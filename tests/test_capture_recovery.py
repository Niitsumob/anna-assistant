"""截图恢复回归，只用模拟窗口、时钟和截图控制器。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import capture_recovery as cr
import panel_reader as panel
import dungeon_farm as farm
import scene


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.frame[:, :600] = 120
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "诊断"
        self.enterContext(patch.object(cr, "OUT", self.folder))
        self.enterContext(patch.object(cr.time, "monotonic", lambda: self.now))
        self.enterContext(patch.object(cr.time, "sleep", self.advance))
        self.enterContext(patch.object(cr.gc, "collect"))
        self.enterContext(patch.object(cr.KB, "tap", side_effect=AssertionError("不应发键")))
        self.front = self.enterContext(patch.object(cr.KB, "is_foreground", return_value=True))
        self.focus = self.enterContext(patch.object(cr.KB, "ensure_focus"))
        self.target = self.enterContext(patch.object(cr.KB, "set_target"))
        self.enterContext(patch.object(cr.KB, "window_exists", return_value=False))
        self.find = self.enterContext(patch.object(cr.H, "find_game", return_value=Mock(hwnd=42)))
        self.raw = [Mock() for _ in range(3)]
        for i in range(3):
            self.capture(i).return_value = self.frame
        self.create = self.enterContext(patch.object(cr.H, "make_ctrl", side_effect=self.raw))
        self.ctrl = cr.CaptureSession(41, "mouse", "key", "dxgi")
        self.enterContext(patch.object(panel, "close_town_notice", return_value=False))

    def advance(self, seconds):
        self.now += seconds

    def capture(self, i):
        return self.raw[i].post_screencap.return_value.wait.return_value.get

    def test_normal_read_and_static_known_screen(self):
        watch = cr.CaptureWatch(self.ctrl, "town")
        for _ in range(4):
            self.assertIs(watch.read(), self.frame)
            watch.known()
            self.advance(10)
        self.assertEqual(self.create.call_count, 1)
        self.assertFalse(self.folder.exists())

    def test_black_then_exception_then_real_frame(self):
        self.capture(0).return_value = np.zeros_like(self.frame)
        self.capture(1).side_effect = OSError
        with patch.object(scene, "where", side_effect=lambda f, **kw: "town" if f is not None else "other"):
            self.assertTrue(panel.ensure_town(self.ctrl, verbose=False)[0])
        self.assertTrue(15 <= self.now < 18)
        self.assertEqual(self.create.call_count, 3)
        for raw in self.raw[:2]:
            raw.post_inactive.assert_called_once()
        self.ctrl.post_click(1, 2)
        self.raw[2].post_click.assert_called_once_with(1, 2)
        self.assertEqual(self.ctrl.hwnd, 42)

    def test_unknown_timeout_writes_one_snapshot_and_no_more_than_two_reconnects(self):
        with patch.object(scene, "where", return_value="other"):
            self.assertFalse(panel.ensure_town(self.ctrl, verbose=False)[0])
        self.assertTrue(45 <= self.now < 46)
        self.assertEqual(self.find.call_count, 2)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "town.png"])

    def test_foreground_failure_does_not_record_desktop(self):
        self.front.return_value = False
        watch = cr.CaptureWatch(self.ctrl, "town")
        for t in (0, 5, 15, 22):
            self.now = t
            self.assertIsNone(watch.read())
            watch.unknown()
        watch.timeout()
        self.assertTrue(self.focus.called)
        self.assertFalse(self.folder.exists())
        for raw in self.raw:
            raw.post_screencap.assert_not_called()

    def test_counter_resets_after_recovery(self):
        watch = cr.CaptureWatch(self.ctrl, "town")
        for t in (0, 4.99, 5, 6, 30, 35):
            self.now = t
            watch.read()
            watch.known() if t == 6 else watch.unknown()
        self.assertEqual(self.find.call_count, 2)
        self.assertFalse(self.folder.exists())

    def test_expected_fade_and_animated_loading(self):
        watch = cr.CaptureWatch(self.ctrl, "switch")
        watch.transition()
        self.capture(0).return_value = np.zeros_like(self.frame)
        for t in range(22):
            self.now = t
            if t >= 7:
                self.capture(0).return_value = self.frame
                self.frame[[66, 576]] = (10, 185, 225)
                self.frame[120, 120, 0] = t
            self.assertIsNone(watch.read())
            watch.unknown()
        self.assertEqual(self.find.call_count, 0)
        for t in range(22, 29):
            self.now = t
            self.assertIsNone(watch.read())
            watch.unknown()
        self.assertEqual(self.find.call_count, 1)

    def test_combat_entry_recovers_without_replaying_start(self):
        self.capture(0).return_value = None
        with patch.object(farm.gate, "is_gate", return_value=False), \
             patch.object(farm.dungeon_death, "is_dead", return_value=False), \
             patch.object(farm.ui_state, "detect", return_value=("world", {})), \
             patch.object(farm, "hud_present", return_value=.5), patch.object(farm, "hp_ratio", return_value=1):
            self.assertTrue(farm.start_battle_wait(self.ctrl, timeout=25, verbose=False))
        self.assertEqual(self.create.call_count, 2)

    def test_first_connection_failed_second_attempt_can_replace_it(self):
        self.create.side_effect = [OSError("模拟首次重建失败"), self.raw[2]]
        self.capture(0).return_value = None
        with patch.object(scene, "where", side_effect=lambda f, **kw: "town" if f is not None else "other"):
            self.assertTrue(panel.ensure_town(self.ctrl, verbose=False)[0])
        self.assertIs(self.ctrl.raw, self.raw[2])
        self.assertEqual(self.find.call_count, 2)
