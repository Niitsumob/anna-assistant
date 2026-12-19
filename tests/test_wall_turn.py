"""撞墙换向回归。模拟时钟与键盘，不向游戏发送操作。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import skill_groups as sg
import dungeon_farm as farm
import walk_observer as observer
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
        self.assertEqual([self.sample(0) for _ in range(3)], [False, False, True])
        self.assertEqual(self.wall.direction, "LEFT")
        self.assertFalse(self.wall.advance("RIGHT"))
        self.sleep(2.5)
        self.assertTrue(self.wall.advance("RIGHT"))
        self.assertFalse(any(self.sample(0) for _ in range(17)))
        self.assertTrue(self.sample(0))
        self.assertEqual(self.wall.turns, 2)

    def test_arrow_then_wall_and_five_second_protection(self):
        self.assertTrue(self.wall.advance("LEFT"))
        self.assertFalse(any(self.sample(0) for _ in range(8)))
        self.sleep(.5)
        self.assertTrue(self.sample(0))
        self.sleep(4.99)
        self.assertFalse(self.wall.advance("LEFT"))
        self.sleep(.02)
        self.assertTrue(self.wall.advance("LEFT"))

    def test_short_release_freezes_only_movement_clock(self):
        self.sample(0)
        self.sample(0)
        self.wall.pause()
        self.assertFalse(self.sample(0))
        self.wall.resume()
        self.assertFalse(self.wall.observe(self.frame))
        self.assertTrue(self.sample(0))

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
        self.assertEqual(runner.running(), self.wall.direction)
        runner.stop_run()
        self.assertEqual(self.events[-1], ("up", self.wall.direction))

    def test_combo_and_hold_finish_before_turn(self):
        runner = self.runner(["Q", {"key": "A", "casts": 2, "hold_seconds": .2}, "W"])
        runner.run("attack", "RIGHT")
        releases = [i for i, event in enumerate(self.events) if event == ("up", "A")]
        self.assertEqual(len(releases), 2)
        self.assertLess(releases[-1], self.events.index(("down", "LEFT")))
        runner.stop_run()
        self.assertEqual(self.events[-2:], [("tap", "W"), ("up", "LEFT")])

    def test_explicit_direction_resets_evidence(self):
        runner = self.runner(["A", "W", {"key": "G", "dir": "UP"}, "Q"])
        runner.run("attack", "RIGHT")
        self.assertEqual(self.wall.turns, 0)
        runner.stop_run()
        self.assertEqual(self.events[-5:], [("tap", "G"), ("up", "UP"), ("down", "RIGHT"),
                                             ("tap", "Q"), ("up", "RIGHT")])

    def test_stationary_group_releases_only_when_ready(self):
        runner = self.runner(["A"])
        runner.groups["attack"]["hold_dir"] = False
        runner.start_walk("RIGHT")
        runner._ready_at["attack"] = 1
        self.assertEqual(runner.run("attack", "RIGHT"), 0)
        self.assertEqual(runner.running(), "RIGHT")
        self.sleep(1)
        runner.run("attack", "RIGHT")
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT"), ("tap", "A")])
        self.assertFalse(any(self.sample(0) for _ in range(6)))

    def idle_fight(self, seconds, side=None, gate=None, dead=None):
        runner = self.runner([])
        self.enterContext(patch.object(farm.time, "time", lambda: self.now))
        self.enterContext(patch.object(farm.gate, "is_gate", side_effect=gate, return_value=False))
        self.enterContext(patch.object(farm.dungeon_death, "is_dead", side_effect=dead, return_value=False))
        self.enterContext(patch.object(farm, "sample", return_value=[]))
        self.enterContext(patch.object(farm, "detect_advance_multi",
                                       side_effect=lambda frames: Mock(side=side if self.now else None)))
        return farm.fight(runner.ctrl, max_seconds=seconds, verbose=False, runner=runner)

    def test_idle_walk_spans_rounds_and_releases_on_timeout(self):
        result = self.idle_fight(.8)
        self.assertGreater(result.rounds, 2)
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT")])

    def test_arrow_switches_held_key_once(self):
        self.idle_fight(2, "left")
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT"),
                                       ("down", "LEFT"), ("up", "LEFT")])

    def test_gate_releases_held_direction(self):
        result = self.idle_fight(2, gate=lambda frame: self.now > .4)
        self.assertTrue(result.cleared)
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT")])

    def test_death_releases_before_revive(self):
        def revive(*args, **kwargs):
            self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT")])
            return False
        with patch.object(farm.dungeon_death, "revive", side_effect=revive):
            result = self.idle_fight(2, dead=lambda frame: self.now > .4)
        self.assertEqual(result.stop_reason, "revive_failed")

    def test_fight_error_releases_held_direction(self):
        with self.assertRaises(RuntimeError):
            self.idle_fight(2, gate=[False, False, RuntimeError("interrupted")])
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT")])

    def test_idle_wall_turn_switches_physical_key(self):
        result = self.idle_fight(2)
        self.assertEqual(result.stuck_turns, 1)
        self.assertEqual(self.events, [("down", "RIGHT"), ("up", "RIGHT"),
                                       ("down", "LEFT"), ("up", "LEFT")])

    def test_moving_observation_does_not_override_old_decision(self):
        self.wall.observer = Mock()
        self.wall.observer.compare.return_value = ("移动", 100, None)
        with patch("builtins.print"):
            self.assertEqual([self.sample(0) for _ in range(3)], [False, False, True])
        self.wall.observer.compare.assert_called_once()

    def test_observer_error_does_not_stop_combat(self):
        self.wall.observer = Mock()
        self.wall.observer.sample.side_effect = ValueError()
        with patch("builtins.print"):
            self.assertEqual([self.sample(0) for _ in range(3)], [False, False, True])
        self.assertIsNone(self.wall.observer)


class WalkObserverTest(unittest.TestCase):
    def test_foreground_motion_and_ambiguous_bars(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        def draw(x):
            frame[320:323, x:x+7] = (10, 200, 108)
            frame[324, x:x+7] = (244, 192, 14)
        empty = observer.sample(frame)
        draw(450)
        first = observer.sample(frame)
        draw(550)
        self.assertIsNone(observer.player_x(frame))
        frame[:, :500] = 0
        second = observer.sample(frame)
        self.assertEqual(observer.compare(first, second), ("移动", 100, None))
        self.assertEqual(observer.compare(empty, empty), ("不确定", None, None))

    def test_background_flow_and_stationary(self):
        bg = np.random.default_rng(5).integers(0, 255, (224, 472), dtype=np.uint8)
        self.assertEqual(observer.compare((640, bg), (640, bg))[0], "疑似静止")
        shifted = np.roll(bg, -7, axis=1)
        state, _, dx = observer.compare((640, bg), (640, shifted))
        self.assertEqual(state, "移动")
        self.assertAlmostEqual(dx, -14, delta=1)
