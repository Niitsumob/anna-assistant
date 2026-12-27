import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.platform import window as W  # noqa: E402

GAME = 100


class FakeWindows:
    def __init__(self):
        self.windows = [(GAME, "Direct3DWindowClass", "CLOSERS")]
        self.client = {GAME: (1280, 720)}
        self.rect = {GAME: (100, 100, 1386, 849)}
        self.monitor = (2560, 1440)
        self.screen = (2560, 1440)
        self.minimized = set()
        self.gain = 1.0
        self.moves = []

    def list_windows(self):
        return list(self.windows)

    def client_size(self, hwnd):
        return (0, 0) if hwnd in self.minimized else self.client.get(hwnd, (0, 0))

    def window_rect(self, hwnd):
        return self.rect[hwnd]

    def monitor_size(self, hwnd):
        return self.monitor

    def screen_size(self):
        return self.screen

    def is_minimized(self, hwnd):
        return hwnd in self.minimized

    def brightness(self, _hwnd):
        return self.gain

    def move(self, hwnd, x, y):
        self.moves.append((hwnd, x, y))


class Judging(unittest.TestCase):
    def kind(self, client, minimized=False, fullscreen=False):
        return W.judge(client, minimized, fullscreen).kind

    def test_supported_pictures(self):
        self.assertEqual(self.kind((1280, 720)), "ok")
        self.assertEqual(self.kind((2560, 1440), fullscreen=True), "ok")
        self.assertEqual(self.kind((1920, 1080), fullscreen=True), "ok")
        self.assertEqual(self.kind((1280, 720), fullscreen=True), "ok")

    def test_minimized_window_has_no_picture(self):
        verdict = W.judge((0, 0), True, False)
        self.assertEqual(verdict.kind, "minimized")
        self.assertFalse(verdict.ok)
        self.assertFalse(verdict.can_override)

    def test_zero_size_without_being_minimized_is_not_accepted(self):
        verdict = W.judge((0, 0), False, False)
        self.assertEqual(verdict.kind, "no_picture")
        self.assertFalse(verdict.can_override)

    def test_picture_seen_on_the_remote_desktop_is_rejected(self):
        # 2026-12-21：桌面分辨率的窗口模式，客户区 2560×1400
        verdict = W.judge((2560, 1400), False, False)
        self.assertEqual(verdict.kind, "ratio")
        self.assertIn("2560×1400", verdict.message)
        self.assertTrue(verdict.can_override)

    def test_shrunken_window_is_rejected(self):
        # 2026-12-21：游戏自认 1280×720，屏幕上只有 1024×576
        verdict = W.judge((1024, 576), False, False)
        self.assertEqual(verdict.kind, "small")
        self.assertIn("1024×576", verdict.message)

    def test_too_small_is_reported_before_wrong_ratio(self):
        self.assertEqual(self.kind((1024, 768)), "small")
        self.assertEqual(self.kind((1279, 720)), "small")
        self.assertEqual(self.kind((1280, 719)), "small")

    def test_ratio_tolerance(self):
        self.assertEqual(self.kind((1366, 768), fullscreen=True), "ok")       # 1.7786
        self.assertEqual(self.kind((1440, 900), fullscreen=True), "ratio")    # 16:10
        self.assertEqual(self.kind((2560, 1430), fullscreen=True), "ratio")   # 差 0.012
        self.assertEqual(self.kind((2560, 1436), fullscreen=True), "ok")      # 差 0.005

    def test_other_window_sizes_are_out_of_scope(self):
        verdict = W.judge((1600, 900), False, False)
        self.assertEqual(verdict.kind, "window_size")
        self.assertIn("1600×900", verdict.message)
        self.assertTrue(verdict.can_override)
        self.assertEqual(self.kind((1920, 1080)), "window_size")

    def test_hdr_makes_the_picture_too_bright(self):
        verdict = W.judge((1280, 720), False, False, 3.0)           # 2026-12-27 反馈：240 尼特，亮了 3 倍
        self.assertEqual((verdict.kind, verdict.can_override), ("hdr", True))
        self.assertIn("HDR", verdict.message)
        self.assertTrue(W.judge((1280, 720), False, False, 1.25).ok)
        self.assertEqual(W.judge((1024, 576), False, False, 3.0).kind, "small")     # 先说尺寸
        self.assertEqual(W.judge((0, 0), True, False, 3.0).kind, "minimized")


class Finding(unittest.TestCase):
    def test_game_is_found_with_its_real_size(self):
        backend = FakeWindows()
        game = W.find_game(backend)
        self.assertEqual(game, W.GameWindow(GAME, "CLOSERS", (1280, 720), False, False))
        backend.gain = 3.0
        self.assertEqual(W.find_game(backend).brightness, 3.0)

    def test_other_windows_are_ignored(self):
        backend = FakeWindows()
        backend.windows = [(1, "Notepad", "CLOSERS 攻略.txt"), (2, "Chrome_WidgetWin_1", "x")] + backend.windows
        backend.client.update({1: (1280, 720), 2: (1920, 1080)})
        self.assertEqual([g.hwnd for g in W.find_games(backend)], [GAME])
        self.assertEqual(W.find_game(backend).hwnd, GAME)

    def test_no_game_means_none(self):
        backend = FakeWindows()
        backend.windows = [(1, "Notepad", "x")]
        self.assertEqual(W.find_games(backend), [])
        self.assertIsNone(W.find_game(backend))

    def test_class_and_title_match_loosely(self):
        backend = FakeWindows()
        backend.windows = [(GAME, "direct3dwindowclass", "Closers - 测试服")]
        self.assertEqual(W.find_game(backend).hwnd, GAME)

    def test_minimized_game_is_still_listed(self):
        backend = FakeWindows()
        backend.minimized.add(GAME)
        game = W.find_game(backend)
        self.assertTrue(game.minimized)
        self.assertEqual(game.client, (0, 0))
        self.assertFalse(game.fullscreen)

    def test_tiny_helper_windows_of_the_same_class_are_skipped(self):
        backend = FakeWindows()
        backend.windows.insert(0, (7, "Direct3DWindowClass", "CLOSERS"))
        backend.client[7] = (200, 100)
        self.assertEqual([g.hwnd for g in W.find_games(backend)], [GAME])

    def test_untitled_game_window_gets_the_default_title(self):
        backend = FakeWindows()
        backend.windows = [(GAME, "Direct3DWindowClass", "")]
        self.assertEqual(W.find_game(backend).title, "CLOSERS")

    def test_window_with_another_title_is_listed_but_not_picked(self):
        backend = FakeWindows()
        backend.windows = [(GAME, "Direct3DWindowClass", "别的游戏")]
        self.assertEqual(len(W.find_games(backend)), 1)
        self.assertIsNone(W.find_game(backend))

    def test_fullscreen_means_the_picture_fills_the_monitor(self):
        backend = FakeWindows()
        backend.client[GAME] = (2560, 1440)
        self.assertTrue(W.find_game(backend).fullscreen)
        backend.client[GAME] = (2560, 1400)
        self.assertFalse(W.find_game(backend).fullscreen)


class Restoring(unittest.TestCase):
    def setUp(self):
        self.backend = FakeWindows()
        self.now = 50.0
        self.focused = 0
        self.slept = []
        self.restore_after = None          # 第几次抢前台后窗口还原
        self.picture_after = None          # 第几次抢前台后客户区有尺寸

    def focus(self):
        self.focused += 1
        if self.restore_after is not None and self.focused >= self.restore_after:
            self.backend.minimized.discard(GAME)
        if self.picture_after is not None:
            self.backend.client[GAME] = (2560, 1440) if self.focused >= self.picture_after else (0, 0)
        return True

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def restore(self, **extra):
        return W.restore(GAME, self.focus, self.backend, clock=lambda: self.now, sleep=self.sleep, **extra)

    def test_visible_window_is_left_alone(self):
        self.assertTrue(self.restore())
        self.assertEqual((self.focused, self.slept), (0, []))

    def test_minimized_window_is_restored(self):
        self.backend.minimized.add(GAME)
        self.restore_after = 1
        self.assertTrue(self.restore())
        self.assertEqual((self.focused, self.slept), (1, []))

    def test_keeps_trying_until_the_window_comes_back(self):
        self.backend.minimized.add(GAME)
        self.restore_after = 3
        self.assertTrue(self.restore())
        self.assertEqual(self.focused, 3)
        self.assertEqual(self.slept, [0.25, 0.25])

    def test_restored_window_without_a_picture_is_not_ready(self):
        self.backend.minimized.add(GAME)
        self.restore_after, self.picture_after = 1, 4
        self.assertTrue(self.restore())
        self.assertEqual(self.focused, 4)

    def test_gives_up_after_five_seconds(self):
        self.backend.minimized.add(GAME)
        self.assertFalse(self.restore())
        self.assertAlmostEqual(sum(self.slept), 5.0)
        self.assertEqual(self.focused, 21)

    def test_time_limit_can_be_set(self):
        self.backend.minimized.add(GAME)
        self.assertFalse(self.restore(seconds=1.0))
        self.assertAlmostEqual(sum(self.slept), 1.0)


class KeepingOnScreen(unittest.TestCase):
    def test_window_inside_the_screen_is_not_moved(self):
        backend = FakeWindows()
        self.assertFalse(W.keep_on_screen(GAME, backend))
        self.assertEqual(backend.moves, [])

    def test_fullscreen_window_is_not_moved(self):
        backend = FakeWindows()
        backend.rect[GAME] = (0, 0, 2560, 1440)
        self.assertFalse(W.keep_on_screen(GAME, backend))

    def test_window_past_the_right_edge_is_pulled_back(self):
        # 2026-12-11：窗口贴在屏幕右边缘，截图直接失败
        backend = FakeWindows()
        backend.rect[GAME] = (1283, 200, 2569, 949)
        self.assertTrue(W.keep_on_screen(GAME, backend))
        self.assertEqual(backend.moves, [(GAME, 1274, 200)])

    def test_window_past_the_top_left_is_pulled_back(self):
        backend = FakeWindows()
        backend.rect[GAME] = (-50, -30, 1236, 719)
        W.keep_on_screen(GAME, backend)
        self.assertEqual(backend.moves, [(GAME, 0, 0)])

    def test_window_past_the_bottom_is_pulled_back(self):
        backend = FakeWindows()
        backend.rect[GAME] = (100, 900, 1386, 1649)
        W.keep_on_screen(GAME, backend)
        self.assertEqual(backend.moves, [(GAME, 100, 691)])

    def test_minimized_window_is_never_moved(self):
        backend = FakeWindows()
        backend.minimized.add(GAME)
        backend.rect[GAME] = (-32000, -32000, -31840, -31972)
        self.assertFalse(W.keep_on_screen(GAME, backend))
        self.assertEqual(backend.moves, [])


@unittest.skipUnless(os.name == "nt", "只在 Windows 上有真实后端")
class RealBackend(unittest.TestCase):
    """只读地跑一遍真实接口，确认调用本身不出错。不找游戏，不移动任何窗口。"""

    def test_listing_and_measuring_work(self):
        backend = W.Win32Windows()
        windows = backend.list_windows()
        self.assertTrue(windows)
        hwnd, cls, title = windows[0]
        self.assertIsInstance(cls, str)
        self.assertIsInstance(title, str)
        self.assertEqual(len(backend.client_size(hwnd)), 2)
        self.assertEqual(len(backend.window_rect(hwnd)), 4)
        self.assertGreater(backend.screen_size()[0], 0)
        self.assertIn(backend.is_minimized(hwnd), (True, False))
        self.assertEqual(len(backend.monitor_size(hwnd)), 2)
        self.assertGreaterEqual(backend.brightness(hwnd), 1.0)
        self.assertGreaterEqual(backend._hdr_gain(hwnd), 1.0)       # 这一个出错会抛出来，接口的格式不对就查得到

    def test_invalid_handle_measures_as_empty(self):
        backend = W.Win32Windows()
        self.assertEqual(backend.client_size(0x7FFFFFF0), (0, 0))
        self.assertFalse(backend.is_minimized(0x7FFFFFF0))


class Displays:
    """假的显示器接口：两台显示器，游戏在第二台上。`bits` 和 `white` 是第二台的，第一台一直开着 HDR。"""

    def __init__(self, bits, white):
        self.bits, self.white = bits, white

    def MonitorFromWindow(self, _hwnd, _flags):  # noqa: N802
        return 1

    def GetMonitorInfoW(self, _monitor, info):  # noqa: N802
        info._obj.szDevice = r"\\.\DISPLAY2"
        return 1

    def GetDisplayConfigBufferSizes(self, _flags, paths, modes):  # noqa: N802
        paths._obj.value = modes._obj.value = 2
        return 0

    def QueryDisplayConfig(self, _flags, _count, paths, _modes, _unused, _topology):  # noqa: N802
        for index, path in enumerate(paths):
            path.source.id, path.target.id = index, 10 + index
        return 0

    def DisplayConfigGetDeviceInfo(self, packet):  # noqa: N802
        packet = packet._obj
        if packet.kind == 1:
            packet.name = rf"\\.\DISPLAY{packet.id + 1}"
        elif packet.kind == 9:
            packet.bits = 0b011 if packet.id == 10 else self.bits
        elif packet.kind == 11:
            packet.level = 6000 if packet.id == 10 else self.white
        return 0


@unittest.skipUnless(sys.platform == "win32", "只在 Windows 上有意义")
class Hdr(unittest.TestCase):
    def gain(self, bits, white):
        backend = W.Win32Windows()
        backend._user32 = Displays(bits, white)
        return backend.brightness(7)

    def test_only_the_monitor_with_the_game_counts(self):
        self.assertEqual(self.gain(0b011, 3000), 3.0)
        self.assertEqual(self.gain(0b001, 3000), 1.0)               # 支持 HDR，没开
        self.assertEqual(self.gain(0b111, 3000), 1.0)               # 只是广色域

    def test_cannot_tell(self):
        backend = W.Win32Windows()
        backend._user32 = object()                                  # 旧系统没有这些接口
        self.assertEqual(backend.brightness(7), 1.0)


if __name__ == "__main__":
    unittest.main()
