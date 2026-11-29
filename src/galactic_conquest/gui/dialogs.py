"""Battle and final-report dialogs for the desktop interface."""

from __future__ import annotations

import math

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import BattleExchange, BattleReport, GalacticConquest
from ..reports import game_report, strategy_summary
from .theme import PALETTE, PLAYER_COLORS
from .widgets import BattleSceneWidget

class BattleDialog(QDialog):
    def __init__(
        self, game: GalacticConquest, report: BattleReport, parent: QWidget | None
    ):
        super().__init__(parent)
        self.report = report
        self.setWindowTitle(f"Battle for planet {report.planet}")
        self.setMinimumSize(500, 560)
        self.resize(560, 590)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {PALETTE["panel"]}; }}
            QProgressBar {{
                min-height: 24px;
                background-color: #0e1728;
                border: 1px solid #34445d;
                border-radius: 5px;
                text-align: center;
                color: {PALETTE["white"]};
            }}
            QProgressBar::chunk {{ background-color: #3b82f6; border-radius: 4px; }}
            """
        )
        layout = QVBoxLayout(self)
        title = QLabel(f"Battle for planet {report.planet}")
        title.setStyleSheet(
            f"font-size: 19px; font-weight: bold; color: {PALETTE['white']};"
        )
        layout.addWidget(title)

        attacker = game.player(report.attacker_id)
        defender_name = (
            "Neutral defenders"
            if report.defender_id is None
            else game.player(report.defender_id).name
        )
        sides = QHBoxLayout()
        self.attacker_name = QLabel(f"{attacker.name} — attackers")
        self.attacker_name.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {PLAYER_COLORS[attacker.color]};"
        )
        self.defender_name = QLabel(f"{defender_name} — defenders")
        defender_color = (
            PALETTE["white"]
            if report.defender_id is None
            else PLAYER_COLORS[game.player(report.defender_id).color]
        )
        self.defender_name.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {defender_color};"
        )
        sides.addWidget(self.attacker_name)
        sides.addStretch(1)
        sides.addWidget(self.defender_name)
        layout.addLayout(sides)

        self.scene = BattleSceneWidget(
            PLAYER_COLORS[attacker.color],
            defender_color,
            self,
        )
        layout.addWidget(self.scene, 1)

        self.attacker_bar = self._make_ship_bar(
            report.attackers_initial, PLAYER_COLORS[attacker.color]
        )
        self.defender_bar = self._make_ship_bar(
            report.defenders_initial, defender_color
        )
        layout.addWidget(self.attacker_bar)
        layout.addWidget(self.defender_bar)

        self.exchange_label = QLabel("Preparing for battle…")
        self.exchange_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.exchange_label.setStyleSheet(
            f"font-size: 12px; color: {PALETTE['cyan']}; padding: 8px;"
        )
        layout.addWidget(self.exchange_label)
        self.result_label = QLabel()
        self.result_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_label.setWordWrap(True)
        self.result_label.setStyleSheet(
            f"font-size: 14px; font-weight: bold; color: {PALETTE['yellow']};"
        )
        layout.addWidget(self.result_label)
        self.continue_button = QPushButton("Skip animation")
        self.continue_button.clicked.connect(self._handle_battle_button)
        layout.addWidget(self.continue_button)

        self._steps = self._group_exchanges(report.exchanges, 10)
        self._exchange_index = 0
        self._attackers_left = report.attackers_initial
        self._defenders_left = report.defenders_initial
        self._timer = QTimer(self)
        self._timer.setInterval(550)
        self._timer.timeout.connect(self._advance)
        self._timer.start()
        QTimer.singleShot(0, self._advance)

    @staticmethod
    def _make_ship_bar(initial: int, color: str) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, max(1, initial))
        bar.setValue(initial)
        bar.setFormat(f"{initial:,} ships")
        bar.setStyleSheet(
            f"""
            QProgressBar {{
                min-height: 24px;
                background-color: #0e1728;
                border: 1px solid #34445d;
                border-radius: 5px;
                text-align: center;
                color: {PALETTE["white"]};
            }}
            QProgressBar::chunk {{ background-color: {color}; border-radius: 4px; }}
            """
        )
        return bar

    @staticmethod
    def _group_exchanges(
        exchanges: tuple[BattleExchange, ...], max_steps: int
    ) -> tuple[BattleExchange, ...]:
        chunk_size = max(1, math.ceil(len(exchanges) / max_steps))
        return tuple(
            BattleExchange(
                attacker_losses=sum(
                    item.attacker_losses
                    for item in exchanges[index : index + chunk_size]
                ),
                defender_losses=sum(
                    item.defender_losses
                    for item in exchanges[index : index + chunk_size]
                ),
            )
            for index in range(0, len(exchanges), chunk_size)
        )

    def _advance(self) -> None:
        if self._exchange_index >= len(self._steps):
            self._finish_battle()
            return

        exchange = self._steps[self._exchange_index]
        self._attackers_left -= exchange.attacker_losses
        self._defenders_left -= exchange.defender_losses
        self.attacker_bar.setValue(self._attackers_left)
        self.attacker_bar.setFormat(f"{self._attackers_left:,} ships remaining")
        self.defender_bar.setValue(self._defenders_left)
        self.defender_bar.setFormat(f"{self._defenders_left:,} ships remaining")
        self._exchange_index += 1
        self.exchange_label.setText(
            f"Volley {self._exchange_index} of {len(self._steps)}  ·  "
            f"Attackers lost {exchange.attacker_losses}  ·  "
            f"Defenders lost {exchange.defender_losses}"
        )
        self.scene.fire(exchange.attacker_losses, exchange.defender_losses)
        if self._exchange_index == len(self._steps):
            self._finish_battle()

    def _finish_battle(self) -> None:
        self._timer.stop()
        self.scene._timer.stop()
        if self.report.attacker_won:
            result = (
                f"Victory — planet {self.report.planet} captured. "
                f"{self.report.attackers_remaining:,} attacker ships survive."
            )
        else:
            result = (
                f"Defenders hold — {self.report.defenders_remaining:,} ships remain "
                f"on planet {self.report.planet}."
            )
        self.result_label.setText(result)
        self.continue_button.setText("Continue")

    def _handle_battle_button(self) -> None:
        if not self._timer.isActive():
            self.accept()
            return
        self._attackers_left = self.report.attackers_remaining
        self._defenders_left = self.report.defenders_remaining
        self.attacker_bar.setValue(self._attackers_left)
        self.attacker_bar.setFormat(f"{self._attackers_left:,} ships remaining")
        self.defender_bar.setValue(self._defenders_left)
        self.defender_bar.setFormat(f"{self._defenders_left:,} ships remaining")
        self._finish_battle()


class FinalReportDialog(QDialog):
    def __init__(self, game: GalacticConquest, parent: QWidget | None = None):
        super().__init__(parent)
        winner_score = game.winner()
        winner = game.player(winner_score.player_id)
        statistics = game.battle_statistics[winner.id]
        self.setWindowTitle("Game over — final results")
        self.setMinimumSize(680, 560)
        self.resize(760, 660)

        layout = QVBoxLayout(self)
        self.winner_banner = QLabel(f"WINNER  |  {winner.name}")
        self.winner_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.winner_banner.setStyleSheet(
            f"""
            color: {PALETTE["white"]};
            background: #174335;
            border: 2px solid {PALETTE["green"]};
            border-radius: 8px;
            padding: 12px;
            font-size: 20px;
            font-weight: bold;
            """
        )
        layout.addWidget(self.winner_banner)

        empire_summary = QLabel(
            f"Score: {winner_score.value:,}  |  Planets: {winner_score.planets}  |  "
            f"Ships: {winner_score.ships_on_planets:,} stationed, "
            f"{winner_score.ships_in_transit:,} in transit  |  "
            f"Production: +{winner_score.production:,}/round  |  "
            f"Average kill rate: {winner_score.average_kill_pct:.1f}%"
        )
        empire_summary.setWordWrap(True)
        layout.addWidget(empire_summary)

        self.strategy_label = QLabel(
            f"STRATEGY SNAPSHOT\n{strategy_summary(winner_score, statistics)}\n"
            f"Combat: {statistics.battles_won} wins / {statistics.battles_lost} losses; "
            f"{statistics.ships_lost:,} ships lost."
        )
        self.strategy_label.setWordWrap(True)
        self.strategy_label.setStyleSheet(
            f"""
            color: {PALETTE["yellow"]};
            background: {PALETTE["panel_alt"]};
            border-left: 4px solid {PALETTE["yellow"]};
            border-radius: 4px;
            padding: 10px;
            font-weight: bold;
            """
        )
        layout.addWidget(self.strategy_label)

        standings_label = QLabel("FINAL STANDINGS")
        standings_label.setStyleSheet(
            f"color: {PALETTE['cyan']}; font-weight: bold; font-size: 13px;"
        )
        layout.addWidget(standings_label)
        self.report_text = QPlainTextEdit()
        self.report_text.setReadOnly(True)
        self.report_text.setPlainText(game_report(game))
        self.report_text.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        layout.addWidget(self.report_text, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
