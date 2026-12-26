import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.combat import groups as G  # noqa: E402
from anna.combat import strong as S  # noqa: E402
from anna.vision import moon as M  # noqa: E402
from anna.vision.skillbar import Layout  # noqa: E402

SILVER, GOLDEN = (214, 215, 214), (57, 219, 240)


def ground(seed=0, wall=140):
    """深灰的地、浅一点的墙。"""
    rng = np.random.default_rng(seed)
    frame = np.full((720, 1280, 3), (96, 88, 84), np.uint8)
    frame[:420] = wall
    return cv2.add(frame, rng.integers(0, 12, frame.shape, dtype=np.uint8))


def sign(frame, at, moon=False, big=False, small=False):
    """画上月亮和星星，外面一圈是暗边。"""
    parts, whole, _ring = M._shapes()
    x, y = at
    area = frame[y:y + whole.shape[0], x:x + whole.shape[1]]
    area[cv2.dilate(whole, np.ones((7, 7), np.uint8)) > 0] = 50
    for part, lit in zip(parts, (moon, big, small)):
        area[part] = GOLDEN if lit else SILVER
    return frame


class Seeing(unittest.TestCase):
    def test_every_state_anywhere(self):
        """玩家能把它拖到任何地方。"""
        for index, at in enumerate(((66, 432), (63, 281), (900, 60), (1140, 600))):
            for lit in ((False, False, False), (True, False, False), (False, True, False), (True, True, False), (False, True, True)):
                frame = sign(ground(index), at, *lit)
                found = M.find(frame)
                self.assertTrue(found and max(abs(found[0] - at[0]), abs(found[1] - at[1])) <= 1, (at, found))
                self.assertEqual(M.look(frame, found), M.Sign(*lit))

    def test_in_front_of_a_white_wall(self):
        """白墙前面不好找，但是已经知道在哪了就照样看得清。"""
        self.assertEqual(M.look(sign(ground(wall=190), (63, 281), False, True, True), (63, 281)), M.Sign(False, True, True))
        self.assertIsNone(M.look(ground(wall=190), (63, 281)))

    def test_full_and_empty(self):
        self.assertTrue(M.Sign(False, True, True).full and M.Sign(True, False, False).empty)
        for other in (M.Sign(True, True, False), M.Sign(True, None, True), M.Sign(None, None, None)):
            self.assertFalse(other.full or other.empty)

    def test_not_there(self):
        self.assertIsNone(M.find(ground()))
        self.assertIsNone(M.look(ground(), (66, 432)))
        self.assertIsNone(M.find(None))

    def test_covered(self):
        """大招的立绘盖住了：说不准，不是「没有星星」。"""
        frame = sign(ground(), (66, 432), False, True, True)
        frame[400:560, 40:220] = (200, 90, 40)
        self.assertIsNone(M.look(frame, (66, 432)))


class Field:
    """假的战斗：星星、按键、时间。强普要在上一个动作做完以后（`busy`）按才打得出来。"""

    def __init__(self, test, on=True, code=S.CODE, attack="X", at=(66, 432), after=None):
        self.now, self.stars, self.busy, self.at = 100.0, 2, 0.0, at
        self.events, self.lines, self.struck = [], [], []
        self.covered, self.when = False, []
        pad = types.SimpleNamespace(down=lambda key: self.events.append(("down", key)) or True, up=lambda key: self.events.append(("up", key)) or True, tap=self.tap)
        cfg = {"_class_code": code, S.SWITCH: on, **({S.AFTER: after} if after is not None else {}), "loop": {}, "组": {"steps": [{"key": "Q"}, {"key": "W"}], "hold_dir": True}}
        self.runner = G.GroupRunner(cfg, pad, lambda: None, layout=Layout(attack=attack), log=self.lines.append, clock=lambda: self.now, sleep=self.sleep)
        self.runner.wait = self.sleep
        self.runner.bar = None                              # 技能栏不在这里测
        self.wall = self.runner.wall = types.SimpleNamespace(direction="LEFT", hold_fire=False, hold_position=False, enabled=False, combat_frame=None, next_sample=0.0,
                                                             observe=lambda frame: False, pause=lambda: None, resume=lambda: None, reset=lambda: None)
        for name, fake in (("find", lambda frame: self.at), ("look", self.look)):
            patcher = mock.patch.object(S.moon, name, fake)
            patcher.start()
            test.addCleanup(patcher.stop)

    def look(self, frame, at):
        return None if self.covered or at != self.at else M.Sign(False, self.stars > 0, self.stars > 1)

    def sleep(self, seconds):
        end = self.now + seconds
        while self.now < end - 1e-9:
            self.now += min(0.05, end - self.now)
            self.runner.strong.look(None, self.now)

    def tap(self, key, hold_ms=30):
        self.events.append(("tap", key))
        self.when.append((key, self.now))
        if key == "X" and self.now >= self.busy and self.stars == 2:
            self.stars = 0
            self.struck.append(self.now)
        return True


class Striking(unittest.TestCase):
    def test_strikes_when_both_stars_are_lit(self):
        """方向键加普通攻击，朝着怪那边，打完两个键都松开。"""
        field = Field(self)
        self.assertFalse(field.runner.strong.strike())      # 还没看清
        field.sleep(0.2)
        self.assertTrue(field.runner.strong.strike())
        self.assertEqual(field.events, [("down", "LEFT"), ("tap", "X"), ("up", "LEFT")])
        self.assertIn("星星清零", field.lines[-1])
        self.assertFalse(field.runner.strong.strike())      # 没有星星了

    def test_waits_for_one_or_none(self):
        for stars in (0, 1):
            field = Field(self)
            field.stars = stars
            field.sleep(1)
            self.assertEqual((field.runner.strong.strike(), field.events), (False, []))

    def test_keeps_pressing_until_the_last_skill_is_over(self):
        """第二颗星亮的时候特殊技的动作还没做完，按了会被吃掉。"""
        field = Field(self)
        field.sleep(0.2)
        field.busy = field.now + 0.7
        self.assertTrue(field.runner.strong.strike())
        self.assertEqual(len(field.struck), 1)
        self.assertGreater(field.events.count(("tap", "X")), 2)

    def test_gives_up_for_a_while(self):
        field = Field(self)
        field.sleep(0.2)
        field.busy = field.now + 60
        started = field.now
        field.runner.strong.strike()
        self.assertLess(field.now - started, S.LONGEST + 0.5)
        self.assertFalse(field.runner.strong.strike())
        field.sleep(S.REST + 0.2)
        self.assertTrue(field.runner.strong.strike())

    def test_already_walking_that_way(self):
        """方向键本来就按着：不再按一次、松一次。"""
        field = Field(self)
        field.runner.start_walk("LEFT")
        field.sleep(0.2)
        before = len(field.events)
        field.runner.strong.strike()
        self.assertEqual(field.events[before:], [("tap", "X")])

    def test_before_the_skills_of_a_group(self):
        field = Field(self)
        field.sleep(0.2)
        field.runner.run("组", "LEFT")
        taps = [key for kind, key in field.events if kind == "tap"]
        self.assertEqual(taps, ["X", "Q", "W"])

    def test_time_for_the_blow_itself(self):
        """打出去以后留一段后摇再放技能，不然会被打断（用户 2026-12-24）。开关和秒数玩家自己定。"""
        for after, low, high in ((None, 0.5, 0.7), ({"on": True, "seconds": 1.2}, 1.2, 1.4), ({"on": False, "seconds": 1.2}, 0.0, 0.3), ({"on": True, "seconds": "x"}, 0.5, 0.7)):
            field = Field(self, after=after)
            field.sleep(0.2)
            field.runner.run("组", "LEFT")
            self.assertEqual([key for key, _at in field.when], ["X", "Q", "W"])
            gap = field.when[1][1] - field.struck[0]
            self.assertTrue(low <= gap <= high, (after, gap))

    def test_no_waiting_when_it_did_not_come_out(self):
        field = Field(self, after={"on": True, "seconds": 5.0})
        field.sleep(0.2)
        field.busy, started = field.now + 60, field.now
        field.runner.strong.strike()
        self.assertLess(field.now - started, S.LONGEST + 0.5)

    def test_not_while_walking_up_or_held(self):
        field = Field(self)
        field.sleep(0.2)
        field.wall.hold_fire = True
        self.assertFalse(field.runner.strong.strike())
        field.wall.hold_fire = False
        field.runner.stagger.caught = lambda now: True
        self.assertFalse(field.runner.strong.strike())
        field.runner.stagger.caught = lambda now: False
        field.runner.wall = None                            # 开局放 BUFF 的时候
        self.assertFalse(field.runner.strong.strike())

    def test_only_when_it_is_on(self):
        for field in (Field(self, on=False), Field(self, code="BEAST")):
            field.sleep(1)
            self.assertEqual((field.runner.strong.strike(), field.events), (False, []))

    def test_no_attack_key(self):
        """没填普通攻击键：说一次，不乱按。"""
        field = Field(self, attack="")
        field.sleep(1)
        for _ in range(3):
            self.assertFalse(field.runner.strong.strike())
        self.assertEqual((field.events, len([line for line in field.lines if "普通攻击键" in line])), ([], 1))

    def test_dragged_somewhere_else(self):
        """打着打着把它拖走了：过一会儿重新找。"""
        field = Field(self)
        field.stars = 1
        field.sleep(1)
        field.at, field.stars = (900, 60), 2
        field.sleep(S.MOVED + S.SEARCH + 0.5)
        self.assertTrue(field.runner.strong.strike())

    def test_covered_for_a_moment(self):
        field = Field(self)
        field.sleep(0.2)
        field.covered = True
        field.sleep(0.5)
        self.assertTrue(field.runner.strong.full)


if __name__ == "__main__":
    unittest.main()
