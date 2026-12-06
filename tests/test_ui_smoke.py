"""Drives the real interface code against a fake PyQt6 (see qt_stub.py).

This cannot judge how the HUD LOOKS, but it catches typos, missing attributes and bad wiring.
"""
import unittest

from tests.qt_stub import fake_pyqt6

STATES = ("idle", "listening", "thinking", "speaking", "error", "confirm", "offline")


class UiSmokeTests(unittest.TestCase):
    def test_reactor_runs_every_state_and_level(self):
        with fake_pyqt6("interfaces.reactor_widget") as (mod,):
            reactor = mod.ReactorWidget()
            for state in STATES:
                reactor.set_state(state)
                for i in range(80):
                    reactor.set_level(0.9 if i % 7 == 0 else 0.0)
                    reactor._tick()
            self.assertLess(reactor.dim, 1.0 + 1e-9)
            reactor.set_state("not a state")
            self.assertEqual(reactor.state, "offline")          # unknown states are ignored
            reactor.set_state("error")
            for _ in range(60):
                reactor._tick()
            self.assertGreater(reactor.jitter, 1.0)              # error state shakes
            self.assertLessEqual(len(reactor.ripples), 20)

    def test_reactor_colour_moves_towards_the_new_state(self):
        with fake_pyqt6("interfaces.reactor_widget") as (mod,):
            reactor = mod.ReactorWidget()
            start = reactor.color
            reactor.set_state("thinking")
            for _ in range(80):
                reactor._tick()
            self.assertNotEqual(reactor.color, start)
            self.assertGreater(reactor.color[0], 200)            # orange has a lot of red

    def test_waveform_buffer_follows_levels_and_fades(self):
        with fake_pyqt6("interfaces.waveform_widget") as (mod,):
            wave = mod.WaveformWidget()
            wave.set_level(0.8)
            wave._tick()
            self.assertAlmostEqual(wave.buffer.values()[-1], 0.8)
            for _ in range(40):
                wave._tick()
            self.assertLess(wave.buffer.values()[-1], 0.01)
            wave.set_caption("X")
            self.assertEqual(wave.caption, "X")

    def test_dashboard_has_everything_the_window_needs(self):
        with fake_pyqt6("interfaces.dashboard") as (mod,):
            dash = mod.Dashboard()
            self.assertEqual(list(dash.rows), list(mod.ROW_NAMES))
            for name in ("reactor", "waveform", "chat", "activity", "input", "send_btn", "mic_btn",
                         "hands_btn", "speak_btn", "stop_btn", "bars"):
                self.assertTrue(hasattr(dash, name), name)
            self.assertEqual(set(dash.bars), {"CPU", "RAM", "DISK", "BATTERY"})
            dash.set_accent((255, 140, 20))
            dash.set_clock("MONDAY", "10:00:00 AM")
            dash.set_system_status("ALL SYSTEMS OPERATIONAL", "ok")

    def test_main_window_logic_runs_end_to_end(self):
        with fake_pyqt6("interfaces.desktop_ui") as (ui,):
            window = ui.MainWindow()
            try:
                for state in STATES:
                    window.apply_state(state)
                window.on_ready("Model: x\nOllama: running, model is installed.")
                self.assertFalse(window.offline)
                window.on_ready("Ollama: NOT running. Start it.")
                self.assertTrue(window.offline)
                window.on_task("open chrome")
                self.assertEqual(window.current_task, "open chrome")
                window.on_busy(True)
                window.on_busy(False)
                window.on_net(True)
                self.assertTrue(window.internet_ok)
                window.on_net(False)
                window.on_level(0.05)
                window.on_voice_status("loading")
                self.assertEqual(window.voice_status, "loading")
                window.on_voice_status("listening")
                window.animate_audio()
                window.update_stats()
                window.update_clock()
                window.refresh_status()
                window.on_reply("hi", "[X] open_app: not found")
                window.on_reply("hi", "I can't reach my AI brain right now.")
                window.stop_speaking()
                window.on_escape()
                window.on_confirm("shutdown_pc {}")
                self.assertFalse(window.confirming)
            finally:
                window.net.stop()
                window.speaker.stop()


if __name__ == "__main__":
    unittest.main()
