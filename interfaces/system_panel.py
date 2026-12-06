"""Small building blocks for the dashboard panels."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

DOT_COLORS = {"ok": (70, 255, 150), "warn": (255, 205, 40), "bad": (255, 70, 70), "off": (100, 120, 140)}


class StatusRow(QWidget):
    """One line: a coloured dot, a name on the left and the current value on the right."""

    def __init__(self, name: str, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(8)
        self.dot = QLabel("\u25cf")
        self.name = QLabel(name)
        self.name.setStyleSheet("color: #6f9bb5; font-size: 10px; letter-spacing: 2px;")
        self.value = QLabel("--")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setWordWrap(True)
        self.value.setStyleSheet("color: #d8f3ff; font-size: 12px; font-weight: bold;")
        lay.addWidget(self.dot)
        lay.addWidget(self.name)
        lay.addWidget(self.value, 1)
        self.set("--", "off")

    def set(self, text: str, level: str) -> None:
        r, g, b = DOT_COLORS.get(level, DOT_COLORS["off"])
        self.dot.setStyleSheet(f"color: rgb({r},{g},{b}); font-size: 11px;")
        self.value.setText(text)
