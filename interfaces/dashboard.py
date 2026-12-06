"""The dashboard layout: top bar, AI status (left), reactor + conversation (centre),
system and activity (right), command bar (bottom). It only builds widgets and shows values;
the logic stays in desktop_ui.MainWindow."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                             QTextBrowser, QVBoxLayout, QWidget)

from config import settings
from interfaces.hud_state import OK
from interfaces.hud_widgets import HudPanel, StatBar
from interfaces.reactor_widget import ReactorWidget
from interfaces.system_panel import DOT_COLORS, StatusRow
from interfaces.waveform_widget import WaveformWidget
from services.voice_prefs import LANGUAGES, NATIVE_NAMES

ROW_NAMES = ("AI CORE", "MICROPHONE", "VOICE RECOGNITION", "AI MODEL", "ACTIVE TASK", "INTERNET")


class Dashboard(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---- top bar: title | system status | date, clock, operator
        top = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        self.title = QLabel("J.A.R.V.I.S")
        self.subtitle = QLabel("JUST A RATHER VERY INTELLIGENT SYSTEM")
        title_box.addWidget(self.title)
        title_box.addWidget(self.subtitle)
        self.system_label = QLabel("STARTING...")
        self.system_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_box = QVBoxLayout()
        right_box.setSpacing(0)
        self.date_label = QLabel()
        self.clock_label = QLabel()
        self.user_label = QLabel(f"OPERATOR: {settings.USER_NAME.upper()}")
        for label in (self.date_label, self.clock_label, self.user_label):
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            right_box.addWidget(label)
        top.addLayout(title_box)
        top.addStretch(1)
        top.addWidget(self.system_label)
        top.addStretch(1)
        top.addLayout(right_box)
        root.addLayout(top)

        # ---- middle
        middle = QHBoxLayout()
        middle.setSpacing(16)

        self.left_panel = HudPanel("AI STATUS")
        self.left_panel.setFixedWidth(285)
        self.rows = {name: StatusRow(name) for name in ROW_NAMES}
        for row in self.rows.values():
            self.left_panel.layout_.addWidget(row)
        self.left_panel.layout_.addStretch(1)
        middle.addWidget(self.left_panel)

        center = QVBoxLayout()
        center.setSpacing(6)
        self.reactor = ReactorWidget()
        self.waveform = WaveformWidget()
        self.chat = QTextBrowser()
        self.chat.setMinimumHeight(140)
        center.addWidget(self.reactor, 4)
        center.addWidget(self.waveform)
        center.addWidget(self.chat, 2)
        middle.addLayout(center, 1)

        self.right_panel = HudPanel("SYSTEM")
        self.right_panel.setFixedWidth(300)
        self.bars = {name: StatBar(name) for name in ("CPU", "RAM", "DISK", "BATTERY")}
        for bar in self.bars.values():
            self.right_panel.layout_.addWidget(bar)
        self.activity_title = QLabel("ACTIVITY LOG")
        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.right_panel.layout_.addSpacing(6)
        self.right_panel.layout_.addWidget(self.activity_title)
        self.right_panel.layout_.addWidget(self.activity, 1)
        middle.addWidget(self.right_panel)
        root.addLayout(middle, 1)

        # ---- bottom: command bar
        bottom = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a command or question and press Enter...")
        self.send_btn = QPushButton("SEND")
        self.mic_btn = QPushButton("VOICE")
        self.mic_btn.setToolTip("Click, then speak one command")
        self.hands_btn = QPushButton("HANDS-FREE")
        self.hands_btn.setCheckable(True)
        self.hands_btn.setToolTip(f"Always listening: say '{settings.WAKE_WORD.capitalize()}, <command>'")
        self.speak_btn = QPushButton("SPEAK")
        self.speak_btn.setCheckable(True)
        self.speak_btn.setToolTip("JARVIS reads his answers aloud")
        self.stop_btn = QPushButton("STOP SPEAKING")
        self.stop_btn.setToolTip("Cut JARVIS off immediately (Esc does the same)")
        self.voice_test_btn = QPushButton("VOICE TEST")
        self.voice_test_btn.setCheckable(True)
        self.voice_test_btn.setToolTip("Show one test button for every supported language")
        bottom.addWidget(self.input, 1)
        for button in (self.send_btn, self.mic_btn, self.hands_btn, self.speak_btn, self.stop_btn,
                       self.voice_test_btn):
            bottom.addWidget(button)
        root.addLayout(bottom)

        # ---- voice test strip: one small button per supported language (hidden until VOICE TEST is on)
        self.voice_test_strip = QWidget()
        strip = QHBoxLayout(self.voice_test_strip)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(4)
        self.language_buttons: dict[str, QPushButton] = {}
        for language in LANGUAGES:
            button = QPushButton(NATIVE_NAMES.get(language, LANGUAGES[language]["name"]))
            button.setStyleSheet("padding: 5px 8px; font-size: 12px; letter-spacing: 0px;")
            button.setToolTip(f"Say a test sentence in {LANGUAGES[language]['name']}")
            self.language_buttons[language] = button
            strip.addWidget(button)
        self.voice_test_strip.setVisible(False)
        self.voice_test_btn.toggled.connect(self.voice_test_strip.setVisible)
        root.addWidget(self.voice_test_strip)

        self.footer = QLabel("F11: fullscreen   |   Esc: stop speaking / leave fullscreen   |   "
                             "Risky actions always ask for permission")
        self.footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.footer)
        self.set_accent((0, 190, 255))
        self.set_system_status("STARTING...", OK)

    # ----- display helpers -----
    def set_accent(self, rgb) -> None:
        r, g, b = rgb
        self.left_panel.set_accent(rgb)
        self.right_panel.set_accent(rgb)
        for bar in self.bars.values():
            bar.set_accent(rgb)
        self.waveform.set_accent(rgb)
        self.title.setStyleSheet(
            f"color: rgb({r},{g},{b}); font-size: 28px; font-weight: bold; letter-spacing: 8px;")
        self.subtitle.setStyleSheet("color: #5f8aa3; font-size: 10px; letter-spacing: 3px;")
        self.clock_label.setStyleSheet(f"color: rgb({r},{g},{b}); font-size: 22px; font-weight: bold; letter-spacing: 3px;")
        self.date_label.setStyleSheet("color: #8fbad3; font-size: 11px; letter-spacing: 2px;")
        self.user_label.setStyleSheet("color: #5f8aa3; font-size: 10px; letter-spacing: 2px;")
        self.activity_title.setStyleSheet(f"color: rgb({r},{g},{b}); font-size: 11px; letter-spacing: 3px;")
        self.footer.setStyleSheet("color: #4f7186; font-size: 11px;")

    def set_system_status(self, text: str, level: str) -> None:
        r, g, b = DOT_COLORS.get(level, DOT_COLORS["off"])
        self.system_label.setText(text)
        self.system_label.setStyleSheet(
            f"color: rgb({r},{g},{b}); font-size: 13px; font-weight: bold; letter-spacing: 4px;")

    def set_clock(self, date_text: str, time_text: str) -> None:
        self.date_label.setText(date_text)
        self.clock_label.setText(time_text)
