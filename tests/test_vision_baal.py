import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.vision import baal as B  # noqa: E402
from anna.vision.templates import template  # noqa: E402


def hall(seed=0):
    """暗紫色的墙、灰色的地。"""
    rng = np.random.default_rng(seed)
    frame = np.full((720, 1280, 3), (48, 36, 60), np.uint8)
    cv2.ellipse(frame, (640, 520), (760, 190), 0, 0, 360, (118, 120, 126), -1)
    return cv2.add(frame, rng.integers(0, 9, frame.shape, dtype=np.uint8))


def stand(frame, x, foot, tint=(0, 0, 0)):
    """画一个他：一对角、浅色的肩、黑衣黑腿、紫红的衣摆。"""
    k = (0.4 * foot - 31) / 160
    at = lambda dx, up: (int(round(x + dx * k)), int(round(foot - up * k)))     # noqa: E731
    black, grey, cloth = (np.clip(np.add(colour, tint), 0, 255).tolist() for colour in ((22, 18, 20), (196, 196, 200), (170, 20, 165)))
    cv2.fillPoly(frame, [np.array([at(-14, 95), at(14, 95), at(40, 18), at(20, 6), at(-20, 6), at(-36, 20)])], cloth)
    for side in (-1, 1):
        cv2.line(frame, at(side * 7, 62), at(side * 13, 2), black, max(3, int(9 * k)))
        cv2.polylines(frame, [np.array([at(side * 5, 136), at(side * 15, 146), at(side * 9, 162)])], False, grey, max(2, int(4 * k)))
        cv2.line(frame, at(side * 17, 116), at(side * 27, 76), black, max(3, int(8 * k)))
        cv2.fillPoly(frame, [np.array([at(side * 4, 124), at(side * 26, 120), at(side * 22, 98), at(side * 6, 102)])], grey)
    cv2.fillPoly(frame, [np.array([at(-11, 118), at(11, 118), at(13, 58), at(-13, 58)])], black)
    cv2.circle(frame, at(0, 131), max(3, int(8 * k)), grey, -1)
    return frame


def health(frame, *parts, top=49, left=279):
    """屏幕顶上的血条。`parts` 是 (到哪为止, 颜色)，从左往右。"""
    guard = template("ui/boss_guard.png")
    frame[top:top + guard.shape[0], left:left + guard.shape[1]] = guard
    frame[top + 6:top + 22, left + 45:left + 677] = 20
    begin = 0
    for end, colour in parts:
        frame[top + 8:top + 20, left + 46 + int(begin * 630):left + 46 + int(end * 630)] = colour
        begin = end
    return frame


def countdown(frame, left):
    """中下方的倒计时条。"""
    face = template("ui/baal_gauge.png")
    frame[478:478 + face.shape[0], 486:486 + face.shape[1]] = face
    frame[500:512, 536:792] = 25
    frame[501:511, 539:539 + int(251 * left)] = (18, 20, 190)
    return frame


FACE_AT = 486, 478
YELLOW, RED, WHITE = (30, 190, 210), (5, 5, 150), (240, 240, 245)


class Finding(unittest.TestCase):
    def test_wherever_he_stands(self):
        for x, foot in ((300, 420), (700, 470), (930, 530)):
            spot = B.find(stand(hall(), x, foot))
            self.assertIsNotNone(spot, (x, foot))
            self.assertLess(abs(spot.x - x), 30, (x, foot, spot))
            self.assertLess(abs(spot.foot - foot), 45, (x, foot, spot))

    def test_dyed_dimmer_or_scaled(self):
        """减益会把他整个染上颜色；别人电脑上的画面偏暗、被放大过。"""
        for name, frame in (("青", stand(hall(), 700, 470, (60, 45, 0))), ("红", stand(hall(), 700, 470, (0, 0, 60))),
                            ("暗", cv2.convertScaleAbs(stand(hall(), 700, 470), alpha=0.85)),
                            ("糊", cv2.GaussianBlur(stand(hall(), 700, 470), (5, 5), 1))):
            spot = B.find(frame)
            self.assertIsNotNone(spot, name)
            self.assertLess(abs(spot.x - 700), 30, name)

    def test_nobody_there(self):
        self.assertIsNone(B.find(hall()))
        self.assertIsNone(B.find(np.zeros((720, 1280, 3), np.uint8)))
        self.assertIsNone(B.find(np.full((720, 1280, 3), 255, np.uint8)))

    def test_only_the_usual_size(self):
        self.assertIsNone(B.find(None))
        self.assertIsNone(B.find(np.zeros((1080, 1920, 3), np.uint8)))

    def test_not_through_a_portrait(self):
        """放大招时的立绘占满半边，从墙顶亮到地面。"""
        frame = stand(hall(), 300, 470)
        self.assertIsNotNone(B.find(frame))
        frame[100:300, 180:440] = (210, 215, 235)
        self.assertIsNone(B.find(frame))

    def test_standing_on_the_hero_needs_more(self):
        places = np.array([[640.0, 480.0], [900.0, 480.0]])
        with mock.patch.object(B, "_look", lambda frame: (np.array([4.5, 4.2]), places)):
            self.assertEqual(B.find(hall()).x, 640)
            self.assertEqual(B.find(hall(), hero_x=640).x, 900)

    def test_at_the_edge_of_where_he_can_be(self):
        """最像的正好在找的范围最上面一行：是立绘抬起来的那只手，他站不到那么高（2026-12-25 录像）。"""
        with mock.patch.object(B, "_look", lambda frame: (np.array([4.5]), np.array([[531.0, B.ROWS[0]]]))):
            self.assertIsNone(B.find(hall()))


class Following(unittest.TestCase):
    def look(self, *seen):
        """每一项是 (秒, 横坐标, 分数)，返回每次认为他在哪。"""
        follow, answers = B.Follow(), []
        for t, x, sure in seen:
            spot = B.Spot(x, 480, sure) if sure >= B.LIKELY else None
            with mock.patch.object(B, "find", lambda frame, hero=None, least=0.0, centre=None, spot=spot: spot):
                found = follow.look(None, t)
            answers.append(found and found.x)
        return answers

    def test_sure_at_once(self):
        self.assertEqual(self.look((0, 500, 4.1)), [500])

    def test_twice_in_the_same_place(self):
        self.assertEqual(self.look((0, 500, 2.5), (0.2, 530, 2.5)), [None, 530])
        self.assertEqual(self.look((0, 500, 2.5), (0.2, 700, 2.5)), [None, None])          # 换了地方
        self.assertEqual(self.look((0, 500, 2.5), (1.0, 500, 2.5)), [None, None])          # 隔太久
        self.assertEqual(self.look((0, 500, 1.0), (0.2, 500, 2.5)), [None, None])


def torch(frame, x, y=158):
    cv2.ellipse(frame, (int(x), int(y)), (8, 13), 0, 0, 360, (30, 120, 250), -1)
    return frame


class WhereTheMiddleIs(unittest.TestCase):
    """看不见他时往场地正中走，正中照后墙上的两支火把算。"""

    def test_standing_in_the_middle(self):
        spot = B.Middle().look(torch(torch(hall(), 454), 826), 0.0)
        self.assertAlmostEqual(spot.x, 640, delta=4)
        self.assertAlmostEqual(spot.foot, 517, delta=8)

    def test_far_to_the_left(self):
        """2026-12-24 录像的开局：人在最左边，正中在右边的画面外。"""
        self.assertGreater(B.Middle().look(torch(torch(hall(), 738), 1116), 0.0).x, 1350)

    def test_near_the_camera(self):
        """人靠前时镜头退后，两支火把离得近：正中在上面。同一段录像里复活以后，他的脚在 370 到 400 行。"""
        self.assertAlmostEqual(B.Middle().look(torch(torch(hall(), 573), 874), 0.0).foot, 385, delta=15)

    def test_one_of_them_is_covered(self):
        middle = B.Middle()
        middle.look(torch(torch(hall(), 454), 826), 0.0)
        self.assertAlmostEqual(middle.look(torch(hall(), 440), 0.2).x, 640 - 14 * 2.95, delta=6)          # 镜头挪了 14 像素
        self.assertIsNotNone(middle.look(hall(), 1.0))                                                    # 都盖住了：先用刚才的
        self.assertIsNone(middle.look(hall(), 0.2 + B.TORCH_LAST + 0.1))
        self.assertIsNone(middle.look(torch(hall(), 440), 9.0))                                           # 不知道是哪一支

    def test_subtitle_in_the_way(self):
        """他喊话的橙色大字像一对火把：喊了两秒多都不看，喊完只露出一支，照喊话之前的认（2026-12-27）。"""
        middle = B.Middle()
        middle.look(torch(torch(hall(), 454), 826), 10.0)
        before = middle.across
        for step in range(25):
            middle.hold(10.1 + 0.1 * step)
            self.assertFalse(middle.fresh)
        middle.look(torch(hall(), 826), 12.7)
        self.assertTrue(middle.fresh)
        self.assertAlmostEqual(middle.across, before, delta=3)

    def test_near_the_wall(self):
        """人在后墙跟前，两支火把隔 455：正中在下面。刚进图认镜头归位的时候不认这么宽的。"""
        frame = torch(torch(hall(), 474), 929)
        self.assertGreater(B.Middle().look(frame, 0.0).foot, 575)
        self.assertIsNone(B.Middle(plain=True).look(frame, 0.0))

    def test_against_the_wall(self):
        """人贴着后墙，两支火把隔到 535：也要认得出，而且知道还要往下走很远（2026-12-25 录像，以前认不出，一整次分身都贴在墙上）。"""
        middle = B.Middle()
        spot = middle.look(torch(torch(hall(), 334, 160), 868, 160), 0.0)
        self.assertEqual((spot.foot, middle.fresh), (B.LOWEST, True))
        self.assertGreater(middle.floor, 800)
        closer = B.Middle()
        closer.look(torch(torch(hall(), 430), 849), 0.0)
        self.assertTrue(600 < closer.floor < middle.floor)
        self.assertAlmostEqual(B.Middle().look(torch(torch(torch(hall(), 310), 454), 826), 0.0).x, 640, delta=4)      # 另有一对平常的：用平常的

    def test_how_far_to_walk(self):
        """往上直走，左右要走多远不变：录像里同一段的头和尾。"""
        for left, right, foot in ((525, 829, 386), (497, 877, 533)):
            middle = B.Middle()
            self.assertAlmostEqual(middle.look(torch(torch(hall(), left), right), 0.0).foot, foot, delta=12)
            self.assertAlmostEqual(middle.across, 140, delta=6)

    def test_the_camera_goes_up(self):
        """他放大招时镜头抬高、拉远，火把落到 215 行以下（2026-12-24 录像，以前这时不知道正中在哪）。镜头抬高前后量出来的差不多。"""
        for left, right, row, foot in ((583, 836, 235, 419), (488, 792, 224, 451), (500, 786, 252, 456)):
            middle = B.Middle()
            self.assertAlmostEqual(middle.look(torch(torch(hall(), left, row), right, row), 0.0).foot, foot, delta=16)
            self.assertTrue(middle.fresh)
            self.assertIsNone(B.Middle(plain=True).look(torch(torch(hall(), left, row), right, row), 0.0))        # 入场动画里不算

    def test_two_that_do_not_belong_together(self):
        """不会有的样子：火把在下面，却隔得很开。以前这样认错一次，正中就跑到几百像素外去了。"""
        self.assertIsNone(B.Middle().look(torch(torch(hall(), 300, 240), 742, 240), 0.0))

    def test_still_the_same_two(self):
        """多出来一个像火把的：照刚才的认是哪两支。"""
        middle = B.Middle()
        middle.look(torch(torch(hall(), 454), 826), 0.0)
        self.assertAlmostEqual(middle.look(torch(torch(torch(hall(), 450), 822), 760), 0.1).x, 640 - 4 * 2.95, delta=6)
        self.assertTrue(middle.fresh)

    def test_in_purple_light(self):
        """罩在紫色的大招里，火把变成了玫红的。「浮空！」那行字不算。"""
        frame = hall()
        frame[60:260] = (215, 20, 95)
        for x, y in ((456, 158), (828, 158), (340, 182)):
            cv2.ellipse(frame, (x, y), (9, 13), 0, 0, 360, (175, 50, 235), -1)
        self.assertEqual(B.torches(frame), [])
        middle = B.Middle()
        self.assertAlmostEqual(middle.look(frame, 0.0).x, 646, delta=8)
        self.assertTrue(middle.fresh)
        middle.look(hall(), 0.5)
        self.assertFalse(middle.fresh)                                                                    # 用的是刚才的
        self.assertIsNone(B.Middle(plain=True).look(frame, 0.0))

    def test_orange_numbers(self):
        frame = torch(torch(torch(hall(), 454), 826), 327, 174)
        self.assertAlmostEqual(B.Middle().look(frame, 0.0).x, 640, delta=4)
        self.assertIsNone(B.Middle().look(torch(frame, 745), 0.0))                                        # 分不清是哪两支

    def test_outside_does_not_count(self):
        """聊天栏里的字像他，在场地外面：不算（同一段录像，对着左边墙角打了五十秒）。"""
        def scores(frame):
            return np.array([3.8, 2.4]), np.array([[101.0, 471.0], [900.0, 500.0]])
        with mock.patch.object(B, "_look", scores):
            self.assertEqual(B.find(hall(), 640, B.LIKELY).x, 900)                                        # 聊天栏那里要更像才算
            self.assertIsNone(B.find(hall(), 640, B.SURE, B.Spot(1415, 519, 0.0)))
            self.assertEqual(B.find(hall(), 640, 3.0, B.Spot(910, 510, 0.0)).x, 900)                      # 正好在正中：更容易信


class Health(unittest.TestCase):
    def test_none_without_a_boss(self):
        self.assertIsNone(B.bar(hall()))
        self.assertIsNone(B.bar(np.zeros((720, 1280, 3), np.uint8)))

    def test_states(self):
        for name, parts, expected in (("满", ((1, YELLOW),), (False, False)), ("正在掉", ((0.4, RED), (0.7, WHITE), (1, YELLOW)), (False, True)),
                                      ("空", (), (True, False)), ("刚打空", ((0.5, WHITE),), (True, True)), ("剩一点", ((0.1, RED),), (False, False)),
                                      ("被白光盖住", ((1, WHITE),), (False, True))):
            for top in (49, 41):                            # 血条会抖
                state = B.bar(health(hall(), *parts, top=top))
                self.assertEqual((state.empty, state.hurt, state.unknown), (*expected, False), name)

    def test_unknown_kind(self):
        frame = health(hall())
        for x in range(360, 940, 90):
            frame[58:68, x:x + 14] = (40, 20, 170)
        self.assertEqual(B.bar(frame), B.Bar(False, False, True))


class Meteor(unittest.TestCase):
    """陨石：头上一条细血条，下面是紫光。没有等级也没有名字。"""

    @staticmethod
    def rock(x, fill=1.0, row=236, glow=(230, 90, 170)):
        frame = hall(1)
        cv2.circle(frame, (x, row + 115), 100, glow, -1)
        cv2.circle(frame, (x, row + 115), 56, (70, 45, 75), -1)
        left = x - B.METEOR_BAR // 2
        frame[row - 1:row + 4, left - 1:left + B.METEOR_BAR + 1] = (45, 20, 30)
        full = round(B.METEOR_BAR * fill)
        frame[row:row + 3, left:left + full] = np.linspace((75, 60, 225), (90, 20, 145), full)[None]
        return frame

    def test_wherever_it_flies(self):
        for x in (1100, 800, 400):
            for fill in (1.0, 0.7, 0.35):
                spot = B.meteor(self.rock(x, fill))
                self.assertIsNotNone(spot, (x, fill))
                self.assertAlmostEqual(spot.x, x, delta=6, msg=(x, fill))
                self.assertAlmostEqual(spot.foot, 236 + B.METEOR_DROP, delta=4)

    def test_other_red_things(self):
        self.assertIsNone(B.meteor(hall(2)))
        self.assertIsNone(B.meteor(self.rock(700, glow=(60, 60, 60))))          # 没有紫光
        frame = self.rock(700)
        frame[200:260, 500:900] = (40, 30, 200)                                  # 一大片红的大招
        self.assertIsNone(B.meteor(frame))
        self.assertIsNone(B.meteor(self.rock(700, row=290)))                     # 太低了


class Countdown(unittest.TestCase):
    def test_how_much_is_left(self):
        self.assertIsNone(B.gauge_left(hall()))
        self.assertFalse(B.gauge(hall()))
        for left in (0.0, 0.25, 0.5, 1.0):
            frame = countdown(hall(), left)
            self.assertTrue(B.gauge(frame))
            self.assertAlmostEqual(B.gauge_left(frame), left, delta=0.02)

    def test_scaled_picture(self):
        frame = cv2.resize(cv2.resize(countdown(hall(), 0.5), (1910, 1074)), (1280, 720), interpolation=cv2.INTER_AREA)
        self.assertAlmostEqual(B.gauge_left(frame), 0.5, delta=0.03)

    @staticmethod
    def say(frame, name, light=1.0):
        """在倒计时条上写上那句话。"""
        patch = template(B.WORDS[name])
        frame[FACE_AT[1] + 5:FACE_AT[1] + 5 + patch.shape[0], FACE_AT[0] + 53:FACE_AT[0] + 53 + patch.shape[1]] = (patch * light).astype(np.uint8)
        return frame

    def test_finale(self):
        """照倒计时条上写的话认：血条空没空都算。别的机制写的不一样，没写认得的也不算。"""
        for bar in (health(hall()), health(hall(), (0.5, RED), (1, YELLOW)), hall()):
            for light in (1.0, 0.5):
                self.assertTrue(B.finale(self.say(countdown(bar.copy(), 0.8), "clones", light)))
            self.assertFalse(B.finale(countdown(bar.copy(), 0.8)))
            other = self.say(countdown(bar.copy(), 0.8), "mortals")
            self.assertEqual((B.finale(other), B.words(other)), (False, "mortals"))
        self.assertFalse(B.finale(self.say(hall(), "clones")))                  # 没有倒计时条

    def test_words_on_a_scaled_picture(self):
        frame = self.say(countdown(hall(), 0.5), "clones")
        self.assertEqual(B.words(cv2.resize(cv2.resize(frame, (1910, 1074)), (1280, 720), interpolation=cv2.INTER_AREA)), "clones")

    def test_backdrop(self):
        """后墙左右挪了多少：左半边的立绘、上面的字怎么变都不管；头一张、换了场景的说看不准。"""
        rng = np.random.default_rng(3)
        wall = cv2.GaussianBlur(rng.integers(0, 255, (720, 1700, 3), dtype=np.uint8), (0, 0), 6)
        wall = cv2.normalize(wall, None, 0, 255, cv2.NORM_MINMAX)
        eye, at = B.Backdrop(), 200
        self.assertIsNone(eye.look(wall[:, at:at + 1280].copy(), 0.0))
        for index, step in enumerate((0, 12, -30, 80, -144)):
            at -= step
            frame = wall[:, at:at + 1280].copy()
            frame[:, :630] = rng.integers(0, 255, 3)
            frame[140:186, 364:912] = (30, 160, 250)
            self.assertAlmostEqual(eye.look(frame, 0.1 * index), step, delta=2)
        self.assertIsNone(eye.look(cv2.flip(wall, 0)[:, :1280].copy(), 1.0))
        still = wall[:, at:at + 1280].copy()                                    # 切回来了：过一会儿再信
        self.assertEqual([eye.look(still.copy(), 1.1 + 0.1 * step) is None for step in range(8)], [True] * 5 + [False] * 3)
        zoomed = cv2.resize(still, None, fx=1.15, fy=1.15)[50:770, 96:1376]     # 镜头拉近：左右两半挪得不一样
        self.assertIsNone(eye.look(zoomed.copy(), 3.0))

    def test_foretold(self):
        """召唤分身之前先说的那句话。"""
        frame = hall()
        self.assertFalse(B.foretold(frame))
        patch = template(B.FORETOLD[0])
        frame[146:146 + patch.shape[0], 366:366 + patch.shape[1]] = patch
        self.assertTrue(B.foretold(frame))
        self.assertTrue(B.foretold(cv2.resize(cv2.resize(frame, (1910, 1074)), (1280, 720), interpolation=cv2.INTER_AREA)))
        cv2.putText(frame := hall(), "THE UNIVERSE WILL SWALLOW", (380, 175), 0, 1.0, (40, 200, 250), 2)
        self.assertFalse(B.foretold(frame))
        self.assertFalse(B.foretold(np.zeros((90, 160, 3), np.uint8)))


if __name__ == "__main__":
    unittest.main()
