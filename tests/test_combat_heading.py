import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.combat import heading as H  # noqa: E402


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def gray(value):
    """一幅纯色的画面。两幅之间的读数正好是亮度的差。"""
    return np.full((72, 128, 3), value, np.uint8)


#: 两次观察之间隔这么久时，每次都拿上一幅来比（再早的已经过期）
STEP = 0.625
#: 隔这么久时，拿三幅之前的那一幅来比（0.9375 秒前，离 0.8 秒最近）
SHORT = 0.3125


def wall(raw=None, start=0.0):
    clock = Clock(start)
    lines = []
    return H.WallTurn(raw, log=lines.append, clock=clock), clock, lines


def feed(turn, clock, values, step=STEP):
    """隔 `step` 秒看一幅，返回每次 observe 的结果。"""
    results = []
    for value in values:
        results.append(turn.observe(gray(value)))
        clock.now += step
    return results


class Settings(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(H.settings(None), H.DEFAULTS)
        self.assertEqual(H.DEFAULTS, {"enabled": True, "metric": "median", "floor": 5.0, "ratio": 0.5, "window_s": 0.8,
                                      "hold_s": 0.6, "cooldown_s": 2.5, "count": 2,
                                      "region": [0.25, 0.08, 0.92, 0.80], "grid": [64, 36], "base_n": 8})
        self.assertIsNot(H.settings(None), H.DEFAULTS)
        for raw in ("x", 5, [], {}):
            self.assertEqual(H.settings(raw), H.DEFAULTS)

    def test_values_are_taken_only_with_the_current_metric(self):
        raw = {"floor": 9.0, "count": 4, "enabled": False}
        self.assertEqual(H.settings(raw), H.DEFAULTS)                         # 老配置：整个不用
        self.assertEqual(H.settings({**raw, "metric": "ratio"}), H.DEFAULTS)
        taken = H.settings({**raw, "metric": "median"})
        self.assertEqual((taken["floor"], taken["count"], taken["enabled"]), (9.0, 4, False))
        self.assertEqual(taken["hold_s"], 0.6)

    def test_missing_and_empty_values_keep_the_default(self):
        taken = H.settings({"metric": "median", "floor": None, "grid": None, "enabled": None, "extra": 1})
        self.assertEqual(taken, H.DEFAULTS)

    def test_numbers_are_converted(self):
        taken = H.settings({"metric": "median", "floor": "7", "ratio": 1, "window_s": "1.5", "hold_s": 2,
                            "cooldown_s": "3", "count": "3", "base_n": 5.9})
        self.assertEqual([taken[key] for key in ("floor", "ratio", "window_s", "hold_s", "cooldown_s")],
                         [7.0, 1.0, 1.5, 2.0, 3.0])
        self.assertTrue(all(type(taken[key]) is float for key in ("floor", "ratio", "window_s", "hold_s", "cooldown_s")))
        self.assertEqual((taken["count"], taken["base_n"]), (3, 5))

    def test_bad_numbers_fall_back(self):
        taken = H.settings({"metric": "median", "floor": "x", "ratio": [1], "window_s": {}, "hold_s": "",
                            "cooldown_s": "a", "count": "x", "base_n": [2]})
        self.assertEqual(taken, H.DEFAULTS)

    def test_counts_are_at_least_one(self):
        taken = H.settings({"metric": "median", "count": 0, "base_n": -3})
        self.assertEqual((taken["count"], taken["base_n"]), (1, 1))

    def test_region_and_grid_must_have_the_right_length(self):
        taken = H.settings({"metric": "median", "region": [0.1, 0.2, 0.9], "grid": [32, 18, 1]})
        self.assertEqual((taken["region"], taken["grid"]), ([0.25, 0.08, 0.92, 0.80], [64, 36]))
        taken = H.settings({"metric": "median", "region": "abcd", "grid": 5})
        self.assertEqual((taken["region"], taken["grid"]), ([0.25, 0.08, 0.92, 0.80], [64, 36]))
        taken = H.settings({"metric": "median", "region": (0.1, 0.1, 0.9, 0.9), "grid": (32, 18)})
        self.assertEqual((taken["region"], taken["grid"]), ((0.1, 0.1, 0.9, 0.9), (32, 18)))

    def test_enabled_is_a_bool_and_metric_is_fixed(self):
        self.assertIs(H.settings({"metric": "median", "enabled": 0})["enabled"], False)
        self.assertIs(H.settings({"metric": "median", "enabled": "yes"})["enabled"], True)
        self.assertEqual(H.settings({"metric": "median"})["metric"], "median")


class Interface(unittest.TestCase):
    def test_what_every_heading_has(self):
        heading = H.Heading()
        self.assertEqual((heading.direction, heading.next_sample, heading.hold_position, heading.combat_frame,
                          heading.turns, heading.base), ("RIGHT", 0.0, False, None, 0, None))
        for method in (lambda: heading.observe(None), heading.reset, heading.pause, heading.resume):
            self.assertRaises(NotImplementedError, method)

    def test_enabled_follows_the_settings(self):
        heading = H.Heading()
        heading.cfg = {"enabled": False}
        self.assertFalse(heading.enabled)
        heading.cfg = {"enabled": True}
        self.assertTrue(heading.enabled)

    def test_wall_turn_starts_facing_right(self):
        turn, _clock, _lines = wall()
        self.assertIsInstance(turn, H.Heading)
        self.assertEqual((turn.direction, turn.turns, turn.scores, turn.base, turn.next_sample, turn.enabled),
                         ("RIGHT", 0, [], None, 0.0, True))
        self.assertEqual((H.WallTurn.period, H.WallTurn.turn_window, H.WallTurn.protection), (0.30, 8.0, 5.0))

    def test_real_clock_is_the_default(self):
        turn = H.WallTurn()
        self.assertFalse(turn.observe(gray(10)))
        self.assertGreater(turn.next_sample, 0.0)


class Readings(unittest.TestCase):
    def test_each_frame_is_compared_with_the_previous_one(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})          # 下限 0：永远不算没动
        feed(turn, clock, [10, 40, 45, 100, 100])
        self.assertEqual(turn.scores, [30.0, 5.0, 55.0, 0.0])

    def test_first_frame_has_nothing_to_compare_with(self):
        turn, clock, _lines = wall()
        self.assertFalse(turn.observe(gray(10)))
        self.assertEqual(turn.scores, [])

    def test_samples_are_taken_every_030(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        turn.observe(gray(10))
        self.assertEqual(turn.next_sample, 0.30)
        clock.now = 0.29
        turn.observe(gray(200))                                               # 太早：不看
        self.assertEqual(turn.next_sample, 0.30)
        clock.now = 0.625
        turn.observe(gray(30))
        self.assertEqual(turn.scores, [20.0])                                 # 比的是第一幅，中间那幅没有记下

    def test_reference_must_be_old_enough(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 20], step=0.5)                                  # 隔 0.5 秒：不到 0.6
        self.assertEqual(turn.scores, [])
        turn.observe(gray(50))                                                # 这时第一幅是 1.0 秒前的
        self.assertEqual(turn.scores, [40.0])

    def test_reference_is_never_younger_than_one_sample_period(self):
        # 持续时间设得比取样间隔还短时，拿来比的那一幅也至少要早一个取样间隔。
        # 正好隔 0.3 秒取样时，浮点数算出来的间隔会差一点点不到 0.3，这一幅就不比。
        start = 45.144147603006274
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "hold_s": 0.2}, start=start)
        turn.observe(gray(10))
        clock.now = start + 0.3
        self.assertLess(clock.now - start, 0.3)
        self.assertGreaterEqual(clock.now, turn.next_sample)
        turn.observe(gray(50))
        self.assertEqual(turn.scores, [])
        clock.now = start + 0.6
        turn.observe(gray(90))
        self.assertEqual(turn.scores, [80.0])

    def test_reference_is_the_frame_closest_to_the_window(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 20, 30, 40, 50], step=0.3125)
        # 第三幅起有读数。0.8 秒前最近的是三幅之前（0.9375 秒），没有就用两幅之前（0.625 秒）
        self.assertEqual(turn.scores, [20.0, 30.0, 30.0])

    def test_window_setting_moves_the_reference(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "window_s": 0.6})
        feed(turn, clock, [10, 20, 30, 40, 50], step=0.3125)
        self.assertEqual(turn.scores, [20.0, 20.0, 20.0])                     # 0.6 秒前最近的是两幅之前
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "window_s": 0.1})
        feed(turn, clock, [10, 20, 30, 40, 50], step=0.3125)
        self.assertEqual(turn.scores, [20.0, 20.0, 20.0])                     # 窗口最短 0.6 秒

    def test_old_frames_are_forgotten(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 20], step=1.0)
        self.assertEqual(turn.scores, [10.0])                                 # 1.0 秒前的还能比
        feed(turn, clock, [90], step=0.0)
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 20], step=1.11)
        self.assertEqual(turn.scores, [])                                     # 隔了 1.1 秒以上：重新开始

    def test_frames_older_than_the_window_are_dropped(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        for now, value in ((0.0, 10), (0.875, 30), (1.1875, 90)):
            clock.now = now
            turn.observe(gray(value))
        # 最后一次时第一幅已经是 1.1 秒以前的，过期了；剩下的那一幅才 0.3125 秒前，太近，不比
        self.assertEqual(turn.scores, [20.0])

    def test_unusable_frames_are_skipped(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        turn.observe(gray(10))
        clock.now = 0.625
        self.assertFalse(turn.observe(None))
        self.assertFalse(turn.observe(np.zeros((5, 5, 3), np.uint8)))
        self.assertEqual(turn.next_sample, 0.30)                              # 没看成，不占用这一次取样
        turn.observe(gray(30))
        self.assertEqual(turn.scores, [20.0])

    def test_region_and_grid_come_from_the_settings(self):
        frame_a, frame_b = gray(10), gray(10)
        frame_b[:, :32] = 200                                                 # 只有左边四分之一变了
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        turn.observe(frame_a)
        clock.now = STEP
        turn.observe(frame_b)
        self.assertEqual(turn.scores, [0.0])                                  # 默认的世界区域从 0.25 开始，看不到
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "region": [0.0, 0.0, 0.25, 1.0], "grid": [4, 4]})
        turn.observe(frame_a)
        clock.now = STEP
        turn.observe(frame_b)
        self.assertEqual(turn.scores, [190.0])


class StandingStill(unittest.TestCase):
    def test_turns_after_standing_still(self):
        turn, clock, lines = wall()
        self.assertEqual(feed(turn, clock, [10, 10]), [False, True])
        self.assertEqual((turn.direction, turn.turns), ("LEFT", 1))
        self.assertEqual(lines, ["  [stuck] 0.62s 画面变化=0.0，窗口=0.62s，换方向 -> LEFT"])

    def test_moving_never_turns(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [10, 40, 70, 100, 130, 160, 190]), [False] * 7)
        self.assertEqual((turn.direction, turn.turns), ("RIGHT", 0))
        self.assertEqual(len(turn.scores), 6)

    def test_below_the_floor_counts_at_once(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [10, 14]), [False, True])           # 4 < 5
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [10, 15, 20, 25]), [False] * 4)     # 5 不算

    def test_floor_setting(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 9.0})
        self.assertEqual(feed(turn, clock, [10, 18]), [False, True])
        turn, clock, _lines = wall({"metric": "median", "floor": 3.0})
        self.assertEqual(feed(turn, clock, [10, 14, 18]), [False] * 3)

    def test_must_last_for_the_hold_time(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [10] * 3, SHORT), [False, False, True])         # 0.625 秒，够 0.6
        turn, clock, _lines = wall({"metric": "median", "hold_s": 1.0})
        self.assertEqual(feed(turn, clock, [10] * 5, SHORT), [False] * 4 + [True])         # 0.9375 秒不够，1.25 秒够
        self.assertEqual(turn.turns, 1)

    def test_movement_in_between_starts_the_wait_again(self):
        turn, clock, _lines = wall({"metric": "median", "hold_s": 1.0})
        # 站了 0.9375 秒后动了一下，再站住：从重新站住的那一幅起算，又要 1 秒
        self.assertEqual(feed(turn, clock, [10] * 4 + [60] * 5, SHORT), [False] * 8 + [True])

    def test_relative_reading_needs_several_in_a_row(self):
        # 平时每幅差 30。读数 7：不到下限的两倍，也不到平时值的一半，算一次；要连着两次
        turn, clock, _lines = wall()
        results = feed(turn, clock, [0, 30, 60, 90, 97, 104])
        self.assertEqual(results, [False, False, False, False, False, True])
        self.assertEqual(turn.turns, 1)

    def test_movement_clears_the_count(self):
        turn, clock, _lines = wall()
        # 读数 30、30、30、7（一次）、30（在动：清零）、7（又是一次，不是第二次）、30
        self.assertEqual(feed(turn, clock, [0, 30, 60, 90, 97, 127, 134, 164]), [False] * 8)

    def test_hold_time_reached_exactly(self):
        turn, clock, _lines = wall({"metric": "median", "hold_s": 0.625})
        self.assertEqual(feed(turn, clock, [10, 10]), [False, True])

    def test_long_gap_starts_over(self):
        turn, clock, _lines = wall({"metric": "median", "hold_s": 1.5})
        self.assertEqual(feed(turn, clock, [10] * 4, SHORT), [False] * 4)      # 站了 0.9375 秒
        clock.now += 2.0                                                      # 2 秒没看（长按、过场）
        self.assertEqual(feed(turn, clock, [10] * 4, SHORT), [False] * 4)      # 之前站的不算，重新数
        self.assertEqual(feed(turn, clock, [10] * 2, SHORT), [False, True])

    def test_relative_reading_is_capped_at_twice_the_floor(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [0, 30, 60, 90, 100, 110, 120, 130]), [False] * 8)   # 读数 10：不算
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [0, 30, 60, 90, 99, 108]), [False] * 5 + [True])     # 读数 9：算

    def test_relative_reading_needs_three_readings_first(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [0, 30, 60, 67, 74, 81]), [False] * 5 + [True])
        self.assertEqual(turn.turns, 1)
        # 只有两个读数时还没有平时值，7 不算；等有了三个读数（30、30、7）才开始算
        turn, clock, _lines = wall({"metric": "median", "count": 1})
        self.assertEqual(feed(turn, clock, [0, 30, 60, 67, 74]), [False, False, False, False, True])

    def test_ratio_setting(self):
        slow = [0, 12, 24, 36, 43, 50]                                          # 平时 12，读数 7
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, slow), [False] * 6)                 # 7 不低于 12 的一半
        turn, clock, _lines = wall({"metric": "median", "ratio": 0.8})
        self.assertEqual(feed(turn, clock, slow), [False] * 5 + [True])        # 7 低于 12 的八成

    def test_count_setting(self):
        values = [0, 30, 60, 90, 97, 104, 111]
        turn, clock, _lines = wall({"metric": "median", "count": 1, "hold_s": 0.1})
        self.assertEqual(feed(turn, clock, values)[:5], [False, False, False, False, True])
        turn, clock, _lines = wall({"metric": "median", "count": 3})
        self.assertEqual(feed(turn, clock, values), [False] * 6 + [True])

    def test_usual_value_is_the_median_of_recent_readings(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [0, 10, 30, 60, 100])
        self.assertEqual(turn.scores, [10.0, 20.0, 30.0, 40.0])
        self.assertEqual(turn.base, 20.0)                                      # 算最新那个读数之前的三个
        feed(turn, clock, [150])
        self.assertEqual(turn.base, 30.0)                                      # 四个读数时取偏大的中间那个

    def test_usual_value_uses_only_the_last_few(self):
        values = [0, 100, 110, 130, 160, 161]                                  # 读数 100、10、20、30、1
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "base_n": 3})
        feed(turn, clock, values)
        self.assertEqual(turn.base, 20.0)                                      # 10、20、30 的中间，不算 100
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0, "base_n": 1})
        feed(turn, clock, values)
        self.assertEqual(turn.base, 20.0)                                      # 最少也用三个
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, values)
        self.assertEqual(turn.base, 30.0)                                      # 默认用八个：100 也算

    def test_disabled(self):
        turn, clock, _lines = wall({"metric": "median", "enabled": False})
        self.assertFalse(turn.enabled)
        self.assertEqual(feed(turn, clock, [10, 10, 10, 10]), [False] * 4)
        self.assertEqual((turn.scores, turn.next_sample), ([], 0.0))


class TurnProtection(unittest.TestCase):
    def test_no_second_turn_during_the_cooldown(self):
        turn, clock, _lines = wall()
        results = feed(turn, clock, [10] * 7)                                  # 0 秒到 3.75 秒
        # 第一次在 0.625 秒。1.875 秒、2.5 秒时又站够了，但离上一次不到 2.5 秒；3.125 秒时才换
        self.assertEqual(results, [False, True, False, False, False, True, False])
        self.assertEqual((turn.direction, turn.turns), ("RIGHT", 2))

    def test_cooldown_setting(self):
        turn, clock, _lines = wall({"metric": "median", "cooldown_s": 0.5})
        self.assertEqual(feed(turn, clock, [10] * 4), [False, True, False, True])

    def test_third_turn_waits_for_the_protection(self):
        turn, clock, lines = wall({"metric": "median", "cooldown_s": 0.5})
        results = feed(turn, clock, [10] * 16)                                 # 0 秒到 9.375 秒
        turned_at = [round(index * STEP, 3) for index, hit in enumerate(results) if hit]
        # 第一次 0.625，第二次 1.875（8 秒之内的第二次：保护到 0.625+8=8.625）
        self.assertEqual(turned_at, [0.625, 1.875, 8.75])
        self.assertEqual(lines[1], "  [turn] 连续换向，保持 RIGHT 6.8s")

    def test_protection_is_at_least_five_seconds(self):
        turn, clock, _lines = wall({"metric": "median", "cooldown_s": 0.5})
        clock.now = 100.0
        self.assertTrue(turn.advance("LEFT"))
        clock.now = 107.0                                                     # 离上一次 7 秒：8 秒之内
        self.assertTrue(turn.advance("RIGHT"))
        clock.now = 111.9                                                     # 107+5=112 之前
        self.assertFalse(turn.advance("LEFT"))
        clock.now = 112.0
        self.assertTrue(turn.advance("LEFT"))

    def test_turns_far_apart_are_not_protected(self):
        turn, clock, lines = wall()
        for now, direction in ((100.0, "LEFT"), (108.0, "RIGHT"), (116.0, "LEFT")):
            clock.now = now
            self.assertTrue(turn.advance(direction))
        self.assertEqual(lines, [])

    def test_advance_refuses_bad_or_same_direction(self):
        turn, clock, _lines = wall()
        for direction in ("RIGHT", "UP", "left", None, ""):
            self.assertFalse(turn.advance(direction), direction)
        self.assertTrue(turn.advance("LEFT"))
        self.assertFalse(turn.advance("LEFT"))
        self.assertEqual(turn.turns, 0)                                        # 前进箭头换的向不算撞墙

    def test_advance_shares_the_cooldown_with_the_wall(self):
        turn, clock, _lines = wall()
        self.assertTrue(turn.advance("LEFT"))
        clock.now = 2.4
        self.assertFalse(turn.advance("RIGHT"))
        clock.now = 2.5
        self.assertTrue(turn.advance("RIGHT"))
        # 箭头刚换过向，站着不动也要等冷却
        turn, clock, _lines = wall()
        turn.advance("LEFT")
        self.assertEqual(feed(turn, clock, [10] * 5), [False, False, False, False, True])
        self.assertEqual(turn.direction, "RIGHT")

    def test_changing_direction_forgets_what_was_seen(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 20, 30, 40, 50])
        self.assertEqual(turn.base, 10.0)
        turn.advance("LEFT")
        self.assertEqual((turn.base, turn.next_sample), (None, 0.0))
        feed(turn, clock, [90])
        self.assertEqual(len(turn.scores), 4)                                  # 换向后的第一幅没有可比的
        self.assertEqual(turn.scores, [10.0] * 4)

    def test_reset_forgets_the_usual_value_and_the_count(self):
        turn, clock, _lines = wall()
        self.assertEqual(feed(turn, clock, [0, 30, 60, 90, 97]), [False] * 5)   # 最后一幅算一次
        turn.reset()
        # 重新攒三个读数才有平时值；之前那一次不算，所以这里的一次还不够两次
        self.assertEqual(feed(turn, clock, [0, 30, 60]), [False] * 3)
        self.assertIsNone(turn.base)
        self.assertEqual(feed(turn, clock, [90, 97]), [False, False])
        self.assertEqual(turn.base, 30.0)
        self.assertEqual(feed(turn, clock, [104]), [True])

    def test_reset_keeps_direction_and_turns(self):
        turn, clock, _lines = wall()
        feed(turn, clock, [10, 10, 60])
        turn.reset()
        self.assertEqual((turn.direction, turn.turns, turn.base, turn.next_sample), ("LEFT", 1, None, 0.0))
        self.assertEqual(turn.scores, [0.0, 50.0][:len(turn.scores)])


class Pausing(unittest.TestCase):
    def test_nothing_is_seen_while_paused(self):
        turn, clock, _lines = wall()
        turn.pause()
        self.assertEqual(feed(turn, clock, [10, 10, 10]), [False] * 3)
        self.assertEqual((turn.scores, turn.next_sample), ([], 0.0))

    def test_short_pause_moves_the_next_sample(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 10])                                            # 0 和 0.625；现在 1.25
        turn.pause()
        clock.now += 0.5                                                      # 松键 0.5 秒
        turn.resume()
        self.assertEqual(turn.next_sample, 0.625 + 0.30 + 0.5)

    def test_short_pause_keeps_the_history(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 30])
        turn.pause()
        clock.now += 1.0
        turn.resume()
        turn.observe(gray(100))
        self.assertEqual(turn.scores, [20.0, 70.0])                            # 还能和松键前的那一幅比

    def test_pause_time_is_not_standing_time(self):
        turn, clock, _lines = wall({"metric": "median", "hold_s": 1.5})
        self.assertEqual(feed(turn, clock, [10] * 4, SHORT), [False] * 4)      # 站了 0.9375 秒，现在 1.25
        turn.pause()
        clock.now += 0.5
        turn.resume()
        self.assertFalse(turn.observe(gray(10)))                               # 现在 1.75，不算松键的 0.5 秒：才站了 1.25 秒
        clock.now += SHORT
        self.assertTrue(turn.observe(gray(10)))                                # 1.5625 秒
        # 对照：不松键的话 1.5625 秒时就换了
        turn, clock, _lines = wall({"metric": "median", "hold_s": 1.5})
        self.assertEqual(feed(turn, clock, [10] * 6, SHORT), [False] * 5 + [True])

    def test_long_pause_starts_over(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 30, 40])
        turn.pause()
        clock.now += 1.11                                                     # 超过窗口加一次取样的时间
        turn.resume()
        self.assertEqual((turn.base, turn.next_sample), (None, 0.0))
        turn.observe(gray(100))
        self.assertEqual(turn.scores, [20.0, 10.0])
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 30, 40])
        turn.pause()
        clock.now += 1.09
        turn.resume()
        turn.observe(gray(100))
        self.assertEqual(turn.scores, [20.0, 10.0, 60.0])

    def test_pause_twice_counts_from_the_first(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 30])
        clock.now = 0.75
        turn.pause()
        clock.now += 0.25
        turn.pause()
        clock.now += 1.0
        turn.resume()                                                         # 一共 1.25 秒：重新开始
        turn.observe(gray(100))
        self.assertEqual(turn.scores, [20.0])

    def test_resume_without_pause_does_nothing(self):
        turn, clock, _lines = wall({"metric": "median", "floor": 0.0})
        feed(turn, clock, [10, 30])
        before = turn.next_sample
        clock.now += 5.0
        turn.resume()
        self.assertEqual(turn.next_sample, before)

    def test_protection_runs_on_real_time(self):
        turn, clock, _lines = wall()
        turn.advance("LEFT")
        turn.pause()
        clock.now = 2.5
        turn.resume()
        self.assertTrue(turn.advance("RIGHT"))                                 # 松键的时间也算冷却

    def test_log_times_count_from_the_start_of_the_fight(self):
        turn, clock, lines = wall(start=100.0)
        feed(turn, clock, [10, 10])
        self.assertEqual(lines, ["  [stuck] 0.62s 画面变化=0.0，窗口=0.62s，换方向 -> LEFT"])

    def test_log_is_optional(self):
        clock = Clock()
        turn = H.WallTurn({"metric": "median", "cooldown_s": 0.5}, clock=clock)
        self.assertEqual(feed(turn, clock, [10] * 4), [False, True, False, True])


if __name__ == "__main__":
    unittest.main()
