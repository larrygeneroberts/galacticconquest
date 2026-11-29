"""Reusable map, ticker, and battle-scene widgets."""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from ..engine import Fleet, GalacticConquest, Planet
from .theme import PALETTE, PLAYER_COLORS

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
            show_owner = known or planet.owner is not None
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
