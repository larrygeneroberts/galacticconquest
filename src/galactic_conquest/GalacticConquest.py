#!/usr/bin/env python3
"""A clean-room, terminal reimplementation inspired by Galactic Conquest.

The program is intentionally self-contained: it requires Python 3.10+ and no
third-party packages. It is based on externally observable game behaviour,
not recovered original source code.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shlex
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789[];/"
NORMAL_EVENT_CHANCE = 18
MIN_EVENT_CHANCE = NORMAL_EVENT_CHANCE - 3
MAX_EVENT_CHANCE = NORMAL_EVENT_CHANCE + 3
COLORS = ("green", "red", "blue", "cyan", "yellow", "magenta", "white")
COMPUTER_SKILLS = ("low", "medium", "high")
ANSI = {
    "green": "\033[32m",
    "red": "\033[31m",
    "blue": "\033[34m",
    "cyan": "\033[36m",
    "yellow": "\033[33m",
    "magenta": "\033[35m",
    "white": "\033[37m",
    "dim": "\033[90m",
    "reset": "\033[0m",
}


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
    def new(cls, config: GameConfig, names: Iterable[str] | None = None) -> "GalacticConquest":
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
        planets: dict[str, Planet] = {}
        for index, (x, y) in enumerate(positions):
            owner = index if index < config.players else None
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
        return cls(config=config, players=players, planets=planets, fleets=[], rng=rng)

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
        if self.config.turn_messages:
            messages.append(self._turn_commentary())
        return messages

    def resolve_transit_round(self, record_battles: bool = False) -> list[str]:
        """Produce ships and advance fleets after player turns end, without random events."""
        if not self.is_transit_phase():
            raise GameError("the game is not in its post-turn transit phase")
        self.last_battles = []
        for planet in self.planets.values():
            if planet.owner is not None:
                planet.ships += planet.production
        messages = self._advance_fleets(record_battles)
        self.turn += 1
        return messages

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
        if target.owner == fleet.owner:
            target.ships += fleet.ships
            return [f"{attacker} reinforces {target.label} with {fleet.ships} ships."]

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
        return len(living) <= 1

    def is_transit_phase(self) -> bool:
        return self.turn > self.config.turns and bool(self.fleets)

    def turns_remaining(self) -> int:
        return max(0, self.config.turns - self.turn + 1)

    def winner(self) -> Score:
        return self.scores()[0]

    def to_dict(self) -> dict[str, object]:
        return {
            "format": "galactic-conquest-clean-room-v1",
            "config": asdict(self.config),
            "players": [asdict(player) for player in self.players],
            "planets": [asdict(planet) for planet in self.planets.values()],
            "fleets": [asdict(fleet) for fleet in self.fleets],
            "turn": self.turn,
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
            fleets.append(Fleet(**record))

        turn = payload["turn"]
        if type(turn) is not int or turn < 1:
            raise GameError("save file contains an invalid turn number")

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


def computer_turn(game: GalacticConquest, player_id: int, skill: str) -> list[Fleet]:
    """Choose one fleet order using only this computer player's discovered information."""
    skill = skill.lower()
    if skill not in COMPUTER_SKILLS:
        raise GameError(f"computer skill must be one of: {', '.join(COMPUTER_SKILLS)}")
    sources = [
        planet
        for planet in game.planets.values()
        if planet.owner == player_id and planet.ships > 0
    ]
    targets = [planet for planet in game.planets.values() if planet.owner != player_id]
    if not sources or not targets:
        return []

    def target_estimate(target: Planet) -> tuple[int, int]:
        if game.is_discovered(player_id, target.label):
            return target.ships, target.kill_pct
        return 18, 45

    if skill == "low":
        source = game.rng.choice(sources)
        target = game.rng.choice(targets)
        ships = max(1, source.ships // 2)
    elif skill == "medium":
        source = max(sources, key=lambda planet: (planet.ships, planet.production))
        target = min(
            targets,
            key=lambda planet: (
                target_estimate(planet)[0]
                * (1 + target_estimate(planet)[1] / max(1, source.kill_pct)),
                game.travel_time(source.label, planet.label),
            ),
        )
        ships = max(1, source.ships * 2 // 3)
    else:
        options: list[tuple[int, int, str, str]] = []
        for source in sources:
            reserve = max(5, source.production * 2)
            available = source.ships - reserve
            if available <= 0:
                continue
            for target in targets:
                defenders, defender_kill = target_estimate(target)
                required = math.ceil(
                    defenders * (1 + defender_kill / max(1, source.kill_pct)) * 1.05
                )
                if required <= available:
                    options.append(
                        (
                            game.travel_time(source.label, target.label),
                            required,
                            target.label,
                            source.label,
                        )
                    )
        if not options:
            return []
        _, ships, target_label, source_label = min(options)
        source = game.planet(source_label)
        target = game.planet(target_label)

    return [game.issue_order(player_id, source.label, target.label, ships)]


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


def _paint(text: str, color: str, enabled: bool) -> str:
    return f"{ANSI[color]}{text}{ANSI['reset']}" if enabled else text


def render_map(game: GalacticConquest, color: bool, player_id: int) -> str:
    width, height = 78, 22
    canvas = [[" " for _ in range(width)] for _ in range(height)]
    for planet in game.planets.values():
        x = min(width - 1, planet.x)
        y = min(height - 1, planet.y)
        mark = planet.label
        known = game.is_discovered(player_id, planet.label)
        if not known and planet.label.isalpha():
            mark = planet.label.lower()
        shade = (
            "dim"
            if not known
            else "white" if planet.owner is None else game.player(planet.owner).color
        )
        canvas[y][x] = _paint(mark, shade, color)
    body = "\n".join("".join(row).rstrip() for row in canvas)
    return f"Galaxy map — dim/lowercase is unknown; white is neutral\n{body}"


def planet_table(game: GalacticConquest, color: bool, player_id: int) -> str:
    rows = ["Planet  Owner                 Ships  Prod  Kill%  Position"]
    rows.append("------  --------------------  -----  ----  -----  --------")
    for planet in sorted(game.planets.values(), key=lambda item: item.label):
        known = game.is_discovered(player_id, planet.label)
        if known:
            owner = "Neutral" if planet.owner is None else game.player(planet.owner).name
            ships = str(planet.ships)
            production = str(planet.production)
            kill_pct = f"{planet.kill_pct}%"
            shade = "white" if planet.owner is None else game.player(planet.owner).color
        else:
            owner = "Unknown"
            ships = production = kill_pct = "?"
            shade = "dim"
        label = _paint(f"{planet.label:<6}", shade, color)
        rows.append(
            f"{label}  {owner:<20.20}  {ships:>5}  {production:>4}"
            f"  {kill_pct:>5}  ({planet.x:>2}, {planet.y:>2})"
        )
    return "\n".join(rows)


def score_table(game: GalacticConquest) -> str:
    rows = ["Player                Score  Planets  Ships  Transit  Prod  Avg kill"]
    rows.append("--------------------  -----  -------  -----  -------  ----  --------")
    for score in game.scores():
        player = game.player(score.player_id)
        rows.append(
            f"{player.name:<20.20}  {score.value:>5}  {score.planets:>7}  "
            f"{score.ships_on_planets:>5}  {score.ships_in_transit:>7}  "
            f"{score.production:>4}  {score.average_kill_pct:>7.1f}%"
        )
    return "\n".join(rows)


def strategy_summary(score: Score, statistics: BattleStatistics) -> str:
    net_expansion = statistics.planets_captured - statistics.planets_lost
    return (
        f"Expansion: {statistics.planets_captured} captured / "
        f"{statistics.planets_lost} lost (net {net_expansion:+d}). "
        f"Deployment: {score.ships_on_planets:,} stationed / "
        f"{score.ships_in_transit:,} in transit. "
        f"Production: +{score.production:,}/round; "
        f"average kill rate: {score.average_kill_pct:.1f}%."
    )


def game_report(game: GalacticConquest) -> str:
    standings = game.scores()
    if not standings:
        return "Game over: no players to report."

    winner_score = standings[0]
    winner = game.player(winner_score.player_id)
    winner_statistics = game.battle_statistics[winner.id]
    lines = [
        "GALACTIC CONQUEST — FINAL RESULTS",
        "",
        f"WINNER: {winner.name}",
        f"Final score: {winner_score.value:,}",
        f"Empire: {winner_score.planets} planets, "
        f"{winner_score.ships_on_planets:,} ships stationed, "
        f"{winner_score.ships_in_transit:,} ships in transit.",
        "Strategy snapshot: " + strategy_summary(winner_score, winner_statistics),
        f"Battle record: {winner_statistics.battles_won} wins / "
        f"{winner_statistics.battles_lost} losses; "
        f"{winner_statistics.ships_lost:,} ships lost.",
        "",
        "FINAL STANDINGS",
    ]

    for rank, score in enumerate(standings, start=1):
        player = game.player(score.player_id)
        statistics = game.battle_statistics[player.id]
        label = "Winner" if rank == 1 else "Runner-up" if rank == 2 else f"Place {rank}"
        lines.extend(
            (
                f"{rank}. {label}: {player.name} — score {score.value:,}",
                f"   Planets: {score.planets} | ships: {score.ships_on_planets:,} "
                f"stationed, {score.ships_in_transit:,} in transit",
                f"   Production: +{score.production:,}/round | "
                f"average kill rate: {score.average_kill_pct:.1f}%",
                f"   Battles: {statistics.battles_won} wins / "
                f"{statistics.battles_lost} losses | ships lost: "
                f"{statistics.ships_lost:,} | planets captured/lost: "
                f"{statistics.planets_captured}/{statistics.planets_lost}",
            )
        )
    discovered_labels = set().union(*game.discovered_planets.values())
    lines.extend(
        (
            "",
            "DISCOVERED PLANET STATUS",
            "Planet  Current owner        Ships  Production  Kill",
            "------  --------------------  -----  ----------  ----",
        )
    )
    for label in sorted(discovered_labels):
        planet = game.planet(label)
        owner_name = (
            "Neutral"
            if planet.owner is None
            else game.player(planet.owner).name
        )
        lines.append(
            f"{planet.label:<6}  {owner_name:<20.20}  "
            f"{planet.ships:>5,}  {planet.production:>10,}  {planet.kill_pct:>3}%"
        )
    return "\n".join(lines)


HELP = """Commands
  <FROM> <TO> <SHIPS>   Send a wave, for example: A M 12
  end                   End this player's move phase
  map                   Show the galaxy map; unknown planets are dimmed/lowercase
  planets               Show known planet status; unknown details are masked
  status                Show the score table
  fleets                Show ships currently in transit
  dist <FROM> <TO>      Show distance and travel time
  save <FILE>           Save this clean-room game as JSON
  load <FILE>           Load a previously saved clean-room game
  help                  Show this help
  quit                  Quit without advancing the round

Each player may issue multiple waves before using `end`. Orders are visible in
this terminal version; pass the keyboard between players if hidden moves are desired.
"""


def fleet_table(game: GalacticConquest) -> str:
    if not game.fleets:
        return "No ships are in transit."
    rows = ["Owner                 From  To  Ships  Kill%  Turns left"]
    rows.append("--------------------  ----  --  -----  -----  ----------")
    for fleet in game.fleets:
        rows.append(
            f"{game.player(fleet.owner).name:<20.20}  {fleet.origin:>4}  {fleet.destination:>2}"
            f"  {fleet.ships:>5}  {fleet.kill_pct:>4}%  {fleet.turns_left:>10}"
        )
    return "\n".join(rows)


def _announce_turn(game: GalacticConquest, player_id: int, color: bool) -> None:
    player = game.player(player_id)
    owned = sum(planet.owner == player_id for planet in game.planets.values())
    print()
    print(_paint(f"Turn {game.turn}/{game.config.turns}: {player.name}", player.color, color))
    print(f"{owned} planets under your control. Type `help` for commands.")


def take_player_turn(game: GalacticConquest, player_id: int, color: bool) -> GalacticConquest | None:
    _announce_turn(game, player_id, color)
    while True:
        try:
            line = input("order> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if not line:
            return game
        try:
            parts = shlex.split(line)
        except ValueError as exc:
            print(f"Input error: {exc}")
            continue
        command = parts[0].lower()
        try:
            if command in {"end", "done"}:
                return game
            if command in {"quit", "exit"}:
                return None
            if command == "help":
                print(HELP)
            elif command == "map":
                print(render_map(game, color, player_id))
            elif command in {"planets", "planet"}:
                print(planet_table(game, color, player_id))
            elif command in {"status", "score", "scores"}:
                print(score_table(game))
            elif command == "fleets":
                print(fleet_table(game))
            elif command in {"dist", "distance"}:
                if len(parts) != 3:
                    raise GameError("usage: dist <FROM> <TO>")
                distance = game.distance(parts[1], parts[2])
                time = game.travel_time(parts[1], parts[2])
                print(f"{parts[1].upper()} → {parts[2].upper()}: {distance:.1f} light-years; arrival in {time} turn(s).")
            elif command == "save":
                if len(parts) != 2:
                    raise GameError("usage: save <FILE>")
                path = Path(parts[1]).expanduser()
                game.save(path)
                print(f"Saved to {path}.")
            elif command == "load":
                if len(parts) != 2:
                    raise GameError("usage: load <FILE>")
                loaded = GalacticConquest.load(Path(parts[1]).expanduser())
                print(f"Loaded turn {loaded.turn} from {parts[1]}.")
                return loaded
            elif len(parts) == 3:
                fleet = game.issue_order(player_id, parts[0], parts[1], int(parts[2]))
                print(
                    f"Wave launched: {fleet.ships} ships from {fleet.origin} to {fleet.destination}; "
                    f"arrival in {fleet.turns_left} turn(s)."
                )
            else:
                raise GameError("unknown command; type `help`")
        except (GameError, ValueError, OSError) as exc:
            print(f"Cannot apply order: {exc}")


def play(game: GalacticConquest, color: bool) -> int:
    print("Galactic Conquest — clean-room terminal edition")
    print("Inspired by the 1987 game's observable rules and interface. Type `help` during a turn.")
    while not game.is_finished():
        if game.is_transit_phase():
            print("\nPlayer turns are complete; remaining fleets continue automatically.")
            print(fleet_table(game))
            transit_round = 1
            while game.is_transit_phase():
                messages = game.resolve_transit_round()
                print(f"\nTransit-only round {transit_round}")
                for message in messages:
                    print(f"- {message}")
                print(fleet_table(game))
                transit_round += 1
            continue
        if game.turns_remaining() == 2:
            print("\nWARNING: Only 2 turns remain.")
        elif game.turns_remaining() == 1:
            print("\nFINAL TURN.")
        reloaded = False
        for player in game.players:
            if not any(planet.owner == player.id for planet in game.planets.values()):
                continue
            if player.id in game.computer_players:
                print(f"{player.name} is choosing orders.")
                orders = computer_turn(
                    game,
                    player.id,
                    game.computer_players[player.id],
                )
                print(
                    f"{player.name} launched a fleet."
                    if orders
                    else f"{player.name} holds position."
                )
                continue
            result = take_player_turn(game, player.id, color)
            if result is None:
                print("Game ended without resolving this round.")
                return 0
            if result is not game:
                game = result
                reloaded = True
                break
        if reloaded:
            continue
        round_messages = game.resolve_round()
        print("\nRound resolution")
        print("- Round resolved. Check your known planets for updates.")
        if game.config.turn_messages:
            print(round_messages[-1])
        print(score_table(game))

    print(f"\n{game_report(game)}")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean-room terminal Galactic Conquest reimplementation")
    parser.add_argument("--players", type=int, default=3, help="number of players (2–7; default: 3)")
    parser.add_argument("--planets", type=int, default=25, help="number of planets (players–40; default: 25)")
    parser.add_argument("--turns", type=int, default=20, help="maximum rounds (default: 20)")
    parser.add_argument("--seed", type=int, help="seed for a repeatable galaxy")
    parser.add_argument("--names", help="comma-separated player names")
    parser.add_argument("--no-events", action="store_true", help="disable random planet events")
    parser.add_argument("--no-turn-messages", action="store_true", help="disable round commentary")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colour output")
    parser.add_argument("--load", type=Path, help="load a saved clean-room game")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    try:
        if args.load:
            game = GalacticConquest.load(args.load)
        else:
            config = GameConfig(
                players=args.players,
                planets=args.planets,
                turns=args.turns,
                seed=args.seed,
                events=not args.no_events,
                turn_messages=not args.no_turn_messages,
            )
            names = args.names.split(",") if args.names else None
            game = GalacticConquest.new(config, names)
        return play(game, color=not args.no_color)
    except GameError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
