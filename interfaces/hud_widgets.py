"""Futuristic HUD building blocks: starfield background, animated core orb, glass panels."""
import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

STATE_COLORS = {
    "idle": (0, 190, 255),        # cyan: ready
    "thinking": (255, 140, 20),   # orange: working (like the reference video)
    "confirm": (255, 205, 40),    # amber: waiting for your permission
    "error": (255, 70, 70),       # red: something failed
    "offline": (110, 130, 160),   # grey-blue: Ollama not reachable
    "listening": (80, 255, 150),  # green: microphone is open
    "speaking": (190, 120, 255),  # purple: JARVIS is talking
}
STATE_TEXT = {
    "idle": "ONLINE  -  AWAITING COMMAND",
    "thinking": "PROCESSING...",
    "confirm": "PERMISSION REQUIRED",
    "error": "ACTION FAILED",
    "offline": "AI CORE OFFLINE",
    "listening": "LISTENING...",
    "speaking": "SPEAKING...",
}


def rgba(rgb, alpha=255):
    return QColor(rgb[0], rgb[1], rgb[2], alpha)


def draw_brackets(p: QPainter, rect: QRectF, rgb, length=16, width=2.0, alpha=230):
    """Draw four L-shaped corner brackets (the HUD frame look)."""
    p.setPen(QPen(rgba(rgb, alpha), width))
    x1, y1, x2, y2 = rect.left(), rect.top(), rect.right(), rect.bottom()
    for cx, cy, dx, dy in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        p.drawLine(QPointF(cx, cy), QPointF(cx + dx * length, cy))
        p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * length))


class HudBackground(QWidget):
    """Dark space with slowly drifting twinkling stars and big corner brackets."""

    def __init__(self, parent=None, star_count=140) -> None:
        super().__init__(parent)
        self.accent = STATE_COLORS["idle"]
        self.phase = 0.0
        rnd = random.Random(7)
        self.stars = [
            {"x": rnd.random(), "y": rnd.random(), "speed": rnd.uniform(0.002, 0.012),
             "size": rnd.choice((1.2, 1.6, 2.2)), "offset": rnd.uniform(0, 6.28),
             "freq": rnd.uniform(0.8, 2.5)}
            for _ in range(star_count)
        ]
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(40)

    def _tick(self) -> None:
        self.phase += 0.04
        for s in self.stars:
            s["x"] -= s["speed"] * 0.04
            if s["x"] < 0:
                s["x"] = 1.0
                s["y"] = random.random()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        grad = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.75)
        grad.setColorAt(0.0, QColor(8, 26, 52))
        grad.setColorAt(1.0, QColor(1, 4, 10))
        p.fillRect(self.rect(), QBrush(grad))
        for s in self.stars:
            alpha = int(110 + 100 * math.sin(self.phase * s["freq"] + s["offset"]))
            pen = QPen(QColor(180, 220, 255, max(30, min(255, alpha))), s["size"])
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(s["x"] * w, s["y"] * h))
        draw_brackets(p, QRectF(10, 10, w - 20, h - 20), self.accent, length=34, width=2.5, alpha=200)


class CoreOrb(QWidget):
    """The glowing segmented core in the middle. Colour and speed follow the state."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "idle"
        self.phase = 0.0
        self.spin = 0.0
        self.setMinimumSize(260, 260)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def set_state(self, state: str) -> None:
        if state in STATE_COLORS:
            self.state = state

    def _tick(self) -> None:
        speed = {"idle": 1.0, "thinking": 4.5, "confirm": 2.5, "error": 3.0, "offline": 0.4,
                 "listening": 3.0, "speaking": 2.0}[self.state]
        self.phase += 0.033 * speed
        self.spin = (self.spin + 0.9 * speed) % 360
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        c = QPointF(w / 2, h / 2)
        rgb = STATE_COLORS[self.state]
        r, g, b = rgb
        amp = 0.03 if self.state in ("idle", "offline") else 0.07
        radius = min(w, h) * 0.24 * (1 + amp * math.sin(self.phase * 2))

        # soft outer glow
        glow = QRadialGradient(c, radius * 2.4)
        glow.setColorAt(0.0, QColor(r, g, b, 120))
        glow.setColorAt(0.45, QColor(r, g, b, 35))
        glow.setColorAt(1.0, QColor(r, g, b, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(c, radius * 2.4, radius * 2.4)

        # tick-mark ring
        p.save()
        p.translate(c)
        p.rotate(-self.spin * 0.3)
        for i in range(60):
            long_tick = i % 5 == 0
            p.setPen(QPen(rgba(rgb, 200 if long_tick else 90), 1.6 if long_tick else 1.0))
            p.drawLine(QPointF(radius * 1.62, 0), QPointF(radius * (1.74 if long_tick else 1.68), 0))
            p.rotate(6)
        p.restore()

        # rotating dashed arcs
        for ring, (scale, start, span, width) in enumerate(
                ((1.38, 0, 100, 2.4), (1.38, 140, 70, 1.6), (1.38, 250, 80, 2.4), (1.2, 30, 150, 1.4))):
            direction = 1 if ring % 2 == 0 else -1
            pen = QPen(rgba(rgb, 220 if ring < 3 else 130), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = radius * scale
            angle = (start + direction * self.spin * (1.0 + 0.3 * ring)) % 360
            p.drawArc(QRectF(c.x() - rr, c.y() - rr, rr * 2, rr * 2), int(angle * 16), int(span * 16))

        # the core disc
        disc = QRadialGradient(c, radius)
        disc.setColorAt(0.0, QColor(255, 255, 255, 245))
        disc.setColorAt(0.22, QColor(r, g, b, 230))
        disc.setColorAt(1.0, QColor(r // 3, g // 3, b // 3, 215))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(disc))
        p.drawEllipse(c, radius, radius)

        # the X-shaped gaps that split the disc into four segments
        p.save()
        p.translate(c)
        p.rotate(self.spin * 0.25)
        gap = QPen(QColor(3, 9, 20), max(4.0, radius * 0.11))
        gap.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(gap)
        d = radius * 0.72
        p.drawLine(QPointF(-d, -d), QPointF(d, d))
        p.drawLine(QPointF(-d, d), QPointF(d, -d))
        p.restore()

        # bright centre where the gaps meet, then the rim
        centre = QRadialGradient(c, radius * 0.45)
        centre.setColorAt(0.0, QColor(255, 255, 255, 255))
        centre.setColorAt(1.0, QColor(r, g, b, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(centre))
        p.drawEllipse(c, radius * 0.45, radius * 0.45)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(rgba(rgb, 255), 3))
        p.drawEllipse(c, radius, radius)

        # state label under the orb
        font = QFont("Consolas", 11, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(font)
        p.setPen(rgba(rgb, 235))
        p.drawText(QRectF(0, c.y() + radius * 1.95, w, 28), Qt.AlignmentFlag.AlignCenter,
                   STATE_TEXT[self.state])


class HudPanel(QWidget):
    """A translucent glass panel with corner brackets and a title."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.accent = STATE_COLORS["idle"]
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 14, 16, 14)
        self.layout_.setSpacing(8)
        self.title = QLabel(title)
        self.layout_.addWidget(self.title)
        self._style_title()

    def _style_title(self) -> None:
        r, g, b = self.accent
        self.title.setStyleSheet(
            f"color: rgb({r},{g},{b}); font-weight: bold; letter-spacing: 3px; font-size: 12px;")

    def set_accent(self, rgb) -> None:
        self.accent = rgb
        self._style_title()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(4, 16, 34, 150))
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(rgba(self.accent, 70), 1))
        p.drawRect(rect)
        draw_brackets(p, rect, self.accent, length=14, width=2.0)


class StatBar(QWidget):
    """One labelled usage bar, e.g. CPU 37%."""

    def __init__(self, name: str, parent=None) -> None:
        super().__init__(parent)
        self.accent = STATE_COLORS["idle"]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        row = QHBoxLayout()
        self.name = QLabel(name)
        self.value = QLabel("--")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight)
        row.addWidget(self.name)
        row.addWidget(self.value)
        lay.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)
        self.set_accent(self.accent)

    def set_accent(self, rgb) -> None:
        self.accent = rgb
        r, g, b = rgb
        self.bar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,25); border: none; border-radius: 3px; }"
            f"QProgressBar::chunk {{ background: rgb({r},{g},{b}); border-radius: 3px; }}")

    def set_value(self, percent, text=None) -> None:
        if percent is None:
            self.bar.setValue(0)
            self.value.setText("N/A")
            return
        self.bar.setValue(int(max(0, min(100, percent))))
        self.value.setText(text or f"{percent:.0f}%")
