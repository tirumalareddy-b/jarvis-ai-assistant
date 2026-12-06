import threading
import time
import unittest

from core.confirm_bridge import ConfirmBridge


class ConfirmBridgeTests(unittest.TestCase):
    def _ask_in_thread(self, bridge, results):
        t = threading.Thread(target=lambda: results.append(bridge.ask("delete?")))
        t.start()
        return t

    def test_yes_from_ui_thread_is_returned(self):
        asked, results = [], []
        bridge = ConfirmBridge(asked.append, timeout=5)
        t = self._ask_in_thread(bridge, results)
        time.sleep(0.1)
        bridge.answer(True)
        t.join(2)
        self.assertEqual(asked, ["delete?"])
        self.assertEqual(results, [True])

    def test_no_is_returned(self):
        results = []
        bridge = ConfirmBridge(lambda q: None, timeout=5)
        t = self._ask_in_thread(bridge, results)
        time.sleep(0.1)
        bridge.answer(False)
        t.join(2)
        self.assertEqual(results, [False])

    def test_timeout_means_denied(self):
        self.assertFalse(ConfirmBridge(lambda q: None, timeout=0.2).ask("x"))

    def test_cancel_unblocks_with_denied(self):
        results = []
        bridge = ConfirmBridge(lambda q: None, timeout=5)
        t = self._ask_in_thread(bridge, results)
        time.sleep(0.1)
        bridge.cancel()
        t.join(2)
        self.assertEqual(results, [False])

    def test_old_yes_does_not_leak_into_next_question(self):
        bridge = ConfirmBridge(lambda q: None, timeout=0.2)
        bridge.answer(True)                 # stray answer with no question pending
        self.assertFalse(bridge.ask("x"))


if __name__ == "__main__":
    unittest.main()
