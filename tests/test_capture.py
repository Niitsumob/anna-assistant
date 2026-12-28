import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import images  # noqa: E402
from anna.platform import capture as C  # noqa: E402

HWND = 4242


def noise(seed=1, size=(720, 1280)):
    return np.random.default_rng(seed).integers(0, 256, (*size, 3), dtype=np.uint8)


def black(size=(720, 1280)):
    return np.zeros((*size, 3), dtype=np.uint8)


def loader(seed=1, size=(720, 1280), lines=(66, 576), cover=1.0):
    """带黄色警戒线的加载画面。BGR 里黄色是蓝低、绿高、红高。"""
    frame = noise(seed, size) // 4
    height, width = size
    for y in lines:
        frame[y * height // 720, :int(width * cover)] = (30, 200, 230)
    return frame


def party(members=1, size=(720, 1280)):
    """进副本的加载画面：四格人物卡，没人的格子都一样。"""
    frame = black((720, 1280))
    empty = np.random.default_rng(3).integers(0, 40, (490, 303, 3), dtype=np.uint8) + np.array([28, 18, 8], np.uint8)
    for index in range(4):
        left = 14 + 317 * index
        frame[15:505, left:left + 303] = noise(20 + index, (490, 303)) if index < members else empty
    rows, columns = np.arange(size[0]) * 720 // size[0], np.arange(size[1]) * 1280 // size[1]
    return frame[np.ix_(rows, columns)]


class Job:
    def __init__(self, value=None):
        self.value = value

    def wait(self):
        return self

    def get(self):
        return self.value


class FakeRaw:
    """假的 Maa 控制器：把收到的调用按先后记进共用的序列。"""

    def __init__(self, log, resolution=(1280, 720)):
        self.log = log
        self.resolution = resolution
        self.frames = []
        self.capture_error = None
        self.inactive_error = None
        self.down_error = None

    def post_screencap(self):
        if self.capture_error:
            raise self.capture_error
        self.log.append("screencap")
        return Job(self.frames.pop(0) if len(self.frames) > 1 else (self.frames[0] if self.frames else None))

    def post_touch_move(self, x, y):
        self.log.append(("move", x, y))
        return Job()

    def post_touch_down(self, x, y, contact=0):
        self.log.append(("touch_down", x, y, "右键") if contact == 1 else ("touch_down", x, y))
        if self.down_error:
            raise self.down_error
        return Job()

    def post_touch_up(self, contact=0):
        self.log.append(("touch_up", "右键") if contact == 1 else "touch_up")
        return Job()

    def post_click_key(self, vk):
        self.log.append(("click_key", vk))
        return Job()

    def post_inactive(self):
        if self.inactive_error:
            raise self.inactive_error
        self.log.append("inactive")
        return Job()


class Desktop(FakeRaw):
    """照 MaaFramework 5.16.1 和 Windows 的算法移动指针：`spots` 记下指针在窗口里到过的像素和左键的状态。"""

    corner, screen = (0, 0), (2560, 1440)

    def __init__(self, log, resolution):
        super().__init__(log, resolution)
        self.spots = []

    def post_touch_move(self, x, y):
        def landed(value, corner, size):
            return (int((value + corner) * 65535 / size) * size >> 16) - corner
        self.spots.append(("move", landed(x, self.corner[0], self.screen[0]), landed(y, self.corner[1], self.screen[1])))
        return super().post_touch_move(x, y)

    def post_touch_down(self, x, y):
        self.spots.append(("down", x, y))
        return super().post_touch_down(x, y)


def no_screen(hwnd):
    raise OSError("量不到")


class Rig:
    """一套假环境：控制器、时钟、日志。"""

    def __init__(self, recoverable=False, resolution=(1280, 720), raw_class=FakeRaw, fail_connect=False, screen=no_screen):
        self.log, self.lines, self.connects, self.raws = [], [], [], []
        self.resolution, self.raw_class, self.fail_connect = resolution, raw_class, fail_connect
        self.controller = C.GameController(
            HWND, recoverable=recoverable, connect=self.connect, screen=screen,
            sleep=lambda s: self.log.append(("sleep", round(s, 3))),
            log=self.lines.append, on_mouse=lambda e: self.log.append(("mouse", e)))

    def connect(self, hwnd, capture, mouse, keyboard):
        self.connects.append((hwnd, capture, mouse, keyboard))
        if self.fail_connect:
            raise OSError("拒绝")
        raw = self.raw_class(self.log, self.resolution)
        self.raws.append(raw)
        return raw

    @property
    def raw(self):
        return self.raws[-1]


class Connecting(unittest.TestCase):
    def test_connects_with_foreground_capture_and_seized_input(self):
        rig = Rig()
        self.assertEqual(rig.connects, [(HWND, "DXGI_DesktopDup_Window", "Seize", "Seize")])

    def test_settings_can_be_chosen(self):
        calls = []
        C.GameController(7, capture=C.CAPTURE_WINDOW, mouse=C.INPUT_NONE, keyboard=C.INPUT_NONE,
                         connect=lambda *a: calls.append(a) or FakeRaw([]))
        self.assertEqual(calls, [(7, "FramePool", "Null", "Null")])

    def test_plain_controller_fails_loudly_when_it_cannot_connect(self):
        with self.assertRaises(OSError):
            Rig(fail_connect=True)

    def test_recoverable_controller_survives_a_failed_connection(self):
        rig = Rig(recoverable=True, fail_connect=True)
        self.assertEqual(rig.lines, ["[截图] 连接失败 OSError"])
        with self.assertRaisesRegex(RuntimeError, "尚未连接"):
            rig.controller.frame()

    def test_close_releases_the_controller(self):
        rig = Rig()
        rig.controller.close()
        self.assertEqual(rig.log, ["inactive"])
        with self.assertRaises(RuntimeError):
            rig.controller.frame()
        rig.controller.close()
        self.assertEqual(rig.log, ["inactive"])

    def test_close_ignores_errors_from_the_controller(self):
        rig = Rig()
        rig.raw.inactive_error = OSError("已断开")
        rig.controller.close()
        with self.assertRaises(RuntimeError):
            rig.controller.click((1, 1))

    def test_with_block_closes(self):
        rig = Rig()
        with rig.controller as controller:
            self.assertIs(controller, rig.controller)
        self.assertEqual(rig.log, ["inactive"])


class Reconnecting(unittest.TestCase):
    def reconnect(self, rig, found, alive=True):
        self.targets = []
        return rig.controller.reconnect(lambda: found, lambda hwnd: alive, self.targets.append)

    def test_same_window_gets_a_new_controller(self):
        rig = Rig(recoverable=True)
        self.assertTrue(self.reconnect(rig, HWND))
        self.assertEqual(len(rig.raws), 2)
        self.assertEqual(rig.log, ["inactive"])
        self.assertEqual(self.targets, [HWND])
        self.assertEqual(rig.controller.hwnd, HWND)

    def test_no_game_window_means_no_change(self):
        rig = Rig(recoverable=True)
        self.assertFalse(self.reconnect(rig, None))
        self.assertEqual(rig.lines, ["[截图] 暂未找到游戏窗口"])
        self.assertEqual((len(rig.raws), rig.log, self.targets), (1, [], []))

    def test_another_window_is_ignored_while_the_original_exists(self):
        rig = Rig(recoverable=True)
        self.assertTrue(self.reconnect(rig, 9999, alive=True))
        self.assertEqual(rig.controller.hwnd, HWND)
        self.assertEqual(rig.connects[-1][0], HWND)
        self.assertIn("[截图] 检测到不同窗口，保留原游戏窗口", rig.lines)

    def test_new_window_is_used_once_the_original_is_gone(self):
        rig = Rig(recoverable=True)
        self.assertTrue(self.reconnect(rig, 9999, alive=False))
        self.assertEqual(rig.controller.hwnd, 9999)
        self.assertEqual(rig.connects[-1][0], 9999)
        self.assertEqual(self.targets, [9999])

    def test_failed_reconnection_is_reported(self):
        rig = Rig(recoverable=True)
        rig.fail_connect = True
        self.assertFalse(self.reconnect(rig, HWND))
        self.assertEqual(rig.lines, ["[截图] 连接失败 OSError"])

    def test_errors_while_looking_for_the_game_are_reported(self):
        rig = Rig(recoverable=True)

        def boom():
            raise ValueError("x")

        self.assertFalse(rig.controller.reconnect(boom, lambda hwnd: True, lambda hwnd: None))
        self.assertEqual(rig.lines, ["[截图] 重建失败 ValueError"])
        self.assertEqual(len(rig.raws), 1)


class Coordinates(unittest.TestCase):
    def test_base_size_is_used_as_is(self):
        rig = Rig()
        self.assertEqual(rig.controller.to_client((1185.0, 620.9)), (1185, 620))

    def test_fullscreen_scales(self):
        rig = Rig(resolution=(2560, 1440))
        self.assertEqual(rig.controller.to_client((1185, 620)), (2370, 1240))
        self.assertEqual(rig.controller.to_client((0, 0)), (0, 0))

    def test_each_axis_scales_on_its_own(self):
        rig = Rig(resolution=(2560, 1400))
        self.assertEqual(rig.controller.to_client((1185, 620)), (2370, 1206))

    def test_points_on_the_edge_stay_inside(self):
        rig = Rig(resolution=(2560, 1440))
        self.assertEqual(rig.controller.to_client((1280, 720)), (2559, 1439))
        self.assertEqual(rig.controller.to_client((-5, -5)), (0, 0))

    def test_unknown_resolution_falls_back_to_the_base_size(self):
        for value in (None, (0, 0), (1280,), "1280x720", (1280, -1)):
            rig = Rig(resolution=value)
            self.assertEqual(rig.controller.resolution(), (1280, 720), repr(value))

    def test_list_resolution_is_accepted(self):
        self.assertEqual(Rig(resolution=[1920, 1080]).controller.resolution(), (1920, 1080))


class Clicking(unittest.TestCase):
    def test_moves_first_then_presses_in_place(self):
        rig = Rig()
        rig.controller.click((706, 665))
        self.assertEqual(rig.log, [
            ("move", 706, 665), ("sleep", 0.14), ("mouse", "down"), ("touch_down", 706, 665), ("move", 706, 665),
            ("sleep", 0.08), "touch_up", ("mouse", "up"), ("sleep", 1.0)])

    def test_pointer_never_leaves_the_pixel(self):
        """按住时指针动过一个像素，游戏里的面板就跟着动一个像素。"""
        for size, corner, screen in (((1280, 720), (0, 0), (1280, 720)), ((1280, 720), (633, 329), (2560, 1440)),
                                     ((1280, 720), (8, 31), (1920, 1080)), ((1920, 1080), (0, 0), (1920, 1080)),
                                     ((2560, 1440), (0, 0), (2560, 1440)), ((1280, 720), (-1500, -200), (1920, 1080)),
                                     ((1280, 720), (2700, 100), (2560, 1440))):
            kind = type("Placed", (Desktop,), {"corner": corner, "screen": screen})
            rig = Rig(resolution=size, raw_class=kind, screen=lambda hwnd: (corner, screen))
            for xy in ((0, 0), (1, 1), (1185, 620), (636, 577), (1279, 719), (333, 101)):
                rig.raw.spots = []
                rig.controller.click(xy)
                x, y = rig.controller.to_client(xy)
                self.assertEqual(rig.raw.spots, [("move", x, y), ("down", x, y), ("move", x, y)], (size, corner, xy))
                rig.raw.spots = []
                rig.controller.hover(xy)
                self.assertEqual(rig.raw.spots, [("move", x, y)])

    def test_aim_covers_every_pixel(self):
        for screen in (1080, 1280, 1366, 1440, 1920, 2560, 3840):
            for at in range(screen):
                self.assertEqual(int(C.aim(at, 0, screen) * 65535 / screen) * screen >> 16, at, (screen, at))

    def test_hover_only_moves(self):
        rig = Rig(resolution=(2560, 1440))
        rig.controller.hover((1185, 620))
        self.assertEqual(rig.log, [("move", 2370, 1240)])

    def test_always_lets_go(self):
        rig = Rig()
        rig.raw.down_error = RuntimeError("控制器断开")
        with self.assertRaises(RuntimeError):
            rig.controller.click((5, 6))
        self.assertEqual(rig.log[-2:], ["touch_up", ("mouse", "up")])
        rig = Rig()

        def stop(seconds):
            if seconds < 0.1:
                raise KeyboardInterrupt
        rig.controller._sleep = stop
        with self.assertRaises(KeyboardInterrupt):
            rig.controller.click((5, 6))
        self.assertEqual(rig.log[-2:], ["touch_up", ("mouse", "up")])

    def test_coordinates_are_scaled_before_clicking(self):
        rig = Rig(resolution=(2560, 1440))
        rig.controller.click((1185, 620))
        self.assertEqual(rig.log[0], ("move", 2370, 1240))
        self.assertEqual(rig.log[3], ("touch_down", 2370, 1240))

    def test_right_button(self):
        """按下和松开都要是右键，不然右键一直按着。"""
        rig = Rig()
        rig.controller.click((566, 200), right=True)
        self.assertEqual([step for step in rig.log if "右键" in step], [("touch_down", 566, 200, "右键"), ("touch_up", "右键")])
        self.assertNotIn("touch_up", rig.log)

    def test_timings_can_be_set(self):
        rig = Rig()
        rig.controller.click((10, 20), settle=0.3, hold_ms=40, move_settle=0.25)
        self.assertEqual([step for step in rig.log if step[0] == "sleep"], [("sleep", 0.25), ("sleep", 0.04), ("sleep", 0.3)])

    def test_works_without_a_mouse_listener(self):
        log = []
        controller = C.GameController(1, connect=lambda *a: FakeRaw(log), sleep=lambda s: None, screen=no_screen)
        controller.click((5, 6))
        self.assertEqual(log, [("move", 5, 6), ("touch_down", 5, 6), ("move", 5, 6), "touch_up"])

    def test_key_tap_goes_through_the_controller(self):
        rig = Rig()
        rig.controller.tap_key(0x1B)
        self.assertEqual(rig.log, [("click_key", 0x1B)])
        rig.controller.tap_key(0x1B, settle=1.2)
        self.assertEqual(rig.log[-1], ("sleep", 1.2))


class Popups(unittest.TestCase):
    """自己弹出来的提示框：拿画面的时候顺手点掉。这里的画面是数字，90 以上就是有提示框。"""

    def rig(self, *frames):
        rig = Rig()
        rig.raw.frames = list(frames)
        rig.now = 100.0
        rig.controller._popup = lambda frame: (640, 400) if frame >= 90 else None
        rig.controller._clock = lambda: rig.now
        return rig

    def clicks(self, rig):
        return sum(item[0] == "touch_down" for item in rig.log if isinstance(item, tuple))

    def test_clicked_away(self):
        rig = self.rig(1, 90, 2)
        self.assertEqual((rig.controller.frame(), self.clicks(rig)), (1, 0))
        self.assertEqual((rig.controller.frame(), self.clicks(rig)), (2, 1))
        self.assertIn(("touch_down", 640, 400), rig.log)
        self.assertEqual(len(rig.lines), 1)

    def test_takes_a_few_tries(self):
        rig = self.rig(90, 91, 92, 3)
        self.assertEqual((rig.controller.frame(), self.clicks(rig), len(rig.lines)), (3, 3, 3))
        self.assertEqual(rig.controller.popups, 1)
        held = [item[1] for item in rig.log if isinstance(item, tuple) and item[0] == "sleep"]
        self.assertTrue({0.08, 0.16, 0.26} <= {round(one, 3) for one in held}, held)      # 一次比一次按得久

    def test_will_not_go(self):
        """点不掉就歇一会儿，不能一直占着鼠标。"""
        rig = self.rig(90)
        self.assertEqual((rig.controller.frame(), self.clicks(rig)), (90, 3))
        self.assertIn("没关掉", rig.lines[-1])
        self.assertEqual(rig.controller.popups, 0)
        rig.now += 4
        rig.controller.frame()
        self.assertEqual(self.clicks(rig), 3)
        rig.now += 2
        rig.controller.frame()
        self.assertEqual(self.clicks(rig), 6)


class Frames(unittest.TestCase):
    def test_fullscreen_picture_is_shrunk_to_720(self):
        """控制器给的是实际尺寸，识别用的是 1280×720。"""
        for size, expected in (((720, 1280), (720, 1280)), ((1080, 1920), (720, 1280)), ((1440, 2560), (720, 1280)), ((1400, 2560), (720, 1317))):
            rig = Rig(resolution=size[::-1])
            rig.raw.frames = [np.full((*size, 3), 90, np.uint8)]
            frame = rig.controller.frame()
            self.assertEqual((frame.shape, int(frame.min()), int(frame.max())), ((*expected, 3), 90, 90))
        picture = noise(size=(720, 1280))
        self.assertIs(C.shrink(picture), picture)

    def test_controller_works_in_real_pixels(self):
        """MaaFramework 自己也会换算坐标，不关掉的话全屏时会换算两遍。"""
        import types
        from unittest import mock
        calls = []
        real = types.SimpleNamespace(set_screenshot_use_raw_size=lambda on: calls.append(on), post_connection=lambda: calls.append("connect") or Job())
        methods = types.SimpleNamespace(**{name: 1 for name in ("DXGI_DesktopDup_Window", "Seize")})
        maa = types.ModuleType("maa")
        maa.define = types.SimpleNamespace(MaaWin32ScreencapMethodEnum=methods, MaaWin32InputMethodEnum=methods)
        controller = types.ModuleType("maa.controller")
        controller.Win32Controller = lambda *settings: real
        with mock.patch.dict(sys.modules, {"maa": maa, "maa.controller": controller}):
            self.assertIs(C.connect_maa(1, "DXGI_DesktopDup_Window", "Seize", "Seize"), real)
        self.assertEqual(calls, [True, "connect"])

    def test_usable(self):
        self.assertTrue(C.usable(noise()))
        self.assertTrue(C.usable(np.zeros((4, 4, 4), np.uint8)))
        for bad in (None, "x", np.zeros((0, 0, 3), np.uint8), np.zeros((4, 4), np.uint8),
                    np.zeros((4, 4, 2), np.uint8)):
            self.assertFalse(C.usable(bad))

    def test_loading_screen_needs_both_yellow_lines(self):
        self.assertTrue(C.loading_screen(loader()))
        self.assertFalse(C.loading_screen(loader(lines=(66,))))
        self.assertFalse(C.loading_screen(loader(lines=(576,))))
        self.assertFalse(C.loading_screen(noise()))
        self.assertFalse(C.loading_screen(black()))

    def test_party_cards_while_entering_a_dungeon(self):
        """以前认不出，读条超过 15 秒就存一张「出错截图」，其实什么事都没有（2026-12-24 反馈包）。"""
        self.assertTrue(C.loading_screen(party()))
        self.assertTrue(C.loading_screen(party(2)))
        self.assertTrue(C.loading_screen(party(size=(1440, 2560))))
        self.assertFalse(C.loading_screen(party(3)))            # 只看卡片认不出三个人的
        self.assertFalse(C.loading_screen(black()))
        self.assertFalse(C.loading_screen(np.full((720, 1280, 3), (40, 25, 15), np.uint8)))     # 一整片暗蓝

    def test_card_strip_with_any_number_of_people(self):
        """人物卡下面那条花纹：三、四个人也认得出（2026-12-28 用户截图，三个人的队伍以前认不出，进巴力读条太久被中止）。"""
        from anna.vision.templates import template
        strip = template(C.STRIP)
        for people in (3, 4):
            frame = party(people)
            frame[498:535] = 0
            left, top = C.STRIP_AT
            frame[top:top + strip.shape[0], left:left + strip.shape[1]] = strip
            for size in ((720, 1280), (701, 1280), (1440, 2560)):
                self.assertTrue(C.loading_screen(cv2.resize(frame, size[::-1], interpolation=cv2.INTER_AREA)), (people, size))
        dim = np.random.default_rng(2).integers(0, 40, (720, 1280, 3), dtype=np.uint8)
        self.assertFalse(C.loading_screen(dim))

    def test_black_screen_with_a_note(self):
        """换角色先是一片黑，中间一个小框「正在进入据点区域…」（2026-12-28 录像）。全黑、别处也亮着的不算。"""
        frame = black(size=(720, 1280))
        frame[240:340, 560:720] = (40, 25, 15)
        frame[240:252, 560:720] = (150, 120, 40)
        frame[285:295, 600:680] = 220
        self.assertFalse(C.loading_screen(black(size=(720, 1280))))
        self.assertTrue(C.loading_screen(frame))
        bar = frame.copy()
        bar[700:] = 90                                          # 全屏时盖着任务栏
        self.assertTrue(C.loading_screen(bar))
        frame[60:90, 100:1100] = 200
        self.assertFalse(C.loading_screen(frame))

    def test_loading_screen_at_other_sizes(self):
        self.assertTrue(C.loading_screen(loader(size=(720, 1280))))
        self.assertTrue(C.loading_screen(loader(size=(1440, 2560))))

    def test_lines_must_span_most_of_the_picture(self):
        self.assertTrue(C.loading_screen(loader(size=(720, 1280), cover=0.70)))
        self.assertFalse(C.loading_screen(loader(size=(720, 1280), cover=0.60)))

    def test_other_colours_are_not_the_warning_line(self):
        frame = loader(size=(180, 320))
        frame[66 * 180 // 720, :] = (200, 200, 230)        # 偏白
        self.assertFalse(C.loading_screen(frame))


class Images(unittest.TestCase):
    def test_round_trip_through_a_chinese_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "诊断" / "画面.png"
            frame = noise(3, (20, 30))
            self.assertTrue(images.write_image(path, frame))
            np.testing.assert_array_equal(images.read_image(path), frame)

    def test_missing_empty_or_broken_files_read_as_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(images.read_image(Path(tmp) / "没有.png"))
            (Path(tmp) / "空.png").write_bytes(b"")
            self.assertIsNone(images.read_image(Path(tmp) / "空.png"))
            (Path(tmp) / "坏.png").write_bytes(b"not a picture")
            self.assertIsNone(images.read_image(Path(tmp) / "坏.png"))

    def test_writing_reports_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(images.write_image(Path(tmp) / "a.不认识的格式", noise(1, (4, 4))))
            blocker = Path(tmp) / "文件"
            blocker.write_text("x")
            self.assertFalse(images.write_image(blocker / "a.png", noise(1, (4, 4))))


class Failures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "capture"
        self.lines = []
        self.shots = C.FailureShots(self.folder, log=self.lines.append)
        self.rig = Rig()

    def test_saves_the_frame_it_was_given(self):
        frame = noise(5)
        path = self.shots.save(self.rig.controller, "gate", frame, "选门超时")
        self.assertRegex(path.name, r"^error_gate_\d{8}_\d{6}_\d+\.png$")
        np.testing.assert_array_equal(images.read_image(path), frame)
        self.assertEqual(self.rig.log, [])
        self.assertEqual(self.lines, [f"[截图] 选门超时。当时的画面已保存到 {path}"])

    def test_takes_a_frame_itself_when_none_was_given(self):
        self.rig.raw.frames = [noise(6)]
        path = self.shots.save(self.rig.controller, "entry")
        np.testing.assert_array_equal(images.read_image(path), noise(6))
        self.assertEqual(self.rig.log, ["screencap"])

    def test_capture_errors_do_not_escape(self):
        self.rig.raw.capture_error = OSError("断了")
        self.assertIsNone(self.shots.save(self.rig.controller, "entry"))
        self.assertEqual(self.lines, ["[截图] entry。画面没有存上：断了"])

    def test_nothing_to_save_is_reported(self):
        self.assertIsNone(self.shots.save(self.rig.controller, "entry"))
        self.assertEqual(self.lines, [f"[截图] entry。画面没有存上，请检查这个文件夹能不能写：{self.folder}"])
        self.assertFalse(self.folder.exists())

    def test_other_windows_are_never_saved(self):
        """截图按窗口在桌面上的位置裁：游戏被挡住时截到的是别的窗口。已经拿在手里的画面不受影响。"""
        shots = C.FailureShots(self.folder, log=self.lines.append, visible=lambda: False)
        self.rig.raw.frames = [noise(6)]
        self.assertIsNone(shots.save(self.rig.controller, "halt", None, "进不了波动门"))
        self.assertEqual((self.lines, self.rig.log), (["[截图] 进不了波动门。游戏不在前台，没有截图"], []))
        self.assertTrue(shots.save(self.rig.controller, "halt", noise(7), "进不了波动门").is_file())

    def test_every_picture_has_its_own_name(self):
        """以前监视存的图名字固定，下一次运行就盖掉上一次的，日志里写的那张再也找不到。"""
        self.assertEqual(len({C.shot_path(self.folder, "town").name for _ in range(20) if not time.sleep(0.001)}), 20)

    def test_only_the_newest_are_kept(self):
        self.folder.mkdir(parents=True)
        for index in range(C.KEEP_FAILURES + 2):
            old = self.folder / f"error_old_{index:02d}.png"
            old.write_bytes(b"x")
            os.utime(old, (1000 + index, 1000 + index))
        keep = self.folder / "gate.png"
        keep.write_bytes(b"x")
        os.utime(keep, (1, 1))
        path = self.shots.save(self.rig.controller, "gate", noise(7))
        left = sorted(p.name for p in self.folder.glob("error_*.png"))
        self.assertEqual(len(left), C.KEEP_FAILURES)
        self.assertIn(path.name, left)
        self.assertNotIn("error_old_00.png", left)
        self.assertNotIn("error_old_02.png", left)
        self.assertIn("error_old_03.png", left)
        self.assertTrue(keep.exists())


class Watching(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.now = 1000.0
        self.foreground = True
        self.focus_fixes = False
        self.focused = 0
        self.reconnects = 0
        self.reconnect_ok = True

    def watch(self, recoverable=True, stage="gate"):
        self.rig = Rig(recoverable=recoverable)
        return C.CaptureWatch(self.rig.controller, stage, is_foreground=lambda: self.foreground,
                              focus=self.focus, reconnect=self.reconnect, folder=self.folder,
                              clock=lambda: self.now, log=self.rig.lines.append)

    def focus(self):
        self.focused += 1
        if self.focus_fixes:
            self.foreground = True
        return self.foreground

    def reconnect(self):
        self.reconnects += 1
        return self.reconnect_ok

    def feed(self, watch, frame, seconds=0.0):
        """过 `seconds` 秒后读一帧，当作没认出场景。"""
        self.now += seconds
        self.rig.raw.frames = [frame]
        result = watch.read()
        watch.unknown()
        return result

    # ---- 不可重连的控制器

    def test_plain_controller_is_not_watched(self):
        watch = self.watch(recoverable=False)
        self.foreground = False
        self.rig.raw.frames = [black()]
        self.assertFalse(watch.enabled)
        self.assertIsNotNone(watch.read())
        watch.transition()
        self.now += 100
        watch.unknown()
        watch.timeout()
        self.assertEqual((self.focused, self.reconnects, self.rig.lines), (0, 0, []))

    def test_plain_controller_reports_capture_errors_as_no_frame(self):
        watch = self.watch(recoverable=False)
        self.rig.raw.capture_error = OSError("x")
        self.assertIsNone(watch.read())
        self.assertEqual(watch.reason, "截图异常 OSError")

    # ---- 读一帧

    def test_good_frame_is_returned(self):
        watch = self.watch()
        frame = noise()
        self.rig.raw.frames = [frame]
        self.assertIs(watch.read(), frame)
        self.assertEqual(watch.reason, "场景未识别")
        self.assertFalse(watch.loading)

    def test_game_in_the_background_is_brought_forward(self):
        watch = self.watch()
        self.foreground, self.focus_fixes = False, True
        self.rig.raw.frames = [noise()]
        self.assertIsNotNone(watch.read())
        self.assertEqual(self.focused, 1)

    def test_no_capture_while_the_game_stays_in_the_background(self):
        watch = self.watch()
        self.foreground = False
        self.rig.raw.frames = [noise()]
        self.assertIsNone(watch.read())
        self.assertEqual(watch.reason, "游戏未在前台")
        self.assertEqual((self.focused, self.rig.log), (1, []))

    def test_frame_is_dropped_when_focus_was_lost_during_capture(self):
        watch = self.watch()
        self.rig.raw.frames = [noise()]
        original = self.rig.raw.post_screencap

        def capture():
            self.foreground = False
            return original()

        self.rig.raw.post_screencap = capture
        self.assertIsNone(watch.read())
        self.assertEqual(watch.reason, "截图时焦点已变化")
        self.assertIsNone(watch.frame)

    def test_capture_error_is_a_reason_not_a_crash(self):
        watch = self.watch()
        self.rig.raw.capture_error = TimeoutError()
        self.assertIsNone(watch.read())
        self.assertEqual(watch.reason, "截图异常 TimeoutError")

    def test_empty_capture(self):
        watch = self.watch()
        for bad in (None, np.zeros((0, 0, 3), np.uint8), np.zeros((9, 9), np.uint8)):
            self.rig.raw.frames = [bad]
            self.assertIsNone(watch.read())
            self.assertEqual(watch.reason, "无有效截图")

    def test_black_or_flat_frame(self):
        watch = self.watch()
        for flat in (black(), np.full((720, 1280, 3), 90, np.uint8)):
            self.rig.raw.frames = [flat]
            self.assertIsNone(watch.read())
            self.assertEqual(watch.reason, "黑屏或纯色")
            self.assertFalse(watch.loading)
            self.assertIs(watch.frame, flat)

    def test_time_spent_loading_is_not_counted(self):
        """读条的时间单独记着，各个等待算超时时扣掉；每过一分钟说一声；卡死了也不会永远等下去（用户 2026-12-28）。"""
        watch = self.watch()
        self.feed(watch, noise(1))
        for step in range(300):
            self.feed(watch, loader(seed=step) if "seed" in loader.__code__.co_varnames else loader(), seconds=0.5)
        self.assertAlmostEqual(watch.paused, 149.5)
        self.assertEqual(sum("[读条]" in line for line in self.rig.lines), 2)
        self.feed(watch, noise(2), seconds=0.5)
        self.feed(watch, noise(3), seconds=30)
        self.feed(watch, loader(), seconds=5)                   # 中间认不出的那一阵不算读条
        self.assertAlmostEqual(watch.paused, 149.5)
        for _ in range(30):
            self.feed(watch, loader(), seconds=60)
        self.assertLess(watch.paused, C.LONGEST_LOADING + 61)

    def test_loading_screen_is_not_handed_out(self):
        watch = self.watch()
        self.rig.raw.frames = [loader()]
        self.assertIsNone(watch.read())
        self.assertTrue(watch.loading)

    def test_frozen_picture_is_noticed(self):
        watch = self.watch()
        self.rig.raw.frames = [noise(1)]
        watch.read()
        self.assertIsNotNone(watch.read())
        self.assertEqual(watch.reason, "未识别且采样画面静止")
        self.rig.raw.frames = [noise(2)]
        watch.read()
        self.assertEqual(watch.reason, "场景未识别")

    def test_frozen_loading_screen_stops_counting_as_loading(self):
        """百分比卡在同一个数上好几秒很平常，二十秒都没变才当作截图卡住。"""
        watch = self.watch()
        self.rig.raw.frames = [loader()]
        watch.read()
        self.assertTrue(watch.loading)
        self.now += 19
        self.assertIsNone(watch.read())
        self.assertTrue(watch.loading)
        self.now += 1
        self.assertIsNone(watch.read())
        self.assertFalse(watch.loading)
        self.assertEqual(watch.reason, "未识别且采样画面静止")

    # ---- 黑屏过渡

    def test_black_screen_right_after_a_transition_is_normal(self):
        watch = self.watch()
        watch.transition()
        self.feed(watch, black(), seconds=4.9)
        self.assertTrue(watch.loading)
        self.assertIsNone(watch.since)
        self.feed(watch, black(), seconds=0.2)
        self.assertFalse(watch.loading)
        self.assertEqual(watch.since, self.now)

    def test_loading_time_does_not_count_towards_a_reconnect(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, loader(2), seconds=4)
        self.assertIsNone(watch.since)
        self.feed(watch, noise(3), seconds=4)
        self.assertEqual(self.reconnects, 0)

    # ---- 重连

    def test_first_reconnect_after_five_seconds(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=4.9)
        self.assertEqual(self.reconnects, 0)
        self.feed(watch, noise(3), seconds=0.2)
        self.assertEqual((self.reconnects, watch.attempts), (1, 1))
        self.assertEqual(self.rig.lines, ["[截图/gate] 已经 5.1 秒认不出画面（场景未识别），可能还在加载，第 1 次重新连接截图"])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_second_reconnect_after_fifteen_seconds_saves_a_picture_first(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.feed(watch, noise(3), seconds=8.9)
        self.assertEqual(self.reconnects, 1)
        last = noise(4)
        self.feed(watch, last, seconds=0.2)
        self.assertEqual((self.reconnects, watch.attempts), (2, 2))
        path, = self.folder.glob("error_gate_*.png")
        np.testing.assert_array_equal(images.read_image(path), last)
        self.assertEqual(self.rig.lines[-2:], [
            f"[截图] 认不出的画面已保存到 {path}",
            "[截图/gate] 已经 15.1 秒认不出画面（场景未识别），可能还在加载，第 2 次重新连接截图"])

    def test_no_third_reconnect(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        for seed in range(2, 12):
            self.feed(watch, noise(seed), seconds=10)
        self.assertEqual(self.reconnects, 2)

    def test_time_is_counted_from_the_first_unrecognised_read(self):
        watch = self.watch()
        self.now += 3
        self.rig.raw.frames = [noise(1)]
        watch.read()
        self.now += 2.5                    # 识别花掉的时间也算
        watch.unknown()
        self.assertEqual(watch.since, 1003.0)
        self.feed(watch, noise(2), seconds=2.6)
        self.assertEqual(self.reconnects, 1)

    def test_failed_reconnect_is_reported(self):
        watch = self.watch()
        self.reconnect_ok = False
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.assertEqual(self.rig.lines[-1], "[截图] 等待游戏窗口或下次重试")

    def test_reconnect_without_any_game_frame_saves_nothing(self):
        watch = self.watch()
        self.foreground = False
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.feed(watch, noise(3), seconds=10)
        self.assertEqual(self.reconnects, 2)
        self.assertIn("[截图/gate] 游戏未在前台，没有画面可以保存", self.rig.lines)
        self.assertEqual(list(self.folder.iterdir()), [])

    # ---- 认出场景

    def test_recognised_scene_resets_everything(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.rig.lines.clear()
        self.rig.raw.frames = [noise(3)]
        watch.read()
        watch.known()
        self.assertEqual(self.rig.lines, ["[截图/gate] 画面恢复正常了（重新连接过 1 次截图），不用处理"])
        self.assertEqual((watch.since, watch.attempts, watch.sample, watch.diagnostic), (None, 0, None, None))
        self.feed(watch, noise(4), seconds=4)
        self.assertEqual(self.reconnects, 1)

    def test_trouble_after_a_recovery_gets_a_fresh_picture(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.feed(watch, noise(3), seconds=10)
        self.rig.raw.frames = [noise(4)]
        watch.read()
        watch.known()
        saved = []
        original, C.write_image = C.write_image, lambda path, frame: saved.append(frame) or True
        self.addCleanup(setattr, C, "write_image", original)
        later = noise(5)
        self.feed(watch, later)
        watch.timeout()
        self.assertEqual(len(saved), 1)
        self.assertIs(saved[0], later)

    def test_recognised_scene_without_trouble_is_silent(self):
        watch = self.watch()
        self.rig.raw.frames = [noise(1)]
        watch.read()
        watch.known()
        self.assertEqual(self.rig.lines, [])

    def test_loading_screen_keeps_its_sample_so_a_frozen_one_is_caught(self):
        watch = self.watch()
        self.feed(watch, loader())
        self.assertIsNotNone(watch.sample)
        self.feed(watch, loader(), seconds=19)
        self.assertIsNone(watch.since)
        self.feed(watch, loader(), seconds=2)
        self.assertEqual(watch.since, self.now)

    # ---- 阶段超时

    def test_timeout_points_at_the_saved_picture(self):
        watch = self.watch(stage="entry")
        self.feed(watch, noise(1))
        watch.timeout()
        path, = self.folder.glob("error_entry_*.png")
        self.assertTrue(path.is_file())
        self.assertEqual(self.rig.lines, [f"[截图] 认不出的画面已保存到 {path}",
                                          f"[截图] 一直认不出画面，当时的画面在 {path}"])

    def test_timeout_does_not_save_twice(self):
        watch = self.watch()
        self.feed(watch, noise(1))
        self.feed(watch, noise(2), seconds=6)
        self.feed(watch, noise(3), seconds=10)
        self.rig.lines.clear()
        watch.timeout()
        self.assertEqual(self.rig.lines, [f"[截图] 一直认不出画面，当时的画面在 {next(self.folder.glob('error_gate_*.png'))}"])

    def test_timeout_without_a_frame_asks_for_the_log(self):
        watch = self.watch()
        self.foreground = False
        self.feed(watch, noise(1))
        watch.timeout()
        self.assertEqual(self.rig.lines, ["[截图/gate] 游戏未在前台，没有画面可以保存",
                                          "[截图] 一直认不出画面（游戏未在前台），请确认游戏在前台、没有最小化"])

    def test_timeout_after_a_recognised_scene_is_silent(self):
        watch = self.watch()
        self.rig.raw.frames = [noise(1)]
        watch.read()
        watch.known()
        watch.timeout()
        self.assertEqual(self.rig.lines, [])


if __name__ == "__main__":
    unittest.main()
