import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.platform import keys as K  # noqa: E402

EXT, UP, SCAN = K.KEYEVENTF_EXTENDEDKEY, K.KEYEVENTF_KEYUP, K.KEYEVENTF_SCANCODE


class FakeBackend:
    """记下发出去的事件、抢前台和等待，按发生的先后排在同一条序列里。"""

    def __init__(self):
        self.log = []
        self.fail_send = False
        self.foreground = True

    def send(self, vk, scan, flags):
        self.log.append(("send", vk, scan, flags))
        return not self.fail_send

    def scancode(self, vk):
        return vk + 0x100                      # 和虚拟键码一一对应、又不相等，方便认

    def focus(self, hwnd):
        self.log.append(("focus", hwnd))
        return self.foreground

    def is_foreground(self, hwnd):
        return self.foreground


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make(**extra):
    backend, clock = FakeBackend(), Clock()
    changes = []

    def sleep(seconds):
        backend.log.append(("sleep", round(seconds, 3)))
        clock.now += seconds

    board = K.Keyboard(backend, clock=clock, sleep=sleep,
                       on_change=lambda event, vk: changes.append((event, vk)), **extra)
    return board, backend, clock, changes


def sends(backend):
    return [entry[1:] for entry in backend.log if entry[0] == "send"]


class KeyNames(unittest.TestCase):
    def test_table_matches_the_values_tested_in_game(self):
        self.assertEqual(len(K.VK), 100)
        self.assertEqual((K.VK["LEFT"], K.VK["UP"], K.VK["RIGHT"], K.VK["DOWN"]), (0x25, 0x26, 0x27, 0x28))
        self.assertEqual((K.VK["A"], K.VK["Z"], K.VK["0"], K.VK["9"]), (0x41, 0x5A, 0x30, 0x39))
        self.assertEqual((K.VK["F1"], K.VK["F5"], K.VK["F12"]), (0x70, 0x74, 0x7B))
        self.assertEqual((K.VK["NUMPAD_0"], K.VK["NUMPAD_9"], K.VK["NUMPAD_DIV"]), (0x60, 0x69, 0x6F))
        self.assertEqual(K.VK["/"], 0xBF)
        self.assertEqual(K.VK["NUMLOCK"], K.VK["NUM_LOCK"])
        self.assertEqual(K.VK["ENTER"], K.VK["NUMPAD_ENTER"])

    def test_names_are_normalized(self):
        for written, expected in [
            ("a", "A"), ("A", "A"), ("f9", "F9"), ("up", "UP"), ("Space", "SPACE"),
            ("NumLock", "NUMLOCK"), ("PAGE_UP", "PAGEUP"), ("page up", "PAGEUP"), ("Page-Up", "PAGEUP"),
            ("escape", "ESC"), ("Return", "ENTER"), ("control", "CTRL"), ("Up Arrow", "UP"),
            (",", ","), ("/", "/"), ("slash", "/"), (" a ", "A"), (5, "5"),
        ]:
            self.assertEqual(K.normalize_key(written), expected, written)

    def test_skill_bar_labels_mean_the_numpad(self):
        for written, expected in [
            ("NUM1", "NUMPAD_1"), ("num_5", "NUMPAD_5"), ("numpad9", "NUMPAD_9"), ("num 5", "NUMPAD_5"),
            ("NUM/", "NUMPAD_DIV"), ("num_/", "NUMPAD_DIV"), ("NumSlash", "NUMPAD_DIV"),
            ("NUM-", "NUMPAD_MINUS"), ("NUM+", "NUMPAD_PLUS"), ("NUM*", "NUMPAD_MUL"), ("NUM.", "NUMPAD_DOT"),
        ]:
            self.assertEqual(K.normalize_key(written), expected, written)

    def test_unknown_names_are_rejected(self):
        for written in (None, "", "  ", "F13", "F0", "??", "é", "ab", "win"):
            self.assertIsNone(K.normalize_key(written), repr(written))

    def test_vk_of_accepts_names_and_codes(self):
        self.assertEqual(K.vk_of("left"), 0x25)
        self.assertEqual(K.vk_of(0x41), 0x41)
        self.assertIsNone(K.vk_of("nope"))


class Encoding(unittest.TestCase):
    def scan(self, vk):
        return 0x77

    def test_letters_carry_a_scancode_and_no_extended_flag(self):
        self.assertEqual(K.encode(0x41, False, self.scan), (0x41, 0x77, 0))
        self.assertEqual(K.encode(0x41, True, self.scan), (0x41, 0x77, UP))

    def test_arrows_carry_the_extended_flag(self):
        for vk in (0x25, 0x26, 0x27, 0x28):
            self.assertEqual(K.encode(vk, False, self.scan), (vk, 0x77, EXT))
            self.assertEqual(K.encode(vk, True, self.scan), (vk, 0x77, EXT | UP))

    def test_numpad_arrows_are_not_extended(self):
        for name in ("NUMPAD_UP", "NUMPAD_DOWN", "NUMPAD_LEFT", "NUMPAD_RIGHT"):
            self.assertEqual(K.encode(K.VK[name], False, self.scan)[2], 0, name)

    def test_numpad_divide_differs_from_main_slash_only_by_the_flag(self):
        self.assertEqual(K.encode(K.VK["NUMPAD_DIV"], False, self.scan)[2], EXT)
        self.assertEqual(K.encode(K.VK["/"], False, self.scan)[2], 0)

    def test_numlock_is_sent_as_a_bare_scancode(self):
        self.assertEqual(K.encode(K.VK["NUMLOCK"], False, self.scan), (0, 0x45, SCAN))
        self.assertEqual(K.encode(K.VK["NUMLOCK"], True, self.scan), (0, 0x45, SCAN | UP))

    def test_extended_set_is_the_one_tested_in_game(self):
        self.assertEqual(K.EXTENDED, {0x26, 0x28, 0x25, 0x27, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22,
                                      0x90, 0x91, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5, 0x6F, 0x0D})


class Presses(unittest.TestCase):
    def test_down_sends_and_remembers_the_key(self):
        board, backend, _, changes = make()
        self.assertTrue(board.down("left"))
        self.assertEqual(sends(backend), [(0x25, 0x125, EXT)])
        self.assertEqual(board.held, {0x25})
        self.assertEqual(changes, [("down", 0x25)])

    def test_up_sends_and_forgets_the_key(self):
        board, backend, _, changes = make()
        board.down("A")
        self.assertTrue(board.up("A"))
        self.assertEqual(sends(backend), [(0x41, 0x141, 0), (0x41, 0x141, UP)])
        self.assertEqual(board.held, set())
        self.assertEqual(changes, [("down", 0x41), ("up", 0x41)])

    def test_failed_up_keeps_the_key_marked_as_held(self):
        board, backend, _, changes = make()
        board.down("A")
        backend.fail_send = True
        self.assertFalse(board.up("A"))
        self.assertEqual(board.held, {0x41})
        self.assertEqual(changes, [("down", 0x41)])

    def test_key_is_marked_before_the_event_goes_out(self):
        board, backend, _, _ = make()
        seen = []
        backend.send = lambda *args: seen.append(set(board.held)) or True
        board.down("A")
        self.assertEqual(seen, [{0x41}])

    def test_unknown_key_sends_nothing(self):
        board, backend, _, changes = make()
        self.assertFalse(board.down("nope"))
        self.assertFalse(board.up("nope"))
        self.assertFalse(board.tap("nope"))
        self.assertFalse(board.run_hold("nope"))
        self.assertEqual(backend.log, [])
        self.assertEqual(changes, [])

    def test_tap_holds_for_thirty_milliseconds(self):
        board, backend, _, _ = make()
        self.assertTrue(board.tap("S"))
        self.assertEqual(backend.log, [("send", 0x53, 0x153, 0), ("sleep", 0.03), ("send", 0x53, 0x153, UP)])
        self.assertEqual(board.held, set())

    def test_tap_hold_time_can_be_set(self):
        board, backend, _, _ = make()
        board.tap("S", hold_ms=120)
        self.assertIn(("sleep", 0.12), backend.log)

    def test_tap_reports_failure(self):
        board, backend, _, _ = make()
        backend.fail_send = True
        self.assertFalse(board.tap("S"))

    def test_tap_fails_when_only_the_press_failed(self):
        board, backend, _, _ = make()
        results = iter([False, True])
        backend.send = lambda *args: next(results)
        self.assertFalse(board.tap("S"))

    def test_run_hold_double_taps_then_keeps_the_key_down(self):
        board, backend, _, changes = make()
        self.assertTrue(board.run_hold("RIGHT"))
        down, up = ("send", 0x27, 0x127, EXT), ("send", 0x27, 0x127, EXT | UP)
        self.assertEqual(backend.log, [down, up, ("sleep", 0.07), down, up, ("sleep", 0.05), down])
        self.assertEqual(board.held, {0x27})
        self.assertEqual(changes, [("down", 0x27)])

    def test_release_all_lets_go_of_every_held_key(self):
        board, backend, _, _ = make()
        board.down("LEFT")
        board.run_hold("UP")
        board.down("A")
        backend.log.clear()
        board.release_all()
        self.assertEqual(sorted(sends(backend)), [(0x25, 0x125, EXT | UP), (0x26, 0x126, EXT | UP),
                                                  (0x41, 0x141, UP)])
        self.assertEqual(board.held, set())

    def test_release_all_with_nothing_held_sends_nothing(self):
        board, backend, _, _ = make()
        board.release_all()
        self.assertEqual(backend.log, [])


class Focus(unittest.TestCase):
    def test_without_a_target_nothing_is_focused(self):
        board, backend, _, _ = make()
        self.assertFalse(board.ensure_focus())
        self.assertFalse(board.ensure_focus(force=True))
        self.assertFalse(board.is_foreground())
        self.assertEqual(backend.log, [])

    def test_setting_the_target_focuses_it_at_once(self):
        board, backend, _, _ = make()
        board.set_target(4242)
        self.assertEqual(board.target, 4242)
        self.assertEqual(backend.log, [("focus", 4242)])

    def test_focus_is_taken_at_most_every_450_milliseconds(self):
        board, backend, clock, _ = make()
        board.set_target(7)
        backend.log.clear()
        clock.now += 0.44
        self.assertTrue(board.ensure_focus())
        self.assertEqual(backend.log, [])
        clock.now += 0.02
        board.ensure_focus()
        self.assertEqual(backend.log, [("focus", 7)])

    def test_force_ignores_the_interval(self):
        board, backend, _, _ = make()
        board.set_target(7)
        backend.log.clear()
        board.ensure_focus(force=True)
        self.assertEqual(backend.log, [("focus", 7)])

    def test_result_says_whether_the_game_is_in_front(self):
        board, backend, _, _ = make()
        backend.foreground = False
        board.set_target(7)
        self.assertFalse(board.ensure_focus(force=True))
        self.assertFalse(board.is_foreground())

    def test_every_key_event_checks_focus_first(self):
        board, backend, clock, _ = make()
        board.set_target(7)
        backend.log.clear()
        clock.now += 1
        board.down("A")
        self.assertEqual([entry[0] for entry in backend.log], ["focus", "send"])
        clock.now += 0.1
        board.up("A")
        self.assertEqual([entry[0] for entry in backend.log], ["focus", "send", "send"])


class OfflineGuard(unittest.TestCase):
    def test_env_switch_decides(self):
        with mock.patch.dict(os.environ, {"ANNA_OFFLINE": "1"}):
            self.assertTrue(K.offline())
        with mock.patch.dict(os.environ, {"ANNA_OFFLINE": "0"}):
            self.assertFalse(K.offline())

    def test_test_runs_are_offline_by_default(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ANNA_OFFLINE", None)
            with mock.patch.object(sys, "argv", ["python -m unittest", "discover"]):
                self.assertTrue(K.offline())
            with mock.patch.object(sys, "argv", ["run_task.py"]), \
                    mock.patch.dict(sys.modules, {"pytest": None}):
                sys.modules.pop("pytest", None)
                self.assertFalse(K.offline())
            with mock.patch.object(sys, "argv", ["run_task.py"]), \
                    mock.patch.dict(sys.modules, {"pytest": object()}):
                self.assertTrue(K.offline())

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_borrows_the_focus_from_the_window_in_front(self):
        """定时开始时前面是别的窗口，直接切会被系统拦下：接到前面那个窗口的线程上再切，不管成没成都要断开。"""
        real = K.Win32Keys()
        for front, hung, attached, works in ((99, 0, 1, True), (99, 0, 1, False), (99, 1, 1, None), (None, 0, 1, None), (99, 0, 0, None)):
            real._user32 = user32 = mock.Mock()
            user32.GetForegroundWindow.side_effect = [front, 7 if works else front]
            user32.GetWindowThreadProcessId.return_value = 1234567
            user32.IsHungAppWindow.return_value, user32.AttachThreadInput.return_value = hung, attached
            self.assertEqual(real._borrow_focus(real._wintypes.HWND(7), 7), bool(works))
            self.assertEqual([call.args[2] for call in user32.AttachThreadInput.call_args_list], [True, False] if works is not None else [True] * (attached == 0))

    def insisting(self, front, over=7, size=(1280, 720)):
        """一个装好假系统的真实后端：`front` 依次是每次问「谁在前面」的回答，`over` 是游戏最下面那一行上是哪个窗口。"""
        real = K.Win32Keys()
        real._user32 = user32 = mock.Mock()
        user32.GetForegroundWindow.side_effect = front
        user32.GetAncestor.return_value = over
        real.send = mock.Mock(return_value=True)
        real.scancode = lambda vk: 0x38

        def rect(_handle, pointer):
            pointer._obj.right, pointer._obj.bottom = size
            return 1
        user32.GetClientRect.side_effect = rect
        self.enterContext(mock.patch.object(K.time, "sleep"))
        return real, user32

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_alt_lets_it_through(self):
        real, user32 = self.insisting([7])
        self.assertTrue(real._insist(real._wintypes.HWND(7), 7))
        self.assertEqual([call.args[2] for call in real.send.call_args_list], [0, K.KEYEVENTF_KEYUP])
        user32.mouse_event.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_clicks_the_bottom_line_when_nothing_else_works(self):
        """Alt 也不行：多按一次关掉菜单，点游戏最下面那一行，鼠标放回原处。三秒内不再来第二次。"""
        real, user32 = self.insisting([99, 7])
        self.assertTrue(real._insist(real._wintypes.HWND(7), 7))
        self.assertEqual(real.send.call_count, 4)
        self.assertEqual(user32.SetCursorPos.call_args_list, [mock.call(640, 718), mock.call(0, 0)])
        self.assertEqual([call.args[0] for call in user32.mouse_event.call_args_list], [2, 4])
        self.assertFalse(real._insist(real._wintypes.HWND(7), 7))
        self.assertEqual(real.send.call_count, 4)

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_never_clicks_another_window(self):
        for options in (dict(over=99), dict(over=None), dict(size=(0, 0))):
            real, user32 = self.insisting([99, 99], **options)
            self.assertFalse(real._insist(real._wintypes.HWND(7), 7))
            user32.mouse_event.assert_not_called()
            user32.SetCursorPos.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_names_the_program_in_front(self):
        self.assertIsInstance(K.Win32Keys().front_program(), str)
        real, _user32 = self.insisting([None])
        self.assertIn("没有窗口", real.front_program())

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_real_backend_refuses_to_send_or_focus_offline(self):
        with mock.patch.dict(os.environ, {"ANNA_OFFLINE": "1"}):
            real = K.Win32Keys()
            with self.assertRaises(K.OfflineInputError):
                real.send(0x41, 0x1E, 0)
            with self.assertRaises(K.OfflineInputError):
                real.focus(1)
            with self.assertRaises(K.OfflineInputError):
                real.release_mouse()

    @unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
    def test_keyboard_with_the_real_backend_cannot_press_offline(self):
        with mock.patch.dict(os.environ, {"ANNA_OFFLINE": "1"}):
            board = K.Keyboard()
            with self.assertRaises(K.OfflineInputError):
                board.down("A")


if __name__ == "__main__":
    unittest.main()
