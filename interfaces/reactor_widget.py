"""The animated JARVIS reactor: rotating rings, radar sweep, particles, ripples, arc-reactor core.

Every assistant state (idle, listening, thinking, speaking, error, confirm, offline) has its own
look. The numbers live in hud_state.STATE_PROFILES; this file only paints them.
"""
import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from interfaces.hud_state import approach, lerp_color, profile_for
from interfaces.hud_widgets import STATE_COLORS

GAP = QColor(3, 9, 20)


class ReactorWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "idle"
        self.color = tuple(STATE_COLORS["idle"])
        self.speed, self.pulse, self.radar_speed = 1.0, 0.025, 0.6
        self.dim, self.jitter, self.flicker = 1.0, 0.0, 0.0
        self.level, self.level_target = 0.0, 0.0
        self.phase = self.angle = self.radar = 0.0
        self.ripples: list[float] = []
        self._cooldown = 0
        self._shake = (0.0, 0.0)
        self._flick = 1.0
        rnd = random.Random(3)
        self.particles = [{"a": rnd.uniform(0, 360), "r": rnd.uniform(1.1, 2.0),
                           "s": rnd.choice((-1, 1)) * rnd.uniform(0.15, 0.7),
                           "size": rnd.choice((1.5, 2.0, 2.8))} for _ in range(48)]
        self.setMinimumSize(300, 300)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    # ----- control -----
    def set_state(self, state: str) -> None:
        if state in STATE_COLORS:
            self.state = state

    def set_level(self, level: float) -> None:
        """Audio loudness 0..1 (microphone or speech). Makes the reactor pulse and ripple."""
        self.level_target = max(self.level_target, max(0.0, min(1.0, level)))

    # ----- animation -----
    def _tick(self) -> None:
        prof = profile_for(self.state)
        self.speed = approach(self.speed, prof.speed, 0.08)
        self.pulse = approach(self.pulse, prof.pulse, 0.08)
        self.radar_speed = approach(self.radar_speed, prof.radar, 0.08)
        self.dim = approach(self.dim, prof.dim, 0.06)
        self.jitter = approach(self.jitter, prof.jitter, 0.2)
        self.flicker = approach(self.flicker, prof.flicker, 0.2)
        self.color = lerp_color(self.color, STATE_COLORS[self.state], 0.1)
        self.level = approach(self.level, self.level_target, 0.35)
        self.level_target *= 0.88
        self.phase += 0.033 * self.speed
        self.angle = (self.angle + 0.9 * self.speed) % 360
        self.radar = (self.radar + 2.2 * self.radar_speed) % 360
        for part in self.particles:
            part["a"] = (part["a"] + part["s"] * self.speed) % 360
        self._cooldown -= 1
        if prof.ripples and self.level > 0.3 and self._cooldown <= 0:
            self.ripples.append(0.0)
            self._cooldown = 9
        self.ripples = [t + 0.022 for t in self.ripples if t < 1.0]
        self._shake = (random.uniform(-1, 1) * self.jitter, random.uniform(-1, 1) * self.jitter)
        self._flick = 1.0 - self.flicker * random.random() if random.random() < 0.3 else 1.0
        self.update()

    # ----- painting -----
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        c = QPointF(w / 2 + self._shake[0], (h - 30) / 2 + self._shake[1])
        base = min(w, h - 30) * 0.2
        R = base * (1 + self.pulse * math.sin(self.phase * 2) + self.level * 0.14)
        r, g, b = self.color
        k = self.dim * self._flick

        def col(alpha: float) -> QColor:
            return QColor(r, g, b, int(max(0, min(255, alpha * k))))

        p.setPen(Qt.PenStyle.NoPen)
        glow = QRadialGradient(c, R * 3.2)
        glow.setColorAt(0.0, col(130))
        glow.setColorAt(0.4, col(40))
        glow.setColorAt(1.0, col(0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(c, R * 3.2, R * 3.2)

        self._paint_radar(p, c, R, col)
        self._paint_ripples(p, c, R, col)
        self._paint_ticks(p, c, R, col)
        self._paint_rings(p, c, R, col)
        self._paint_particles(p, c, R, col)
        self._paint_core(p, c, R, col, (r, g, b), k)

        font = QFont("Consolas", 11, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(font)
        p.setPen(col(240))
        p.drawText(QRectF(0, h - 30, w, 26), Qt.AlignmentFlag.AlignCenter, profile_for(self.state).label)

    def _paint_radar(self, p, c, R, col) -> None:
        for mult in (1.0, 1.5, 2.1):                     # range rings
            p.setPen(QPen(col(38), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, R * mult * 1.04, R * mult * 1.04)
        p.setPen(QPen(col(30), 1))
        span = R * 2.25
        p.drawLine(QPointF(c.x() - span, c.y()), QPointF(c.x() + span, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - span), QPointF(c.x(), c.y() + span))
        if self.radar_speed > 0.05:                      # the sweeping beam
            sweep = QConicalGradient(c, -self.radar)
            sweep.setColorAt(0.0, col(115 * min(1.0, self.radar_speed)))
            sweep.setColorAt(0.2, col(0))
            sweep.setColorAt(1.0, col(0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(sweep))
            p.drawEllipse(c, R * 2.18, R * 2.18)

    def _paint_ripples(self, p, c, R, col) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for t in self.ripples:
            p.setPen(QPen(col(170 * (1 - t)), 2))
            rad = R * (1.15 + 1.1 * t)
            p.drawEllipse(c, rad, rad)

    def _paint_ticks(self, p, c, R, col) -> None:
        p.save()
        p.translate(c)
        p.rotate(-self.angle * 0.15)
        for i in range(72):
            major = i % 6 == 0
            p.setPen(QPen(col(210 if major else 85), 1.6 if major else 1.0))
            inner = R * 2.3
            p.drawLine(QPointF(inner, 0), QPointF(inner + R * (0.1 if major else 0.05), 0))
            p.rotate(5)
        p.restore()

    def _paint_rings(self, p, c, R, col) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        rings = ((1.8, ((0, 95), (130, 60), (225, 100)), 2.6, 1.0, 230),
                 (1.52, ((20, 70), (110, 70), (200, 70), (290, 50)), 1.8, -1.45, 200),
                 (1.3, ((0, 160), (180, 150)), 1.3, 0.7, 150))
        for scale, arcs, width, direction, alpha in rings:
            pen = QPen(col(alpha), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            rad = R * scale
            rect = QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2)
            for start, span in arcs:
                p.drawArc(rect, int(((start + direction * self.angle) % 360) * 16), int(span * 16))

    def _paint_particles(self, p, c, R, col) -> None:
        for part in self.particles:
            a = math.radians(part["a"])
            rad = R * part["r"]
            alpha = 70 + 110 * (0.5 + 0.5 * math.sin(self.phase * 2 + part["a"]))
            pen = QPen(col(alpha), part["size"])
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(c.x() + math.cos(a) * rad, c.y() + math.sin(a) * rad))

    def _paint_core(self, p, c, R, col, rgb, k) -> None:
        r, g, b = rgb
        p.save()                                         # arc-reactor coil segments
        p.translate(c)
        p.rotate(-self.angle * 0.3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col(150)))
        for _ in range(10):
            p.drawRoundedRect(QRectF(R * 0.98, -R * 0.075, R * 0.2, R * 0.15), 2, 2)
            p.rotate(36)
        p.restore()

        disc = QRadialGradient(c, R)
        disc.setColorAt(0.0, QColor(255, 255, 255, int(245 * k)))
        disc.setColorAt(0.22, col(235))
        disc.setColorAt(1.0, QColor(int(r / 3), int(g / 3), int(b / 3), int(220 * k)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(disc))
        p.drawEllipse(c, R, R)

        p.save()                                         # the X gaps that split the core in four
        p.translate(c)
        p.rotate(self.angle * 0.25)
        gap = QPen(GAP, max(4.0, R * 0.11))
        gap.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(gap)
        d = R * 0.72
        p.drawLine(QPointF(-d, -d), QPointF(d, d))
        p.drawLine(QPointF(-d, d), QPointF(d, -d))
        p.restore()

        centre = QRadialGradient(c, R * 0.45)
        centre.setColorAt(0.0, QColor(255, 255, 255, int(255 * k)))
        centre.setColorAt(1.0, col(0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(centre))
        p.drawEllipse(c, R * 0.45, R * 0.45)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col(255), 3))
        p.drawEllipse(c, R, R)
