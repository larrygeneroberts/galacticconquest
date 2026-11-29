"""Interactive terminal interface for Galactic Conquest."""

from __future__ import annotations

import argparse
import shlex
import sys
from collections.abc import Callable
from pathlib import Path

from .ai import computer_turn
from .engine import (
    BattleStatistics,
    GameConfig,
    GameError,
    GalacticConquest,
    Score,
)
from .reports import game_report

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

PlayerTurn = Callable[
    [GalacticConquest, int, bool],
    GalacticConquest | None,
]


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
            if not known and planet.owner is None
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


def take_player_turn(
    game: GalacticConquest,
    player_id: int,
    color: bool,
) -> GalacticConquest | None:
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
                travel_time = game.travel_time(parts[1], parts[2])
                print(
                    f"{parts[1].upper()} → {parts[2].upper()}: "
                    f"{distance:.1f} light-years; arrival in {travel_time} turn(s)."
                )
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
                    f"Wave launched: {fleet.ships} ships from {fleet.origin} to "
                    f"{fleet.destination}; arrival in {fleet.turns_left} turn(s)."
                )
            else:
                raise GameError("unknown command; type `help`")
        except (GameError, ValueError, OSError) as exc:
            print(f"Cannot apply order: {exc}")


def play(
    game: GalacticConquest,
    color: bool,
    *,
    take_turn: PlayerTurn | None = None,
) -> int:
    if take_turn is None:
        take_turn = take_player_turn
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
            if player.id < game.next_player_id:
                continue
            game.next_player_id = player.id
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
            result = take_turn(game, player.id, color)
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
    parser = argparse.ArgumentParser(
        description="Clean-room terminal Galactic Conquest reimplementation"
    )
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
