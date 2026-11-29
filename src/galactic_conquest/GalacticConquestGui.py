#!/usr/bin/env python3
"""Cross-platform Qt desktop interface for the clean-room game engine."""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .ai import computer_turn
from .engine import (
    BattleExchange,
    BattleReport,
    COMPUTER_SKILLS,
    Fleet,
    GameConfig,
    GameError,
    GalacticConquest,
    MAX_EVENT_CHANCE,
    MIN_EVENT_CHANCE,
    NORMAL_EVENT_CHANCE,
    Planet,
    Score,
)
from .reports import (
    game_report,
    strategy_summary,
)

from .gui.dialogs import BattleDialog, FinalReportDialog
from .gui.theme import PALETTE, PLAYER_COLORS
from .gui.widgets import BattleSceneWidget, GalaxyMapWidget, NewsTicker


class GalacticConquestGUI(QMainWindow):
    """Dashboard-style Qt interface for the Galactic Conquest game."""

    def __init__(self, game: GalacticConquest):
        super().__init__()
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont))
        self.game = game
        self.turn_order: list[int] = []
        self.turn_order_index = 0
        self.active_player_id = 0
        self._computer_turn_pending = False
        self._game_over_shown = False
        self._transit_timer = QTimer(self)
        self._transit_timer.setSingleShot(True)
        self._transit_timer.timeout.connect(self._advance_transit_round)
        self.messages = ["Galaxy established. Select a friendly planet, then a destination."]

        self.setWindowTitle("Galactic Conquest — Clean-Room Edition")
        self.setMinimumSize(1000, 760)
        self.resize(1200, 780)
        self.setStyleSheet(
            f"""
            QWidget {{
                background-color: {PALETTE["black"]};
                color: {PALETTE["text"]};
                font-size: 10pt;
            }}
            QGroupBox {{
                background-color: {PALETTE["panel"]};
                border: 1px solid #2a3a52;
                border-radius: 8px;
                margin-top: 12px;
                padding: 12px;
                color: {PALETTE["cyan"]};
                font-weight: bold;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
            }}
            QTreeWidget, QPlainTextEdit, QLineEdit, QSpinBox {{
                background-color: #0e1728;
                color: {PALETTE["text"]};
                border: 1px solid #34445d;
                border-radius: 5px;
                selection-background-color: #26415f;
                padding: 5px;
            }}
            QHeaderView::section {{
                background-color: {PALETTE["panel_alt"]};
                color: {PALETTE["cyan"]};
                border: 0;
                padding: 8px 5px;
                font-weight: bold;
            }}
            QPushButton {{
                background-color: #22334b;
                color: {PALETTE["text"]};
                border: 1px solid #3c526f;
                border-radius: 6px;
                padding: 9px 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: #2b4260;
                border-color: {PALETTE["cyan"]};
            }}
            QPushButton:disabled {{
                color: #74839a;
                background-color: #172235;
                border-color: #26364d;
            }}
            QLineEdit:focus, QSpinBox:focus {{
                border: 1px solid {PALETTE["cyan"]};
            }}
            QMenuBar {{
                background-color: {PALETTE["panel"]};
                color: {PALETTE["text"]};
            }}
            QMenuBar::item:selected, QMenu::item:selected {{
                background-color: #26415f;
                color: {PALETTE["white"]};
            }}
            QMenu {{
                background-color: {PALETTE["panel"]};
                color: {PALETTE["text"]};
                border: 1px solid #34445d;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 6px 24px 6px 12px;
            }}
            """
        )
        self._make_menu()
        self._build_layout()
        self._begin_round()

    def _make_menu(self) -> None:
        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(False)
        file_menu = menu_bar.addMenu("&File")
        file_menu.addAction("New game", self.new_game)
        file_menu.addAction("Save…", self.save_game)
        file_menu.addAction("Load…", self.load_game)
        file_menu.addSeparator()
        file_menu.addAction("Quit", self.close)

        game_menu = menu_bar.addMenu("&Game")
        self.launch_action = game_menu.addAction("Launch fleet", self.launch_fleet)
        self.end_turn_action = game_menu.addAction("End player turn", self.end_player_turn)
        self.watch_battles_action = game_menu.addAction("Watch battles")
        self.watch_battles_action.setCheckable(True)
        self.turn_messages_action = game_menu.addAction("Turn messages")
        self.turn_messages_action.setCheckable(True)
        self.turn_messages_action.setChecked(self.game.config.turn_messages)
        self.turn_messages_action.toggled.connect(self._set_turn_messages_enabled)
        self.random_events_action = game_menu.addAction("Random events")
        self.random_events_action.setCheckable(True)
        self.random_events_action.setChecked(self.game.config.events)
        self.random_events_action.toggled.connect(self._set_random_events_enabled)
        game_menu.addAction("Show rules", self.show_rules)

    def _build_layout(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Galactic Conquest")
        title.setStyleSheet(f"color: {PALETTE['white']}; font-size: 22px; font-weight: bold;")
        self.header_label = QLabel()
        self.header_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.header_label.setStyleSheet(
            f"""
            color: {PALETTE["cyan"]};
            background: {PALETTE["panel_alt"]};
            border: 1px solid #2a3a52;
            border-radius: 6px;
            padding: 8px 12px;
            font-weight: bold;
            """
        )
        self.turn_warning_label = QLabel()
        self.turn_warning_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.turn_warning_label.setStyleSheet(
            f"""
            color: {PALETTE["yellow"]};
            background: #3a2d17;
            border: 1px solid #80652b;
            border-radius: 6px;
            padding: 8px 12px;
            font-weight: bold;
            """
        )
        self.turn_warning_label.setVisible(False)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.turn_warning_label)
        header.addWidget(self.header_label)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_status_panel())
        splitter.addWidget(self._build_map_panel())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([420, 760])
        root.addWidget(splitter, 1)
        self.news_ticker = NewsTicker(central)
        self.news_ticker.setVisible(self.game.config.turn_messages)
        root.addWidget(self.news_ticker)
        root.addWidget(self._build_message_panel())

        self.setCentralWidget(central)

    def _build_status_panel(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(8)

        status_group = QGroupBox("EMPIRE OVERVIEW")
        status_layout = QVBoxLayout(status_group)
        status_layout.setSpacing(8)
        identity = QHBoxLayout()
        self.empire_name_label = QLabel()
        self.empire_name_label.setStyleSheet(
            f"font-size: 15px; font-weight: bold; color: {PALETTE['white']};"
        )
        self.empire_color_label = QLabel()
        identity.addWidget(self.empire_name_label)
        identity.addStretch(1)
        identity.addWidget(self.empire_color_label)
        status_layout.addLayout(identity)

        metrics = QGridLayout()
        metrics.setHorizontalSpacing(8)
        metrics.setVerticalSpacing(8)
        self.metric_values: dict[str, QLabel] = {}
        metric_specs = (
            ("planets", "PLANETS"),
            ("ships", "SHIPS"),
            ("transit", "IN TRANSIT"),
            ("production", "PRODUCTION / TURN"),
            ("kill", "AVG. KILL RATE"),
        )
        for index, (key, caption) in enumerate(metric_specs):
            card = QFrame()
            card.setObjectName("metricCard")
            card.setStyleSheet(
                f"""
                QFrame#metricCard {{
                    background-color: {PALETTE["panel_alt"]};
                    border: 1px solid #293b55;
                    border-radius: 7px;
                }}
                """
            )
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(8, 5, 8, 5)
            card_layout.setSpacing(6)
            caption_label = QLabel(caption)
            caption_label.setStyleSheet(
                f"color: {PALETTE['dim']}; font-size: 8pt; font-weight: bold;"
            )
            value_label = QLabel("—")
            value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value_label.setStyleSheet(
                f"color: {PALETTE['white']}; font-size: 15px; font-weight: bold;"
            )
            self.metric_values[key] = value_label
            card_layout.addWidget(caption_label)
            card_layout.addWidget(value_label, 1)
            placements = ((0, 0), (0, 1), (0, 2), (1, 0, 1, 2), (1, 2))
            metrics.addWidget(card, *placements[index])
        status_layout.addLayout(metrics)

        planet_group = QGroupBox("PLANET INTEL")
        planet_layout = QVBoxLayout(planet_group)
        planet_layout.setContentsMargins(8, 8, 8, 8)
        self.planet_tree = QTreeWidget()
        self.planet_tree.setHeaderLabels(["PLANET", "OWNER", "SHIPS", "PROD", "KILL"])
        self.planet_tree.setRootIsDecorated(False)
        self.planet_tree.setAlternatingRowColors(True)
        self.planet_tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        self.planet_tree.setColumnWidth(0, 62)
        self.planet_tree.setColumnWidth(1, 105)
        self.planet_tree.setColumnWidth(2, 52)
        self.planet_tree.setColumnWidth(3, 45)
        self.planet_tree.setColumnWidth(4, 50)
        self.planet_tree.setMinimumHeight(145)
        self.planet_tree.setStyleSheet(
            f"""
            QTreeWidget {{ alternate-background-color: #142037; font-size: 9pt; }}
            QTreeWidget::item {{ min-height: 23px; padding: 3px; }}
            """
        )
        self.planet_tree.itemSelectionChanged.connect(self.select_planet_row)
        self._fill_planet_table()
        planet_layout.addWidget(self.planet_tree)

        command_group = QGroupBox("FLEET ORDERS")
        command_layout = QVBoxLayout(command_group)
        command_layout.setSpacing(5)
        command_hint = QLabel("Choose a friendly source and a destination.")
        command_hint.setStyleSheet(f"color: {PALETTE['dim']};")
        command_layout.addWidget(command_hint)
        origin_row = QHBoxLayout()
        origin_label = QLabel("From")
        self.origin_entry = QLineEdit()
        self.origin_entry.setMinimumHeight(30)
        self.origin_entry.setPlaceholderText("Select source planet")
        self.origin_entry.textChanged.connect(self._update_map)
        origin_row.addWidget(origin_label)
        origin_row.addWidget(self.origin_entry, 1)
        command_layout.addLayout(origin_row)

        destination_row = QHBoxLayout()
        destination_label = QLabel("To")
        self.destination_entry = QLineEdit()
        self.destination_entry.setMinimumHeight(30)
        self.destination_entry.setPlaceholderText("Select destination")
        self.destination_entry.textChanged.connect(self._update_map)
        destination_row.addWidget(destination_label)
        destination_row.addWidget(self.destination_entry, 1)
        command_layout.addLayout(destination_row)
        self.travel_time_label = QLabel("Travel time: —")
        self.travel_time_label.setStyleSheet(
            f"color: {PALETTE['cyan']}; font-weight: bold; padding: 2px 0;"
        )
        command_layout.addWidget(self.travel_time_label)

        ships_row = QHBoxLayout()
        ships_row.addWidget(QLabel("Ships to send"))
        self.ship_spin = QSpinBox()
        self.ship_spin.setMinimumHeight(30)
        self.ship_spin.setRange(1, 999_999)
        self.ship_spin.setValue(10)
        ships_row.addStretch(1)
        ships_row.addWidget(self.ship_spin)
        command_layout.addLayout(ships_row)

        buttons = QHBoxLayout()
        self.launch_button = QPushButton("Launch fleet")
        self.launch_button.setMinimumHeight(36)
        self.launch_button.setStyleSheet(
            f"""
            QPushButton {{
                background-color: #087e8b;
                color: {PALETTE["white"]};
                border: 1px solid #1ca4b4;
                border-radius: 6px;
                padding: 9px 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: #0b96a5; }}
            """
        )
        self.launch_button.clicked.connect(self.launch_fleet)
        self.end_turn_button = QPushButton("End turn")
        self.end_turn_button.setMinimumHeight(36)
        self.end_turn_button.clicked.connect(self.end_player_turn)
        buttons.addWidget(self.launch_button)
        buttons.addWidget(self.end_turn_button)
        command_layout.addLayout(buttons)

        layout.addWidget(status_group)
        layout.addWidget(planet_group, 1)
        layout.addWidget(command_group)
        return container

    def _build_map_panel(self) -> QWidget:
        group = QGroupBox("GALAXY MAP")
        layout = QVBoxLayout(group)
        self.map_widget = GalaxyMapWidget(self.game)
        self.map_widget.planet_clicked.connect(self.pick_planet)
        layout.addWidget(self.map_widget, 1)
        legend = QLabel(
            "Undiscovered planets appear dim. Select a friendly planet, then a destination "
            "to see travel time. Fleet ships and arrival times are shown on your routes; "
            "other players' routes stay hidden."
        )
        legend.setWordWrap(True)
        legend.setStyleSheet(f"color: {PALETTE['dim']}; padding: 4px;")
        layout.addWidget(legend)
        return group

    def _build_message_panel(self) -> QWidget:
        group = QGroupBox("RECENT EVENTS")
        layout = QVBoxLayout(group)
        self.message_text = QPlainTextEdit()
        self.message_text.setReadOnly(True)
        self.message_text.setMaximumBlockCount(3)
        self.message_text.setMaximumHeight(72)
        self.message_text.setStyleSheet(f"color: {PALETTE['green']};")
        layout.addWidget(self.message_text)
        return group

    def _begin_round(self) -> None:
        self.turn_order = [
            player.id
            for player in self.game.players
            if any(planet.owner == player.id for planet in self.game.planets.values())
        ]
        self.turn_order_index = next(
            (i for i, player_id in enumerate(self.turn_order)
             if player_id >= self.game.next_player_id), 0
        )
        if self.turn_order:
            self.active_player_id = self.turn_order[self.turn_order_index]
        self.refresh()

    def _set_turn_messages_enabled(self, enabled: bool) -> None:
        self.game.config.turn_messages = enabled
        self.news_ticker.setVisible(enabled)
        if not enabled:
            self.news_ticker.set_message("")

    def _set_random_events_enabled(self, enabled: bool) -> None:
        self.game.config.events = enabled

    def refresh(self) -> None:
        finished = self.game.is_finished()
        transit_phase = self.game.is_transit_phase()
        if finished:
            self._show_game_over()
        active = self.game.player(self.active_player_id)
        if transit_phase:
            transit_round = max(1, self.game.turn - self.game.config.turns)
            self.header_label.setText(
                f"AUTONOMOUS TRANSIT  ·  Round {transit_round}  ·  "
                f"{len(self.game.fleets)} fleets underway"
            )
            warning = ""
            self._set_turn_controls_enabled(False)
        elif finished:
            self.header_label.setText("GAME OVER")
            warning = ""
            self._set_turn_controls_enabled(False)
        else:
            self.header_label.setText(
                f"Turn {min(self.game.turn, self.game.config.turns)} of "
                f"{self.game.config.turns}  ·  {active.name} to move"
            )
            turns_remaining = self.game.turns_remaining()
            warning = (
                "2 TURNS LEFT"
                if turns_remaining == 2
                else "FINAL TURN"
                if turns_remaining == 1
                else ""
            )
        self.turn_warning_label.setText(warning)
        self.turn_warning_label.setVisible(bool(warning))
        self._update_empire_overview(self._viewer_player_id())
        self._fill_planet_table()
        self._update_map()
        self._show_messages()
        if transit_phase:
            if not self._transit_timer.isActive():
                self._transit_timer.start(1000)
        else:
            self._transit_timer.stop()

    def _update_empire_overview(self, player_id: int) -> None:
        score = self._score_for(player_id)
        player = self.game.player(player_id)
        self.empire_name_label.setText(player.name)
        self.empire_color_label.setText(f"{player.color.capitalize()} empire")
        self.empire_color_label.setStyleSheet(
            f"color: {PLAYER_COLORS[player.color]}; font-weight: bold;"
        )
        values = {
            "planets": str(score.planets),
            "ships": f"{score.ships_on_planets:,}",
            "transit": f"{score.ships_in_transit:,}",
            "production": f"+{score.production:,}",
            "kill": f"{score.average_kill_pct:.1f}%",
        }
        for key, value in values.items():
            self.metric_values[key].setText(value)

    def _score_for(self, player_id: int) -> Score:
        return next(score for score in self.game.scores() if score.player_id == player_id)

    def _viewer_player_id(self) -> int:
        return 0 if self.game.computer_players else self.active_player_id

    def _fill_planet_table(self) -> None:
        planets = sorted(self.game.planets.values(), key=lambda item: item.label)
        if self.planet_tree.selectedItems():
            self.planet_tree.clearSelection()
        while self.planet_tree.topLevelItemCount() > len(planets):
            self.planet_tree.takeTopLevelItem(self.planet_tree.topLevelItemCount() - 1)
        while self.planet_tree.topLevelItemCount() < len(planets):
            self.planet_tree.addTopLevelItem(QTreeWidgetItem())

        for row, planet in enumerate(planets):
            known = self.game.is_discovered(self._viewer_player_id(), planet.label)
            if known:
                owner = (
                    "NEUTRAL"
                    if planet.owner is None
                    else self.game.player(planet.owner).name.upper()[:12]
                )
                values = [
                    planet.label,
                    owner,
                    str(planet.ships),
                    str(planet.production),
                    f"{planet.kill_pct}%",
                ]
                color_name = "white" if planet.owner is None else self.game.player(planet.owner).color
                color = QColor(PLAYER_COLORS[color_name])
            else:
                values = [planet.label, "UNKNOWN", "?", "?", "?"]
                color = QColor(PALETTE["dim"])
            item = self.planet_tree.topLevelItem(row)
            if item is None:
                raise RuntimeError(f"planet table row {row} was not created")
            for column, value in enumerate(values):
                item.setText(column, value)
            item.setData(0, Qt.ItemDataRole.UserRole, planet.label)
            for column in range(len(values)):
                item.setForeground(column, color)

    def _update_map(self) -> None:
        origin = self.origin_entry.text().strip().upper()
        destination = self.destination_entry.text().strip().upper()
        if (
            origin in self.game.planets
            and destination in self.game.planets
            and origin != destination
        ):
            turns = self.game.travel_time(origin, destination)
            unit = "turn" if turns == 1 else "turns"
            self.travel_time_label.setText(f"Travel time: {turns} {unit}")
        else:
            self.travel_time_label.setText("Travel time: —")
        self.map_widget.set_game_state(
            self.game,
            self._viewer_player_id(),
            origin,
            destination,
            show_all_fleets=self.game.is_transit_phase(),
        )

    def select_planet_row(self) -> None:
        items = self.planet_tree.selectedItems()
        if items:
            self.pick_planet(str(items[0].data(0, Qt.ItemDataRole.UserRole)))

    def pick_planet(self, label: str) -> None:
        planet = self.game.planet(label)
        origin = self.origin_entry.text().strip()
        destination = self.destination_entry.text().strip()
        if not origin and planet.owner == self.active_player_id:
            self.origin_entry.setText(label)
        elif origin and not destination:
            self.destination_entry.setText(label)
        elif planet.owner == self.active_player_id:
            self.origin_entry.setText(label)
            self.destination_entry.clear()
        else:
            self.destination_entry.setText(label)

    def launch_fleet(self) -> None:
        try:
            fleet = self.game.issue_order(
                self.active_player_id,
                self.origin_entry.text().strip(),
                self.destination_entry.text().strip(),
                self.ship_spin.value(),
            )
        except GameError as exc:
            QMessageBox.critical(self, "Cannot launch fleet", str(exc))
            return
        self.messages.append(
            f"Fleet launched with {fleet.ships} ships; arrival after "
            f"{fleet.turns_left} turn(s)."
        )
        self.destination_entry.clear()
        self.refresh()

    def end_player_turn(self) -> None:
        if (
            self.game.is_finished()
            or self.game.is_transit_phase()
            or self._computer_turn_pending
        ):
            return
        if self.turn_order_index + 1 < len(self.turn_order):
            self.turn_order_index += 1
            self.active_player_id = self.turn_order[self.turn_order_index]
            self.game.next_player_id = self.active_player_id
            self.origin_entry.clear()
            self.destination_entry.clear()
            self.messages.append(f"Pass control to {self.game.player(self.active_player_id).name}.")
            self.refresh()
            self._schedule_computer_turn()
            return
        round_messages = self.game.resolve_round(
            record_battles=self.watch_battles_action.isChecked()
        )
        if self.game.config.turn_messages:
            self.news_ticker.set_message(round_messages[-1])
        self._show_battle_reports()
        self.messages.append("Round resolved. Check your known planets for updates.")
        self.origin_entry.clear()
        self.destination_entry.clear()
        if self.game.is_transit_phase():
            self.messages.append(
                "Player input is complete. Remaining fleets will continue automatically."
            )
            self.refresh()
            return
        if self.game.is_finished():
            self.refresh()
            return
        self._begin_round()

    def _advance_transit_round(self) -> None:
        self._transit_timer.stop()
        if not self.game.is_transit_phase():
            return
        transit_round = max(1, self.game.turn - self.game.config.turns)
        round_messages = self.game.resolve_transit_round(
            record_battles=self.watch_battles_action.isChecked()
        )
        self.messages.extend(round_messages)
        fleet_status = (
            f"{len(self.game.fleets)} fleets remain."
            if self.game.fleets
            else "All fleets have reached their destinations."
        )
        self.messages.append(f"Transit-only round {transit_round} complete. {fleet_status}")
        self._show_battle_reports()
        self.refresh()

    def _show_battle_reports(self) -> None:
        for report in self.game.last_battles:
            BattleDialog(self.game, report, self).exec()

    def _schedule_computer_turn(self) -> None:
        if self.active_player_id not in self.game.computer_players or self.game.is_finished():
            return
        self._computer_turn_pending = True
        self._set_turn_controls_enabled(False)
        name = self.game.player(self.active_player_id).name
        self.header_label.setText(f"{name.upper()} IS THINKING…")
        self.messages.append(f"{name} is choosing orders.")
        self._show_messages()
        QTimer.singleShot(350, self._play_computer_turn)

    def _set_turn_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.origin_entry,
            self.destination_entry,
            self.ship_spin,
            self.launch_button,
            self.end_turn_button,
            self.map_widget,
        ):
            widget.setEnabled(enabled)
        self.launch_action.setEnabled(enabled)
        self.end_turn_action.setEnabled(enabled)

    def _play_computer_turn(self) -> None:
        if not self._computer_turn_pending:
            return
        self._computer_turn_pending = False
        self._game_over_shown = False
        self._set_turn_controls_enabled(True)
        skill = self.game.computer_players.get(self.active_player_id)
        if skill is None or self.game.is_finished():
            self.refresh()
            return
        name = self.game.player(self.active_player_id).name
        fleets = computer_turn(self.game, self.active_player_id, skill)
        self.messages.append(
            f"{name} launched a fleet." if fleets else f"{name} holds position this turn."
        )
        self.refresh()
        self.end_player_turn()

    def save_game(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Galactic Conquest game",
            "",
            "Galactic Conquest saves (*.json);;All files (*)",
        )
        if not path:
            return
        try:
            self.game.save(Path(path))
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self.messages.append(f"Game saved to {path}.")
        self._show_messages()

    def load_game(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Galactic Conquest game",
            "",
            "Galactic Conquest saves (*.json);;All files (*)",
        )
        if not path:
            return
        try:
            self.game = GalacticConquest.load(Path(path))
        except GameError as exc:
            QMessageBox.critical(self, "Load failed", str(exc))
            return
        self._computer_turn_pending = False
        self._set_turn_controls_enabled(True)
        self.turn_messages_action.setChecked(self.game.config.turn_messages)
        self.random_events_action.setChecked(self.game.config.events)
        self.news_ticker.set_message("")
        self.messages = [f"Loaded game from {path}."]
        self._begin_round()

    def new_game(self) -> None:
        game = _prompt_new_game(self, self.game.config, self.game.computer_players)
        if game is None:
            return
        self.game = game
        self._computer_turn_pending = False
        self._game_over_shown = False
        self._set_turn_controls_enabled(True)
        self.turn_messages_action.setChecked(self.game.config.turn_messages)
        self.random_events_action.setChecked(self.game.config.events)
        self.news_ticker.set_message("")
        self.messages = ["A new galaxy has been established."]
        self.origin_entry.clear()
        self.destination_entry.clear()
        self._begin_round()

    def _show_messages(self) -> None:
        self.message_text.setPlainText("\n".join(f"> {message}" for message in self.messages[-3:]))

    def _show_game_over(self) -> None:
        if self._game_over_shown:
            return
        self._game_over_shown = True
        winner = self.game.winner()
        player = self.game.player(winner.player_id)
        self.messages.append(
            f"GAME OVER — {player.name} wins with {winner.planets} planet(s)."
        )
        FinalReportDialog(self.game, self).exec()

    def show_rules(self) -> None:
        QMessageBox.information(
            self,
            "How to play",
            "Select one of your planets, select a destination, choose a ship count, and "
            "launch as many waves as you wish.\n\n"
            "When every player ends a turn, planets produce ships, fleets move, arrivals "
            "fight or reinforce, and an optional event may occur.\n\n"
            "Your map shows ship counts and remaining travel turns for your fleets. "
            "New game can start a single-player match against a computer opponent.\n\n"
            "The presentation follows the original 1987 game's black, split-panel, "
            "colour-coded DOS style; game equations are clean-room rules documented in the README.",
        )


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cross-platform Qt Galactic Conquest interface")
    parser.add_argument("--players", type=int, default=3, help="number of local players (2–7)")
    parser.add_argument("--planets", type=int, default=25, help="number of planets (players–40)")
    parser.add_argument("--turns", type=int, default=20, help="maximum rounds")
    parser.add_argument("--seed", type=int, help="seed for a repeatable galaxy")
    parser.add_argument("--names", help="comma-separated player names")
    parser.add_argument("--no-events", action="store_true", help="disable random planet events")
    parser.add_argument("--no-turn-messages", action="store_true", help="disable round commentary")
    parser.add_argument("--load", help="load a clean-room JSON save")
    return parser.parse_args(argv)


def _prompt_event_settings(
    parent: QWidget | None,
    events_enabled: bool,
    current_chance: int,
) -> tuple[bool, int] | None:
    levels = ("Low", "Medium", "High")
    chances = (MIN_EVENT_CHANCE, NORMAL_EVENT_CHANCE, MAX_EVENT_CHANCE)
    dialog = QDialog(parent)
    dialog.setWindowTitle("Random event settings")
    layout = QVBoxLayout(dialog)
    events_checkbox = QCheckBox("Enable random events")
    events_checkbox.setChecked(events_enabled)
    layout.addWidget(events_checkbox)
    layout.addWidget(QLabel("How often should random events occur?"))

    selected_level = QLabel()
    layout.addWidget(selected_level)
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(0, len(levels) - 1)
    slider.setSingleStep(1)
    slider.setTickInterval(1)
    slider.setTickPosition(QSlider.TickPosition.TicksBelow)
    slider.setValue(chances.index(current_chance))
    slider.valueChanged.connect(
        lambda value: selected_level.setText(f"Selected: {levels[value]}")
    )
    layout.addWidget(slider)

    level_labels = QGridLayout()
    for index, level in enumerate(levels):
        level_labels.addWidget(
            QLabel(level),
            0,
            index,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )
    layout.addLayout(level_labels)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok
        | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    selected_level.setText(f"Selected: {levels[slider.value()]}")

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return events_checkbox.isChecked(), chances[slider.value()]


def _prompt_new_game(
    parent: QWidget | None,
    current_config: GameConfig,
    current_computer_players: dict[int, str],
    names: list[str] | None = None,
    seed: int | None = None,
) -> GalacticConquest | None:
    players, accepted = QInputDialog.getInt(
        parent,
        "New game",
        "Players (2-7):",
        current_config.players,
        2,
        7,
    )
    if not accepted:
        return None

    assignments: list[str | None] = []
    choices = ["Human"] + [
        f"Computer ({skill.title()})" for skill in COMPUTER_SKILLS
    ]
    for player_id in range(players):
        previous_skill = current_computer_players.get(player_id)
        default_choice = (
            COMPUTER_SKILLS.index(previous_skill) + 1
            if previous_skill in COMPUTER_SKILLS
            else 0
        )
        assignment, accepted = QInputDialog.getItem(
            parent,
            "Player assignment",
            f"Player {player_id + 1}:",
            choices,
            default_choice,
            False,
        )
        if not accepted:
            return None
        assignment_index = choices.index(assignment)
        assignments.append(
            None if assignment_index == 0 else COMPUTER_SKILLS[assignment_index - 1]
        )

    human_count = assignments.count(None)
    if not human_count:
        QMessageBox.warning(
            parent,
            "Player assignment",
            "At least one player must be human.",
        )
        return None

    supplied_names = names or []
    player_names = []
    for player_id, skill in enumerate(assignments):
        if skill is not None:
            player_names.append(f"Computer ({skill.title()})")
            continue
        supplied_name = (
            supplied_names[player_id].strip()
            if player_id < len(supplied_names)
            and isinstance(supplied_names[player_id], str)
            else ""
        )
        player_names.append(
            supplied_name
            or ("You" if human_count == 1 else f"Player {player_id + 1}")
        )

    planets, accepted = QInputDialog.getInt(
        parent,
        "New game",
        f"Planets ({players}–40):",
        max(players, current_config.planets),
        players,
        40,
    )
    if not accepted:
        return None
    turns, accepted = QInputDialog.getInt(
        parent,
        "New game",
        "Turns:",
        current_config.turns,
        1,
        1_000_000,
    )
    if not accepted:
        return None

    event_settings = _prompt_event_settings(
        parent,
        current_config.events,
        current_config.event_chance,
    )
    if event_settings is None:
        return None
    events, event_chance = event_settings

    config = GameConfig(
        players=players,
        planets=planets,
        turns=turns,
        seed=seed,
        events=events,
        event_chance=event_chance,
        turn_messages=current_config.turn_messages,
    )
    game = GalacticConquest.new(config, player_names)
    game.computer_players = {
        player_id: skill
        for player_id, skill in enumerate(assignments)
        if skill is not None
    }
    return game


def _choose_startup_game(args: argparse.Namespace) -> GalacticConquest | None:
    if args.load:
        return GalacticConquest.load(Path(args.load))

    choice = QMessageBox()
    choice.setWindowTitle("Welcome to Galactic Conquest")
    choice.setText("How would you like to begin?")
    choice.setInformativeText("Start a new galaxy or continue from a saved game.")
    choice.setIcon(QMessageBox.Icon.Question)
    new_button = choice.addButton("New game", QMessageBox.ButtonRole.AcceptRole)
    load_button = choice.addButton("Load existing…", QMessageBox.ButtonRole.ActionRole)
    choice.addButton(QMessageBox.StandardButton.Cancel)
    choice.setDefaultButton(new_button)
    choice.exec()

    if choice.clickedButton() is new_button:
        config = GameConfig(
            args.players,
            args.planets,
            args.turns,
            args.seed,
            not args.no_events,
            not args.no_turn_messages,
        )
        return _prompt_new_game(
            None,
            config,
            {},
            args.names.split(",") if args.names else None,
            args.seed,
        )
    if choice.clickedButton() is not load_button:
        return None

    path, _ = QFileDialog.getOpenFileName(
        None,
        "Load Galactic Conquest game",
        "",
        "Galactic Conquest saves (*.json);;All files (*)",
    )
    return GalacticConquest.load(Path(path)) if path else None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("Galactic Conquest")
    app.setStyle("Fusion")
    app.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont))
    try:
        game = _choose_startup_game(args)
    except GameError as exc:
        QMessageBox.critical(None, "Unable to start game", str(exc))
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if game is None:
        return 0

    window = GalacticConquestGUI(game)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
