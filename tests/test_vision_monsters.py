import sys
import unittest
from unittest import mock
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arena as A  # noqa: E402
from anna.vision import monsters as M  # noqa: E402
from anna.vision import motion  # noqa: E402
from anna.vision.stamp import stamp  # noqa: E402
from anna.vision.templates import template  # noqa: E402

YELLOW, GREEN, ORANGE = (30, 200, 215), (30, 185, 110), (50, 103, 198)


def monster(frame, x, y, fill=1.0, width=48, white=0.0, mark=YELLOW, name=(20, 15, 205), letters=6):
    """照游戏里的原图画一只怪的头顶：黑框宽 `width`、中心在 x、中间那行是 y。

    渐变压在剩下的血里（左端总是亮橙红，右端总是暗红），后面可以有一段灰白（刚掉的血），再后面是黑的。
    名字和血条中点对齐，菱形在名字左边。`mark`、`name` 给 None 就不画。
    """
    left, scale = x - width // 2, width / 48
    frame[y - 2:y + 3, max(0, left):left + width] = 10
    red = int(round((width - 2) * fill))
    for i in range(red):
        t = i / max(1, red - 1)
        frame[y - 1:y + 2, max(0, left + 1 + i)] = (12 - 12 * t, 58 - 58 * t, 246 - 114 * t)
    frame[y - 1:y + 2, left + 1 + red:left + 1 + red + int(width * white)] = 225
    row = y - int(round(0.215 * width))
    half, tall = int(letters * 3 * scale), int(round(4 * scale))
    if name:
        for i in range(letters):
            at = x - half + int(i * 6 * scale)
            frame[row - tall:row + tall, at:at + max(2, int(4 * scale))] = name
            frame[row - 1:row, at:at + 5] = (10, 10, 60)
    if mark:
        size = (int(16 * scale), int(10 * scale))
        shape = cv2.resize(template("ui/level_mark.png", gray=True), size, interpolation=cv2.INTER_AREA) > 110
        at = x - half - size[0] - 1
        if at + size[0] > 0:
            area = frame[row - size[1] // 2:row - size[1] // 2 + size[1], max(0, at):at + size[0]]
            area[:] = 25
            area[shape[:, size[0] - area.shape[1]:]] = mark
    return frame


def seen(frame):
    return [(bar.x, bar.y, bar.fill) for bar in M.find_bars(frame)]


class Bars(unittest.TestCase):
    def assertBar(self, frame, x, y, fill, note=None):
        bars = M.find_bars(frame)
        self.assertEqual(len(bars), 1, (note, bars))
        self.assertAlmostEqual(bars[0].x, x, delta=5, msg=note)
        self.assertAlmostEqual(bars[0].y, y, delta=3, msg=note)
        self.assertAlmostEqual(bars[0].fill, fill, delta=0.08, msg=note)

    def test_every_amount_of_health(self):
        """剩得越少渐变压得越紧。以前只认斜率和满血一样的，剩不到七成就看不见。"""
        for percent in (100, 85, 70, 60, 50, 40, 30, 20, 10, 5, 0):
            self.assertBar(monster(A.ground(), 500, 300, percent / 100), 500, 300, percent / 100, percent)

    def test_near_and_far(self):
        for width in (32, 40, 48, 60, 72, 88):
            for fill in (1.0, 0.5, 0.1):
                self.assertBar(monster(A.ground(), 500, 300, fill, width), 500, 300, fill, (width, fill))

    def test_health_just_lost_is_white(self):
        self.assertBar(monster(A.ground(), 500, 300, 0.4, white=0.3), 500, 300, 0.4)
        self.assertBar(monster(A.ground(), 500, 300, 0.1, white=0.5), 500, 300, 0.1)

    def test_tick_marks_do_not_end_the_bar(self):
        frame = monster(A.ground(), 500, 300, 0.9, 60)
        frame[298:303, 490:492] = frame[298:303, 510:512] = 15
        self.assertBar(frame, 500, 300, 0.9)

    def test_different_backgrounds(self):
        for colour in ((20, 20, 24), (60, 60, 60), (230, 230, 230), (40, 60, 150), (180, 120, 40), (30, 90, 40)):
            for fill in (1.0, 0.45):
                frame = np.full((720, 1280, 3), colour, np.uint8)
                self.assertBar(monster(frame, 500, 300, fill), 500, 300, fill, (colour, fill))

    def test_nearly_empty_on_dark_and_bright_ground(self):
        for level in (55, 90, 200):
            frame = np.full((720, 1280, 3), level, np.uint8)
            self.assertBar(monster(frame, 500, 300, 0.05), 500, 300, 0.05, level)

    def test_level_mark_colour_depends_on_the_level_difference(self):
        for mark in (YELLOW, GREEN, ORANGE):
            for fill in (0.8, 0.1):
                self.assertBar(monster(A.ground(), 500, 300, fill, mark=mark), 500, 300, fill, (mark, fill))

    def test_mark_hidden_or_name_short(self):
        self.assertBar(monster(A.ground(), 500, 300, 0.8, mark=None), 500, 300, 0.8)
        self.assertBar(monster(A.ground(), 500, 300, 0.5, 60, letters=3), 500, 300, 0.5)

    def test_several_monsters_sorted_by_x(self):
        frame = monster(monster(monster(A.ground(), 700, 320, 0.5), 300, 250, 1.0), 900, 400, 0.1)
        self.assertEqual([bar.x // 20 for bar in M.find_bars(frame)], [15, 35, 45])

    def test_overlapping_bars_are_told_apart(self):
        frame = monster(monster(A.ground(), 500, 300, mark=None), 536, 300, mark=None)        # 右边一条压在左边一条上面
        self.assertEqual(len(M.find_bars(frame)), 2)
        frame = monster(monster(A.ground(), 500, 300, 0.7), 530, 309, 0.7)
        self.assertEqual(len(M.find_bars(frame)), 2)

    def test_cut_by_the_screen_edge(self):
        left = M.find_bars(monster(A.ground(), 14, 300, 0.8))
        right = M.find_bars(monster(A.ground(), 1262, 300, 0.8))
        self.assertEqual((len(left), len(right)), (1, 1))
        self.assertLess(left[0].x, 40)
        self.assertGreater(right[0].x, 1240)

    def test_player_and_pet_are_not_monsters(self):
        self.assertEqual(seen(A.draw_player(A.ground())), [])
        frame = A.draw_player(A.ground())
        frame[338:350, 610:670:6] = (30, 40, 220)                             # 头顶的红字称号
        self.assertEqual(seen(frame), [])
        pet = monster(A.ground(), 500, 300, 0.0, mark=(120, 125, 130), name=(40, 200, 40))
        pet[299:302, 477:510] = (75, 110, 230)                                # 宠物的条是浅橙色的，没有渐变
        self.assertEqual(seen(pet), [])

    def test_other_red_things(self):
        frame = A.ground()
        frame[300:303, 470:530] = (5, 28, 190)                                # 没有渐变的红条
        frame[287:293, 478:522:5] = (5, 5, 210)
        self.assertEqual(seen(frame), [])
        frame = A.ground()
        for row in range(260, 320):                                           # 一大片红渐变
            frame[row, 400:460] = np.linspace((10, 50, 240), (0, 0, 130), 60)
        self.assertEqual(seen(frame), [])
        frame = A.ground()
        cv2.putText(frame, "34,427,420", (400, 300), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (30, 30, 210), 3)     # 伤害数字
        self.assertEqual(seen(frame), [])
        frame = np.full((720, 1280, 3), (15, 20, 170), np.uint8)              # 整个画面都是红的
        self.assertEqual(seen(frame), [])

    def test_combo_text_place(self):
        """「浮空！」「击杀！！」固定在左上，横笔画是橙红渐变的。没有菱形的血条在那里不算。"""
        for x, y in ((320, 185), (320, 350)):
            self.assertEqual(seen(monster(A.ground(), x, y, 0.8, mark=None)), [], (x, y))
            self.assertEqual(len(seen(monster(A.ground(), x, y, 0.8))), 1, (x, y))

    def test_coin_with_red_beside_it_is_not_a_level_mark(self):
        frame = np.full((720, 1280, 3), 25, np.uint8)
        cv2.circle(frame, (530, 170), 9, (40, 190, 230), -1)
        frame[162:180, 545:570] = (40, 40, 150)
        self.assertEqual(seen(frame), [])

    def test_status_area_and_skill_bar(self):
        self.assertEqual(seen(monster(A.ground(), 500, 60)), [])
        self.assertEqual(seen(monster(A.ground(), 500, 600)), [])


def edge_mark(frame, side, y, size=30, away=20):
    """在屏幕边上贴一个怪物圆标，圆心离边 `away`。"""
    colour, mask = stamp("ui/monster_mark.png", (size, size))
    left = (away if side < 0 else 1280 - away) - size // 2
    area = frame[y - size // 2:y - size // 2 + size, left:left + size]
    area[mask > 0] = colour[mask > 0]
    return frame


class FarAway(unittest.TestCase):
    """镜头离得远的图（棒球场、天浮岛）：血条小三分之一，黑边不到一个像素，画不出来。
    2026-12-30 录像：棒球场两趟，41 秒和 73 秒，几乎一直在「往前找怪」。"""

    def test_bars_without_a_frame(self):
        for scene in (A.ground, A.grass):
            for width in (27, 38, 46):
                for fill in (1.0, 0.6):
                    frame = A.draw_far_bar(A.draw_far_bar(scene(), 520, 330, width, fill), 820, 361, width, fill)
                    found = M.find_bars(frame)
                    self.assertEqual(len(found), 2, (scene.__name__, width, fill))
                    for bar, (x, row) in zip(found, ((520, 330), (820, 361))):
                        self.assertAlmostEqual(bar.x, x, delta=6)
                        self.assertAlmostEqual(bar.y, row, delta=2)

    def test_what_is_not_a_bar(self):
        def box(frame):                                                 # 场景里的红箱子：上面也是红的，但是一整条
            frame[340:352, 600:640] = (30, 30, 170)
            frame[344:347, 612:628] = 200
            return frame

        def plain(frame):                                               # 从头到尾一样红
            A.draw_far_bar(frame, 640, 360)
            frame[360:362, 621:659] = (15, 40, 200)
            return frame

        def nameless(frame):
            A.draw_far_bar(frame, 640, 360)
            frame[348:357, 600:680] = A.grass()[348:357, 600:680]
            return frame

        def aside(frame):                                               # 名字不在正中
            A.draw_far_bar(frame, 640, 360)
            part = frame[351:356, 625:655].copy()
            frame[351:356, 600:680] = A.grass()[351:356, 600:680]
            frame[351:356, 645:675] = part
            return frame
        for draw in (box, plain, nameless, aside):
            self.assertEqual(M.find_bars(draw(A.grass())), [], draw.__name__)

    def test_own_bar_without_a_frame(self):
        for scene in (A.ground, A.grass):
            for x, head in ((640, 450), (300, 330), (980, 520)):
                spot = motion.player_bar(A.draw_far_player(scene(), x, head))
                self.assertIsNotNone(spot, (scene.__name__, x))
                self.assertAlmostEqual(spot[0], x, delta=3)
                self.assertAlmostEqual(spot[1], head, delta=2)

    def test_own_bar_needs_the_blue_one_and_the_name(self):
        frame = A.draw_far_player(A.grass())
        frame[452:454] = A.grass()[452:454]
        self.assertIsNone(motion.player_bar(frame))
        frame = A.draw_far_player(A.grass())
        frame[436:446] = A.grass()[436:446]
        self.assertIsNone(motion.player_bar(frame))
        self.assertIsNone(motion.player_bar(A.grass()))


class EdgeMarks(unittest.TestCase):
    def assertMarks(self, frame, expected, note=None):
        marks = M.edge_marks(frame)
        self.assertEqual([mark.side for mark in marks], [side for side, _y in expected], (note, marks))
        for mark, (_side, y) in zip(marks, expected):
            self.assertAlmostEqual(mark.y, y, delta=4, msg=note)

    def test_nothing(self):
        self.assertMarks(A.ground(), [])
        self.assertMarks(np.zeros((720, 1280, 3), np.uint8), [])

    def test_each_side_and_size(self):
        for side in (-1, 1):
            for size in (18, 22, 26, 30, 34, 37):
                self.assertMarks(edge_mark(A.ground(), side, 470, size), [(side, 470)], (side, size))

    def test_height_follows_the_monster(self):
        for y in (110, 300, 560):
            self.assertMarks(edge_mark(A.ground(), -1, y), [(-1, y)], y)

    def test_both_sides(self):
        frame = edge_mark(edge_mark(edge_mark(A.ground(), 1, 300), -1, 520), -1, 400, 22)
        self.assertMarks(frame, [(-1, 400), (-1, 520), (1, 300)])

    def test_away_from_the_edge_it_is_something_else(self):
        self.assertMarks(edge_mark(A.ground(), -1, 400, away=120), [])

    def test_partly_covered_by_chat(self):
        frame = edge_mark(A.ground(), -1, 540, 34)
        frame[530:545:3, 28:45] = (120, 220, 230)
        self.assertMarks(frame, [(-1, 540)])

    def test_other_red_things_at_the_edge(self):
        frame = A.ground()
        cv2.circle(frame, (20, 400), 14, (30, 30, 190), -1)                   # 红色圆招牌
        frame[200:230, 1250:1275] = (90, 20, 190)                             # 旗子
        self.assertMarks(monster(frame, 24, 300, 0.7), [])                    # 贴着边的怪名字和血条
        fire = np.full((720, 1280, 3), (30, 110, 240), np.uint8)
        fire[380:410, :40] = (20, 40, 200)
        self.assertMarks(fire, [])


class MonsterGround(unittest.TestCase):
    def test_centre_of_the_ring(self):
        for x, foot, radius in ((640, 470, 64), (640, 440, 40), (560, 520, 90), (700, 480, 28)):
            frame = A.draw_ring(A.ground(), x, foot, radius)
            self.assertAlmostEqual(M.monster_ground(frame, M.Bar(x, foot - 150, 1.0)), foot, delta=4, msg=(x, foot, radius))

    def test_ring_is_tilted_away_from_the_middle(self):
        for x, angle in ((1000, 8), (280, -8)):
            frame = A.ground()
            cv2.ellipse(frame, (x, 480), (64, 24), angle, 0, 360, (15, 70, 225), 4)
            self.assertAlmostEqual(M.monster_ground(frame, M.Bar(x, 330, 1.0)), 480, delta=6, msg=x)

    def test_partly_hidden(self):
        frame = A.draw_ring(A.ground(), 640, 470)
        frame[430:466, 610:670] = 90                                          # 怪的腿挡住上沿
        self.assertAlmostEqual(M.monster_ground(frame, M.Bar(640, 320, 1.0)), 470, delta=5)

    def test_unknown(self):
        bar = M.Bar(640, 320, 1.0)
        self.assertIsNone(M.monster_ground(A.ground(), bar))
        self.assertIsNone(M.monster_ground(A.draw_ring(A.ground(), 760, 470), bar))       # 是旁边那只的
        streak = A.ground()
        streak[466:474, 540:740] = (15, 70, 225)                              # 横着的红光
        self.assertIsNone(M.monster_ground(streak, bar))
        disc = A.ground()
        cv2.ellipse(disc, (640, 470), (64, 25), 0, 0, 360, (15, 70, 225), -1)
        self.assertIsNone(M.monster_ground(disc, bar))
        self.assertIsNone(M.monster_ground(A.ground(), M.Bar(640, 540, 1.0)))             # 怪站得太低，圈在技能栏后面


class PartialGround(unittest.TestCase):
    """身体挡住了大半圈，只露出前面一段。"""

    @staticmethod
    def covered(x, foot, radius, upto):
        frame = A.draw_ring(A.ground(), x, foot, radius)
        frame[foot - 60:foot + upto, x - radius - 8:x + radius + 9] = 90
        return frame

    def test_front_of_the_ring_is_enough(self):
        for x, foot, radius, upto in ((640, 470, 64, 18), (560, 500, 90, 18), (700, 450, 50, 12)):
            frame, bar = self.covered(x, foot, radius, upto), M.Bar(x, foot - 180, 1.0)
            self.assertIsNone(M.monster_ground(frame, bar), (x, foot, radius))
            self.assertAlmostEqual(M.partial_ground(frame, bar), foot, delta=10, msg=(x, foot, radius))

    def test_shorter_piece_counts_when_it_is_where_it_should_be(self):
        frame, bar = self.covered(700, 450, 50, 15), M.Bar(700, 270, 1.0)
        self.assertIsNone(M.partial_ground(frame, bar))
        self.assertAlmostEqual(M.partial_ground(frame, bar, 445.0), 450, delta=12)
        self.assertIsNone(M.partial_ground(frame, bar, 370.0))

    def test_unknown(self):
        bar = M.Bar(640, 320, 1.0)
        self.assertIsNone(M.partial_ground(A.ground(), bar))
        self.assertIsNone(M.partial_ground(A.draw_ring(A.ground(), 780, 470), bar))       # 是旁边那只的
        disc = A.ground()
        cv2.ellipse(disc, (640, 470), (120, 60), 0, 0, 360, (15, 70, 225), -1)            # 一整片红光
        self.assertIsNone(M.partial_ground(disc, bar))
        self.assertIsNone(M.partial_ground(A.ground(), M.Bar(640, 560, 1.0)))


class SameFrame(unittest.TestCase):
    def test_looked_for_once_per_frame(self):
        one, other = A.draw_player(A.ground(), 640, 360), A.draw_player(A.ground(), 400, 360)
        with mock.patch.object(motion, "_player_bar", wraps=motion._player_bar) as look:
            with motion.same_frame():
                self.assertEqual({motion.player_bar(one) for _ in range(3)}, {motion.player_bar(one[:, :, :3])})
                self.assertEqual(look.call_count, 1)
                self.assertNotEqual(motion.player_bar(other), motion.player_bar(one))
            before = look.call_count
            motion.player_bar(one)
            motion.player_bar(one)
            self.assertEqual(look.call_count, before + 2)                                 # 平时每次都重新找


class PlayerGround(unittest.TestCase):
    def test_purple_shadow(self):
        self.assertAlmostEqual(M.player_ground(A.draw_player(A.ground(), 637, 369), 637), 470, delta=5)
        self.assertAlmostEqual(M.player_ground(A.draw_player(A.ground(), 300, 300), 300), 401, delta=5)

    def test_shadow_stays_down_when_jumping(self):
        frame = A.draw_player(A.ground(), 637, 280, shadow=False)
        cv2.ellipse(frame, (637, 480), (60, 23), 0, 0, 360, (50, 10, 35), -1)
        self.assertAlmostEqual(M.player_ground(frame, 637), 480, delta=5)

    def test_green_ring(self):
        frame = A.draw_player(A.ground(), 637, 369, shadow=False)
        cv2.ellipse(frame, (637, 474), (30, 11), 0, 0, 360, (30, 190, 110), 2)
        self.assertAlmostEqual(M.player_ground(frame, 637), 474, delta=4)

    def test_unknown(self):
        self.assertIsNone(M.player_ground(A.draw_player(A.ground(), 637, 369, shadow=False), 637))
        self.assertIsNone(M.player_ground(A.draw_player(A.ground(), 637, 369), 760))      # 说的不是这个角色
        self.assertIsNone(M.player_ground(A.draw_player(A.ground(), 637, 369), None))
        self.assertIsNone(M.player_ground(A.ground(), 637))


class PlayerBar(unittest.TestCase):
    def assertHead(self, frame, x, y, note=None):
        head = motion.player_bar(frame)
        self.assertIsNotNone(head, note)
        self.assertAlmostEqual(head[0], x, delta=5, msg=note)
        self.assertAlmostEqual(head[1], y, delta=3, msg=note)

    def draw(self, x=640, y=360, hp=1.0, mp=1.0, width=48, name=True, frame=None):
        """照原图画角色头顶：黑框里上面一条绿的、下面一条蓝的，再上面是菱形和绿名字。"""
        frame = A.ground() if frame is None else frame
        left = x - width // 2
        frame[y - 2:y + 7, left:left + width] = 10
        for part, rows, first, last in ((hp, slice(y - 1, y + 2), (12, 248, 156), (0, 116, 32)),
                                        (mp, slice(y + 3, y + 6), (252, 200, 15), (120, 65, 0))):
            count = int((width - 2) * part)
            if count:
                frame[rows, left + 1:left + 1 + count] = np.linspace(first, last, count)
        if name:
            monster(frame, x, y, 0.0, width, name=(40, 200, 30))
            frame[y - 2:y + 7, left:left + width] = np.where(
                frame[y - 2:y + 7, left:left + width] > 10, frame[y - 2:y + 7, left:left + width], 10)
            self.draw(x, y, hp, mp, width, name=False, frame=frame)
        return frame

    def test_position(self):
        for x, y in ((640, 360), (100, 300), (1180, 420), (640, 120), (640, 500)):
            self.assertHead(self.draw(x, y), x, y, (x, y))
        self.assertEqual(motion.player_x(self.draw()), motion.player_bar(self.draw())[0])

    def test_near_and_far(self):
        for width in (42, 48, 56, 66, 84):
            self.assertHead(self.draw(width=width), 640, 360, width)

    def test_health_and_mana_missing(self):
        for hp, mp in ((0.5, 1), (0.2, 1), (1, 0.3), (0.6, 0.6)):
            self.assertHead(self.draw(hp=hp, mp=mp), 640, 360, (hp, mp))

    def test_colours_a_little_off(self):
        frame = self.draw()
        washed = np.clip(frame * 0.8 + 40, 0, 255).astype(np.uint8)           # 白光罩着
        self.assertHead(washed, 640, 360)
        half = cv2.resize(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA), (1280, 720))      # 画面糊
        self.assertHead(cv2.addWeighted(frame, 0.6, half, 0.4, 0), 640, 360)

    def test_partly_covered(self):
        frame = self.draw()
        frame[350:372, 646:670] = (230, 200, 250)                             # 右半边被特效盖住
        head = motion.player_bar(frame)
        self.assertIsNotNone(head)
        self.assertAlmostEqual(head[0], 640, delta=12)

    def test_not_a_player(self):
        self.assertIsNone(motion.player_bar(A.ground()))
        self.assertIsNone(motion.player_bar(monster(A.ground(), 640, 360, 0.7)))
        frame = A.ground()
        cv2.rectangle(frame, (470, 128), (720, 330), (90, 220, 20), 3)        # 选中的副本卡片，纯绿的框
        frame[132:300, 474:716] = (120, 70, 20)
        self.assertIsNone(motion.player_bar(frame))
        grass = A.ground()
        grass[300:420, 400:800] = (50, 150, 70)
        grass[420:430, 400:800] = (230, 180, 60)
        self.assertIsNone(motion.player_bar(grass))

    def test_two_characters_are_not_guessed(self):
        self.assertIsNone(motion.player_bar(self.draw(900, 380, frame=self.draw(400, 360))))

    def test_outside_the_play_area(self):
        self.assertIsNone(motion.player_bar(self.draw(y=70)))
        self.assertIsNone(motion.player_bar(self.draw(y=600)))


class Bosses(unittest.TestCase):
    """首领头顶只有等级菱形和红名字，血条在屏幕顶上。"""

    @staticmethod
    def plate(frame, x, y, colour=(20, 20, 200), blur=True):
        mark = cv2.resize(template("ui/level_mark.png", gray=True), (22, 13), interpolation=cv2.INTER_AREA) > 110
        frame[y:y + 13, x:x + 22][mark] = (20, 200, 215)
        if blur:                                            # 红光把菱形的边盖掉一点
            frame[y:y + 13, x + 8:x + 11] = (120, 40, 190)
        for offset in range(4, 34, 4):
            frame[y + 2:y + 11, x + 22 + offset:x + 24 + offset] = colour
        return frame

    def test_only_when_the_big_bar_is_there(self):
        frame = self.plate(A.ground(), 800, 300)
        found = M.find_bars(frame, True)
        self.assertEqual([bar.boss for bar in found], [True])
        self.assertTrue(abs(found[0].x - 840) <= 6 and 300 < found[0].y < 330, found)
        self.assertFalse(any(bar.boss for bar in M.find_bars(frame)))

    def test_friends_are_not_bosses(self):
        self.assertEqual(M.find_bars(self.plate(A.ground(), 800, 300, (40, 220, 60)), True), [])
        self.assertEqual(M.find_bars(A.ground(), True), [])

    def test_ordinary_monsters_are_not_counted_twice(self):
        frame = monster(A.ground(), 600, 300, 0.8)
        self.assertEqual(len(M.find_bars(frame, True)), 1)

    def test_big_bar(self):
        frame = A.ground()
        self.assertFalse(M.boss_bar(frame))
        self.assertFalse(M.boss_bar(np.zeros((720, 1280, 3), np.uint8)))
        self.assertFalse(M.boss_bar(np.zeros((2, 2, 3), np.uint8)))
        piece = template("ui/boss_guard.png")
        for x in (280, 333):                                # 首领不同，血条长短不一样
            image = frame.copy()
            image[49:49 + piece.shape[0], x:x + piece.shape[1]] = piece
            for name, other in self.looks(image):
                self.assertTrue(M.boss_bar(other), name)

    @staticmethod
    def looks(image):
        """换一台电脑可能变成的样子。"""
        big = cv2.resize(cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_CUBIC), (1280, 720), interpolation=cv2.INTER_AREA)
        half = cv2.warpAffine(image, np.float32([[1, 0, 0.5], [0, 1, 0.5]]), (1280, 720))
        return (("原样", image), ("全屏", big), ("错开半个像素", cv2.GaussianBlur(half, (3, 3), 0.8)), ("偏暗", (image * 0.65).astype(np.uint8)))

    def test_other_computers(self):
        frame = self.plate(A.ground(), 800, 300)
        for name, other in self.looks(frame)[1:]:
            self.assertTrue(any(bar.boss for bar in M.find_bars(other, True)), name)


if __name__ == "__main__":
    unittest.main()
