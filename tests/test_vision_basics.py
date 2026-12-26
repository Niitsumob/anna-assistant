import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import arena as A  # noqa: E402
import frames as F  # noqa: E402
from anna.vision import advance, hud, motion  # noqa: E402
from anna.vision.frame import normalize  # noqa: E402
from anna.vision.stamp import stamp  # noqa: E402


def paste(frame, sign):
    """把图案按它的蒙版贴上去，周围的背景不动。"""
    name, (x, y) = sign
    colour, mask = stamp(name)
    area = frame[y:y + mask.shape[0], x:x + mask.shape[1]]
    area[mask > 0] = colour[mask > 0]
    return frame


class Normalizing(unittest.TestCase):
    def test_base_size_is_returned_untouched(self):
        frame = F.blank()
        self.assertIs(normalize(frame), frame)

    def test_other_sizes_are_scaled_to_the_base(self):
        for size in ((1440, 2560), (720, 1317), (576, 1024), (1400, 2560)):
            self.assertEqual(normalize(F.blank(size=size)).shape, (720, 1280, 3), size)

    def test_scaling_averages_instead_of_skipping_pixels(self):
        big = np.zeros((1440, 2560, 3), np.uint8)
        big[::2, ::2] = 200                            # 每四个像素亮一个
        small = normalize(big)
        self.assertEqual(int(small.min()), 50)
        self.assertEqual(int(small.max()), 50)

    def test_not_a_picture(self):
        for bad in (None, "x", 5, np.zeros((0, 0, 3), np.uint8), np.zeros(7, np.uint8)):
            self.assertIsNone(normalize(bad))


class Bars(unittest.TestCase):
    def test_full_bars_read_as_one(self):
        frame = F.battle(1.0, 1.0)
        self.assertEqual(hud.hp_ratio(frame), 1.0)
        self.assertEqual(hud.mana_ratio(frame), 1.0)

    def test_partial_bars(self):
        for hp, mp in ((0.5, 0.25), (0.781, 0.1), (0.02, 0.98)):
            frame = F.battle(hp, mp)
            self.assertAlmostEqual(hud.hp_ratio(frame), hp, delta=0.004, msg=str(hp))
            self.assertAlmostEqual(hud.mana_ratio(frame), mp, delta=0.004, msg=str(mp))

    def test_bars_are_read_independently(self):
        frame = F.battle(1.0, None)
        self.assertEqual((hud.hp_ratio(frame), hud.mana_ratio(frame)), (1.0, 0.0))
        frame = F.battle(None, 1.0)
        self.assertEqual((hud.hp_ratio(frame), hud.mana_ratio(frame)), (0.0, 1.0))

    def test_empty_bars_and_missing_frames_read_as_zero(self):
        self.assertEqual(hud.hp_ratio(F.blank()), 0.0)
        self.assertEqual(hud.mana_ratio(F.blank()), 0.0)
        for bad in (None, np.zeros((0, 0, 3), np.uint8)):
            self.assertEqual((hud.hp_ratio(bad), hud.mana_ratio(bad), hud.hud_present(bad)), (0.0, 0.0, 0.0))

    def test_ratio_is_the_rightmost_filled_column(self):
        frame = F.battle(None, None)
        frame[670:680, 249 + 100:249 + 110] = F.HP_COLOUR      # 中间孤立的一段
        self.assertAlmostEqual(hud.hp_ratio(frame), 110 / 248)

    def test_a_few_stray_pixels_do_not_count(self):
        frame = F.battle(None, None)
        frame[670:674, 249 + 200] = F.HP_COLOUR                # 一列只有 4 个
        self.assertEqual(hud.hp_ratio(frame), 0.0)
        frame[670:675, 249 + 200] = F.HP_COLOUR                # 5 个就算
        self.assertAlmostEqual(hud.hp_ratio(frame), 201 / 248)

    def test_decorations_right_of_the_bar_are_ignored(self):
        frame = F.battle(0.5, 0.5)
        frame[668:702, 249 + 248:249 + 270] = F.MP_COLOUR
        self.assertAlmostEqual(hud.mana_ratio(frame), 0.5, delta=0.004)

    def test_colour_outside_the_bar_rows_is_ignored(self):
        frame = F.battle(None, None)
        frame[640:668, 249:497] = F.HP_COLOUR
        frame[702:720, 249:497] = F.MP_COLOUR
        self.assertEqual((hud.hp_ratio(frame), hud.mana_ratio(frame)), (0.0, 0.0))

    def test_dull_colours_are_not_the_bar(self):
        frame = F.battle(None, None)
        frame[668:686, 249:497] = F.hsv(55, 80, 200)           # 饱和度不够
        frame[688:702, 249:497] = F.hsv(92, 200, 90)           # 太暗（空蓝条的底色）
        self.assertEqual((hud.hp_ratio(frame), hud.mana_ratio(frame)), (0.0, 0.0))

    def test_other_resolutions_scale(self):
        for size in ((1440, 2560), (1080, 1920)):
            frame = F.battle(0.5, 0.25, size=size)
            self.assertAlmostEqual(hud.hp_ratio(frame), 0.5, delta=0.01, msg=str(size))
            self.assertAlmostEqual(hud.mana_ratio(frame), 0.25, delta=0.01, msg=str(size))

    def test_four_channel_frames_work(self):
        frame = np.dstack([F.battle(0.5, 0.5), np.full((720, 1280), 255, np.uint8)])
        self.assertAlmostEqual(hud.hp_ratio(frame), 0.5, delta=0.004)


class Triggers(unittest.TestCase):
    def setUp(self):
        self.frame = F.battle(hp=0.6, mp=0.3)

    def met(self, when, threshold):
        return hud.trigger_met({"when": when, "threshold": threshold}, self.frame)

    def test_mana(self):
        self.assertTrue(self.met("mana_below", 0.35))
        self.assertFalse(self.met("mana_below", 0.25))

    def test_hp(self):
        self.assertTrue(self.met("hp_below", 0.65))
        self.assertFalse(self.met("hp_below", 0.55))

    def test_either(self):
        self.assertTrue(self.met("mana_or_hp_below", 0.35))
        self.assertFalse(self.met("mana_or_hp_below", 0.25))
        self.frame = F.battle(hp=0.2, mp=0.9)
        self.assertTrue(self.met("mana_or_hp_below", 0.35))

    def test_default_threshold_is_half(self):
        self.assertTrue(hud.trigger_met({"when": "mana_below"}, self.frame))
        self.assertFalse(hud.trigger_met({"when": "hp_below"}, self.frame))

    def test_unknown_kind_never_fires(self):
        self.assertFalse(self.met("", 1.0))
        self.assertFalse(self.met("stamina_below", 1.0))
        self.assertFalse(hud.trigger_met({}, self.frame))

    def test_kinds_offered_to_the_editor(self):
        self.assertEqual(list(hud.TRIGGER_KINDS), ["mana_below", "hp_below", "mana_or_hp_below"])
        for kind in hud.TRIGGER_KINDS:
            self.assertTrue(hud.trigger_met({"when": kind, "threshold": 1.01}, self.frame), kind)


class SkillBar(unittest.TestCase):
    def test_share_of_colourful_pixels(self):
        self.assertAlmostEqual(hud.hud_present(F.battle(None, None, skill_bar=0.5)), 0.5, delta=0.01)
        self.assertAlmostEqual(hud.hud_present(F.battle(None, None, skill_bar=1.0)), 1.0, delta=0.01)

    def test_loading_screen_has_no_skill_bar(self):
        self.assertEqual(hud.hud_present(F.blank()), 0.0)
        self.assertEqual(hud.hud_present(np.zeros((720, 1280, 3), np.uint8)), 0.0)

    def test_grey_or_dark_pixels_do_not_count(self):
        frame = F.blank()
        frame[633:712, 486:921] = (150, 150, 150)
        self.assertEqual(hud.hud_present(frame), 0.0)
        frame[633:712, 486:921] = F.hsv(140, 220, 80)
        self.assertEqual(hud.hud_present(frame), 0.0)

    def test_only_the_skill_bar_area_counts(self):
        frame = F.blank()
        frame[:600] = F.hsv(140, 220, 200)
        frame[633:712, :480] = F.hsv(140, 220, 200)
        frame[633:712, 925:] = F.hsv(140, 220, 200)
        self.assertEqual(hud.hud_present(frame), 0.0)

    def test_other_resolutions(self):
        self.assertAlmostEqual(hud.hud_present(F.battle(None, None, skill_bar=0.5, size=(1440, 2560))), 0.5, delta=0.01)


class AdvanceSign(unittest.TestCase):
    """「前进」标识。以前数青色像素，汽车、广告牌、天空、伤害数字都会算进去。"""

    def assertSide(self, frame, side, note=None):
        seen = advance.detect_advance(frame)
        self.assertEqual(seen.side, side, (note, str(seen)))

    def test_no_sign(self):
        for frame in (A.ground(), F.blank(), np.full((720, 1280, 3), 128, np.uint8), None):
            self.assertSide(frame, "none")

    def test_either_side(self):
        left = advance.detect_advance(A.draw_sign(A.ground(), advance.LEFT_SIGN))
        self.assertEqual(left.side, "left")
        self.assertGreater(left.left, 0.9)
        self.assertLess(left.right, 0.4)
        self.assertSide(A.draw_sign(A.ground(), advance.RIGHT_SIGN), "right")
        self.assertRegex(str(left), r"^left\(左=.* 右=.*\)$")

    def test_background_does_not_matter(self):
        for colour in ((20, 20, 30), (220, 220, 220), (60, 70, 170), (190, 120, 60)):
            frame = np.full((720, 1280, 3), colour, np.uint8)
            self.assertSide(paste(frame, advance.RIGHT_SIGN), "right", colour)

    def test_fading_sign(self):
        plain = A.ground()
        lit = paste(plain.copy(), advance.LEFT_SIGN)
        self.assertSide(cv2.addWeighted(plain, 0.35, lit, 0.65, 0), "left")
        self.assertSide(cv2.addWeighted(plain, 0.98, lit, 0.02, 0), "none")

    def test_blue_and_white_things_are_not_the_sign(self):
        for colour in (F.hsv(95, 200, 230), (255, 255, 255), F.hsv(110, 220, 250)):
            frame = A.ground()
            frame[330:380, 40:130] = frame[330:380, 1150:1240] = colour       # 青色、白色的块
            self.assertSide(frame, "none", colour)
        frame = A.ground()
        cv2.putText(frame, "728", (20, 385), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 230, 120), 9)     # 伤害数字
        cv2.ellipse(frame, (1190, 360), (60, 26), 0, 0, 360, (250, 200, 90), -1)                  # 车窗
        self.assertSide(frame, "none")

    def test_sign_somewhere_else_does_not_count(self):
        name, (x, y) = advance.LEFT_SIGN
        self.assertSide(paste(A.ground(), (name, (x + 60, y))), "none")
        self.assertSide(paste(A.ground(), (name, (x, y - 90))), "none")
        self.assertSide(paste(A.ground(), (name, (x + 1, y + 1))), "left")    # 差一两个像素不要紧

    def test_flashing_sign_is_caught_over_several_frames(self):
        frames = [A.ground(), A.draw_sign(A.ground(), advance.RIGHT_SIGN), A.ground()]
        self.assertEqual(advance.detect_advance_multi(frames).side, "right")
        self.assertEqual(advance.detect_advance_multi([A.ground()] * 3).side, "none")
        self.assertEqual(advance.detect_advance_multi([]).side, "none")

    def test_other_resolutions(self):
        frame = A.draw_sign(A.ground(), advance.LEFT_SIGN)
        for size in ((2560, 1440), (1920, 1080)):
            self.assertSide(cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR), "left", size)


class AreaBreak(unittest.TestCase):
    def test_the_words(self):
        for colour in ((20, 20, 30), (200, 200, 200), (190, 120, 60)):
            frame = np.full((720, 1280, 3), colour, np.uint8)
            self.assertFalse(advance.is_area_break(frame), colour)
            self.assertTrue(advance.is_area_break(paste(frame, advance.BREAK_SIGN)), colour)
        self.assertFalse(advance.is_area_break(None))

    def test_blue_glass_building(self):
        """天台那张图背景是蓝玻璃大楼，青色像素比真的「区域突破」还多。"""
        frame = A.ground()
        frame[200:420, 330:950] = F.hsv(95, 200, 230)
        frame[200:420:14, 330:950] = frame[200:420, 330:950:14] = (90, 60, 30)
        self.assertFalse(advance.is_area_break(frame))

    def test_other_words_at_the_same_place(self):
        frame = A.ground()
        cv2.putText(frame, "MISSION END", (440, 375), cv2.FONT_HERSHEY_DUPLEX, 2, (255, 210, 90), 9)
        self.assertFalse(advance.is_area_break(frame))


class WorldGrid(unittest.TestCase):
    def test_grid_shape_and_type(self):
        grid = motion.world_grid(F.textured())
        self.assertEqual((grid.shape, grid.dtype), ((36, 64), np.uint8))

    def test_same_frame_has_no_difference(self):
        grid = motion.world_grid(F.textured())
        self.assertEqual(motion.grid_difference(grid, grid), 0.0)

    def test_moving_picture_differs_everywhere(self):
        texture = F.textured()
        a, b = motion.world_grid(texture), motion.world_grid(F.shifted(texture, 40))
        self.assertGreater(motion.grid_difference(a, b), 5.0)

    def test_local_effect_does_not_move_the_median(self):
        still = F.textured()
        effect = still.copy()
        effect[250:400, 550:750] = 255                     # 角色附近的技能特效
        self.assertEqual(motion.grid_difference(motion.world_grid(still), motion.world_grid(effect)), 0.0)

    def test_changes_outside_the_world_region_are_invisible(self):
        still = F.textured()
        busy = still.copy()
        busy[:, :300] = 255                                # 左侧聊天栏
        busy[590:] = 255                                   # 底部技能栏
        busy[:50] = 255                                    # 顶部
        busy[:, 1190:] = 255                               # 右侧
        np.testing.assert_array_equal(motion.world_grid(still), motion.world_grid(busy))

    def test_region_and_grid_can_be_set(self):
        grid = motion.world_grid(F.textured(), region=[0, 0, 1, 1], grid=[32, 18])
        self.assertEqual(grid.shape, (18, 32))
        frame = F.blank()
        frame[:, :640] = 200
        halves = motion.world_grid(frame, region=(0, 0, 1, 1), grid=(2, 1))
        self.assertGreater(int(halves[0, 0]), 150)
        self.assertLess(int(halves[0, 1]), 60)

    def test_unusable_input(self):
        self.assertIsNone(motion.world_grid(None))
        self.assertIsNone(motion.world_grid(np.zeros((0, 0, 3), np.uint8)))
        self.assertIsNone(motion.world_grid(F.blank(), region=(0.5, 0.5, 0.502, 0.9)))
        self.assertIsNone(motion.world_grid(F.blank(), region=(0.1, 0.5, 0.9, 0.505)))

    def test_any_resolution(self):
        self.assertEqual(motion.world_grid(F.textured(size=(1440, 2560))).shape, (36, 64))


class Tracking(unittest.TestCase):
    def test_sample_gives_position_and_a_small_grey_picture(self):
        x, grey = motion.track_sample(A.draw_player(A.ground(), 640, 160, shadow=False))
        self.assertEqual((grey.shape, grey.dtype), ((224, 472), np.uint8))
        self.assertAlmostEqual(x, 640, delta=3)

    def test_sample_scales_other_resolutions(self):
        small = A.draw_player(A.ground(), 640, 160, shadow=False)
        big = cv2.resize(small, (2560, 1440), interpolation=cv2.INTER_NEAREST)
        x, grey = motion.track_sample(big)
        self.assertAlmostEqual(x, 640, delta=3)
        np.testing.assert_array_equal(grey, motion.track_sample(small)[1])

    def test_background_shift_is_measured_in_full_size_pixels(self):
        texture = F.textured(3)
        before = motion.track_sample(texture)[1]
        for dx in (-30, -8, 10, 24):
            after = motion.track_sample(F.shifted(texture, dx))[1]
            self.assertAlmostEqual(motion.background_dx(before, after), dx, delta=1.5, msg=str(dx))

    def test_still_background(self):
        grey = motion.track_sample(F.textured(3))[1]
        self.assertEqual(motion.background_dx(grey, grey), 0.0)

    def test_featureless_background_gives_no_answer(self):
        flat = np.full((224, 472), 80, np.uint8)
        self.assertIsNone(motion.background_dx(flat, flat))

    def test_unrelated_pictures_give_no_answer(self):
        a, b = motion.track_sample(F.textured(3))[1], motion.track_sample(F.textured(4))[1]
        self.assertIsNone(motion.background_dx(a, b))

    def test_two_layers_moving_apart_give_no_answer(self):
        texture = F.textured(3)
        mixed = F.shifted(texture, 12)
        mixed[324:] = F.shifted(texture, -12)[324:]        # 上半向右、下半向左，各占一半
        before, after = motion.track_sample(texture)[1], motion.track_sample(mixed)[1]
        self.assertIsNone(motion.background_dx(before, after))

    def test_features_in_one_corner_are_not_enough(self):
        texture = np.full((720, 1280, 3), 30, np.uint8)
        texture[100:548, 272:500] = F.textured(5)[100:548, 272:500]
        before = motion.track_sample(texture)[1]
        after = motion.track_sample(F.shifted(texture, 10))[1]
        self.assertIsNone(motion.background_dx(before, after))


if __name__ == "__main__":
    unittest.main()
