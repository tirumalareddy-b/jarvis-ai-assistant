"""Voice waveform strip: real microphone level while you talk, speech animation while JARVIS talks."""
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from interfaces.hud_state import LevelBuffer
from interfaces.hud_widgets import STATE_COLORS


class WaveformWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.buffer = LevelBuffer(72)
        self.level = 0.0
        self.accent = tuple(STATE_COLORS["idle"])
        self.caption = "STANDBY"
        self.setFixedHeight(66)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(40)

    def set_level(self, level: float) -> None:
        self.level = max(self.level, max(0.0, min(1.0, level)))      # keep the peak until the next frame

    def set_accent(self, rgb) -> None:
        self.accent = tuple(rgb)

    def set_caption(self, text: str) -> None:
        self.caption = text

    def _tick(self) -> None:
        self.buffer.push(self.level)
        self.level *= 0.8
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r, g, b = self.accent
        mid = h / 2
        p.setPen(QPen(QColor(r, g, b, 45), 1))
        p.drawLine(0, int(mid), w, int(mid))
        values = self.buffer.values()
        step = w / len(values)
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(values):
            height = max(2.0, v * (h - 14))
            alpha = int(60 + 190 * (i / len(values)))              # newest bars are brightest
            p.setBrush(QColor(r, g, b, alpha))
            p.drawRoundedRect(QRectF(i * step + 1, mid - height / 2, max(1.5, step - 2), height), 1.5, 1.5)
        p.setFont(QFont("Consolas", 8))
        p.setPen(QColor(r, g, b, 190))
        p.drawText(QRectF(8, 2, w, 14), Qt.AlignmentFlag.AlignLeft, self.caption)
