import os
import sys
import unittest
from unittest import mock
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import gate as G  # noqa: E402
from anna.vision import ocr  # noqa: E402
from anna.vision.templates import template  # noqa: E402
from test_vision_entry import FakeEngine, box  # noqa: E402

BADGE = template(G.BADGE)


def with_badge(frame, x, y, height=37, gap=0):
    """在中心为 (x, y) 的节点下面贴一个宝箱徽章。"""
    return F.paste(frame, BADGE, x - BADGE.shape[1] // 2, y + height // 2 + gap)


def block(width, height, x=300, y=300):
    """地图上一块实心的亮色，左上角在 (x, y)。"""
    frame = F.gate_canvas(())
    cv2.rectangle(frame, (x, y), (x + width - 1, y + height - 1), F.hsv(105, 220, 230), -1)
    return frame


class Colours(unittest.TestCase):
    def test_share_of_each_band(self):
        shares = G.color_shares(np.array([0, 12, 165, 180, 13, 35, 36, 80, 85, 125, 126, 164]))
        self.assertEqual(shares, {"red": 4 / 12, "yellow": 2 / 12, "green": 2 / 12, "blue": 2 / 12, "purple": 2 / 12})

    def test_hues_between_bands_count_for_nobody(self):
        self.assertEqual(sum(G.color_shares(np.array([81, 82, 83, 84])).values()), 0.0)

    def test_no_pixels(self):
        self.assertEqual(G.color_shares(np.array([], np.int32)), dict.fromkeys(G.COLOR_BANDS, 0.0))

    def shares(self, **values):
        return {**dict.fromkeys(G.COLOR_BANDS, 0.0), **values}

    def test_one_dominant_band(self):
        self.assertEqual(G.classify(self.shares(blue=1.0)), ("blue", 1.0))
        self.assertEqual(G.classify(self.shares(red=0.45, blue=0.24)), ("red", 0.45))

    def test_two_strong_bands_are_rainbow(self):
        self.assertEqual(G.classify(self.shares(red=0.5, blue=0.25)), ("rainbow", 0.5))
        self.assertEqual(G.classify(self.shares(green=0.45, purple=0.45)), ("rainbow", 0.45))

    def test_three_faint_bands_are_rainbow(self):
        self.assertEqual(G.classify(self.shares(red=0.44, blue=0.12, green=0.12)), ("rainbow", 0.44))
        self.assertEqual(G.classify(self.shares(red=0.3, blue=0.3, green=0.3)), ("rainbow", 0.3))

    def test_unrecognised(self):
        self.assertEqual(G.classify(self.shares(red=0.44, blue=0.12, green=0.11)), ("?", 0.44))
        self.assertEqual(G.classify(self.shares(red=0.44, blue=0.40)), ("?", 0.44))
        self.assertEqual(G.classify(self.shares()), ("?", 0.0))

    def test_six_colours_from_worst_to_best(self):
        self.assertEqual(G.COLORS, ("blue", "green", "yellow", "red", "purple", "rainbow"))
        self.assertEqual([G.COLOR_LABELS[color] for color in G.COLORS], ["蓝", "绿", "黄", "橙", "紫", "彩"])


class Nodes(unittest.TestCase):
    def test_finds_each_node_with_its_colour(self):
        nodes = G.find_nodes(F.gate_canvas(F.FIVE_NODES))
        self.assertEqual([(node.x, node.y, node.color) for node in nodes],
                         [(220, 324, "blue"), (390, 324, "green"), (560, 324, "yellow"),
                          (220, 409, "red"), (390, 409, "purple")])
        for node in nodes:
            self.assertEqual((node.share, node.chest, node.rewards, node.rewards_known), (1.0, False, [], False))
            self.assertTrue(31 <= node.w <= 34 and 35 <= node.h <= 38, (node.w, node.h))
            self.assertTrue(700 < node.area < 1100, node.area)

    def test_reading_order_is_rows_then_columns(self):
        nodes = G.find_nodes(F.gate_canvas(((600, 330, "red"), (100, 350, "blue"), (300, 250, "green"), (50, 500, "purple"))))
        self.assertEqual([node.color for node in nodes], ["green", "blue", "red", "purple"])

    def test_something_off_the_grid(self):
        """不在格子上的不是节点：有位玩家的歌姬每一批都在 (144,424) 多认出一个蓝的（2026-12-26 反馈包）。选中时中心动几个像素没关系。"""
        frame = F.gate_canvas((*F.FIVE_NODES, (144, 424, "blue", (44, 50))))
        nodes = G.find_nodes(frame)
        self.assertEqual([(node.x, node.y) for node in nodes], [node[:2] for node in F.FIVE_NODES])
        self.assertFalse(any(node.selected for node in nodes))                  # 它再大也不算选中的
        shifted = [(x + 5, y - 5, *rest) for x, y, *rest in F.FIVE_NODES]
        self.assertEqual(len(G.find_nodes(F.gate_canvas(shifted))), 5)
        moved = [(x + 40, y + 40, *rest) for x, y, *rest in F.FIVE_NODES]       # 整张地图挪了：一个都不筛
        self.assertEqual(len(G.find_nodes(F.gate_canvas(moved))), 5)

    def test_other_shades_of_each_band(self):
        frame = F.gate_canvas(((100, 200, 172), (200, 200, 30), (300, 200, 75), (400, 200, 90), (500, 200, 160)))
        self.assertEqual([node.color for node in G.find_nodes(frame)], ["red", "yellow", "green", "blue", "purple"])

    def test_rainbow_node(self):
        frame = F.gate_canvas(((220, 324, (4, 55, 105)), (390, 324, (24, 145)), (560, 324, "blue")))
        nodes = G.find_nodes(frame)
        self.assertEqual([node.color for node in nodes], ["rainbow", "rainbow", "blue"])
        self.assertLess(nodes[0].share, 0.45)
        self.assertEqual(sorted(name for name, value in nodes[1].shares.items() if value > 0.25), ["purple", "yellow"])

    def test_unrecognised_colour_is_a_question_mark(self):
        nodes = G.find_nodes(F.gate_canvas(((220, 324, 83), (390, 324, "blue"))))
        self.assertEqual([node.color for node in nodes], ["?", "blue"])
        self.assertEqual(nodes[0].share, 0.0)

    def test_dull_or_dark_shapes_are_not_nodes(self):
        frame = F.gate_canvas(((220, 324, "blue"),))
        for x, saturation, value in ((390, 90, 230), (560, 220, 150), (700, 60, 60)):
            cv2.rectangle(frame, (x - 16, 306), (x + 16, 342), F.hsv(105, saturation, value), -1)
        self.assertEqual(len(G.find_nodes(frame)), 1)
        cv2.rectangle(frame, (374, 306), (406, 342), F.hsv(105, 96, 156), -1)       # 过了门槛
        self.assertEqual(len(G.find_nodes(frame)), 2)

    def test_size_limits(self):
        def count(width, height):
            return len(G.find_nodes(block(width, height)))
        self.assertEqual([count(*size) for size in ((24, 26), (56, 60), (40, 40))], [1, 1, 1])
        self.assertEqual([count(*size) for size in ((23, 26), (24, 25), (57, 60), (56, 61), (12, 12), (70, 70))], [0] * 6)

    def test_sparse_shapes_are_not_nodes(self):
        frame = F.gate_canvas(())
        cv2.rectangle(frame, (300, 300), (339, 339), F.hsv(105, 220, 230), 5)        # 空心的框：实心程度不够
        self.assertEqual(G.find_nodes(frame), [])
        cv2.rectangle(frame, (300, 300), (339, 339), F.hsv(105, 220, 230), -1)
        self.assertEqual(len(G.find_nodes(frame)), 1)

    def test_wide_or_tall_shapes_are_not_nodes(self):
        def count(width, height):
            return len(G.find_nodes(block(width, height)))
        self.assertEqual((count(30, 40), count(29, 40)), (1, 0))                       # 宽高比不到 0.75 的不要
        # 偏宽的不按宽高比筛，只受大小上限管（和旧版一样：宽高比的上限只在切掉徽章之后才用）
        self.assertEqual((count(55, 40), count(56, 26)), (1, 1))

    def test_only_the_map_area_is_searched(self):
        frame = F.gate_canvas(((220, 324, "blue"),))
        for x, y in ((20, 300), (900, 300), (400, 30), (400, 680)):
            F.draw_node(frame, x, y, "red")
        self.assertEqual([(node.x, node.y) for node in G.find_nodes(frame)], [(220, 324)])

    def test_hairline_cracks_do_not_split_a_node(self):
        frame = F.gate_canvas(((220, 324, "blue"), (390, 324, "green")))
        frame[300:350, 220] = frame[10, 10]                            # 一条一像素宽的暗缝
        nodes = G.find_nodes(frame)
        self.assertEqual([(node.x, node.color) for node in nodes], [(220, "blue"), (390, "green")])
        self.assertTrue(31 <= nodes[0].w <= 34, nodes[0].w)

    def test_thin_bright_lines_do_not_join_a_node(self):
        frame = F.gate_canvas(((220, 324, "blue"), (390, 324, "green")))
        frame[324, 100:700] = F.hsv(105, 220, 230)                     # 一条一像素宽的亮线穿过两个节点
        nodes = G.find_nodes(frame)
        self.assertEqual([(node.x, node.color) for node in nodes], [(220, "blue"), (390, "green")])
        self.assertTrue(all(31 <= node.w <= 34 for node in nodes), [node.w for node in nodes])

    def test_no_frame(self):
        self.assertEqual(G.find_nodes(None), [])
        self.assertEqual(G.find_nodes(np.zeros((0, 0, 3), np.uint8)), [])
        self.assertEqual(G.find_nodes(F.gate_canvas(())), [])

    def test_other_frame_shapes(self):
        frame = F.gate_canvas(F.FIVE_NODES)
        big = cv2.resize(frame, (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertEqual([node.color for node in G.find_nodes(big)], ["blue", "green", "yellow", "red", "purple"])
        self.assertLessEqual(max(abs(a.x - b.x) + abs(a.y - b.y) for a, b in zip(G.find_nodes(big), G.find_nodes(frame))), 2)
        with_alpha = np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])
        self.assertEqual(len(G.find_nodes(with_alpha)), 5)


class Selected(unittest.TestCase):
    def test_the_bigger_node_is_selected(self):
        frame = F.gate_canvas(((220, 324, "blue"), (390, 324, "green", (43, 48)), (560, 324, "red")))
        self.assertEqual([node.selected for node in G.find_nodes(frame)], [False, True, False])

    def test_not_big_enough_is_not_selected(self):
        frame = F.gate_canvas(((220, 324, "blue"), (390, 324, "green", (35, 39)), (560, 324, "red")))
        self.assertEqual([node.selected for node in G.find_nodes(frame)], [False, False, False])

    def glowing(self, level):
        frame = F.gate_canvas(())
        cv2.circle(frame, (390, 324), 32, (level, level, level), -1)
        for x, color in ((220, "blue"), (390, "green"), (560, "red")):
            F.draw_node(frame, x, 324, color)
        return G.find_nodes(frame)

    def test_same_size_falls_back_to_the_glow(self):
        nodes = self.glowing(120)
        self.assertEqual([node.selected for node in nodes], [False, True, False])
        self.assertGreater(nodes[1].glow, 1.6 * nodes[0].glow)

    def test_faint_glow_is_not_enough(self):
        self.assertEqual([node.selected for node in self.glowing(40)], [False, False, False])

    def test_a_single_node_is_the_selected_one(self):
        self.assertEqual([node.selected for node in G.find_nodes(F.gate_canvas(((220, 324, "blue"),)))], [True])

    def test_glow_is_the_brightness_around_the_node(self):
        frame = F.gate_canvas(())
        cv2.rectangle(frame, (294, 294), (345, 345), (200, 200, 200), -1)
        cv2.rectangle(frame, (300, 300), (339, 339), F.hsv(105, 220, 230), -1)
        self.assertEqual(G.find_nodes(frame)[0].glow, 200.0)

    def test_glow_ring_is_six_pixels_wide(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        cv2.rectangle(frame, (294, 294), (345, 345), (200, 200, 200), -1)     # 往外 6 像素都是亮的
        cv2.rectangle(frame, (297, 297), (342, 342), (0, 0, 0), -1)           # 贴着节点的 3 像素是黑的
        cv2.rectangle(frame, (300, 300), (339, 339), F.hsv(105, 220, 230), -1)
        glow = G.find_nodes(frame)[0].glow
        self.assertTrue(90 < glow < 120, glow)                                # 外面 3 像素亮、里面 3 像素黑


class Chest(unittest.TestCase):
    def test_badge_touching_the_node(self):
        frame = F.gate_canvas(F.FIVE_NODES)
        with_badge(frame, 390, 324, gap=-2)
        nodes = G.find_nodes(frame)
        self.assertEqual([node.chest for node in nodes], [False, True, False, False, False])
        self.assertEqual((nodes[1].x, nodes[1].color), (390, "green"))
        self.assertLessEqual(abs(nodes[1].y - 324), 4)                 # 位置还是节点的中心，不被徽章拉偏
        self.assertTrue(28 <= nodes[1].h <= 45, nodes[1].h)            # 徽章那一截被切掉了（连体时整块有 60 高）

    def test_badge_a_little_below_the_node(self):
        frame = F.gate_canvas(F.FIVE_NODES)
        with_badge(frame, 220, 409, gap=6)
        self.assertEqual([node.chest for node in G.find_nodes(frame)], [False, False, False, True, False])

    def test_badge_far_away_does_not_count(self):
        frame = F.gate_canvas(F.FIVE_NODES)
        with_badge(frame, 560, 324, gap=30)
        F.paste(frame, BADGE, 650, 200)
        self.assertEqual([node.chest for node in G.find_nodes(frame)], [False] * 5)
        frame = F.gate_canvas(F.FIVE_NODES)
        with_badge(frame, 560, 324, gap=14)
        self.assertEqual([node.chest for node in G.find_nodes(frame)], [False, False, True, False, False])

    def test_tall_shape_without_a_badge_is_not_a_node(self):
        frame = F.gate_canvas(((220, 324, "blue"),))
        F.draw_node(frame, 390, 324, "green")
        cv2.rectangle(frame, (378, 340), (402, 362), F.hsv(55, 220, 230), -1)        # 下面连着一块同色的东西
        self.assertEqual([node.x for node in G.find_nodes(frame)], [220])

    def test_badge_on_any_background(self):
        frame = F.gate_canvas(((390, 324, "green"),))
        frame[330:372, 360:420] = F.hsv(55, 120, 120)                                # 徽章压在暗绿的底上
        F.draw_node(frame, 390, 324, "green")
        with_badge(frame, 390, 324, gap=2)
        self.assertTrue(G.find_nodes(frame)[0].chest)

    def test_worn_badge_still_counts(self):
        def chest(strength):
            frame = F.gate_canvas(((390, 324, "green"),))
            noise = np.random.default_rng(3).integers(0, 256, BADGE.shape, dtype=np.uint8)
            F.paste(frame, cv2.addWeighted(BADGE, 1 - strength, noise, strength, 0), 390 - 18, 324 + 18 + 6)
            return G.find_nodes(frame)[0].chest
        self.assertTrue(chest(0.3))                                           # 0.59 分
        self.assertFalse(chest(0.4))                                          # 0.46 分

    def test_tall_shape_with_a_badge_must_still_look_like_a_node(self):
        def head_and_stem(head_height):
            """一块 40 宽的头，下面连着一条 10 宽的细柄，总高 54；旁边有一个徽章。"""
            frame = block(40, head_height, x=370, y=300)
            cv2.rectangle(frame, (400, 300), (409, 353), F.hsv(105, 220, 230), -1)
            return F.paste(frame, BADGE, 352, 300 + head_height + 4)
        nodes = G.find_nodes(head_and_stem(36))                               # 头 40×36：像个节点
        self.assertEqual([(node.x, node.y, node.h, node.chest) for node in nodes], [(390, 318, 36, True)])
        self.assertEqual(G.find_nodes(head_and_stem(28)), [])                 # 头 40×28：太扁，不算

    def test_something_gold_but_not_the_badge(self):
        frame = F.gate_canvas(((390, 324, "green"),))
        cv2.rectangle(frame, (372, 348), (407, 371), F.hsv(22, 120, 140), -1)
        self.assertFalse(G.find_nodes(frame)[0].chest)


class RewardPanel(unittest.TestCase):
    def test_title_where_it_normally_is(self):
        geom = G.locate_reward_panel(F.gate_canvas(()))
        self.assertEqual((geom.scale, geom.tx, geom.ty, geom.canon), (1.0, 838.0, 286.0, (838, 286)))
        self.assertGreater(geom.score, 0.99)

    def test_title_moved(self):
        geom = G.locate_reward_panel(F.gate_canvas((), title=(880, 300)))
        self.assertEqual((geom.scale, geom.tx, geom.ty), (1.0, 880.0, 300.0))
        self.assertEqual(geom.point(G.CANON_SLOT0), (888, 329))

    def test_scaled_interface(self):
        for scale in (0.9, 1.1):
            frame = F.gate_canvas((), title=None)
            F.paste(frame, template(G.TITLE), 838, 286, scale)
            geom = G.locate_reward_panel(frame)
            # 模板只有 54×20，缩放估得比较粗；位置是准的
            self.assertLess(abs(geom.scale - scale), 0.1, scale)
            self.assertNotEqual(geom.scale, 1.0)
            self.assertTrue(abs(geom.tx - 838) <= 3 and abs(geom.ty - 286) <= 3, (geom.tx, geom.ty))
            self.assertGreater(geom.score, 0.75)

    def scaled(self, scale, at=(838, 286)):
        frame = F.gate_canvas((), title=None)
        return G.locate_reward_panel(F.paste(frame, template(G.TITLE), *at, scale))

    def test_slightly_scaled_title_is_not_taken_as_unscaled(self):
        # 不缩放去比也有 0.78 分，但没到直接采用的分数，所以接着试别的大小，找到 0.965
        geom = self.scaled(0.96)
        self.assertLess(abs(geom.scale - 0.96), 0.01)
        self.assertGreater(geom.score, 0.95)

    def test_scale_is_refined_and_confirmed_at_full_size(self):
        geom = self.scaled(0.86, at=(838, 287))
        self.assertAlmostEqual(geom.scale, 0.86, places=3)                    # 粗扫只到 0.85，细扫才到 0.86
        self.assertEqual((geom.tx, geom.ty), (838.0, 287.0))
        self.assertGreater(geom.score, 0.995)                                 # 缩小一半的画面上只有 0.989

    def test_not_there(self):
        self.assertIsNone(G.locate_reward_panel(F.gate_canvas((), title=None)))
        self.assertIsNone(G.locate_reward_panel(None))

    def test_only_the_upper_right_block_is_searched(self):
        for at in ((300, 286), (838, 420), (838, 200), (1200, 286)):
            self.assertIsNone(G.locate_reward_panel(F.gate_canvas((), title=at)), at)

    def noisy(self, strength):
        title = template(G.TITLE)
        noise = np.random.default_rng(5).integers(0, 256, title.shape, dtype=np.uint8)
        frame = F.gate_canvas((), title=None)
        return F.paste(frame, cv2.addWeighted(title, 1 - strength, noise, strength, 0), 838, 286)

    def test_weak_match_is_rejected(self):
        self.assertIsNone(G.locate_reward_panel(self.noisy(0.8)))
        self.assertGreater(G.locate_reward_panel(self.noisy(0.3)).score, 0.9)


class Geometry(unittest.TestCase):
    def test_points_and_rectangles(self):
        geom = G.Geom(1.1, 850, 300)
        self.assertEqual(geom.point((838, 286)), (850, 300))
        self.assertEqual(geom.point((848, 296)), (861, 311))
        self.assertEqual(geom.rect(848, 296, 49, 47), (861, 311, 54, 52))
        self.assertEqual(G.Geom(0.01, 0, 0).rect(838, 286, 1, 1)[2:], (1, 1))
        self.assertEqual(G.Geom(1.0, 5, 6, canon=(0, 0)).point((10, 10)), (15, 16))

    def test_crop(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[315:362, 846:895] = 9
        geom = G.Geom(1.0, 838, 286)
        patch = geom.crop(frame, 846, 315, 49, 47)
        self.assertEqual(patch.shape, (47, 49, 3))
        self.assertTrue((patch == 9).all())
        patch[:] = 1                                                   # 是拷贝，不会改到画面
        self.assertTrue((frame[315:362, 846:895] == 9).all())
        self.assertEqual(geom.crop(frame, 846, 315, 49, 47, (51, 51)).shape, (51, 51, 3))

    def test_crop_at_the_edge(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        geom = G.Geom(1.0, 838, 286)
        self.assertEqual(geom.crop(frame, 1270, 710, 30, 30).shape, (10, 10, 3))
        frame[0:30, 0:30] = 5
        moved = geom.crop(frame, -10, -10, 30, 30)                     # 左上出界：整块往里挪，大小不变（和旧版一样）
        self.assertEqual(moved.shape, (30, 30, 3))
        self.assertTrue((moved == 5).all())
        self.assertIsNone(geom.crop(frame, 1280, 100, 30, 30))
        self.assertIsNone(geom.crop(frame, 100, 720, 30, 30))
        self.assertIsNone(geom.crop(frame, -30, 100, 30, 30))
        self.assertIsNone(geom.crop(frame, 1278, 100, 30, 30))         # 只剩两列
        self.assertIsNotNone(geom.crop(frame, 1277, 100, 30, 30))
        self.assertIsNone(geom.crop(None, 100, 100, 30, 30))

    def test_frames_are_brought_to_three_channels_at_the_base_size(self):
        grey = np.full((720, 1280), 7, np.uint8)
        self.assertEqual(G.to_bgr(grey).shape, (720, 1280, 3))
        self.assertEqual(G.to_bgr(np.zeros((720, 1280, 4), np.uint8)).shape, (720, 1280, 3))
        self.assertEqual(G.to_bgr(np.zeros((1080, 1920, 3), np.uint8)).shape, (720, 1280, 3))
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertIs(G.to_bgr(frame), frame)
        for odd in (None, "x", np.zeros((0, 0, 3), np.uint8), np.zeros((2, 2, 2, 2), np.uint8)):
            self.assertIsNone(G.to_bgr(odd))


class Refresh(unittest.TestCase):
    def test_button_centre(self):
        self.assertEqual(G.locate_refresh(F.gate_canvas(())), (746, 511))
        self.assertEqual(G.locate_refresh(F.gate_canvas((), refresh=(700, 480))), (764, 497))

    def test_scaled_button(self):
        for scale in (0.92, 1.08):
            frame = F.gate_canvas((), refresh=None)
            F.paste(frame, template(G.REFRESH), 682, 494, scale)
            x, y = G.locate_refresh(frame)
            self.assertTrue(abs(x - (682 + 64 * scale)) <= 3 and abs(y - (494 + 17 * scale)) <= 3, (scale, x, y))

    def test_scaled_button_is_located_on_the_half_size_frame_only(self):
        frame = F.gate_canvas((), refresh=None)
        F.paste(frame, template(G.REFRESH), 682, 494, 0.91)
        self.assertEqual(G.locate_refresh(frame), (741, 510))

    def test_not_there(self):
        self.assertIsNone(G.locate_refresh(F.gate_canvas((), refresh=None)))
        self.assertIsNone(G.locate_refresh(F.gate_canvas((), refresh=(300, 494))))
        self.assertIsNone(G.locate_refresh(F.gate_canvas((), refresh=(682, 300))))
        self.assertIsNone(G.locate_refresh(None))


class IsGate(unittest.TestCase):
    def test_refresh_button_is_enough(self):
        self.assertTrue(G.is_gate(F.gate_canvas((), title=None)))

    def test_a_poor_likeness_of_the_title_is_not_enough(self):
        """副本里的伤害数字能有七成像，地上的特效又像节点（2026-12-24 反馈）。真的界面上是 0.999。"""
        frame = F.gate_canvas(F.FIVE_NODES, refresh=None)
        for score, gate in ((0.74, False), (0.85, False), (0.95, True)):
            with mock.patch.object(G, "locate_reward_panel", return_value=G.Geom(1.0, 838, 286, score)):
                self.assertEqual(G.is_gate(frame), gate, score)

    def test_reward_title_with_three_nodes(self):
        self.assertTrue(G.is_gate(F.gate_canvas(F.FIVE_NODES[:3], refresh=None)))
        self.assertFalse(G.is_gate(F.gate_canvas(F.FIVE_NODES[:2], refresh=None)))

    def test_nodes_alone_are_not_enough(self):
        self.assertFalse(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=None, refresh=None)))

    def test_reward_title_in_the_wrong_place_is_another_page(self):
        # 日常任务页也有「通关奖励」四个字，但偏右
        self.assertFalse(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=(1068, 286), refresh=None)))
        self.assertTrue(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=(898, 286), refresh=None)))
        self.assertFalse(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=(899, 286), refresh=None)))
        self.assertTrue(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=(838, 321), refresh=None)))
        self.assertFalse(G.is_gate(F.gate_canvas(F.FIVE_NODES, title=(838, 322), refresh=None)))

    def test_other_screens(self):
        self.assertFalse(G.is_gate(F.plain()))
        self.assertFalse(G.is_gate(None))


def claim_frame(pixels=89, color=(255, 255, 255), at=(1115, 286)):
    """右上角的「领取奖励」按钮：蓝底上有 `pixels` 个字的像素。"""
    frame = F.gate_canvas(F.FIVE_NODES)
    button = np.empty((22 * 65, 3), np.uint8)
    button[:] = F.hsv(105, 200, 220)
    button[:pixels] = color
    frame[at[1]:at[1] + 22, at[0]:at[0] + 65] = button.reshape(22, 65, 3)
    return frame


class ClaimButton(unittest.TestCase):
    def test_lit_button_has_white_text(self):
        self.assertEqual(G.claim_brightness(claim_frame(89)), 89)
        self.assertTrue(G.claimable(claim_frame(89)))

    def test_grey_button(self):
        frame = claim_frame(0)
        frame[286:308, 1115:1180] = (90, 90, 90)
        frame[290:300, 1120:1170] = (150, 150, 150)                   # 灰字
        self.assertEqual(G.claim_brightness(frame), 0)
        self.assertFalse(G.claimable(frame))

    def test_needs_twenty_bright_pixels(self):
        self.assertFalse(G.claimable(claim_frame(19)))
        self.assertTrue(G.claimable(claim_frame(20)))

    def test_only_bright_and_colourless_pixels_count(self):
        self.assertEqual(G.claim_brightness(claim_frame(50, (170, 170, 170))), 0)      # 不够亮
        self.assertEqual(G.claim_brightness(claim_frame(50, (171, 171, 171))), 50)
        self.assertEqual(G.claim_brightness(claim_frame(50, F.hsv(105, 80, 255))), 0)  # 有颜色
        self.assertEqual(G.claim_brightness(claim_frame(50, F.hsv(105, 70, 255))), 50)
        self.assertEqual(G.claim_brightness(claim_frame(0)), 0)                        # 只有蓝底

    def test_only_the_button_area_is_looked_at(self):
        for at in ((1049, 286), (1181, 286), (1115, 263), (1115, 309)):
            self.assertEqual(G.claim_brightness(claim_frame(89, at=at)), 0, at)
        self.assertEqual(G.claim_brightness(claim_frame(1430, at=(1115, 285))), 65 * 21)

    def test_edges_of_the_button_area(self):
        def lit(x0, y0, x1, y1):
            frame = claim_frame(0)
            frame[y0:y1, x0:x1] = (255, 255, 255)
            return G.claim_brightness(frame)
        self.assertEqual(lit(1179, 286, 1180, 308), 22)               # 最右一列
        self.assertEqual(lit(1180, 286, 1181, 308), 0)
        self.assertEqual(lit(1115, 286, 1116, 308), 22)               # 最左一列
        self.assertEqual(lit(1114, 286, 1115, 308), 0)
        self.assertEqual(lit(1115, 307, 1180, 308), 65)               # 最下一行
        self.assertEqual(lit(1115, 308, 1180, 309), 0)
        self.assertEqual(lit(1115, 286, 1180, 287), 65)               # 最上一行
        self.assertEqual(lit(1115, 285, 1180, 286), 0)

    def test_other_frames(self):
        self.assertEqual(G.claim_brightness(None), 0)
        self.assertFalse(G.claimable(None))
        big = cv2.resize(claim_frame(1430), (2560, 1440), interpolation=cv2.INTER_NEAREST)
        self.assertTrue(G.claimable(big))
        frame = claim_frame(89)
        self.assertEqual(G.claim_brightness(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])), 89)


def attempts_reader(*texts):
    return ocr.Reader(FakeEngine([[box(30, 30), text, 0.9] for text in texts]))


class Attempts(unittest.TestCase):
    FRAME = np.zeros((720, 1280, 3), np.uint8)

    def test_reads_current_and_limit(self):
        for text, expected in (("4 / 6", (4, 6)), ("4/6", (4, 6)), ("0 /6", (0, 6)), ("12 / 6", (12, 6))):
            self.assertEqual(G.read_attempts(self.FRAME, attempts_reader(text)), expected)

    def test_other_text_around_the_numbers(self):
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("次数3/6")), (3, 6))
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("奖励可获得次数", "2 / 6")), (2, 6))
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("1人副本", "5 / 6")), (5, 6))

    def test_first_two_numbers_are_used(self):
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("3:6:9")), (3, 6))
        # 空格先被去掉，所以只隔着空格的两个数会连成一个，读不出来（和旧版一样）
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("3 6")), (None, None))

    def test_unreadable(self):
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader()), (None, None))
        self.assertEqual(G.read_attempts(self.FRAME, attempts_reader("奖励", "6")), (None, None))
        self.assertEqual(G.read_attempts(None, attempts_reader("4 / 6")), (None, None))
        self.assertEqual(G.read_attempts(self.FRAME, ocr.Reader(load=lambda: 1 / 0)), (None, None))

    def test_only_that_line_is_read_at_triple_size(self):
        engine = FakeEngine([[box(30, 30), "4 / 6", 0.9]])
        frame = self.FRAME.copy()
        frame[480:540, 900:1060] = 77
        G.read_attempts(frame, ocr.Reader(engine))
        self.assertEqual(engine.calls[0][0].shape, (180, 480, 3))
        self.assertTrue((engine.calls[0][0] == 77).all())


def dialog_frame(digit_columns=6, at=(600, 350), start=46):
    """刷新确认框。数字画成 `digit_columns` 列宽的白块，从那一小条的第 `start` 列开始。"""
    frame = F.plain() // 2
    F.paste(frame, template(G.CONFIRM), *at)
    x, y = at[0] + 43, at[1] + 20
    strip_x, strip_y = x - 113, y - 44
    frame[strip_y + 4:strip_y + 14, strip_x + 2:strip_x + 44] = 200          # 「刷新次数」四个字
    if digit_columns:
        frame[strip_y + 4:strip_y + 14, strip_x + start:strip_x + start + digit_columns] = 230
    return frame


def count_reader(*lines):
    """按顺序回答每一次单行识别。"""
    lines = list(lines)

    class Engine(FakeEngine):
        def __call__(self, image, **options):
            self.calls.append((image, options))
            answer = lines.pop(0) if lines else None
            if isinstance(answer, Exception):
                raise answer
            return (None if answer is None else [list(answer)]), [0.01]

    engine = Engine()
    return ocr.Reader(engine), engine


class RefreshDialog(unittest.TestCase):
    def test_anchor_is_the_centre_of_the_confirm_button(self):
        self.assertEqual(G.refresh_anchor(dialog_frame()), (643, 370))
        self.assertEqual(G.refresh_anchor(dialog_frame(at=(450, 335))), (493, 355))
        self.assertTrue(G.has_refresh_dialog(dialog_frame()))

    def test_no_dialog(self):
        self.assertIsNone(G.refresh_anchor(F.gate_canvas(F.FIVE_NODES)))
        self.assertFalse(G.has_refresh_dialog(F.gate_canvas(F.FIVE_NODES)))
        self.assertIsNone(G.refresh_anchor(None))

    def test_button_outside_the_dialog_area_does_not_count(self):
        for at in ((600, 200), (600, 500), (200, 350), (900, 350)):
            self.assertIsNone(G.refresh_anchor(dialog_frame(at=at)), at)

    def test_weak_match_is_rejected(self):
        frame = F.plain() // 2
        confirm = template(G.CONFIRM)
        noise = np.random.default_rng(5).integers(0, 256, confirm.shape, dtype=np.uint8)
        F.paste(frame, cv2.addWeighted(confirm, 0.4, noise, 0.6, 0), 600, 350)
        self.assertIsNone(G.refresh_anchor(frame))
        F.paste(frame, cv2.addWeighted(confirm, 0.8, noise, 0.2, 0), 600, 350)
        self.assertEqual(G.refresh_anchor(frame), (643, 370))


class RefreshCount(unittest.TestCase):
    def read(self, frame, *lines, anchor=None):
        reader, engine = count_reader(*lines)
        return G.read_refresh_count(frame, anchor, reader), engine

    def test_one_digit(self):
        count, engine = self.read(dialog_frame(6), ("刷新次数7", 0.95), ("刷新次数7", 0.9))
        self.assertEqual(count, 7)
        self.assertEqual([call[0].shape for call in engine.calls], [(45, 177, 3), (75, 295, 3)])   # 右边裁紧了
        self.assertEqual(engine.calls[0][1], {"use_det": False, "use_cls": False})

    def test_two_and_three_digits_use_the_whole_strip(self):
        count, engine = self.read(dialog_frame(11), ("刷新次数12", 0.95), ("刷新次数12", 0.95))
        self.assertEqual(count, 12)
        self.assertEqual([call[0].shape for call in engine.calls], [(54, 243, 3), (90, 405, 3)])
        self.assertEqual(self.read(dialog_frame(17), ("刷新次数120", 0.95), ("刷新次数120", 0.95))[0], 120)

    def test_zero_is_read_as_zero(self):
        self.assertEqual(self.read(dialog_frame(6), ("刷新次数0", 0.95), ("刷新次数0", 0.95))[0], 0)

    def test_spaces_in_the_text_are_ignored(self):
        self.assertEqual(self.read(dialog_frame(6), ("刷新次数 3", 0.95), ("刷新 次数3", 0.95))[0], 3)

    def test_two_readings_must_agree(self):
        self.assertIsNone(self.read(dialog_frame(6), ("刷新次数7", 0.95), ("刷新次数1", 0.95))[0])

    def test_number_of_digits_must_match_the_ink(self):
        self.assertIsNone(self.read(dialog_frame(6), ("刷新次数10", 0.95), ("刷新次数10", 0.95))[0])
        self.assertIsNone(self.read(dialog_frame(11), ("刷新次数0", 0.95), ("刷新次数0", 0.95))[0])
        self.assertIsNone(self.read(dialog_frame(17), ("刷新次数12", 0.95), ("刷新次数12", 0.95))[0])

    def test_score_must_be_high(self):
        self.assertIsNone(self.read(dialog_frame(11), ("刷新次数12", 0.84), ("刷新次数12", 0.95))[0])
        self.assertIsNone(self.read(dialog_frame(11), ("刷新次数12", 0.95), ("刷新次数12", 0.84))[0])
        self.assertIsNone(self.read(dialog_frame(11), ("刷新次数12", 1.01), ("刷新次数12", 0.95))[0])
        self.assertEqual(self.read(dialog_frame(11), ("刷新次数12", 0.85), ("刷新次数12", 1.0))[0], 12)

    def test_text_must_be_exactly_the_count(self):
        for text in ("刷新次数", "刷新次数07", "刷新次数1234", "刷新次数x", "次数3", "刷新次数3次", "3"):
            self.assertIsNone(self.read(dialog_frame(11), (text, 0.95), (text, 0.95))[0], text)

    def test_nothing_may_follow_or_precede_the_count(self):
        for text in ("刷新次数3次", "x刷新次数3", "刷新次数3 / 6"):
            self.assertIsNone(self.read(dialog_frame(6), (text, 0.95), (text, 0.95), (text, 0.95), (text, 0.95))[0], text)

    def test_one_digit_gets_a_second_try_with_a_looser_crop(self):
        count, engine = self.read(dialog_frame(6), ("刷新次数?", 0.95), ("刷新次数7", 0.95), ("刷新次数7", 0.95))
        self.assertEqual(count, 7)
        self.assertEqual([call[0].shape for call in engine.calls], [(45, 177, 3), (48, 177, 3), (80, 295, 3)])

    def test_second_try_only_after_the_first_reading_fails(self):
        # 第一遍读出来了、第二遍不对：不再换裁法，直接放弃
        count, engine = self.read(dialog_frame(6), ("刷新次数7", 0.95), ("刷新次数?", 0.95), ("刷新次数7", 0.95))
        self.assertIsNone(count)
        self.assertEqual(len(engine.calls), 2)
        # 换了裁法还读不出来：放弃
        count, engine = self.read(dialog_frame(6), ("x", 0.95), ("y", 0.95), ("刷新次数7", 0.95))
        self.assertIsNone(count)
        self.assertEqual(len(engine.calls), 2)
        # 两位数没有第二种裁法
        count, engine = self.read(dialog_frame(11), ("x", 0.95), ("刷新次数12", 0.95), ("刷新次数12", 0.95))
        self.assertIsNone(count)
        self.assertEqual(len(engine.calls), 1)

    def test_engine_failure_is_never_zero(self):
        self.assertIsNone(self.read(dialog_frame(6), RuntimeError("坏了"))[0])
        self.assertIsNone(self.read(dialog_frame(6), None)[0])
        self.assertIsNone(self.read(dialog_frame(6), ("刷新次数7", 0.95), None)[0])
        self.assertIsNone(G.read_refresh_count(dialog_frame(6), reader=ocr.Reader(load=lambda: 1 / 0)))

    def test_ink_decides_before_the_engine_is_asked(self):
        for frame in (dialog_frame(0), dialog_frame(6, start=50), dialog_frame(8), dialog_frame(14), dialog_frame(20)):
            count, engine = self.read(frame, ("刷新次数7", 0.95), ("刷新次数7", 0.95))
            self.assertIsNone(count)
            self.assertEqual(engine.calls, [])

    def test_ink_width_limits(self):
        def width_used(columns):
            _count, engine = self.read(dialog_frame(columns), None)
            return engine.calls[0][0].shape[1] if engine.calls else None
        self.assertEqual([width_used(columns) for columns in (1, 6, 7)], [177, 177, 177])       # 一位数：裁紧了的
        self.assertEqual([width_used(columns) for columns in (8, 9, 13)], [None, 243, 243])     # 两位数：9~13 列
        self.assertEqual([width_used(columns) for columns in (14, 15, 19, 20)], [None, 243, 243, None])
        _count, engine = self.read(dialog_frame(6, start=49), None)
        self.assertEqual(len(engine.calls), 1)                                                 # 起点最多偏 3 列

    def test_faint_ink_does_not_count(self):
        frame = dialog_frame(0)
        x, y = 643 - 113, 370 - 44
        frame[y + 4:y + 14, x + 46:x + 52] = 110                       # 不够亮
        self.assertEqual(self.read(frame, ("刷新次数7", 0.95))[1].calls, [])
        frame[y + 4:y + 14, x + 46:x + 52] = frame[y + 20, x + 46]     # 擦掉
        frame[y + 4:y + 5, x + 46:x + 52] = 230                        # 每列只有一个亮点
        self.assertEqual(self.read(frame, ("刷新次数7", 0.95))[1].calls, [])
        frame[y + 4:y + 6, x + 46:x + 52] = (230, 230, 100)            # 有颜色的不算白字
        self.assertEqual(self.read(frame, ("刷新次数7", 0.95))[1].calls, [])
        frame[y + 4:y + 6, x + 46:x + 52] = 111
        self.assertTrue(self.read(frame, ("刷新次数7", 0.95))[1].calls)

    def test_no_dialog_or_given_anchor(self):
        count, engine = self.read(F.gate_canvas(F.FIVE_NODES), ("刷新次数7", 0.95))
        self.assertIsNone(count)
        self.assertEqual(engine.calls, [])
        moved = dialog_frame(6, at=(500, 340))
        self.assertEqual(self.read(moved, ("刷新次数7", 0.95), ("刷新次数7", 0.95))[0], 7)
        self.assertEqual(self.read(moved, ("刷新次数7", 0.95), ("刷新次数7", 0.95), anchor=(543, 360))[0], 7)
        self.assertEqual(self.read(moved, ("刷新次数7", 0.95), anchor=(643, 370))[1].calls, [])   # 给错了位置：那里没有字


@unittest.skipUnless(os.environ.get("ANNA_TEST_OCR") == "1", "要跑真的识别引擎：设 ANNA_TEST_OCR=1")
class RealEngine(unittest.TestCase):
    def draw(self, frame, at, words, size):
        from PIL import Image, ImageDraw, ImageFont
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", size)
        ImageDraw.Draw(image).text(at, words, font=font, fill=(225, 225, 225))
        frame[:] = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    def test_attempts_and_refresh_count(self):
        reader = ocr.Reader()
        frame = F.gate_canvas(F.FIVE_NODES)
        self.draw(frame, (930, 495), "4 / 6", 16)
        self.assertEqual(G.read_attempts(frame, reader), (4, 6))
        read = {}
        for number in (3, 15, 120):
            frame = F.plain() // 2
            cv2.rectangle(frame, (400, 250), (880, 440), (38, 34, 30), -1)
            F.paste(frame, template(G.CONFIRM), 600, 350)
            self.draw(frame, (643 - 113 + 1, 370 - 44), f"刷新次数{number}", 11)
            read[number] = G.read_refresh_count(frame, reader=reader)
        self.assertTrue(all(got in (None, number) for number, got in read.items()), read)   # 读不清可以，读错不行
        self.assertGreaterEqual(sum(got is not None for got in read.values()), 2, read)


if __name__ == "__main__":
    unittest.main()
