"""Core game models and rules for Galactic Conquest."""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789[];/"
NORMAL_EVENT_CHANCE = 18
MIN_EVENT_CHANCE = NORMAL_EVENT_CHANCE - 3
MAX_EVENT_CHANCE = NORMAL_EVENT_CHANCE + 3
COLORS = ("green", "red", "blue", "cyan", "yellow", "magenta", "white")
COMPUTER_SKILLS = ("low", "medium", "high")


class GameError(ValueError):
    """Raised when a command cannot be applied to the current game state."""


@dataclass
class GameConfig:
    players: int = 3
    planets: int = 25
    turns: int = 20
    seed: int | None = None
    events: bool = True
    turn_messages: bool = True
    event_chance: int = NORMAL_EVENT_CHANCE
    teams: list[int] | None = None
    layout: str = "random"
    victory: str = "score"

    def validate(self) -> None:
        if any(
            type(value) is not int for value in (self.players, self.planets, self.turns)
        ):
            raise GameError("players, planets, and turns must be integers")
        if self.seed is not None and type(self.seed) is not int:
            raise GameError("seed must be an integer")
        if type(self.events) is not bool or type(self.turn_messages) is not bool:
            raise GameError("event and turn-message settings must be boolean")
        if not 2 <= self.players <= 7:
            raise GameError("players must be between 2 and 7")
        if not self.players <= self.planets <= min(40, len(LABELS)):
            raise GameError("planets must be between the player count and 40")
        if self.layout not in ("random", "balanced") or self.victory not in ("score", "majority", "domination"):
            raise GameError("invalid galaxy layout or victory condition")
        if self.teams is not None and (
            not isinstance(self.teams, list) or len(self.teams) != self.players
            or any(type(team) is not int or not 0 <= team < self.players for team in self.teams)
            or len(set(self.teams)) < 2
        ):
            raise GameError("teams must assign every player to one of at least two teams")
        if self.turns < 1:
            raise GameError("turns must be at least 1")
        if (
            type(self.event_chance) is not int
            or not MIN_EVENT_CHANCE <= self.event_chance <= MAX_EVENT_CHANCE
        ):
            raise GameError(
                f"event chance must be between {MIN_EVENT_CHANCE}% and "
                f"{MAX_EVENT_CHANCE}%"
            )


@dataclass
class Player:
    id: int
    name: str
    color: str


@dataclass
class Planet:
    label: str
    x: int
    y: int
    owner: int | None
    ships: int
    production: int
    kill_pct: int
    home: bool = False


@dataclass
class Fleet:
    owner: int
    origin: str
    destination: str
    ships: int
    kill_pct: int
    turns_left: int


@dataclass(frozen=True)
class BattleExchange:
    attacker_losses: int
    defender_losses: int


@dataclass(frozen=True)
class BattleReport:
    planet: str
    attacker_id: int
    defender_id: int | None
    attackers_initial: int
    defenders_initial: int
    attackers_remaining: int
    defenders_remaining: int
    attacker_won: bool
    exchanges: tuple[BattleExchange, ...]


@dataclass
class BattleStatistics:
    battles_won: int = 0
    battles_lost: int = 0
    ships_lost: int = 0
    planets_captured: int = 0
    planets_lost: int = 0


@dataclass
class Score:
    player_id: int
    planets: int
    ships_on_planets: int
    ships_in_transit: int
    production: int
    average_kill_pct: float

    @property
    def total_ships(self) -> int:
        return self.ships_on_planets + self.ships_in_transit

    @property
    def value(self) -> int:
        """A transparent tiebreak value; it is not claimed to match 1987 scoring."""
        return self.planets * 1_000 + self.total_ships * 5 + self.production * 20


@dataclass
class GalacticConquest:
    config: GameConfig
    players: list[Player]
    planets: dict[str, Planet]
    fleets: list[Fleet]
    turn: int = 1
    next_player_id: int = 0
    rng: random.Random = field(default_factory=random.Random, repr=False)
    discovered_planets: dict[int, set[str]] = field(default_factory=dict)
    computer_players: dict[int, str] = field(default_factory=dict)
    battle_statistics: dict[int, BattleStatistics] = field(default_factory=dict)
    last_battles: list[BattleReport] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        for player in self.players:
            self.discovered_planets.setdefault(player.id, set())
            self.battle_statistics.setdefault(player.id, BattleStatistics())
        for planet in self.planets.values():
            if planet.owner is not None:
                self.discovered_planets.setdefault(planet.owner, set()).add(planet.label)

    @classmethod
    def new(cls, config: GameConfig, names: Iterable[str] | None = None, *, starting_planets: Iterable[str] | None = None) -> "GalacticConquest":
        config.validate()
        if isinstance(names, str):
            raise GameError("player names must be provided as a list of names")
        if names is None:
            name_list = []
        else:
            try:
                name_list = list(names)
            except TypeError as exc:
                raise GameError("player names must be an iterable of names") from exc
        if any(not isinstance(name, str) for name in name_list):
            raise GameError("player names must be text")
        if any(not name.isprintable() for name in name_list):
            raise GameError("player names cannot contain control characters")
        name_list = [name.strip() for name in name_list if name.strip()]
        players = [
            Player(i, (name_list[i] if i < len(name_list) else f"Player {i + 1}")[:20], COLORS[i])
            for i in range(config.players)
        ]
        rng = random.Random(config.seed)
        positions = _make_positions(config.planets, rng)
        if starting_planets is None:
            home_labels = rng.sample(list(LABELS[:config.planets]), config.players)
        else:
            home_labels = list(starting_planets)
            if (len(home_labels) != config.players or len(set(home_labels)) != config.players
                    or any(label not in LABELS[:config.planets] for label in home_labels)):
                raise GameError("starting planets must name one distinct planet per player")
        if config.layout == "balanced" and starting_planets is None:
            selected = [rng.randrange(len(positions))]
            while len(selected) < config.players:
                selected.append(max((i for i in range(len(positions)) if i not in selected),
                    key=lambda i: min(math.dist(positions[i], positions[j]) for j in selected)))
            home_labels = [LABELS[i] for i in selected]
        home_owners = {label: player_id for player_id, label in enumerate(home_labels)}
        planets: dict[str, Planet] = {}
        for index, (x, y) in enumerate(positions):
            owner = home_owners.get(LABELS[index])
            planets[LABELS[index]] = Planet(
                label=LABELS[index],
                x=x,
                y=y,
                owner=owner,
                ships=45 if owner is not None else rng.randint(8, 28),
                production=5 if owner is not None else rng.randint(2, 5),
                kill_pct=55 if owner is not None else rng.randint(35, 50),
                home=owner is not None,
            )
        if config.layout == "balanced":
            for planet in planets.values():
                if planet.owner is None:
                    planet.ships, planet.production, planet.kill_pct = 18, 3, 45
        return cls(config=config, players=players, planets=planets, fleets=[], rng=rng)

    def team(self, player_id: int) -> int:
        return self.config.teams[player_id] if self.config.teams is not None else player_id

    def allied(self, first: int | None, second: int | None) -> bool:
        return first is not None and second is not None and self.team(first) == self.team(second)

    def player(self, player_id: int) -> Player:
        return self.players[player_id]

    def planet(self, label: str) -> Planet:
        try:
            return self.planets[label.upper()]
        except KeyError as exc:
            raise GameError(f"unknown planet {label!r}") from exc

    def is_discovered(self, player_id: int, label: str) -> bool:
        return label.upper() in self.discovered_planets.get(player_id, set())

    def distance(self, origin: str, destination: str) -> float:
        a, b = self.planet(origin), self.planet(destination)
        return math.hypot(a.x - b.x, a.y - b.y) * 0.5

    def travel_time(self, origin: str, destination: str) -> int:
        if origin.upper() == destination.upper():
            return 1
        return max(1, math.ceil(self.distance(origin, destination)))

    def issue_order(self, player_id: int, origin: str, destination: str, ships: int) -> Fleet:
        if self.is_finished():
            raise GameError("the game is over; no more fleet orders can be issued")
        if self.turn > self.config.turns:
            raise GameError("player turns are over; fleets are continuing automatically")
        source = self.planet(origin)
        target = self.planet(destination)
        if source.owner != player_id:
            raise GameError(f"{source.label} is not controlled by {self.player(player_id).name}")
        if source.label == target.label:
            raise GameError("origin and destination must differ")
        if ships < 1:
            raise GameError("send at least one ship")
        if ships > source.ships:
            raise GameError(f"{source.label} has only {source.ships} ships")
        source.ships -= ships
        fleet = Fleet(
            owner=player_id,
            origin=source.label,
            destination=target.label,
            ships=ships,
            kill_pct=source.kill_pct,
            turns_left=self.travel_time(source.label, target.label),
        )
        self.fleets.append(fleet)
        return fleet

    def resolve_round(self, record_battles: bool = False) -> list[str]:
        """Produce ships, move fleets, settle arrivals, then apply at most one event."""
        self._validate_arriving_battles()
        self.last_battles = []
        messages: list[str] = []
        for planet in self.planets.values():
            if planet.owner is not None:
                planet.ships += planet.production

        messages.extend(self._advance_fleets(record_battles))
        if self.config.events:
            event = self._random_event()
            if event:
                messages.append(event)
        self.turn += 1
        self.next_player_id = 0
        if self.config.turn_messages:
            messages.append(self._turn_commentary())
        return messages

    def resolve_transit_round(self, record_battles: bool = False) -> list[str]:
        """Produce ships and advance fleets after player turns end, without random events."""
        if not self.is_transit_phase():
            raise GameError("the game is not in its post-turn transit phase")
        self._validate_arriving_battles()
        self.last_battles = []
        for planet in self.planets.values():
            if planet.owner is not None:
                planet.ships += planet.production
        messages = self._advance_fleets(record_battles)
        self.turn += 1
        self.next_player_id = 0
        return messages

    def _validate_arriving_battles(self) -> None:
        for fleet in self.fleets:
            target = self.planet(fleet.destination)
            if (fleet.turns_left <= 1 and not self.allied(fleet.owner, target.owner)
                    and fleet.kill_pct == 0 and target.kill_pct == 0
                    and (target.ships > 0 or (target.owner is not None and target.production > 0))):
                raise GameError("Cannot resolve a battle when both sides have zero combat rating")

    def _advance_fleets(self, record_battles: bool) -> list[str]:
        messages: list[str] = []
        arrivals: list[Fleet] = []
        still_in_transit: list[Fleet] = []
        for fleet in self.fleets:
            fleet.turns_left -= 1
            (arrivals if fleet.turns_left <= 0 else still_in_transit).append(fleet)
        self.fleets = still_in_transit

        for fleet in arrivals:
            messages.extend(self._resolve_arrival(fleet, record_battle=record_battles))
        return messages

    def _turn_commentary(self) -> str:
        selector = random.Random(
            f"{self.turn}:{self.config.seed}:{self.rng.getstate()!r}"
        )
        family = selector.randrange(4)
        if family == 0:
            return selector.choice(
                (
                    "Sector weather stations report a vivid meteor shower beyond the outer routes.",
                    "The Galactic Beacon is relaying civilian traffic across the inhabited systems.",
                    "A trade bulletin lists a refurbished survey craft; delivery is negotiable.",
                    "Cartographers are requesting fresh route data from passing captains.",
                )
            )
        if family == 1:
            score = selector.choice(self.scores())
            player = self.player(score.player_id)
            detail = selector.randrange(8)
            if detail == 0:
                return f"Fleet register: {player.name} has {score.ships_on_planets:,} ships stationed planetside."
            if detail == 1:
                return f"Long-range sensors track {score.ships_in_transit:,} ships moving for {player.name}."
            if detail == 2:
                return f"Territory report: {player.name} currently controls {score.planets} planets."
            if detail == 3:
                return f"Shipyards under {player.name} produce {score.production:,} ships per round."
            if detail == 4:
                return (
                    f"{player.name}'s worlds average a {score.average_kill_pct:.1f}% "
                    "attack rating."
                )
            if detail == 5:
                return f"Strategic index update: {player.name} is rated at {score.value:,}."
            if detail == 6:
                return f"Planetary garrisons for {player.name} total {score.ships_on_planets:,} ships."
            if score.planets:
                average = score.total_ships / score.planets
                return f"{player.name} averages {average:.1f} ships per controlled world."
            return (
                f"{player.name} has no controlled planets; "
                f"{score.ships_in_transit:,} ships remain in flight."
            )
        if family == 2:
            standings = self.scores()
            fleets_in_transit = len(self.fleets)
            first = self.player(standings[0].player_id)
            last = self.player(standings[-1].player_id)
            commentary = [
                f"Current standings put {first.name} in front, with the next round still to play.",
                f"{last.name} has room to improve its position before the campaign ends.",
                f"Flight control is monitoring {fleets_in_transit} active fleets across the galaxy.",
                "Command analysts recommend checking fleet destinations before issuing new orders.",
                "Long-range diplomacy is quiet; several systems are waiting for the next move.",
            ]
            if len(self.players) > 1:
                other_players = [player for player in self.players if player.id != first.id]
                other = selector.choice(other_players)
                commentary.append(
                    f"Observers are watching the strategic distance between "
                    f"{first.name} and {other.name}."
                )
            return selector.choice(commentary)

        color_counts: dict[str, int] = {"unclaimed": 0}
        for player in self.players:
            color_counts[player.color] = 0
        for planet in self.planets.values():
            color = (
                "unclaimed"
                if planet.owner is None
                else self.player(planet.owner).color
            )
            color_counts[color] += 1
        highest_count = max(color_counts.values())
        dominant_color = selector.choice(
            [
                color
                for color, count in color_counts.items()
                if count == highest_count
            ]
        )
        if dominant_color == "unclaimed":
            return f"Map census: {highest_count} planets remain outside every empire."
        return (
            f"Map census: {dominant_color} markers currently identify "
            f"{highest_count} planets."
        )

    def _resolve_arrival(self, fleet: Fleet, record_battle: bool = False) -> list[str]:
        target = self.planet(fleet.destination)
        attacker = self.player(fleet.owner).name
        if self.allied(target.owner, fleet.owner):
            target.ships += fleet.ships
            return [f"{attacker} reinforces {target.label} with {fleet.ships} ships."]

        if fleet.kill_pct == 0 and target.kill_pct == 0 and target.ships > 0:
            raise GameError("Cannot resolve a battle when both sides have zero combat rating")
        original_owner = target.owner
        attackers = fleet.ships
        defenders = target.ships
        attackers_initial = attackers
        defenders_initial = defenders
        defender_kill = target.kill_pct + (self.rng.randint(0, 12) if target.home else 0)
        defender_kill = min(90, defender_kill)
        exchanges: list[BattleExchange] = []
        while attackers and defenders:
            attacker_losses = 0
            defender_losses = 0
            if self.rng.randrange(100) < fleet.kill_pct:
                defenders -= 1
                defender_losses += 1
            if defenders and self.rng.randrange(100) < defender_kill:
                attackers -= 1
                attacker_losses += 1
            if record_battle:
                exchanges.append(BattleExchange(attacker_losses, defender_losses))

        attacker_stats = self.battle_statistics[fleet.owner]
        attacker_stats.ships_lost += attackers_initial - attackers
        if defenders:
            attacker_stats.battles_lost += 1
            if original_owner is not None:
                defender_stats = self.battle_statistics[original_owner]
                defender_stats.battles_won += 1
                defender_stats.ships_lost += defenders_initial - defenders
        else:
            attacker_stats.battles_won += 1
            attacker_stats.planets_captured += 1
            if original_owner is not None:
                defender_stats = self.battle_statistics[original_owner]
                defender_stats.battles_lost += 1
                defender_stats.ships_lost += defenders_initial
                defender_stats.planets_lost += 1

        if defenders:
            if record_battle:
                self.last_battles.append(
                    BattleReport(
                        planet=target.label,
                        attacker_id=fleet.owner,
                        defender_id=target.owner,
                        attackers_initial=attackers_initial,
                        defenders_initial=defenders_initial,
                        attackers_remaining=attackers,
                        defenders_remaining=defenders,
                        attacker_won=False,
                        exchanges=tuple(exchanges),
                    )
                )
            target.ships = defenders
            return [
                f"{attacker}'s attack on {target.label} fails: "
                f"{defenders} defending ships remain."
            ]

        target.owner = fleet.owner
        target.ships = attackers
        target.home = False
        target.kill_pct = max(30, fleet.kill_pct - self.rng.randint(0, 5))
        self.discovered_planets.setdefault(fleet.owner, set()).add(target.label)
        if record_battle:
            self.last_battles.append(
                BattleReport(
                    planet=target.label,
                    attacker_id=fleet.owner,
                    defender_id=original_owner,
                    attackers_initial=attackers_initial,
                    defenders_initial=defenders_initial,
                    attackers_remaining=attackers,
                    defenders_remaining=0,
                    attacker_won=True,
                    exchanges=tuple(exchanges),
                )
            )
        old_name = "Neutral" if original_owner is None else self.player(original_owner).name
        return [
            f"{attacker} captures {target.label} from {old_name}; {attackers} ships survive."
        ]

    def _random_event(self) -> str | None:
        if self.rng.random() >= self.config.event_chance / 100:
            return None
        controlled = [planet for planet in self.planets.values() if planet.owner is not None]
        if not controlled:
            return None
        planet = self.rng.choice(controlled)
        roll = self.rng.choice(("ships", "production_up", "production_down", "kill_up", "kill_down", "revolt"))
        if roll == "ships":
            bonus = self.rng.randint(4, 15)
            planet.ships += bonus
            return f"New ships reach {planet.label}: +{bonus} ships."
        if roll == "production_up":
            planet.production = min(12, planet.production + 1)
            return f"Strong economy on {planet.label}: production is now {planet.production}."
        if roll == "production_down":
            planet.production = max(1, planet.production - 1)
            return f"Morale falls on {planet.label}: production is now {planet.production}."
        if roll == "kill_up":
            planet.kill_pct = min(85, planet.kill_pct + 5)
            return f"Ammunition improves on {planet.label}: kill rate is now {planet.kill_pct}%."
        if roll == "kill_down":
            planet.kill_pct = max(20, planet.kill_pct - 5)
            return f"Bad ammunition reaches {planet.label}: kill rate is now {planet.kill_pct}%."
        if planet.home or planet.ships < 2:
            return None
        previous_owner = planet.owner
        new_owner = self.rng.choice(
            [player for player in self.players if player.id != previous_owner]
        )
        planet.owner = new_owner.id
        planet.home = False
        planet.ships = max(1, planet.ships // 2)
        self.discovered_planets.setdefault(new_owner.id, set()).add(planet.label)
        return (
            f"Residents of {planet.label} transfer their allegiance to {new_owner.name}; "
            f"{planet.ships} ships remain."
        )

    def scores(self) -> list[Score]:
        scores: list[Score] = []
        for player in self.players:
            owned = [planet for planet in self.planets.values() if planet.owner == player.id]
            transit = sum(fleet.ships for fleet in self.fleets if fleet.owner == player.id)
            scores.append(
                Score(
                    player_id=player.id,
                    planets=len(owned),
                    ships_on_planets=sum(planet.ships for planet in owned),
                    ships_in_transit=transit,
                    production=sum(planet.production for planet in owned),
                    average_kill_pct=(sum(planet.kill_pct for planet in owned) / len(owned) if owned else 0.0),
                )
            )
        return sorted(scores, key=lambda score: (score.value, score.planets, score.total_ships), reverse=True)

    def is_finished(self) -> bool:
        living = {planet.owner for planet in self.planets.values() if planet.owner is not None}
        if self.turn > self.config.turns:
            return not self.fleets
        coalitions = {self.team(owner) for owner in living}
        if self.config.victory == "majority":
            if any(sum(p.owner is not None and self.team(p.owner) == team for p in self.planets.values())
                   > len(self.planets) // 2 for team in coalitions):
                return True
        if self.config.victory == "domination":
            return len(coalitions) <= 1 and all(p.owner is not None for p in self.planets.values())
        return len(coalitions) <= 1

    def is_transit_phase(self) -> bool:
        return self.turn > self.config.turns and bool(self.fleets)

    def turns_remaining(self) -> int:
        return max(0, self.config.turns - self.turn + 1)

    def winning_team(self) -> int:
        totals = {}
        planets = {}
        for score in self.scores():
            team = self.team(score.player_id)
            totals[team] = totals.get(team, 0) + score.value
            planets[team] = planets.get(team, 0) + score.planets
        if self.config.victory == "majority":
            majority = next((team for team, count in planets.items() if count > len(self.planets)//2), None)
            if majority is not None:
                return majority
        living = [team for team, count in planets.items() if count]
        if len(living) == 1:
            return living[0]
        return max(totals, key=lambda team: totals[team])

    def winner(self) -> Score:
        team = self.winning_team()
        return next(score for score in self.scores() if self.team(score.player_id) == team)

    def to_dict(self) -> dict[str, object]:
        return {
            "format": "galactic-conquest-clean-room-v1",
            "config": asdict(self.config),
            "players": [asdict(player) for player in self.players],
            "planets": [asdict(planet) for planet in self.planets.values()],
            "fleets": [asdict(fleet) for fleet in self.fleets],
            "turn": self.turn,
            "next_player_id": self.next_player_id,
            "discovered_planets": {
                str(player_id): sorted(labels)
                for player_id, labels in self.discovered_planets.items()
            },
            "computer_players": {
                str(player_id): skill for player_id, skill in self.computer_players.items()
            },
            "battle_statistics": {
                str(player_id): asdict(statistics)
                for player_id, statistics in self.battle_statistics.items()
            },
            "rng_state": self.rng.getstate(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> "GalacticConquest":
        if not isinstance(payload, dict):
            raise GameError("save file must contain an object")
        required_fields = {
            "format",
            "config",
            "players",
            "planets",
            "fleets",
            "turn",
            "rng_state",
        }
        optional_fields = {
            "next_player_id",
            "discovered_planets",
            "computer_players",
            "battle_statistics",
        }
        if (
            not required_fields.issubset(payload)
            or set(payload) - required_fields - optional_fields
        ):
            raise GameError("save file has an invalid structure")
        if payload.get("format") != "galactic-conquest-clean-room-v1":
            raise GameError("not a save file from this reimplementation")

        raw_config = payload["config"]
        config_fields = set(GameConfig.__dataclass_fields__)
        if (
            not isinstance(raw_config, dict)
            or not {"players", "planets", "turns"}.issubset(raw_config)
            or set(raw_config) - config_fields
        ):
            raise GameError("save file has invalid game settings")
        try:
            config = GameConfig(**raw_config)
        except TypeError as exc:
            raise GameError("save file has invalid game settings") from exc
        config.validate()

        raw_players = payload["players"]
        player_fields = {"id", "name", "color"}
        if not isinstance(raw_players, list) or len(raw_players) != config.players:
            raise GameError("save file contains invalid player data")
        players: list[Player] = []
        for record in raw_players:
            if not isinstance(record, dict) or set(record) != player_fields:
                raise GameError("save file contains invalid player data")
            if (
                type(record["id"]) is not int
                or not isinstance(record["name"], str)
                or not record["name"].strip()
                or len(record["name"]) > 20
                or not record["name"].isprintable()
                or record["color"] not in COLORS
            ):
                raise GameError("save file contains invalid player data")
            players.append(Player(**record))
        if [player.id for player in players] != list(range(config.players)):
            raise GameError("save file contains inconsistent player IDs")

        raw_planets = payload["planets"]
        required_planet_fields = {
            "label",
            "x",
            "y",
            "owner",
            "ships",
            "production",
            "kill_pct",
        }
        allowed_planet_fields = required_planet_fields | {"home"}
        if not isinstance(raw_planets, list) or len(raw_planets) != config.planets:
            raise GameError("save file contains invalid planet data")
        planets: dict[str, Planet] = {}
        for record in raw_planets:
            if (
                not isinstance(record, dict)
                or not required_planet_fields.issubset(record)
                or set(record) - allowed_planet_fields
            ):
                raise GameError("save file contains invalid planet data")
            label = record["label"]
            owner = record["owner"]
            if (
                not isinstance(label, str)
                or label not in LABELS
                or label in planets
                or (
                    owner is not None
                    and (type(owner) is not int or owner not in range(config.players))
                )
                or type(record["x"]) is not int
                or not 0 <= record["x"] < 78
                or type(record["y"]) is not int
                or not 0 <= record["y"] < 22
                or type(record["ships"]) is not int
                or record["ships"] < 0
                or type(record["production"]) is not int
                or record["production"] < 0
                or type(record["kill_pct"]) is not int
                or not 0 <= record["kill_pct"] <= 100
                or type(record.get("home", False)) is not bool
            ):
                raise GameError("save file contains invalid planet data")
            planets[label] = Planet(**{**record, "home": record.get("home", False)})

        if len(players) != config.players or not planets:
            raise GameError("save file contains inconsistent player or planet data")

        raw_fleets = payload["fleets"]
        fleet_fields = {
            "owner",
            "origin",
            "destination",
            "ships",
            "kill_pct",
            "turns_left",
        }
        if not isinstance(raw_fleets, list):
            raise GameError("save file contains invalid fleet data")
        fleets: list[Fleet] = []
        for record in raw_fleets:
            if not isinstance(record, dict) or set(record) != fleet_fields:
                raise GameError("save file contains invalid fleet data")
            if (
                type(record["owner"]) is not int
                or record["owner"] not in range(config.players)
                or not isinstance(record["origin"], str)
                or record["origin"] not in planets
                or not isinstance(record["destination"], str)
                or record["destination"] not in planets
                or record["origin"] == record["destination"]
                or type(record["ships"]) is not int
                or record["ships"] < 1
                or type(record["kill_pct"]) is not int
                or not 0 <= record["kill_pct"] <= 100
                or type(record["turns_left"]) is not int
                or record["turns_left"] < 1
            ):
                raise GameError("save file contains invalid fleet data")
            target = planets[record['destination']]
            same_team = target.owner == record['owner'] or (target.owner is not None and config.teams is not None
                        and config.teams[target.owner] == config.teams[record['owner']])
            if (not same_team and record['kill_pct'] == 0 and target.kill_pct == 0
                    and (target.ships > 0 or (target.owner is not None and target.production > 0))):
                raise GameError("save file contains a zero-damage battle that cannot be resolved")
            fleets.append(Fleet(**record))

        turn = payload["turn"]
        if type(turn) is not int or turn < 1:
            raise GameError("save file contains an invalid turn number")

        next_player_id = payload.get("next_player_id", 0)
        if type(next_player_id) is not int or next_player_id not in range(config.players):
            raise GameError("save file contains an invalid next player ID")

        raw_discoveries = payload.get("discovered_planets", {})
        if not isinstance(raw_discoveries, dict):
            raise GameError("save file has invalid planet discovery data")
        discovered_planets: dict[int, set[str]] = {}
        for raw_player_id, raw_labels in raw_discoveries.items():
            try:
                player_id = int(raw_player_id)
            except (TypeError, ValueError) as exc:
                raise GameError("save file has invalid planet discovery data") from exc
            if (
                str(player_id) != raw_player_id
                or player_id not in range(len(players))
                or player_id in discovered_planets
                or not isinstance(raw_labels, list)
            ):
                raise GameError("save file has invalid planet discovery data")
            labels: set[str] = set()
            for label in raw_labels:
                if not isinstance(label, str) or label.upper() not in planets:
                    raise GameError("save file has invalid planet discovery data")
                labels.add(label.upper())
            if len(labels) != len(raw_labels):
                raise GameError("save file has invalid planet discovery data")
            discovered_planets[player_id] = labels
        raw_computer_players = payload.get("computer_players", {})
        if not isinstance(raw_computer_players, dict):
            raise GameError("save file has invalid computer-player data")
        computer_players: dict[int, str] = {}
        for raw_player_id, raw_skill in raw_computer_players.items():
            try:
                player_id = int(raw_player_id)
            except (TypeError, ValueError) as exc:
                raise GameError("save file has invalid computer-player data") from exc
            if (
                str(player_id) != raw_player_id
                or player_id not in range(len(players))
                or player_id in computer_players
                or not isinstance(raw_skill, str)
                or raw_skill.lower() not in COMPUTER_SKILLS
            ):
                raise GameError("save file has invalid computer-player data")
            computer_players[player_id] = raw_skill.lower()
        raw_battle_statistics = payload.get("battle_statistics", {})
        if not isinstance(raw_battle_statistics, dict):
            raise GameError("save file has invalid battle statistics")
        battle_statistics: dict[int, BattleStatistics] = {}
        for raw_player_id, raw_statistics in raw_battle_statistics.items():
            try:
                player_id = int(raw_player_id)
            except (TypeError, ValueError) as exc:
                raise GameError("save file has invalid battle statistics") from exc
            if player_id not in range(len(players)) or not isinstance(raw_statistics, dict):
                raise GameError("save file has invalid battle statistics")
            if str(player_id) != raw_player_id or player_id in battle_statistics:
                raise GameError("save file has invalid battle statistics")
            statistics_fields = set(BattleStatistics.__dataclass_fields__)
            if set(raw_statistics) - statistics_fields:
                raise GameError("save file has invalid battle statistics")
            try:
                statistics = BattleStatistics(**raw_statistics)
            except TypeError as exc:
                raise GameError("save file has invalid battle statistics") from exc
            if any(
                type(value) is not int or value < 0
                for value in asdict(statistics).values()
            ):
                raise GameError("save file has invalid battle statistics")
            battle_statistics[player_id] = statistics
        game = cls(
            config=config,
            players=players,
            planets=planets,
            fleets=fleets,
            turn=turn,
            next_player_id=next_player_id,
            discovered_planets=discovered_planets,
            computer_players=computer_players,
            battle_statistics=battle_statistics,
        )
        try:
            game.rng.setstate(_tupleify(payload["rng_state"]))
        except (TypeError, ValueError, IndexError) as exc:
            raise GameError("save file has an invalid random-state field") from exc
        return game

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "GalacticConquest":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise GameError(f"cannot read save file: {exc}") from exc
        except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
            raise GameError(f"invalid save file: {exc}") from exc
        if not isinstance(payload, dict):
            raise GameError("save file must contain an object")
        return cls.from_dict(payload)


def _make_positions(count: int, rng: random.Random) -> list[tuple[int, int]]:
    """Place labels on an 80x24-like board while keeping symbols readable."""
    positions: list[tuple[int, int]] = []
    attempts = 0
    minimum = 3
    while len(positions) < count:
        x, y = rng.randint(2, 75), rng.randint(1, 20)
        if all(math.hypot(x - old_x, y - old_y) >= minimum for old_x, old_y in positions):
            positions.append((x, y))
            attempts = 0
            continue
        attempts += 1
        if attempts > 2_000:
            minimum = max(1, minimum - 1)
            attempts = 0
    return positions


def _tupleify(value: object) -> object:
    """Restore JSON lists to the tuple shape expected by random.setstate()."""
    if isinstance(value, list):
        return tuple(_tupleify(item) for item in value)
    return value
