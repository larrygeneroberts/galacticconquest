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

from .GalacticConquest import (
    BattleExchange,
    BattleReport,
    Fleet,
    GameConfig,
    GameError,
    GalacticConquest,
    MAX_EVENT_CHANCE,
    MIN_EVENT_CHANCE,
    NORMAL_EVENT_CHANCE,
    Planet,
    Score,
    computer_turn,
    game_report,
    strategy_summary,
)


PALETTE = {
    "black": "#0b1120",
    "panel": "#111c2e",
    "panel_alt": "#19263b",
    "dim": "#9aa9bd",
    "text": "#e6edf7",
    "green": "#55d6a5",
    "red": "#fb7185",
    "blue": "#60a5fa",
    "cyan": "#38bdf8",
    "yellow": "#fbbf24",
    "magenta": "#c084fc",
    "white": "#f8fafc",
}

PLAYER_COLORS = {
    "green": PALETTE["green"],
    "red": PALETTE["red"],
    "blue": PALETTE["blue"],
    "cyan": PALETTE["cyan"],
    "yellow": PALETTE["yellow"],
    "magenta": PALETTE["magenta"],
    "white": PALETTE["white"],
}


class NewsTicker(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.message = ""
        self._offset = 0
        self.setFixedHeight(36)
        ticker_font = self.font()
        ticker_font.setBold(True)
        self.setFont(ticker_font)
        self.setAccessibleName("Galactic news ticker")
        self._timer = QTimer(self)
        self._timer.setInterval(24)
        self._timer.timeout.connect(self._advance)
        self._timer.start()

    def set_message(self, message: str) -> None:
        self.message = message
        self._offset = 0
        self.setToolTip(message)
        self.update()

    def _advance(self) -> None:
        if not self.message:
            return
        metrics = self.fontMetrics()
        cycle_width = self.width() + metrics.horizontalAdvance(self.message) + 72
        self._offset += 2
        if self._offset >= cycle_width:
            self._offset = 0
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(PALETTE["panel_alt"]))
        painter.setPen(QColor("#34445d"))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.setPen(QColor(PALETTE["green"]))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        baseline = (self.height() + metrics.ascent() - metrics.descent()) // 2
        if not self.message:
            painter.drawText(12, baseline, "Awaiting the next round report.")
            return
        x = self.width() - self._offset
        painter.drawText(x, baseline, self.message)


class GalaxyMapWidget(QWidget):
    planet_clicked = Signal(str)

    def __init__(self, game: GalacticConquest, parent: QWidget | None = None):
        super().__init__(parent)
        self.game = game
        self.viewer_player_id: int | None = None
        self.origin = ""
        self.destination = ""
        self.show_all_fleets = False
        self.setMinimumSize(420, 360)
        self.setMouseTracking(True)
        star_rng = random.Random(8675309)
        self._stars = tuple(
            (
                star_rng.random(),
                star_rng.random(),
                star_rng.choice((0.7, 1.0, 1.4)),
                star_rng.random() * math.tau,
                star_rng.random() < 0.18,
            )
            for _ in range(220)
        )
        self._star_phase = 0.0
        self._twinkle_timer = QTimer(self)
        self._twinkle_timer.setInterval(180)
        self._twinkle_timer.timeout.connect(self._advance_starfield)
        self._twinkle_timer.start()

    def set_game_state(
        self,
        game: GalacticConquest,
        viewer_player_id: int,
        origin: str,
        destination: str,
        show_all_fleets: bool = False,
    ) -> None:
        self.game = game
        self.viewer_player_id = viewer_player_id
        self.origin = origin.upper()
        self.destination = destination.upper()
        self.show_all_fleets = show_all_fleets
        self.update()

    def _advance_starfield(self) -> None:
        self._star_phase = (self._star_phase + 0.32) % math.tau
        self.update()

    @property
    def visible_fleets(self) -> tuple[Fleet, ...]:
        if self.show_all_fleets:
            return tuple(self.game.fleets)
        return tuple(
            fleet for fleet in self.game.fleets if fleet.owner == self.viewer_player_id
        )

    def _coordinates(self, planet: Planet) -> QPointF:
        planets = tuple(self.game.planets.values())
        min_x = min(item.x for item in planets)
        max_x = max(item.x for item in planets)
        min_y = min(item.y for item in planets)
        max_y = max(item.y for item in planets)
        padding = 38.0
        usable_width = max(1.0, self.width() - padding * 2)
        usable_height = max(1.0, self.height() - padding * 2)
        span_x = max(1, max_x - min_x)
        span_y = max(1, max_y - min_y)
        return QPointF(
            padding + (planet.x - min_x) / span_x * usable_width,
            padding + (planet.y - min_y) / span_y * usable_height,
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = QLinearGradient(0, 0, self.width(), self.height())
        background.setColorAt(0, QColor("#070b19"))
        background.setColorAt(0.55, QColor("#11152c"))
        background.setColorAt(1, QColor("#090e20"))
        painter.fillRect(self.rect(), background)

        for center_x, center_y, radius, nebula_color in (
            (0.25, 0.32, 0.42, QColor("#47306f")),
            (0.78, 0.72, 0.38, QColor("#174968")),
        ):
            center = QPointF(self.width() * center_x, self.height() * center_y)
            nebula = QRadialGradient(center, self.width() * radius)
            nebula_color.setAlpha(78)
            transparent = QColor(nebula_color)
            transparent.setAlpha(0)
            nebula.setColorAt(0, nebula_color)
            nebula.setColorAt(1, transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(nebula)
            painter.drawEllipse(
                QRectF(
                    center.x() - self.width() * radius,
                    center.y() - self.width() * radius,
                    self.width() * radius * 2,
                    self.width() * radius * 2,
                )
            )

        for x, y, size, phase, twinkles in self._stars:
            pulse = (math.sin(self._star_phase + phase) + 1) * 0.5
            brightness = min(
                255,
                int(125 + size * 65 + (pulse * 55 if twinkles else 0)),
            )
            painter.setPen(QPen(QColor(brightness, brightness, min(255, brightness + 20)), 1))
            point = QPointF(x * self.width(), y * self.height())
            if twinkles and pulse > 0.9:
                painter.drawLine(point + QPointF(-2, 0), point + QPointF(2, 0))
                painter.drawLine(point + QPointF(0, -2), point + QPointF(0, 2))
            elif size > 1:
                painter.drawLine(point + QPointF(-2, 0), point + QPointF(2, 0))
                painter.drawLine(point + QPointF(0, -2), point + QPointF(0, 2))
            else:
                painter.drawPoint(point)

        if self.origin in self.game.planets and self.destination in self.game.planets:
            origin_point = self._coordinates(self.game.planet(self.origin))
            destination_point = self._coordinates(self.game.planet(self.destination))
            if self.origin != self.destination:
                painter.setPen(QPen(QColor(PALETTE["cyan"]), 2, Qt.PenStyle.DashLine))
                painter.drawLine(origin_point, destination_point)
                midpoint = (origin_point + destination_point) / 2
                turns = self.game.travel_time(self.origin, self.destination)
                route_label = f"{turns} turn" + ("" if turns == 1 else "s")
                route_rect = QRectF(midpoint.x() - 48, midpoint.y() - 12, 96, 24)
                painter.fillRect(route_rect, QColor("#08101f"))
                painter.setPen(QColor(PALETTE["cyan"]))
                painter.drawText(route_rect, Qt.AlignmentFlag.AlignCenter, route_label)

        fleet_ships: list[tuple[QPointF, float, QColor]] = []
        for fleet in self.visible_fleets:
            origin = self._coordinates(self.game.planet(fleet.origin))
            destination = self._coordinates(self.game.planet(fleet.destination))
            color = QColor(PLAYER_COLORS[self.game.player(fleet.owner).color])
            painter.setPen(QPen(color, 1, Qt.PenStyle.DashLine))
            painter.drawLine(origin, destination)
            midpoint = (origin + destination) / 2
            painter.setPen(color)
            turns_unit = "turn" if fleet.turns_left == 1 else "turns"
            label = f"{fleet.ships:,} ships · {fleet.turns_left} {turns_unit}"
            label_rect = QRectF(midpoint.x() - 85, midpoint.y() - 11, 170, 22)
            painter.fillRect(label_rect, QColor("#08101f"))
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label)

            delta = destination - origin
            total_turns = self.game.travel_time(fleet.origin, fleet.destination)
            progress = min(1.0, max(0.0, (total_turns - fleet.turns_left) / total_turns))
            distance_px = math.hypot(delta.x(), delta.y())
            if distance_px > 100:
                travel_px = min(distance_px - 50, max(50, distance_px * progress))
            else:
                travel_px = distance_px * 0.5
            ship_point = origin + delta * (travel_px / max(distance_px, 1))
            fleet_ships.append(
                (ship_point, math.degrees(math.atan2(delta.y(), delta.x())), color)
            )

        for planet in self.game.planets.values():
            point = self._coordinates(planet)
            known = (
                self.viewer_player_id is not None
                and self.game.is_discovered(self.viewer_player_id, planet.label)
            )
            show_owner = known or (
                bool(self.game.computer_players) and planet.owner is not None
            )
            color = (
                QColor("#66758f")
                if not show_owner
                else QColor(
                    PLAYER_COLORS[
                        "white" if planet.owner is None else self.game.player(planet.owner).color
                    ]
                )
            )
            owned_and_visible = show_owner and planet.owner is not None
            selected = planet.label in {self.origin, self.destination}
            radius = 14 if selected else 11
            halo_color = QColor(color)
            halo_color.setAlpha(62)
            clear_halo = QColor(color)
            clear_halo.setAlpha(0)
            halo = QRadialGradient(point, radius * 2.2)
            halo.setColorAt(0, halo_color)
            halo.setColorAt(1, clear_halo)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(point, radius * 2.2, radius * 2.2)

            if selected:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(PALETTE["yellow"]), 2))
                painter.drawEllipse(point, radius + 4, radius + 4)

            light_source = point + QPointF(-radius * 0.42, -radius * 0.48)
            surface = QRadialGradient(light_source, radius * 1.7)
            surface.setColorAt(0, color.lighter(175))
            surface.setColorAt(0.55, color)
            surface.setColorAt(1, color.darker(210))
            outline = QColor(PALETTE["yellow"]) if selected else color
            painter.setPen(QPen(outline, 1.5))
            painter.setBrush(surface)
            painter.drawEllipse(point, radius, radius)
            painter.setPen(
                QColor("#111827") if owned_and_visible else QColor("#e6edf7")
            )
            label_rect = QRectF(
                point.x() - radius,
                point.y() - radius,
                radius * 2,
                radius * 2,
            )
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, planet.label)
            if known:
                painter.setPen(QColor(PALETTE["dim"]))
                painter.drawText(point + QPointF(-12, 25), f"{planet.ships}/{planet.production}")

        for ship_point, angle, color in fleet_ships:
            painter.save()
            painter.translate(ship_point)
            painter.rotate(angle)
            painter.scale(1.25, 1.25)
            painter.setPen(QPen(QColor("#eaf5ff"), 1))
            painter.setBrush(color)
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(11, 0),
                        QPointF(1, -3),
                        QPointF(-3, -7),
                        QPointF(-2, -2),
                        QPointF(-7, -4),
                        QPointF(-5, 0),
                        QPointF(-7, 4),
                        QPointF(-2, 2),
                        QPointF(-3, 7),
                        QPointF(1, 3),
                    ]
                )
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#dff7ff"))
            painter.drawEllipse(QPointF(3, 0), 1.2, 1.2)
            painter.setPen(QPen(QColor("#ffb86b"), 2))
            painter.drawLine(QPointF(-6, 0), QPointF(-11, 0))
            painter.restore()

        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        click = event.position()
        closest: tuple[float, str] | None = None
        for planet in self.game.planets.values():
            point = self._coordinates(planet)
            distance = (point.x() - click.x()) ** 2 + (point.y() - click.y()) ** 2
            if distance <= 24**2 and (closest is None or distance < closest[0]):
                closest = distance, planet.label
        if closest is not None:
            self.planet_clicked.emit(closest[1])


class BattleSceneWidget(QWidget):
    def __init__(
        self,
        attacker_color: str,
        defender_color: str,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.attacker_color = QColor(attacker_color)
        self.defender_color = QColor(defender_color)
        self._progress = 1.0
        self._orbit_angle = -math.pi / 2
        self._return_fire = False
        star_rng = random.Random(421)
        self._stars = tuple(
            (star_rng.random(), star_rng.random(), star_rng.choice((1, 1, 1, 2)))
            for _ in range(55)
        )
        self.setMinimumHeight(220)
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._advance_animation)

    def fire(self, attacker_losses: int, defender_losses: int) -> None:
        del defender_losses
        self._progress = 0.0
        self._return_fire = attacker_losses > 0
        self._timer.start()
        self.update()

    def _advance_animation(self) -> None:
        self._orbit_angle = (self._orbit_angle + 0.15) % (2 * math.pi)
        if self._progress < 1:
            self._progress = min(1.0, self._progress + 0.06)
        self.update()

    def _draw_spaceship(
        self, painter: QPainter, position: QPointF, rotation: float
    ) -> None:
        painter.save()
        painter.translate(position)
        painter.rotate(rotation)

        painter.setPen(QPen(QColor("#dce8f8"), 1))
        painter.setBrush(QColor("#52647d"))
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(-4, -10),
                    QPointF(-20, -1),
                    QPointF(-13, 9),
                    QPointF(-6, 6),
                    QPointF(-4, 14),
                    QPointF(4, 14),
                    QPointF(6, 6),
                    QPointF(13, 9),
                    QPointF(20, -1),
                    QPointF(4, -10),
                ]
            )
        )

        hull = QLinearGradient(0, -23, 0, 17)
        hull.setColorAt(0, QColor("#f0f5ff"))
        hull.setColorAt(0.35, QColor("#aebdd2"))
        hull.setColorAt(1, QColor("#43536b"))
        painter.setBrush(hull)
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(0, -24),
                    QPointF(5, -12),
                    QPointF(6, 4),
                    QPointF(4, 13),
                    QPointF(2, 18),
                    QPointF(-2, 18),
                    QPointF(-4, 13),
                    QPointF(-6, 4),
                    QPointF(-5, -12),
                ]
            )
        )

        painter.setPen(QPen(QColor("#d8f6ff"), 1))
        canopy = QLinearGradient(0, -14, 0, -3)
        canopy.setColorAt(0, QColor("#b8f1ff"))
        canopy.setColorAt(1, QColor("#1683ac"))
        painter.setBrush(canopy)
        painter.drawEllipse(QRectF(-3.5, -14, 7, 10))
        painter.setPen(QPen(QColor("#52647d"), 1))
        painter.drawLine(QPointF(-5, 0), QPointF(5, 0))
        painter.drawLine(QPointF(-3, 5), QPointF(3, 5))

        flame_length = 4 + (math.sin(self._orbit_angle * 8) + 1) * 3
        painter.setPen(QPen(QColor("#ffb86b"), 2))
        painter.drawLine(QPointF(-2, 18), QPointF(-2, 18 + flame_length))
        painter.drawLine(QPointF(2, 18), QPointF(2, 18 + flame_length))
        painter.restore()

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = QLinearGradient(0, 0, 0, self.height())
        background.setColorAt(0, QColor("#101a31"))
        background.setColorAt(1, QColor("#070b18"))
        painter.fillRect(self.rect(), background)

        for x, y, size in self._stars:
            painter.setPen(QPen(QColor("#bac9e8"), size))
            painter.drawPoint(int(x * self.width()), int(y * self.height()))

        center_x = self.width() / 2
        planet_radius = min(44.0, max(29.0, self.height() * 0.14))
        planet_y = self.height() * 0.57
        planet_center = QPointF(center_x, planet_y)
        orbit_x = planet_radius + 70
        orbit_y = min(planet_radius + 45, self.height() * 0.25)
        ship_position = QPointF(
            center_x + orbit_x * math.cos(self._orbit_angle),
            planet_y + orbit_y * math.sin(self._orbit_angle),
        )
        tangent_x = -orbit_x * math.sin(self._orbit_angle)
        tangent_y = orbit_y * math.cos(self._orbit_angle)
        ship_rotation = math.degrees(math.atan2(tangent_y, tangent_x)) + 90

        orbit_color = QColor("#9db2d0")
        orbit_color.setAlpha(110)
        painter.setPen(QPen(orbit_color, 1, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(planet_center, orbit_x, orbit_y)

        if math.sin(self._orbit_angle) < 0:
            self._draw_spaceship(painter, ship_position, ship_rotation)

        atmosphere = QRadialGradient(planet_center, planet_radius * 1.8)
        glow = QColor(self.defender_color)
        glow.setAlpha(70)
        clear_glow = QColor(glow)
        clear_glow.setAlpha(0)
        atmosphere.setColorAt(0, glow)
        atmosphere.setColorAt(1, clear_glow)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(atmosphere)
        painter.drawEllipse(planet_center, planet_radius * 1.8, planet_radius * 1.8)

        surface = QRadialGradient(
            planet_center + QPointF(-planet_radius * 0.38, -planet_radius * 0.42),
            planet_radius * 1.7,
        )
        surface.setColorAt(0, self.defender_color.lighter(175))
        surface.setColorAt(0.55, self.defender_color)
        surface.setColorAt(1, self.defender_color.darker(210))
        painter.setPen(QPen(QColor("#d7e5ff"), 1))
        painter.setBrush(surface)
        painter.drawEllipse(planet_center, planet_radius, planet_radius)
        painter.setPen(QPen(QColor("#243149"), 2))
        painter.drawArc(
            QRectF(center_x - 20, planet_y - 10, 20, 13),
            15 * 16,
            120 * 16,
        )
        painter.drawArc(
            QRectF(center_x + 3, planet_y + 5, 15, 10),
            190 * 16,
            100 * 16,
        )

        if math.sin(self._orbit_angle) >= 0:
            self._draw_spaceship(painter, ship_position, ship_rotation)

        if self._progress < 1:
            beam_delta = planet_center - ship_position
            beam_length = math.hypot(beam_delta.x(), beam_delta.y())
            impact_point = planet_center - beam_delta * (
                planet_radius / max(beam_length, 1)
            )
            if self._progress < 0.62:
                beam_progress = self._progress / 0.62
                beam_end = ship_position + (impact_point - ship_position) * beam_progress
                painter.setPen(QPen(QColor(56, 189, 248, 90), 8))
                painter.drawLine(ship_position, beam_end)
                painter.setPen(QPen(QColor("#9cf6ff"), 3))
                painter.drawLine(ship_position, beam_end)
                bolt_glow = QColor("#38bdf8")
                bolt_glow.setAlpha(150)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bolt_glow)
                painter.drawEllipse(beam_end, 7, 9)
                painter.setBrush(QColor("#ffffff"))
                painter.drawEllipse(beam_end, 2.5, 4)
                painter.setPen(QPen(QColor("#ffffff"), 1))
                painter.drawLine(ship_position + QPointF(-2, 0), beam_end + QPointF(-2, 0))
            elif self._return_fire and self._progress < 0.88:
                return_progress = (self._progress - 0.62) / 0.26
                beam_start = impact_point + (ship_position - impact_point) * return_progress
                painter.setPen(QPen(QColor("#ffb86b"), 3))
                painter.drawLine(impact_point, beam_start)
            else:
                impact_progress = (self._progress - 0.62) / 0.38
                explosion_radius = 8 + impact_progress * 25
                painter.setPen(
                    QPen(QColor(255, 202, 112, max(0, int(230 * (1 - impact_progress)))), 2)
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(
                    impact_point,
                    explosion_radius,
                    explosion_radius,
                )

        if self._return_fire and 0.82 < self._progress < 1:
            flash = QColor("#ffcf83")
            flash.setAlpha(int(220 * (1 - self._progress)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(flash)
            painter.drawEllipse(ship_position, 24, 24)
            self._draw_spaceship(painter, ship_position, ship_rotation)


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
        self.turn_order_index = 0
        if self.turn_order:
            self.active_player_id = self.turn_order[0]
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
    modes = ["Local multiplayer", "Single player vs computer"]
    mode, accepted = QInputDialog.getItem(
        parent,
        "New game",
        "Game mode:",
        modes,
        1 if current_computer_players else 0,
        False,
    )
    if not accepted:
        return None

    computer_skill: str | None = None
    if mode == "Single player vs computer":
        skills = ["Low", "Medium", "High"]
        previous_skill = next(iter(current_computer_players.values()), "medium")
        selected_skill, accepted = QInputDialog.getItem(
            parent,
            "Computer opponent",
            "Skill level:",
            skills,
            skills.index(previous_skill.capitalize()),
            False,
        )
        if not accepted:
            return None
        computer_skill = selected_skill.lower()
        players = 2
        names = ["You", f"Computer ({selected_skill})"]
    else:
        players, accepted = QInputDialog.getInt(
            parent,
            "New game",
            "Players (2–7):",
            current_config.players,
            2,
            7,
        )
        if not accepted:
            return None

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
    game = GalacticConquest.new(config, names)
    game.computer_players = {1: computer_skill} if computer_skill else {}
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
