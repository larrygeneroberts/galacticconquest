"""Compatibility imports and the legacy terminal-game entry point."""

from __future__ import annotations

from . import terminal as _terminal
from .ai import computer_turn
from .engine import (
    COLORS,
    COMPUTER_SKILLS,
    LABELS,
    MAX_EVENT_CHANCE,
    MIN_EVENT_CHANCE,
    NORMAL_EVENT_CHANCE,
    BattleExchange,
    BattleReport,
    BattleStatistics,
    Fleet,
    GameConfig,
    GameError,
    GalacticConquest,
    Planet,
    Player,
    Score,
)
from .reports import game_report, strategy_summary
from .terminal import (
    ANSI,
    HELP,
    _announce_turn,
    _paint,
    fleet_table,
    parse_args,
    planet_table,
    render_map,
    score_table,
    take_player_turn,
)

__all__ = [
    "ANSI",
    "BattleExchange",
    "BattleReport",
    "BattleStatistics",
    "COLORS",
    "COMPUTER_SKILLS",
    "Fleet",
    "GameConfig",
    "GameError",
    "GalacticConquest",
    "HELP",
    "LABELS",
    "MAX_EVENT_CHANCE",
    "MIN_EVENT_CHANCE",
    "NORMAL_EVENT_CHANCE",
    "Planet",
    "Player",
    "Score",
    "_announce_turn",
    "_paint",
    "computer_turn",
    "fleet_table",
    "game_report",
    "main",
    "parse_args",
    "planet_table",
    "play",
    "render_map",
    "score_table",
    "strategy_summary",
    "take_player_turn",
]


def play(game: GalacticConquest, color: bool) -> int:
    return _terminal.play(game, color, take_turn=take_player_turn)


def main(argv: list[str] | None = None) -> int:
    return _terminal.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
