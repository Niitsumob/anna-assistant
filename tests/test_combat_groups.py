import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.combat import groups as G  # noqa: E402
from anna.vision.roles import CLASS_BY_NAME  # noqa: E402
from test_combat_tracker import NAMES, Clock, Screen, bar  # noqa: E402

# 技能栏上排前八格依次是 NAMES 里的八个技能，绑的键是 Q W E R T G 1 2
S1, S2, S3 = NAMES[:3]
MISSING = "技能栏上没有的技能"


class Keys:
    """假键盘：记下每次按键和当时的时间。`fail` 里的 (动作, 键) 发送失败。"""

    def __init__(self, clock):
        self.clock, self.events, self.fail = clock, [], set()

    def _do(self, action, key):
        self.events.append((action, key, round(self.clock.now - 100.0, 3)))
        return (action, key) not in self.fail

    def down(self, key):
        return self._do("down", key)

    def up(self, key):
        return self._do("up", key)

    def tap(self, key):
        return self._do("tap", key)

    def keys(self):
        return [(action, key) for action, key, _time in self.events]


class Wall:
    """假的前进方向判定。`turn_on` 是第几次看画面时掉头；`alive` 是还在不在战斗画面。"""

    def __init__(self, clock, direction="RIGHT"):
        self.clock, self.direction = clock, direction
        self.next_sample, self.period = 0.0, 0.0
        self.hold_position, self.hold_fire, self.enabled = False, False, True
        self.combat_frame = None
        self.calls, self.turn_on, self.times = [], None, []

    def observe(self, frame):
        self.calls.append("observe")
        self.times.append(round(self.clock.now - 100.0, 3))
        if self.period:
            self.next_sample = self.clock.now + self.period
        if self.turn_on == self.calls.count("observe"):
            self.direction = "LEFT" if self.direction == "RIGHT" else "RIGHT"
            return True
        return False

    def reset(self):
        self.calls.append("reset")

    def pause(self):
        self.calls.append("pause")

    def resume(self):
        self.calls.append("resume")


def config(**extra):
    cfg = {"_class_code": "STRIKER", "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "_speeds": {},
           "连招": {"steps": [{"key": S1}, {"key": S2}]}}
    cfg.update(extra)
    return cfg


def runner(cfg=None, frame=None, log=False, **options):
    clock = Clock()
    screen = Screen(bar() if frame is None else frame)
    keys = Keys(clock)
    lines = []
    run = G.GroupRunner(config() if cfg is None else cfg, keys, screen, log=lines.append if log else None,
                        clock=clock, sleep=clock.sleep, **options)
    return run, keys, screen, clock, lines


def battle(hp=1.0, mp=1.0):
    return F.draw_bars(bar(), hp, mp)


class Files(unittest.TestCase):
    def test_load(self):
        name = next(name for name, code in CLASS_BY_NAME.items() if code == "STRIKER")
        data = {"连招": {"steps": [{"key": "A", "dir": "LEFT"}]}, "loop": {"attack_cycle": ["连招"]},
                "_profiles": {"daily": {"loop": {"attack_cycle": []}}}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"{name}.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            cfg = G.load(path)
            self.assertEqual(cfg["_class_code"], "STRIKER")
            self.assertEqual(cfg["loop"], {"attack_cycle": ["连招"]})
            self.assertEqual(cfg["连招"], {"steps": [{"key": "A"}]})
            self.assertEqual(G.load(str(path), "daily")["loop"], {"attack_cycle": []})
            other = Path(folder) / "不是角色.json"
            other.write_text("{}", encoding="utf-8")
            self.assertEqual(G.load(other)["_class_code"], "")
            self.assertEqual(G.load(Path(folder) / "没有.json"), {})
            self.assertEqual(G.load(folder), {})

    def test_is_group(self):
        self.assertTrue(G.is_group("a", {"steps": []}))
        self.assertTrue(G.is_group("a", {"keys": []}))
        self.assertTrue(G.is_group("a", {"steps": "写错了", "keys": ["A"]}))
        self.assertFalse(G.is_group("_说明", {"steps": []}))
        self.assertFalse(G.is_group("a", {"steps": "步骤列表"}))
        self.assertFalse(G.is_group("a", {"gap": 1}))
        self.assertFalse(G.is_group("a", ["A"]))
        self.assertFalse(G.is_group("a", "A"))

    def test_steps(self):
        raw = {"steps": ["A", {"key": "S", "dir": "UP"}, {"key": 3}, 5, {"k": 1}, None]}
        steps = G.steps_of(raw)
        self.assertEqual(steps, [{"key": "A"}, {"key": "S", "dir": "UP"}])
        self.assertIsNot(steps[1], raw["steps"][1])
        self.assertEqual(G.steps_of({"keys": ["A", 3, {"key": "S"}, None, ["D"]]}), [{"key": "A"}])
        self.assertEqual(G.steps_of({"steps": "x", "keys": ["A"]}), [{"key": "A"}])
        self.assertEqual(G.steps_of({"steps": [], "keys": ["A"]}), [])
        self.assertEqual(G.steps_of({}), [])
        self.assertEqual(G.steps_of({"keys": None}), [])

    def test_constants(self):
        self.assertEqual(G.MIN_KEY_GAP, 0.03)
        self.assertEqual(G.OPENING_NAMES, ("open_buff", "form"))
        self.assertEqual(G.DIR_KEYS, ("UP", "DOWN", "LEFT", "RIGHT"))


class Casting(unittest.TestCase):
    def test_skills_are_pressed_in_order_on_their_keys(self):
        run, keys, _screen, clock, _lines = runner()
        self.assertEqual(run.run("连招"), 2)
        self.assertEqual(keys.events, [("tap", "Q", 0.0), ("tap", "W", 0.3)])     # 没分档的技能按完等 0.3 秒
        self.assertEqual(run.sent, ["Q", "W"])
        self.assertAlmostEqual(clock.now, 100.6, places=6)

    def test_speed_tier_decides_the_wait(self):
        run, keys, _screen, clock, _lines = runner(config(_speeds={S1: 3, S2: 0}))
        run.run("连招")
        self.assertEqual(keys.events, [("tap", "Q", 0.0), ("tap", "W", 0.8)])
        self.assertAlmostEqual(clock.now, 101.0, places=6)

    def test_wait_is_never_shorter_than_003(self):
        run, keys, _screen, clock, _lines = runner(config(_seconds=[0.0, 0.01, 0.5, 0.8, 1.2]))
        run.run("连招")
        self.assertEqual(keys.events, [("tap", "Q", 0.0), ("tap", "W", 0.03)])
        self.assertAlmostEqual(clock.now, 100.06, places=6)

    def test_plain_key_steps(self):
        run, keys, _screen, _clock, _lines = runner(config(键=dict(steps=["A", {"key": "SPACE"}, {"key": "不是键"}])))
        self.assertEqual(run.run("键"), 2)
        self.assertEqual(keys.keys(), [("tap", "A"), ("tap", "SPACE")])

    def test_skill_that_is_not_on_the_bar_is_skipped_without_waiting(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": MISSING}, {"key": S2}])))
        self.assertEqual(run.run("连招"), 1)
        self.assertEqual(keys.events, [("tap", "W", 0.0)])
        self.assertAlmostEqual(clock.now, 100.3, places=6)

    def test_skill_on_cooldown_is_skipped(self):
        run, keys, screen, clock, _lines = runner()
        run.bar.resolve(S1)
        screen.frame = bar(dark=[S1])
        clock.now += 0.1
        self.assertEqual(run.run("连招"), 1)
        self.assertEqual(keys.keys(), [("tap", "W")])

    def test_nothing_ready_presses_nothing(self):
        cfg = config(连招=dict(steps=[{"key": S1, "dir": "DOWN"}], hold_dir=True, cooldown=5))
        run, keys, screen, clock, _lines = runner(cfg)
        run.bar.resolve(S1)
        screen.frame = bar(dark=[S1])
        clock.now += 0.1
        self.assertEqual(run.run("连招", "RIGHT"), 0)
        self.assertEqual(keys.events, [])                                     # 方向键也不碰
        self.assertTrue(run.is_ready("连招"))                                  # 没放出去不进冷却

    def test_skipped_skill_does_not_touch_the_direction_key_either(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": MISSING, "dir": "DOWN"}, {"key": S2}])))
        run.run("连招")
        self.assertEqual(keys.events, [("tap", "W", 0.0)])

    def test_keys_come_from_the_layout(self):
        layout = G.skillbar.Layout(("NUM7", "W"), ())
        run, keys, _screen, _clock, _lines = runner(layout=layout)
        run.run("连招")
        self.assertEqual(keys.keys(), [("tap", "NUMPAD_7"), ("tap", "W")])

    def test_plain_keys_do_not_read_the_bar(self):
        run, keys, screen, clock, _lines = runner(config(键=dict(steps=["A", "S"])))
        self.assertEqual(run.run("键"), 2)
        run.wait(0.5)
        self.assertEqual(screen.shots, 0)                                     # 还没有要盯的技能，等的时候不截图
        self.assertAlmostEqual(clock.now, 101.1, places=6)

    def test_unknown_group(self):
        run, _keys, _screen, _clock, _lines = runner()
        with self.assertRaises(KeyError):
            run.run("没有这个组")
        self.assertFalse(run.has("没有这个组"))
        self.assertTrue(run.has("连招"))
        self.assertFalse(run.has(None))

    def test_empty_group(self):
        for code in ("STRIKER", ""):
            run, keys, screen, _clock, _lines = runner(config(_class_code=code, 空=dict(steps=[], hold_dir=True)))
            self.assertEqual(run.run("空", "RIGHT"), 0)
            self.assertEqual((keys.events, screen.shots), ([], 0))

    def test_sent_keys_are_those_of_the_last_run(self):
        run, _keys, _screen, clock, _lines = runner(config(键=dict(steps=["A"])))
        run.run("连招")
        run.run("键")
        self.assertEqual(run.sent, ["A"])
        run.run("连招")                                                        # 刚放过，都放不出来
        self.assertEqual(run.sent, [])

    def test_failed_key_is_not_counted_but_still_waited_for(self):
        run, keys, _screen, clock, _lines = runner()
        keys.fail.add(("tap", "Q"))
        self.assertEqual(run.run("连招"), 1)
        self.assertEqual(run.sent, ["W"])
        self.assertEqual(run.bar.guards.keys(), {("top", 1)})
        self.assertAlmostEqual(clock.now, 100.6, places=6)

    def test_log(self):
        run, _keys, _screen, _clock, lines = runner(config(连招=dict(steps=[{"key": S1}, {"key": S2}], cooldown=8)), log=True)
        run.run("连招")
        self.assertEqual(lines, ["  [技能] 连招  Q → W"])
        run.run("连招")
        self.assertEqual(lines[1:], ["    [cd] 连招 还要 8.0s"])

    def test_nothing_is_logged_when_nothing_was_pressed(self):
        run, _keys, _screen, _clock, lines = runner(config(连招=dict(steps=[{"key": MISSING}])), log=True)
        run.run("连招")
        self.assertEqual(lines, [])
        run, keys, _screen, _clock, lines = runner(config(键=dict(steps=["A"], cooldown=8)), log=True)
        keys.fail.add(("tap", "A"))
        self.assertEqual(run.run("键"), 0)                                     # 键没发出去
        self.assertEqual(lines, [])
        self.assertTrue(run.is_ready("键"))                                    # 也不进冷却

    def test_without_a_class_only_plain_keys_work(self):
        cfg = config(_class_code="", 混合=dict(steps=["A", {"key": S1}, "S"]))
        run, keys, screen, clock, _lines = runner(cfg)
        self.assertIsNone(run.bar)
        self.assertEqual(run.run("混合"), 2)
        self.assertEqual(keys.events, [("tap", "A", 0.0), ("tap", "S", 0.3)])
        self.assertEqual(screen.shots, 0)
        run.wait(0.25)
        self.assertAlmostEqual(clock.now, 100.85, places=6)


class BreakingFree(unittest.TestCase):
    """被怪连着打：用强制打断。"""

    def make(self, name="强制打断"):
        run, keys, screen, clock, lines = runner(log=True)
        run.run("连招")
        run.bar.slots[name] = ("top", 9)
        run.bar.base[("top", 9)] = 1.0
        run.bar.guards.clear()
        run.bar.sample_at = 0.0
        keys.events.clear()
        run.stagger.caught = lambda now: now >= run.stagger.rest
        return run, keys, clock, lines

    def test_before_the_next_skill(self):
        run, keys, _clock, lines = self.make()
        run.run("连招")
        key = run.layout.key(9, True)
        self.assertEqual(keys.keys()[0], ("tap", key))
        self.assertEqual(keys.keys().count(("tap", key)), 1)                # 刚用过，不连着按
        self.assertTrue(any("[挣脱]" in line for line in lines))
        self.assertIn(("top", 9), run.bar.guards)

    def test_not_while_it_is_saved_for_the_ultimate(self):
        """留着给五大用的时候，被控住也不拿去挣脱，知道动不了也一样；放完五大就又可以了（用户 2026-12-27）。"""
        run, keys, _clock, _lines = self.make()
        run.bar.reserved = {"强制打断"}
        self.assertFalse(run.break_free() or run.break_free(sure=True))
        self.assertEqual(keys.events, [])
        run.bar.reserved = set()
        self.assertTrue(run.break_free())

    def test_still_cooling(self):
        run, keys, clock, _lines = self.make()
        run.bar.guards[("top", 9)] = G.CastGuard(clock.now)
        self.assertFalse(run.break_free())
        self.assertEqual(keys.events, [])

    def test_not_on_this_page(self):
        run, keys, clock, lines = self.make("别的")
        for _ in range(3):
            self.assertFalse(run.break_free())
            clock.now += 5
        self.assertEqual(sum("[挣脱]" in line for line in lines), 1)

    def test_not_beaten(self):
        run, keys, _clock, _lines = self.make()
        run.stagger.caught = lambda now: False
        self.assertFalse(run.break_free())


class IdleKeys(unittest.TestCase):
    """整场都亮着、又没编进释放策略的技能。"""

    def make(self, **extra):
        run, _keys, _screen, clock, _lines = runner(config(别的={"steps": [{"key": S3}]}, loop={"attack_cycle": ["连招"]}, **extra))
        run.run("连招")
        for slot in run.bar.slots.values():
            run.bar.lit[slot] = [200, 200]
        return run, clock

    def test_only_what_no_group_in_use_asks_for(self):
        run, clock = self.make()
        self.assertEqual(run.idle_keys(), ["E", "R", "T", "G", "1", "2"])       # 编了组但没放进循环的也算
        self.assertGreater(clock.now, run.cast_at)
        self.assertGreater(run.cast_at, 99.0)

    def test_groups_used_elsewhere(self):
        for extra in (dict(triggers=[{"when": "hp_below", "group": "别的"}]), dict(open_buff={"group": "别的"})):
            self.assertNotIn("E", self.make(**extra)[0].idle_keys())
        run, _clock = self.make()
        run.loop_cfg["priority"] = {"group": "别的", "enabled": True}
        self.assertNotIn("E", run.idle_keys())

    def test_dark_part_of_the_time_or_hardly_seen(self):
        run, _clock = self.make()
        run.bar.lit[run.bar.slots[S3]] = [180, 200]
        run.bar.lit[run.bar.slots[NAMES[3]]] = [100, 100]
        self.assertEqual(run.idle_keys(), ["T", "G", "1", "2"])

    def test_unknown_class(self):
        self.assertEqual(runner(config(_class_code=""))[0].idle_keys(), [])


class Cooldown(unittest.TestCase):
    def cfg(self, cooldown):
        return config(键=dict(steps=["A"], cooldown=cooldown))

    def test_group_waits_for_its_cooldown(self):
        run, keys, _screen, clock, _lines = runner(self.cfg(5))
        self.assertEqual(run.run("键"), 1)
        self.assertFalse(run.is_ready("键"))
        self.assertAlmostEqual(run.remaining("键"), 5.0, places=6)            # 从放完那一刻算
        self.assertEqual(run.run("键"), 0)
        clock.now = 105.29
        self.assertEqual(run.run("键"), 0)
        clock.now = 100.0 + 0.3 + 5                                           # 正好到时间
        self.assertTrue(run.is_ready("键"))
        self.assertEqual(run.run("键"), 1)

    def test_force_ignores_the_cooldown(self):
        run, _keys, _screen, _clock, _lines = runner(self.cfg(5))
        run.run("键")
        self.assertEqual(run.run("键", force=True), 1)

    def test_no_cooldown(self):
        for value in (0, -3, "乱写", None):
            run, _keys, _screen, _clock, _lines = runner(self.cfg(value))
            self.assertEqual(run.cooldown("键"), 0.0, value)
            run.run("键")
            self.assertTrue(run.is_ready("键"))
            self.assertEqual(run.remaining("键"), 0.0)
        run, _keys, _screen, _clock, _lines = runner(self.cfg("2.5"))
        self.assertEqual(run.cooldown("键"), 2.5)
        run, _keys, _screen, _clock, _lines = runner()
        self.assertEqual(run.cooldown("连招"), 0.0)


class CastsAndHolds(unittest.TestCase):
    def test_several_casts(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "casts": 3}])))
        self.assertEqual(run.run("连招"), 3)
        self.assertEqual(keys.events, [("tap", "Q", 0.0), ("tap", "Q", 0.3), ("tap", "Q", 0.6)])
        self.assertEqual(run.bar.guards[("top", 0)].start, 100.0)             # 只在第一下登记

    def test_just_cast_skill_is_not_cast_again_until_its_cooldown_is_over(self):
        run, keys, _screen, clock, _lines = runner()
        run.run("连招")
        self.assertEqual(run.run("连招"), 0)
        clock.now += 1.2                                                      # 一直亮着：亮满 1 秒算转完了
        self.assertEqual(run.run("连招"), 2)

    def test_same_skill_twice_in_one_group(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1}, {"key": S2}, {"key": S1}])))
        self.assertEqual(run.run("连招"), 2)                                   # 第二次还在冷却，跳过
        self.assertEqual(keys.keys(), [("tap", "Q"), ("tap", "W")])

    def test_skill_whose_cooldown_was_reset_by_another_can_be_cast_again(self):
        run, keys, screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1}, {"key": S2}, {"key": S1}])))
        # 第一下放出去后它变暗；放了第二个技能以后它又亮了（冷却被重置）
        run.before_key = lambda: setattr(screen, "frame", bar(dark=[S1]) if not keys.events else bar())
        self.assertEqual(run.run("连招"), 3)
        self.assertEqual(keys.keys(), [("tap", "Q"), ("tap", "W"), ("tap", "Q")])

    def test_repeating_a_skill_with_nothing_cast_in_between_does_not_wait_for_a_reset(self):
        run, keys, screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1}, {"key": S1}])))
        run.before_key = lambda: setattr(screen, "frame", bar(dark=[S1]))
        self.assertEqual(run.run("连招"), 1)
        self.assertAlmostEqual(clock.now, 100.3, places=6)

    def test_hold(self):
        run, keys, _screen, clock, lines = runner(config(连招=dict(steps=[{"key": S1, "hold_seconds": 0.5}])), log=True)
        self.assertEqual(run.run("连招"), 1)
        self.assertEqual(keys.events, [("down", "Q", 0.0), ("up", "Q", 0.5)])
        self.assertEqual(lines[0], "  [长按] Q 0.5 秒")
        self.assertAlmostEqual(clock.now, 100.8, places=6)

    def test_hold_keeps_checking_every_012(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "hold_seconds": 0.5}])))
        calls = []
        run.before_key = lambda: calls.append(round(clock.now - 100.0, 3))
        run.run("连招")
        self.assertEqual(calls, [0.0, 0.12, 0.24, 0.36, 0.48])                # 发键前一次，按住期间每 0.12 秒一次
        self.assertEqual(keys.events, [("down", "Q", 0.0), ("up", "Q", 0.5)])

    def test_hold_releases_the_key_when_the_check_raises(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "hold_seconds": 0.5}])))
        calls = []

        def check():
            calls.append(1)
            if len(calls) == 3:
                raise RuntimeError("停")

        run.before_key = check
        with self.assertRaises(RuntimeError):
            run.run("连招")
        self.assertEqual(keys.keys(), [("down", "Q"), ("up", "Q")])

    def test_hold_that_cannot_be_pressed_or_released(self):
        cfg = config(连招=dict(steps=[{"key": S1, "hold_seconds": 0.5}, {"key": S2, "hold_seconds": 0.5}]))
        run, keys, _screen, clock, _lines = runner(cfg)
        keys.fail |= {("down", "Q"), ("up", "W")}
        self.assertEqual(run.run("连招"), 0)
        self.assertEqual(keys.events, [("down", "Q", 0.0), ("down", "W", 0.3), ("up", "W", 0.8)])   # 按不下去就不等那 0.5 秒

    def test_check_before_every_key(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "casts": 2}, {"key": MISSING}, "A"])))
        calls = []
        run.before_key = lambda: calls.append(len(keys.events))
        run.run("连招")
        self.assertEqual(calls, [0, 1, 2])

    def test_casts_stop_when_the_bar_can_no_longer_be_read(self):
        run, keys, screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "casts": 5}])))
        run.before_key = lambda: setattr(screen, "frame", None) if len(keys.events) == 2 else None
        self.assertEqual(run.run("连招"), 3)                                   # 第三下已经在发了；它之后的等待里读不到技能栏，后面两下不按


class Directions(unittest.TestCase):
    def test_step_with_a_direction(self):
        run, keys, _screen, clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "dir": "DOWN"}, {"key": S2}])))
        self.assertEqual(run.run("连招"), 2)
        self.assertEqual(keys.events, [("down", "DOWN", 0.0), ("tap", "Q", 0.03), ("up", "DOWN", 0.33), ("tap", "W", 0.33)])

    def test_left_and_right_on_a_step_are_ignored(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "dir": "LEFT"}])))
        run.run("连招")
        self.assertEqual(keys.keys(), [("tap", "Q")])

    def test_check_before_the_direction_key(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "dir": "UP"}])))
        calls = []
        run.before_key = lambda: calls.append(len(keys.events))
        run.run("连招")
        self.assertEqual(calls, [0, 1])

    def test_direction_key_is_released_when_the_step_fails(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1, "dir": "UP"}])))
        run.before_key = lambda: (_ for _ in ()).throw(RuntimeError("停")) if keys.events else None
        with self.assertRaises(RuntimeError):
            run.run("连招")
        self.assertEqual(keys.keys(), [("down", "UP"), ("up", "UP")])

    def test_group_held_towards_the_given_direction(self):
        run, keys, _screen, _clock, _lines = runner(config(连招=dict(steps=[{"key": S1}, {"key": S2}], hold_dir=True)))
        run.run("连招", "RIGHT")
        self.assertEqual(keys.events, [("down", "RIGHT", 0.0), ("tap", "Q", 0.03), ("tap", "W", 0.33), ("up", "RIGHT", 0.63)])

    def test_no_direction_key_without_hold_dir_or_direction(self):
        for cfg, direction in ((config(), "RIGHT"), (config(连招=dict(steps=[{"key": S1}], hold_dir=True)), None),
                               (config(连招=dict(steps=[{"key": S1}], hold_dir=True)), "右")):
            run, keys, _screen, _clock, _lines = runner(cfg)
            run.run("连招", direction)
            self.assertEqual({action for action, _key in keys.keys()}, {"tap"})

    def test_step_direction_takes_over_and_gives_back(self):
        cfg = config(连招=dict(steps=[{"key": S1, "dir": "DOWN"}, {"key": S2}], hold_dir=True))
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("up", "RIGHT"), ("down", "DOWN"), ("tap", "Q"), ("up", "DOWN"),
                                       ("down", "RIGHT"), ("tap", "W"), ("up", "RIGHT")])

    def test_step_direction_already_held_by_the_group(self):
        cfg = config(连招=dict(steps=[{"key": S1, "dir": "DOWN"}], hold_dir=True))
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.run("连招", "DOWN")
        self.assertEqual(keys.keys(), [("down", "DOWN"), ("tap", "Q"), ("up", "DOWN")])

    def test_direction_key_that_is_already_held_is_left_alone(self):
        cfg = config(连招=dict(steps=[{"key": S1}], hold_dir=True))
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.start_walk("RIGHT")
        keys.events.clear()
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("tap", "Q")])                          # 再按一次、松一次会把跑步打断
        self.assertEqual(run.running(), "RIGHT")

    def test_other_direction_while_one_is_held(self):
        cfg = config(连招=dict(steps=[{"key": S1}], hold_dir=True))
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.start_walk("RIGHT")
        keys.events.clear()
        run.run("连招", "LEFT")
        self.assertEqual(keys.keys(), [("down", "LEFT"), ("tap", "Q"), ("up", "LEFT")])
        self.assertEqual(run.running(), "RIGHT")

    def test_repeat(self):
        run, keys, _screen, _clock, _lines = runner(config(键=dict(steps=["A", "S"], repeat=2, hold_dir=True)))
        self.assertEqual(run.run("键", "LEFT"), 4)
        self.assertEqual(keys.keys(), [("down", "LEFT"), ("tap", "A"), ("tap", "S"), ("up", "LEFT")] * 2)
        run, keys, _screen, _clock, _lines = runner(config(键=dict(steps=["A"], repeat=0)))
        self.assertEqual(run.run("键"), 1)


class OldFiles(unittest.TestCase):
    def cfg(self, **group):
        return {"_class_code": "STRIKER", "键": {"steps": ["A", "S"], **group}}

    def test_group_gap(self):
        run, keys, _screen, clock, _lines = runner(self.cfg(gap=0.5))
        run.run("键")
        self.assertEqual(keys.events, [("tap", "A", 0.0), ("tap", "S", 0.5)])
        self.assertAlmostEqual(clock.now, 101.0, places=6)

    def test_default_and_smallest_gap(self):
        run, keys, _screen, _clock, _lines = runner(self.cfg())
        run.run("键")
        self.assertEqual(keys.events[1], ("tap", "S", 0.16))
        run, keys, _screen, _clock, _lines = runner(self.cfg(gap=0.001))
        run.run("键")
        self.assertEqual(keys.events[1], ("tap", "S", 0.03))

    def test_wait_after_a_step(self):
        cfg = {"_class_code": "STRIKER", "键": {"steps": [{"key": "A", "after": 0.4}, {"key": "S", "after": 0.001},
                                                         {"key": "D", "after": -1}, "F"], "gap": 0.2}}
        run, keys, _screen, clock, _lines = runner(cfg)
        run.run("键")
        self.assertEqual(keys.events, [("tap", "A", 0.0), ("tap", "S", 0.6), ("tap", "D", 0.83), ("tap", "F", 1.03)])

    def test_new_files_ignore_gap_and_after(self):
        run, keys, _screen, _clock, _lines = runner(config(键=dict(steps=[{"key": "A", "after": 0.4}, "S"], gap=0.7)))
        run.run("键")
        self.assertEqual(keys.events, [("tap", "A", 0.0), ("tap", "S", 0.3)])


class Walking(unittest.TestCase):
    def test_start_and_stop(self):
        run, keys, _screen, clock, _lines = runner()
        self.assertTrue(run.start_walk("RIGHT"))
        self.assertEqual(keys.events, [("down", "RIGHT", 0.0)])
        self.assertAlmostEqual(clock.now, 100.05, places=6)
        self.assertEqual(run.running(), "RIGHT")
        self.assertTrue(run.start_walk("RIGHT"))                              # 已经按着：什么都不做
        self.assertEqual(len(keys.events), 1)
        self.assertTrue(run.start_walk("LEFT"))
        self.assertEqual(keys.keys()[1:], [("up", "RIGHT"), ("down", "LEFT")])
        run.stop_run()
        self.assertEqual(keys.keys()[3:], [("up", "LEFT")])
        self.assertIsNone(run.running())
        run.stop_run()
        self.assertEqual(len(keys.events), 4)

    def test_bad_direction_and_failed_key(self):
        run, keys, _screen, clock, _lines = runner()
        self.assertFalse(run.start_walk("右"))
        self.assertFalse(run.start_walk(None))
        keys.fail.add(("down", "LEFT"))
        self.assertFalse(run.start_walk("LEFT"))
        self.assertIsNone(run.running())
        self.assertEqual(clock.now, 100.0)

    def test_wall_is_told(self):
        run, keys, _screen, clock, _lines = runner()
        run.wall = wall = Wall(clock)
        run.start_walk("RIGHT")
        self.assertEqual(wall.calls, ["pause", "resume"])                     # 先松开原来的（没有也告诉一声），再开始走
        run.start_walk("UP")
        self.assertEqual(wall.calls, ["pause", "resume", "pause"])            # 上下不算往前走
        run.stop_run()
        self.assertEqual(wall.calls[-1], "pause")

    def test_holding_position(self):
        run, keys, _screen, clock, _lines = runner()
        run.wall = wall = Wall(clock)
        wall.hold_position = True
        self.assertFalse(run.start_walk("RIGHT"))
        self.assertEqual((keys.events, wall.calls), ([], []))


class Leaning(unittest.TestCase):
    """上下方向键：和左右各管各的。"""

    def test_holds_until_told_otherwise(self):
        run, keys, _screen, _clock, _lines = runner()
        run.lean("UP")
        run.lean("UP")
        self.assertEqual(keys.keys(), [("down", "UP")])
        run.lean("DOWN")
        run.lean(None)
        run.lean(None)
        self.assertEqual(keys.keys()[1:], [("up", "UP"), ("down", "DOWN"), ("up", "DOWN")])

    def test_walking_and_leaning_do_not_disturb_each_other(self):
        run, keys, _screen, _clock, _lines = runner()
        run.start_walk("RIGHT")
        run.lean("UP")
        self.assertEqual(run.running(), "RIGHT")
        run.start_walk("LEFT")
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("down", "UP"), ("up", "RIGHT"), ("down", "LEFT")])
        run.stop_walk()
        self.assertEqual(keys.keys()[4:], [("up", "LEFT")])

    def test_running_is_a_double_tap(self):
        """上下跑：快速点一下，第二下按住。"""
        run, keys, _screen, clock, _lines = runner()
        before = clock.now
        run.lean("UP", run=True)
        run.lean("UP", run=True)
        self.assertEqual(keys.keys(), [("down", "UP"), ("up", "UP"), ("down", "UP")])
        self.assertAlmostEqual(clock.now - before, G.RUN_TAP + G.RUN_GAP)
        self.assertGreaterEqual(min(G.RUN_TAP, G.RUN_GAP), 0.03)            # 再短游戏就吃掉了
        run.lean(None)
        self.assertEqual(keys.keys()[3:], [("up", "UP")])

    def test_stop_lets_go_of_both(self):
        run, keys, _screen, _clock, _lines = runner()
        run.start_walk("RIGHT")
        run.lean("UP")
        run.stop_run()
        self.assertEqual(sorted(keys.keys()[2:]), [("up", "RIGHT"), ("up", "UP")])
        run.stop_run()
        self.assertEqual(len(keys.keys()), 4)

    def test_check_before_the_key(self):
        run, keys, _screen, _clock, _lines = runner()
        run.before_key = lambda: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            run.lean("UP")
        self.assertEqual(keys.keys(), [])


class InCombat(unittest.TestCase):
    def setup(self, cfg=None, direction="RIGHT"):
        cfg = cfg or config(连招=dict(steps=[{"key": S1}, {"key": S2}], hold_dir=True, cooldown=8))
        run, keys, screen, clock, lines = runner(cfg, log=True)
        run.wall = wall = Wall(clock, direction)
        return run, keys, screen, clock, lines, wall

    def test_walk_key_belongs_to_the_fight(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        self.assertEqual(run.run("连招", "RIGHT"), 2)
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("tap", "Q"), ("tap", "W")])   # 放完继续按着
        self.assertEqual(run.running(), "RIGHT")
        run.bar.guards.clear()
        run.run("连招", "RIGHT", force=True)
        self.assertEqual(keys.keys()[3:], [("tap", "Q"), ("tap", "W")])        # 不重复按方向键

    def test_direction_comes_from_the_wall(self):
        run, keys, _screen, _clock, _lines, wall = self.setup(direction="LEFT")
        run.run("连招", "RIGHT")                                               # 调用方说右，但这场战斗现在往左
        self.assertEqual(keys.keys()[0], ("down", "LEFT"))

    def test_frames_are_shown_to_the_wall_while_waiting(self):
        run, keys, screen, _clock, _lines, wall = self.setup()
        run.run("连招", "RIGHT")
        self.assertGreaterEqual(wall.calls.count("observe"), 8)               # 两次 0.3 秒的等待，每 0.05 秒一帧

    def test_turning_round(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        wall.turn_on = 2
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("tap", "Q"), ("up", "RIGHT"), ("down", "LEFT"), ("tap", "W")])
        self.assertEqual(run.running(), "LEFT")

    def test_leaving_the_fight_stops_the_group(self):
        run, keys, _screen, clock, lines, wall = self.setup()
        wall.combat_frame = lambda frame: False
        self.assertEqual(run.run("连招", "RIGHT"), 1)
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("tap", "Q")])
        self.assertTrue(run.is_ready("连招"))                                  # 不进冷却
        self.assertEqual(lines, [])
        self.assertNotIn("observe", wall.calls)
        self.assertLess(clock.now, 100.2)                                     # 不把剩下的等完

    def test_walking_first_stops_the_group(self):
        run, keys, _screen, clock, lines, wall = self.setup()
        original = wall.observe

        def observe(frame):
            wall.hold_fire = wall.calls.count("observe") >= 1                  # 第二次看画面时要先走再打
            return original(frame)
        wall.observe = observe
        self.assertEqual(run.run("连招", "RIGHT"), 1)
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("tap", "Q")])        # 方向键还按着
        self.assertTrue(run.is_ready("连招"))                                  # 不进冷却，走完再放剩下的
        self.assertIn("要先走位", lines[-1])

    def test_group_started_on_the_way_is_finished(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        wall.hold_fire = True                                                 # 赶路途中喝药
        self.assertEqual(run.run("连招", "RIGHT"), 2)

    def test_fight_check_waits_for_the_walls_own_schedule(self):
        run, keys, _screen, clock, _lines, wall = self.setup()
        seen = []
        wall.combat_frame = lambda frame: seen.append(round(clock.now - 100.0, 3)) or True
        wall.next_sample = 100.22
        run.run("连招", "RIGHT")
        self.assertEqual(seen[0], 0.25)
        self.assertEqual(run.run("连招", "RIGHT"), 0)                           # 正常放完：进了冷却

    def test_once_out_of_the_fight_it_stays_out(self):
        run, _keys, _screen, _clock, _lines, wall = self.setup()
        answers = [False, True]
        wall.combat_frame = lambda frame: answers.pop(0)
        hold = run._direction_keys("RIGHT")
        self.assertIs(hold.observe(bar()), False)
        self.assertIs(hold.observe(bar()), False)                             # 后来的画面又像战斗了也不算
        self.assertEqual(answers, [True])

    def test_several_casts_are_watched_only_after_the_last_one(self):
        cfg = config(连招=dict(steps=[{"key": S1, "casts": 3}], hold_dir=True))
        run, keys, _screen, clock, _lines, wall = self.setup(cfg)
        seen = []
        wall.combat_frame = lambda frame: seen.append(round(clock.now - 100.0, 3)) and False
        self.assertEqual(run.run("连招", "RIGHT"), 3)
        self.assertEqual([time for _action, _key, time in keys.events], [0.0, 0.05, 0.35, 0.65])
        self.assertGreaterEqual(seen[0], 0.65)                                # 连按完成之前不看要不要停
        self.assertEqual(len(seen), 1)

    def test_repeats_stop_too(self):
        cfg = config(键=dict(steps=["A"], hold_dir=True, repeat=3), 连招=dict(steps=[{"key": S1}]))
        run, keys, _screen, _clock, _lines, wall = self.setup(cfg)
        run.bar.resolve(S1)                                                   # 技能栏上有东西要读，等待时才有画面
        wall.combat_frame = lambda frame: False
        self.assertEqual(run.run("键", "RIGHT"), 1)

    def test_old_file_wait_after_a_step_is_watched_too(self):
        cfg = {"_class_code": "STRIKER", "键": {"steps": [{"key": "A", "after": 0.4}, "S"], "hold_dir": True},
               "连招": {"steps": [{"key": S1}]}}
        run, keys, _screen, clock, _lines, wall = self.setup(cfg)
        run.bar.resolve(S1)
        checks = []
        wall.combat_frame = lambda frame: checks.append(1) or len(checks) < 5
        self.assertEqual(run.run("键", "RIGHT"), 1)                             # 第 5 帧落在「按完后等」里
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("tap", "A")])

    def test_old_file_wait_after_a_step_is_at_least_003_while_walking(self):
        cfg = {"键": {"steps": [{"key": "A", "after": 0.001}, "S"], "hold_dir": True, "gap": 0.2}}
        run, keys, _screen, clock, _lines, wall = self.setup(cfg)
        wall.next_sample = 200.0
        run.run("键", "RIGHT")
        self.assertEqual(keys.events, [("down", "RIGHT", 0.0), ("tap", "A", 0.05), ("tap", "S", 0.28)])

    def test_group_that_stays_in_place_lets_go_of_the_walk_key(self):
        run, keys, _screen, _clock, _lines, wall = self.setup(config())
        run.start_walk("RIGHT")
        keys.events.clear()
        wall.calls.clear()
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("up", "RIGHT"), ("tap", "Q"), ("tap", "W")])
        self.assertEqual(wall.calls, ["pause"])                               # 原地放的组不看撞没撞墙
        self.assertIsNone(run.running())

    def test_group_on_cooldown_keeps_walking(self):
        run, keys, _screen, _clock, _lines, wall = self.setup(config(连招=dict(steps=[{"key": S1}], cooldown=8)))
        run.run("连招")
        run.start_walk("RIGHT")
        keys.events.clear()
        self.assertEqual(run.run("连招"), 0)
        self.assertEqual(keys.events, [])
        self.assertEqual(run.running(), "RIGHT")

    def test_vertical_direction_is_the_groups_own(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        run.start_walk("RIGHT")
        keys.events.clear()
        run.run("连招", "UP")
        self.assertEqual(keys.keys(), [("up", "RIGHT"), ("down", "UP"), ("tap", "Q"), ("tap", "W"), ("up", "UP")])
        self.assertNotIn("observe", wall.calls)

    def test_step_with_a_direction_while_walking(self):
        cfg = config(连招=dict(steps=[{"key": S1, "dir": "DOWN"}, {"key": S2}], hold_dir=True))
        run, keys, _screen, _clock, _lines, wall = self.setup(cfg)
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("down", "RIGHT"), ("up", "RIGHT"), ("down", "DOWN"), ("tap", "Q"), ("up", "DOWN"),
                                       ("down", "RIGHT"), ("tap", "W")])
        self.assertEqual(wall.calls.count("reset"), 1)                        # 按着下放出去的位移不算往前走不动
        self.assertLess(wall.calls.index("reset"), wall.calls.index("observe"))   # 带方向的那一步期间不看画面

    def test_holding_position_still_watches(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        wall.hold_position = True
        run.run("连招", "RIGHT")
        self.assertEqual(keys.keys(), [("tap", "Q"), ("tap", "W")])            # 站着不走
        self.assertIn("observe", wall.calls)

    def test_disabled_wall_is_not_shown_frames(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        wall.enabled = False
        wall.combat_frame = lambda frame: False
        self.assertEqual(run.run("连招", "RIGHT"), 2)
        self.assertEqual(keys.keys()[0], ("down", "RIGHT"))
        self.assertNotIn("observe", wall.calls)

    def test_not_watched_when_the_walk_key_could_not_be_pressed(self):
        run, keys, _screen, _clock, _lines, wall = self.setup()
        keys.fail.add(("down", "RIGHT"))
        run.run("连招", "RIGHT")
        self.assertNotIn("observe", wall.calls)

    def test_plain_keys_only_capture_when_the_wall_is_due(self):
        cfg = {"_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "键": {"steps": ["A", "S"], "hold_dir": True}}
        run, keys, screen, clock, _lines, wall = self.setup(cfg)
        wall.next_sample, wall.period = 100.1, 0.3
        self.assertEqual(run.run("键", "RIGHT"), 2)
        self.assertEqual(keys.events, [("down", "RIGHT", 0.0), ("tap", "A", 0.05), ("tap", "S", 0.35)])
        self.assertEqual((screen.shots, wall.times), (2, [0.1, 0.4]))
        self.assertAlmostEqual(clock.now, 100.65, places=6)

    def test_plain_keys_of_a_known_class_before_any_skill_is_tracked(self):
        cfg = config(键=dict(steps=["A", "S"], hold_dir=True))
        run, keys, screen, clock, _lines, wall = self.setup(cfg)
        wall.next_sample, wall.period = 100.1, 0.3
        run.run("键", "RIGHT")
        self.assertEqual((screen.shots, wall.times), (2, [0.1, 0.4]))          # 没有技能栏要读：同样只在该看的时候截图

    def test_wall_that_does_not_ask_for_a_later_frame(self):
        cfg = {"_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "键": {"steps": ["A", "S"], "hold_dir": True}}
        run, keys, screen, clock, _lines, wall = self.setup(cfg)             # next_sample 一直停在过去
        run.run("键", "RIGHT")
        self.assertEqual((screen.shots, wall.times), (2, [0.05, 0.35]))        # 每次等待看一帧，然后把剩下的等完
        self.assertAlmostEqual(clock.now, 100.65, places=6)

    def test_plain_keys_stop_when_the_fight_is_over(self):
        cfg = {"_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "键": {"steps": ["A", "S"], "hold_dir": True}}
        run, keys, screen, clock, _lines, wall = self.setup(cfg)
        wall.next_sample = 100.1
        wall.combat_frame = lambda frame: False
        self.assertEqual(run.run("键", "RIGHT"), 1)
        self.assertAlmostEqual(clock.now, 100.1, places=6)


class Opening(unittest.TestCase):
    def name(self, **extra):
        run, _keys, _screen, _clock, _lines = runner(config(**extra))
        return run.opening_name()

    def test_which_group(self):
        buff = {"steps": ["A"]}
        self.assertIsNone(self.name())
        self.assertEqual(self.name(open_buff={"enabled": True, "group": "连招"}), "连招")
        self.assertEqual(self.name(open_buff={"group": "连招"}), "连招")
        self.assertIsNone(self.name(open_buff={"enabled": False, "group": "连招"}))
        self.assertIsNone(self.name(open_buff={"enabled": True, "group": "没有"}))
        self.assertEqual(self.name(open_buff=buff), "open_buff")              # 老配置：这一段本身就是组
        self.assertEqual(self.name(open_buff={**buff, "group": "没有"}), "open_buff")
        self.assertEqual(self.name(open_buff={**buff, "group": 3}), "open_buff")
        self.assertEqual(self.name(open_buff={**buff, "group": ["连招"]}), "open_buff")
        self.assertIsNone(self.name(open_buff={**buff, "enabled": False}))
        self.assertEqual(self.name(form=buff), "form")
        self.assertEqual(self.name(form=buff, open_buff=buff), "open_buff")
        self.assertEqual(self.name(form=buff, open_buff={"enabled": True}), "form")
        self.assertIsNone(self.name(form={**buff, "enabled": False}))
        self.assertEqual(self.name(form=buff, open_buff="乱写"), "form")
        self.assertEqual(self.name(form=buff, open_buff={}), "form")

    def test_runs_once_whatever_the_cooldown(self):
        cfg = config(键=dict(steps=["A"], cooldown=30, hold_dir=True), open_buff={"enabled": True, "group": "键"})
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.run("键")
        self.assertEqual(run.run_opening("RIGHT"), 1)
        self.assertEqual(keys.keys()[1:], [("down", "RIGHT"), ("tap", "A"), ("up", "RIGHT")])

    def test_nothing_to_run(self):
        run, keys, _screen, _clock, _lines = runner()
        self.assertEqual(run.run_opening(), 0)
        self.assertEqual(keys.events, [])

    def test_skills_missing_from_the_bar_are_reported(self):
        cfg = config(开局=dict(steps=[{"key": S1}, {"key": MISSING}, "A"]), open_buff={"group": "开局"})
        run, _keys, _screen, _clock, lines = runner(cfg, log=True)
        self.assertEqual(run.run_opening(), 2)
        self.assertEqual(lines, ["  [技能] 开局  Q → A", f"  [开局] 技能栏未匹配「{MISSING}」，已跳过"])
        run, _keys, _screen, _clock, lines = runner(cfg)
        run.run_opening()
        self.assertEqual(lines, [])


class Priority(unittest.TestCase):
    def run_with(self, priority):
        return runner(config(键=dict(steps=["A"], cooldown=30), loop={"priority": priority}))

    def test_which(self):
        for priority in (None, "乱写", {"group": "键"}, {"enabled": False, "group": "键"}, {"enabled": True},
                         {"enabled": True, "group": "没有"}, {"enabled": True, "group": ""}):
            run, _keys, _screen, _clock, _lines = self.run_with(priority)
            self.assertIsNone(run.priority(), priority)
            self.assertEqual((run.priority_interval(), run.priority_due(), run.run_priority()), (0.0, False, 0))
        run, _keys, _screen, _clock, _lines = self.run_with({"enabled": True, "group": "键"})
        self.assertEqual(run.priority(), {"enabled": True, "group": "键"})

    def test_interval(self):
        for value, expected in ((3, 3.0), ("1.5", 1.5), (0.01, 0.1), (0, 2.0), (None, 2.0), ("乱写", 2.0), ([1], 2.0)):
            run, _keys, _screen, _clock, _lines = self.run_with({"enabled": True, "group": "键", "interval": value})
            self.assertEqual(run.priority_interval(), expected, value)
        run, _keys, _screen, _clock, _lines = self.run_with({"enabled": True, "group": "键"})
        self.assertEqual(run.priority_interval(), 2.0)

    def test_timed(self):
        run, keys, _screen, clock, _lines = self.run_with({"enabled": True, "group": "键", "interval": 3})
        self.assertTrue(run.priority_due())
        self.assertEqual(run.run_priority(), 1)
        self.assertFalse(run.priority_due())
        clock.now = 103.29
        self.assertFalse(run.priority_due())
        clock.now = 100.0 + 0.3 + 3                                           # 放完那一刻起正好 3 秒
        self.assertTrue(run.priority_due())
        self.assertEqual(run.run_priority(), 1)                               # 不管组自己的冷却

    def test_ready_mode_is_always_due(self):
        run, _keys, _screen, _clock, _lines = self.run_with({"enabled": True, "group": "键", "mode": "ready", "interval": 3})
        run.run_priority()
        self.assertTrue(run.priority_due())

    def test_nothing_pressed_means_try_again_next_time(self):
        cfg = config(loop={"priority": {"enabled": True, "group": "连招", "interval": 3}}, 连招=dict(steps=[{"key": MISSING}]))
        run, _keys, _screen, _clock, _lines = runner(cfg)
        self.assertEqual(run.run_priority(), 0)
        self.assertTrue(run.priority_due())

    def test_direction_is_passed_on(self):
        cfg = config(键=dict(steps=["A"], hold_dir=True), loop={"priority": {"enabled": True, "group": "键"}})
        run, keys, _screen, _clock, _lines = runner(cfg)
        run.run_priority("LEFT")
        self.assertEqual(keys.keys()[0], ("down", "LEFT"))


class Triggers(unittest.TestCase):
    HP = {"when": "hp_below", "threshold": 0.5, "group": "键"}
    MP = {"when": "mana_below", "threshold": 0.5, "group": "连招"}

    def run_with(self, *rules):
        return runner(config(键=dict(steps=["A"], cooldown=30, hold_dir=True), triggers=list(rules)))

    def test_active_rules(self):
        off, gone = {**self.HP, "enabled": False}, {**self.HP, "group": "没有"}
        run, _keys, _screen, _clock, _lines = self.run_with(self.HP, off, gone, "乱写", {"when": "hp_below"}, self.MP)
        self.assertEqual(run.triggers(), [self.HP, self.MP])
        run, _keys, _screen, _clock, _lines = runner()
        self.assertEqual(run.triggers(), [])
        self.assertEqual(run.ready_triggers(battle(0.2)), [])

    def test_rules_met_on_a_frame(self):
        run, _keys, _screen, _clock, _lines = self.run_with(self.HP, self.MP)
        self.assertEqual(run.ready_triggers(battle(0.2, 1.0)), [self.HP])
        self.assertEqual(run.ready_triggers(battle(1.0, 0.2)), [self.MP])
        self.assertEqual(run.ready_triggers(battle(0.2, 0.2)), [self.HP, self.MP])
        self.assertEqual(run.ready_triggers(battle(1.0, 1.0)), [])

    def test_not_a_battle_frame(self):
        run, _keys, _screen, _clock, _lines = self.run_with(self.HP, self.MP)
        self.assertEqual(run.ready_triggers(None), [])
        self.assertEqual(list(run.matching_rules(None, lambda: battle(0.2, 0.2))), [])
        self.assertEqual(run.ready_triggers(battle(None, 0.2)), [])            # 读不到生命条
        without_bar = F.draw_bars(F.blank(), 0.2, 0.2)                        # 没有技能栏
        self.assertEqual(run.ready_triggers(without_bar), [])
        few = F.draw_bars(F.draw_skill_bar(F.blank(), 0.1), 0.2, 0.2)
        self.assertEqual(run.ready_triggers(few), [self.HP, self.MP])          # 技能栏占比 0.1：算

    def test_only_low_health_counts_on_the_way(self):
        rules = [dict(when="mana_below", threshold=0.5, group="连招"), dict(when="hp_below", threshold=0.5, group="连招"),
                 dict(when="mana_or_hp_below", threshold=0.6, group="连招")]
        run, *_rest = runner(config(triggers=rules))
        self.assertEqual(run.healing_triggers(battle(hp=0.3, mp=0.2)), rules[1:])
        self.assertEqual(run.healing_triggers(battle(hp=0.55, mp=0.2)), rules[2:])
        self.assertEqual(run.healing_triggers(battle(hp=0.9, mp=0.2)), [])      # 只是没蓝：等打起来再回

    def test_broken_rule_does_not_stop_the_others(self):
        broken = {**self.HP, "threshold": "乱写"}
        run, _keys, _screen, _clock, _lines = self.run_with(broken, self.MP)
        self.assertEqual(run.ready_triggers(battle(0.2, 0.2)), [self.MP])

    def test_later_rules_are_judged_on_a_fresh_frame(self):
        run, _keys, _screen, _clock, _lines = self.run_with(self.HP, self.MP)
        shots = []

        def capture():
            shots.append(1)
            return battle(0.2, 0.2)

        self.assertEqual(list(run.matching_rules(battle(0.2, 1.0), capture)), [self.HP, self.MP])
        self.assertEqual(len(shots), 1)                                       # 最后一条之后不用再截
        self.assertEqual(list(run.matching_rules(battle(1.0, 0.2), capture)), [self.MP])
        self.assertEqual(len(shots), 1)
        self.assertEqual(list(run.matching_rules(battle(0.2, 0.2), lambda: battle(1.0, 1.0))), [self.HP])

    def test_running_a_rule_respects_the_cooldown(self):
        run, keys, _screen, _clock, _lines = self.run_with(self.HP)
        self.assertEqual(run.run_triggered(self.HP, "LEFT"), 1)
        self.assertEqual(keys.keys(), [("down", "LEFT"), ("tap", "A"), ("up", "LEFT")])
        self.assertEqual(run.run_triggered(self.HP), 0)
        self.assertEqual(run.run_triggered({"group": "没有"}), 0)
        self.assertEqual(run.run_triggered({}), 0)


class Settings(unittest.TestCase):
    def test_stuck_settings_come_from_the_loop(self):
        run, _keys, _screen, _clock, _lines = runner(config(loop={"stuck": {"metric": "median", "floor": 7, "enabled": False}}))
        settings = run.stuck_settings()
        self.assertEqual((settings["floor"], settings["enabled"], settings["ratio"]), (7.0, False, 0.5))
        run, _keys, _screen, _clock, _lines = runner()
        self.assertEqual((run.stuck_settings()["floor"], run.loop_cfg), (5.0, {}))

    def test_groups_are_the_top_level_entries_with_steps(self):
        cfg = config(_说明={"steps": []}, loop={"attack_cycle": []}, open_buff={"enabled": True}, 键={"keys": ["A"]})
        run, _keys, _screen, _clock, _lines = runner(cfg)
        self.assertEqual(sorted(run.groups), ["连招", "键"])
        self.assertEqual(run.group("键"), {"keys": ["A"]})


if __name__ == "__main__":
    unittest.main()
