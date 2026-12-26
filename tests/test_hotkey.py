import queue
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.platform import hotkey as H  # noqa: E402

NR, CTRL, ALT, SHIFT = H.MOD_NOREPEAT, H.MOD_CONTROL, H.MOD_ALT, H.MOD_SHIFT


class Parsing(unittest.TestCase):
    def test_plain_keys(self):
        self.assertEqual(H.parse_hotkey("F9"), (NR, 0x78))
        self.assertEqual(H.parse_hotkey("F1"), (NR, 0x70))
        self.assertEqual(H.parse_hotkey("F12"), (NR, 0x7B))
        self.assertEqual(H.parse_hotkey("K"), (NR, ord("K")))
        self.assertEqual(H.parse_hotkey("7"), (NR, ord("7")))
        self.assertEqual(H.parse_hotkey("Pause"), (NR, 0x13))
        self.assertEqual(H.parse_hotkey("escape"), H.parse_hotkey("ESC"))

    def test_values_are_the_ones_windows_expects(self):
        self.assertEqual(H.parse_hotkey("F9"), (0x4000, 0x78))
        self.assertEqual(H.parse_hotkey("Ctrl+Alt+Shift+F9"), (0x4000 | 0x0002 | 0x0001 | 0x0004, 0x78))
        self.assertEqual((H.WM_HOTKEY, H.WM_QUIT), (0x0312, 0x0012))

    def test_modifiers(self):
        self.assertEqual(H.parse_hotkey("Ctrl+F9"), (CTRL | NR, 0x78))
        self.assertEqual(H.parse_hotkey("Ctrl+F8"), (CTRL | NR, 0x77))
        self.assertEqual(H.parse_hotkey("control+alt+shift+home"), (CTRL | ALT | SHIFT | NR, 0x24))
        self.assertEqual(H.parse_hotkey("F9+Ctrl"), (CTRL | NR, 0x78))

    def test_spacing_case_and_fullwidth_plus(self):
        self.assertEqual(H.parse_hotkey(" alt + shift + f10 "), (ALT | SHIFT | NR, 0x79))
        self.assertEqual(H.parse_hotkey("Ctrl＋F9"), (CTRL | NR, 0x78))

    def test_rejected(self):
        for text in (None, 9, "", "   ", "??", "Ctrl", "Ctrl+", "+F9", "Ctrl++F9", "F9+F10", "Ctrl+??",
                     "F13", "F0", "é", "Win+F9", "AB", "Ctrl F9"):
            self.assertIsNone(H.parse_hotkey(text), repr(text))


class FakeBackend:
    def __init__(self):
        self.messages = queue.Queue()
        self.calls = []
        self.taken = set()                  # 被别的程序占用的 (修饰键, 键)
        self.attached_on = None

    def attach(self):
        self.attached_on = threading.current_thread().name
        self.calls.append("attach")

    def register(self, ident, modifiers, vk):
        self.calls.append(("register", ident, modifiers, vk, threading.current_thread().name))
        return (modifiers, vk) not in self.taken

    def unregister(self, ident):
        self.calls.append(("unregister", ident))

    def wait(self):
        return self.messages.get()

    def wake(self):
        self.messages.put(None)

    def press(self, ident):
        self.messages.put(ident)


class Listening(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.lines = []
        self.listener = H.HotkeyListener(self.backend, log=self.lines.append)
        self.addCleanup(self.listener.stop)
        self.fired = queue.Queue()

    def callback(self, name):
        return lambda: self.fired.put((name, threading.current_thread().name))

    def test_registers_on_its_own_thread(self):
        result = self.listener.start({"F9": self.callback("stop"), "Ctrl+F8": self.callback("pause")})
        self.assertEqual(result, {"F9": True, "Ctrl+F8": True})
        self.assertEqual(self.backend.calls, [
            "attach",
            ("register", 0xC001, NR, 0x78, "anna-hotkeys"),
            ("register", 0xC002, CTRL | NR, 0x77, "anna-hotkeys")])
        self.assertEqual(self.backend.attached_on, "anna-hotkeys")

    def test_pressing_a_hotkey_runs_its_callback_off_the_main_thread(self):
        self.listener.start({"F9": self.callback("stop"), "Ctrl+F8": self.callback("pause")})
        self.backend.press(0xC002)
        self.assertEqual(self.fired.get(timeout=2), ("pause", "anna-hotkeys"))
        self.backend.press(0xC001)
        self.backend.press(0xC001)
        self.assertEqual(self.fired.get(timeout=2)[0], "stop")
        self.assertEqual(self.fired.get(timeout=2)[0], "stop")

    def test_unknown_ids_are_ignored(self):
        self.listener.start({"F9": self.callback("stop")})
        self.backend.press(0xBEEF)
        self.backend.press(0xC001)
        self.assertEqual(self.fired.get(timeout=2)[0], "stop")
        self.assertTrue(self.fired.empty())
        self.assertEqual(self.lines, [])

    def test_start_waits_until_registration_is_done(self):
        original = self.backend.register

        def slow(ident, modifiers, vk):
            time.sleep(0.05)
            return original(ident, modifiers, vk)

        self.backend.register = slow
        result = self.listener.start({"F9": self.callback("stop"), "Ctrl+F8": self.callback("pause")})
        self.assertEqual(dict(result), {"F9": True, "Ctrl+F8": True})
        self.assertEqual(len(result), 2)

    def test_bad_spelling_is_reported_and_not_registered(self):
        result = self.listener.start({"??": self.callback("x"), "F9": self.callback("stop")})
        self.assertEqual(result, {"??": False, "F9": True})
        registered = [call for call in self.backend.calls if call[0] == "register"]
        self.assertEqual([call[1] for call in registered], [0xC002])

    def test_hotkey_taken_by_another_program_is_reported(self):
        self.backend.taken.add((NR, 0x78))
        result = self.listener.start({"F9": self.callback("stop"), "Ctrl+F8": self.callback("pause")})
        self.assertEqual(result, {"F9": False, "Ctrl+F8": True})
        self.listener.stop()
        self.assertEqual([call for call in self.backend.calls if call[0] == "unregister"], [("unregister", 0xC002)])

    def test_stop_unregisters_and_ends_the_thread(self):
        self.listener.start({"F9": self.callback("stop"), "Ctrl+F8": self.callback("pause")})
        thread = self.listener._thread
        self.listener.stop()
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.backend.calls[-2:], [("unregister", 0xC001), ("unregister", 0xC002)])
        self.listener.stop()
        self.assertEqual(len([call for call in self.backend.calls if call[0] == "unregister"]), 2)

    def test_starting_again_replaces_the_old_hotkeys(self):
        self.listener.start({"F9": self.callback("old")})
        first = self.listener._thread
        self.listener.start({"F10": self.callback("new")})
        self.assertFalse(first.is_alive())
        self.assertIn(("unregister", 0xC001), self.backend.calls)
        self.backend.press(0xC001)
        self.assertEqual(self.fired.get(timeout=2)[0], "new")

    def test_failing_callback_does_not_kill_the_listener(self):
        def boom():
            raise ValueError("坏了")

        self.listener.start({"F9": boom, "Ctrl+F8": self.callback("pause")})
        self.backend.press(0xC001)
        self.backend.press(0xC002)
        self.assertEqual(self.fired.get(timeout=2)[0], "pause")
        self.assertEqual(self.lines, ["[热键] 处理失败 ValueError: 坏了"])

    def test_no_hotkeys_is_allowed(self):
        self.assertEqual(self.listener.start({}), {})
        self.listener.stop()
        self.assertEqual(self.backend.calls, ["attach"])

    def test_start_returns_even_when_attaching_fails(self):
        self.backend.attach = lambda: (_ for _ in ()).throw(OSError("x"))
        done = []
        worker = threading.Thread(target=lambda: done.append(self.listener.start({"F9": self.callback("stop")})))
        hook = threading.excepthook
        threading.excepthook = lambda args: None        # 监听线程里的报错不打到测试输出里
        self.addCleanup(setattr, threading, "excepthook", hook)
        worker.start()
        worker.join(2)
        self.assertEqual(done, [{}])


if __name__ == "__main__":
    unittest.main()
