import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
from anna.combat import stagger as S  # noqa: E402

Q, W, E = ("top", 0), ("top", 1), ("top", 2)


class Beaten(unittest.TestCase):
    """帧就是血量：0 到 1。"""

    def setUp(self):
        patcher = mock.patch.object(S.hud, "hp_ratio", lambda frame: frame)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.one, self.now, self.hp, self.lit = S.Stagger(), 0.0, 1.0, {Q: True, W: True, E: True}

    def wait(self, seconds, lose=0.0):
        steps = round(seconds / 0.05)
        for _ in range(steps):
            self.now += 0.05
            self.hp -= lose / steps
            self.one.look(self.hp, self.lit, self.now)
        return self.one.caught(self.now)

    def press(self, slot, goes=False):
        self.one.pressed(slot, self.now)
        if goes:
            self.lit[slot] = False

    def test_two_presses_with_no_effect_while_losing_blood(self):
        self.press(Q)
        self.assertFalse(self.wait(0.5, lose=0.05))
        self.press(W)
        self.assertTrue(self.wait(0.5, lose=0.05))

    def test_unhurt(self):
        """没掉血：只是前一个技能的动作没做完，按键被吃掉了。"""
        for slot in (Q, W, E):
            self.press(slot)
            self.assertFalse(self.wait(0.5))

    def test_hurt_but_skills_still_go_off(self):
        for slot in (Q, W, E):
            self.press(slot, goes=True)
            self.assertFalse(self.wait(0.5, lose=0.1))
        self.lit = {Q: True, W: True, E: True}
        self.press(Q)
        self.wait(0.5, lose=0.05)
        self.press(W, goes=True)                                # 中间放出去过一个：从头数
        self.wait(0.5)
        self.press(E)
        self.assertFalse(self.wait(0.5, lose=0.05))

    def test_a_flurry_of_blows_needs_one_press(self):
        self.press(Q)
        self.assertTrue(self.wait(1.0, lose=0.2))

    def test_long_ago(self):
        self.press(Q)
        self.wait(0.5, lose=0.05)
        self.wait(4.0)
        self.press(W)
        self.assertFalse(self.wait(0.5, lose=0.05))

    def test_rests_after_breaking_free(self):
        self.press(Q)
        self.wait(0.5, lose=0.05)
        self.press(W)
        self.assertTrue(self.wait(0.5, lose=0.05))
        self.one.tried(self.now)
        self.press(Q)
        self.press(W)
        self.assertFalse(self.wait(1.0, lose=0.2))
        self.press(Q)
        self.press(W)
        self.assertTrue(self.wait(1.0, lose=0.2))


if __name__ == "__main__":
    unittest.main()
