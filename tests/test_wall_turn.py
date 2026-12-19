"""撞墙换向回归。模拟时钟与键盘，不向游戏发送操作。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import skill_groups as sg
from stuck_detect import WallTurn


class WallTurnTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.events = []
        self.frame = np.zeros((90, 160, 3), np.uint8)
        self.enterContext(patch.object(sg.time, "monotonic", lambda: self.now))
        self.enterContext(patch.object(sg.time, "sleep", self.sleep))
        for action in ("up", "down", "tap"):
            self.enterContext(patch.object(sg.KB, action, lambda k, a=action:
                                           self.events.append((a, k)) or True))
        self.wall = WallTurn({})

    def sleep(self, delay):
        self.now += delay

    def sample(self, value):
        self.sleep(.31)
        self.frame.fill(value)
        return self.wall.observe(self.frame)

    def test_advance_turn_and_cooldown(self):
        self.wall.advance("LEFT")
        self.assertEqual([self.sample(0) for _ in range(3)], [False, False, True])
        self.assertEqual(self.wall.direction, "RIGHT")
        self.assertFalse(any(self.sample(0) for _ in range(4)))
        self.assertTrue(self.sample(0))
        self.assertEqual(self.wall.direction, "LEFT")

    def test_stale_sample(self):
        self.sample(0)
        self.sample(0)
        self.sleep(2)
        self.assertFalse(self.sample(0))
        self.assertFalse(self.sample(0))

    def test_effects_do_not_raise_threshold_into_movement_range(self):
        # 0.31 秒采样，第四帧起与前三帧之前的画面比较。
        for v in [0, 20, 40, 50, 70, 90, 64, 87]:
            self.assertFalse(self.sample(v))
        self.assertEqual(self.wall.scores[-2:], [14, 17])
        self.assertFalse(self.sample(97))
        self.assertTrue(self.sample(71))

    def runner(self, steps):
        ctrl = Mock()
        ctrl.post_screencap.return_value.wait.return_value.get.return_value = self.frame
        r = sg.GroupRunner(ctrl, {"attack": {"hold_dir": True, "steps": steps, "gap": .2}})
        r.wall = self.wall
        return r

    def test_long_group_reuses_skillbar(self):
        keys = list("QWERTASDFG123")
        runner = self.runner(keys)
        runner.bar = sg.SkillBar(lambda: self.frame, "WITCH")
        runner.bar.slots["dummy"] = ("top", 0)
        with patch("hud_probe.hud_present", return_value=1), patch("skill_recognizer.measure_baseline", return_value={}):
            self.assertEqual(runner.run("attack", "RIGHT"), len(keys))
        runner.ctrl.post_screencap.assert_not_called()
        self.assertEqual(runner.sent, keys)
        i = self.events.index(("down", "LEFT"))
        self.assertEqual(self.events[i-1], ("up", "RIGHT"))
        self.assertLess(i, self.events.index(("tap", "G")))
        self.assertEqual(self.events[-1], ("up", self.wall.direction))

    def test_combo_and_hold_finish_before_turn(self):
        runner = self.runner(["Q", {"key": "A", "casts": 2, "hold_seconds": .2}, "W"])
        runner.run("attack", "RIGHT")
        releases = [i for i, event in enumerate(self.events) if event == ("up", "A")]
        self.assertEqual(len(releases), 2)
        self.assertLess(releases[-1], self.events.index(("down", "LEFT")))
        self.assertEqual(self.events[-2:], [("tap", "W"), ("up", "LEFT")])

    def test_explicit_direction_resets_evidence(self):
        runner = self.runner(["A", "W", {"key": "G", "dir": "UP"}, "Q"])
        runner.run("attack", "RIGHT")
        self.assertEqual(self.wall.turns, 0)
        self.assertEqual(self.events[-5:], [("tap", "G"), ("up", "UP"), ("down", "RIGHT"),
                                             ("tap", "Q"), ("up", "RIGHT")])
