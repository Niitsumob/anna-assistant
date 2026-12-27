import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import panel as P  # noqa: E402
from anna.vision import templates  # noqa: E402

CANON = P.Geom(1.0, 24, 10, 1.0)


class Templates(unittest.TestCase):
    def test_reads_colour_and_grey(self):
        colour = templates.template("ui/panel_title.png")
        grey = templates.template("ui/panel_title.png", gray=True)
        self.assertEqual(colour.shape, (46, 300, 3))
        self.assertEqual(grey.shape, (46, 300))

    def test_read_once_and_protected_from_changes(self):
        first = templates.template("ui/panel_title.png")
        self.assertIs(templates.template("ui/panel_title.png"), first)
        with self.assertRaises(ValueError):
            first[0, 0] = 0

    def test_missing_file(self):
        self.assertIsNone(templates.template("ui/没有这张图.png"))
        self.assertIsNone(templates.template("ui/没有这张图.png", gray=True))

    def test_every_shipped_template_is_readable(self):
        files = sorted(templates.DATA.rglob("*.png"))
        self.assertTrue(files)
        for path in files:
            self.assertIsNotNone(templates.template(path.relative_to(templates.DATA).as_posix()), path.name)


class Locating(unittest.TestCase):
    def test_panel_in_its_usual_place(self):
        geom = P.locate(F.panel_canvas())
        self.assertAlmostEqual(geom.scale, 1.0, delta=0.006)
        self.assertEqual((geom.tx, geom.ty), (24, 10))
        self.assertGreater(geom.score, 0.99)
        self.assertTrue(geom.canonical)

    def test_moved_and_scaled_panel(self):
        for scale, tx, ty in ((0.9, 60, 40), (1.15, 5, 70), (0.82, 150, 100), (1.0, 100, 30)):
            geom = P.locate(F.place_panel(F.panel_canvas(), scale, tx, ty))
            self.assertIsNotNone(geom, (scale, tx, ty))
            self.assertAlmostEqual(geom.scale, scale, delta=0.012)
            self.assertAlmostEqual(geom.tx, tx, delta=2.5)
            self.assertAlmostEqual(geom.ty, ty, delta=2.5)
            self.assertGreater(geom.score, 0.9)
            self.assertFalse(geom.canonical)

    def test_scale_between_the_coarse_steps_is_refined(self):
        # 粗找每 0.02 一档（0.88、0.90……），0.89 和 1.07 正好落在两档中间
        for scale in (0.89, 1.07):
            geom = P.locate(F.place_panel(F.panel_canvas(), scale, 60, 40))
            self.assertAlmostEqual(geom.scale, scale, delta=0.006, msg=str(scale))

    def test_no_panel(self):
        self.assertIsNone(P.locate(F.blank()))
        self.assertIsNone(P.locate(F.textured()))
        self.assertIsNone(P.locate(None))

    def test_title_outside_the_top_left_corner_is_not_a_panel(self):
        self.assertIsNone(P.locate(F.place_panel(F.panel_canvas(), 1.0, 700, 100)))
        self.assertIsNone(P.locate(F.place_panel(F.panel_canvas(), 1.0, 100, 400)))

    def test_weak_match_is_rejected(self):
        canvas = F.panel_canvas()
        noise = np.random.default_rng(5).integers(0, 256, (46, 300, 3), dtype=np.uint8)
        canvas[10:56, 24:324] = cv2.addWeighted(canvas[10:56, 24:324], 0.35, noise, 0.65, 0)
        self.assertIsNone(P.locate(canvas))

    def test_fullscreen_frame_gives_the_same_answer(self):
        small = F.place_panel(F.panel_canvas(), 1.0, 60, 40)
        big = cv2.resize(small, (2560, 1440), interpolation=cv2.INTER_NEAREST)
        a, b = P.locate(small), P.locate(big)
        self.assertEqual((a.scale, a.tx, a.ty), (b.scale, b.tx, b.ty))

    def test_missing_template_means_no_panel(self):
        with mock.patch.object(P, "template", return_value=None):
            self.assertIsNone(P.locate(F.panel_canvas()))

    def test_text_form(self):
        self.assertEqual(str(P.Geom(0.91234, 60.04, 40.0, 0.987)), "面板(缩放=0.912, 位置=(60.0, 40.0), 匹配=0.99)")


class Mapping(unittest.TestCase):
    def test_canonical_geometry_changes_nothing(self):
        self.assertEqual(CANON.point((1235, 698)), (1235, 698))
        self.assertEqual(CANON.rect(945, 179, 70, 25), (945, 179, 70, 25))

    def test_scale_and_shift(self):
        geom = P.Geom(0.5, 100, 50)
        self.assertEqual(geom.point((24, 10)), (100, 50))
        self.assertEqual(geom.point((124, 110)), (150, 100))
        self.assertEqual(geom.rect(124, 110, 70, 25), (150, 100, 35, 12))
        self.assertEqual(geom.rect(124, 110, 1, 1)[2:], (1, 1))

    def test_canonical_tolerance(self):
        self.assertTrue(P.Geom(1.019, 30, 16).canonical)
        self.assertTrue(P.Geom(0.981, 18, 4).canonical)
        self.assertFalse(P.Geom(1.03, 24, 10).canonical)
        self.assertFalse(P.Geom(1.0, 31, 10).canonical)
        self.assertFalse(P.Geom(1.0, 24, 17).canonical)

    def test_crop_inside_the_frame(self):
        frame = F.textured()
        patch = CANON.crop(frame, 100, 200, 30, 20)
        np.testing.assert_array_equal(patch, frame[200:220, 100:130])
        patch[:] = 0
        self.assertTrue(frame[200:220, 100:130].any())           # 裁出来的是副本

    def test_crop_can_resize(self):
        frame = F.textured()
        self.assertEqual(CANON.crop(frame, 100, 200, 30, 20, (60, 40)).shape, (40, 60, 3))
        self.assertEqual(P.Geom(2.0, 24, 10).crop(frame, 100, 200, 30, 20, (30, 20)).shape, (20, 30, 3))

    def test_crop_past_the_edge_is_clamped(self):
        frame = F.textured()
        np.testing.assert_array_equal(CANON.crop(frame, 1260, 700, 40, 40), frame[700:720, 1260:1280])
        # 左上出界时整块挪回画面内，大小不变
        np.testing.assert_array_equal(CANON.crop(frame, -10, -10, 40, 40), frame[0:40, 0:40])

    def test_crop_with_almost_nothing_left(self):
        frame = F.textured()
        self.assertIsNone(CANON.crop(frame, 1278, 100, 40, 40))
        self.assertIsNone(CANON.crop(frame, 100, 718, 40, 40))
        self.assertIsNone(CANON.crop(frame, 1400, 100, 40, 40))
        self.assertIsNone(CANON.crop(None, 0, 0, 10, 10))

    def test_back_to_canonical(self):
        canvas = F.panel_canvas(header_x=None)
        self.assertIs(CANON.to_canonical(canvas), canvas)
        moved = F.place_panel(canvas, 0.9, 60, 40)
        restored = P.locate(moved).to_canonical(moved)
        self.assertEqual(restored.shape, (720, 1280, 3))
        title = templates.template("ui/panel_title.png")
        _low, score, _at, where = cv2.minMaxLoc(cv2.matchTemplate(restored[:200, :600], title, cv2.TM_CCOEFF_NORMED))
        self.assertGreater(score, 0.9)
        self.assertAlmostEqual(where[0], 24, delta=2)
        self.assertAlmostEqual(where[1], 10, delta=2)
        self.assertIsNone(CANON.to_canonical(None))


class Rows(unittest.TestCase):
    def test_portrait_size(self):
        frame = F.textured()
        self.assertEqual(CANON.portrait(frame, 0).shape, (33, 36, 3))
        self.assertEqual(CANON.portrait(frame, 11, pad=4).shape, (41, 44, 3))
        self.assertEqual(P.Geom(0.85, 60, 40).portrait(frame, 5, pad=4).shape, (41, 44, 3))

    def test_portrait_position(self):
        frame = F.textured()
        np.testing.assert_array_equal(CANON.portrait(frame, 3), frame[292:325, 24:60])
        np.testing.assert_array_equal(CANON.portrait(frame, 3, pad=2), frame[290:327, 22:62])

    def test_portrait_follows_the_panel(self):
        canvas = F.panel_canvas()
        canvas[F.row_y(2):F.row_y(2) + 33, 24:60] = F.textured(9)[:33, :36]
        moved = F.place_panel(canvas, 1.0, 80, 50)
        np.testing.assert_array_equal(P.Geom(1.0, 80, 50).portrait(moved, 2), CANON.portrait(canvas, 2))

    def test_attempts_column_is_found_by_its_header(self):
        self.assertEqual(CANON.attempts_span(F.panel_canvas(header_x=937)), (945, 1011))
        self.assertEqual(CANON.attempts_span(F.panel_canvas(header_x=600)), (608, 674))

    def test_no_header(self):
        self.assertIsNone(CANON.attempts_span(F.panel_canvas(header_x=None)))
        self.assertIsNone(CANON.attempts_span(None))
        with mock.patch.object(P, "template", return_value=None):
            self.assertIsNone(CANON.attempts_span(F.panel_canvas()))

    def test_header_outside_its_band_is_not_found(self):
        canvas = F.panel_canvas(header_x=None)
        header = templates.template("ui/panel_hdr_wavegate.png")
        canvas[300:322, 937:1017] = header
        self.assertIsNone(CANON.attempts_span(canvas))

    def test_red_number_means_no_attempts_left(self):
        canvas = F.panel_canvas()
        self.assertTrue(CANON.has_attempts(canvas, 4))
        canvas[F.row_y(4) + 10:F.row_y(4) + 20, 970:980] = F.RED_TEXT
        self.assertFalse(CANON.has_attempts(canvas, 4))
        self.assertTrue(CANON.has_attempts(canvas, 3))
        self.assertTrue(CANON.has_attempts(canvas, 5))

    def test_a_few_red_pixels_are_tolerated(self):
        canvas = F.panel_canvas()
        canvas[F.row_y(4) + 10, 970:975] = F.RED_TEXT          # 5 个
        self.assertTrue(CANON.has_attempts(canvas, 4))
        canvas[F.row_y(4) + 10, 970:976] = F.RED_TEXT          # 6 个
        self.assertFalse(CANON.has_attempts(canvas, 4))

    def test_other_colours_are_not_red(self):
        canvas = F.panel_canvas()
        y = F.row_y(4)
        canvas[y + 10:y + 20, 950:960] = (255, 255, 255)
        canvas[y + 10:y + 20, 965:975] = (40, 140, 220)        # 橙色
        canvas[y + 10:y + 20, 980:990] = (40, 40, 120)         # 暗红
        self.assertTrue(CANON.has_attempts(canvas, 4))

    def test_attempts_are_read_where_the_header_says(self):
        canvas = F.panel_canvas(header_x=600)
        y = F.row_y(4)
        canvas[y + 10:y + 20, 630:640] = F.RED_TEXT            # 新的列位置
        span = CANON.attempts_span(canvas)
        self.assertTrue(CANON.has_attempts(canvas, 4))                       # 固定位置看不到
        self.assertFalse(CANON.has_attempts(canvas, 4, span))
        self.assertFalse(CANON.has_attempts(canvas, 4, span, canon=canvas))
        self.assertTrue(CANON.has_attempts(canvas, 5, span))

    def test_a_ready_made_canonical_picture_is_used_as_given(self):
        clean, used = F.panel_canvas(), F.panel_canvas()
        used[F.row_y(4) + 10:F.row_y(4) + 20, 970:980] = F.RED_TEXT
        self.assertTrue(CANON.has_attempts(clean, 4, (945, 1011)))
        self.assertFalse(CANON.has_attempts(clean, 4, (945, 1011), canon=used))

    def test_red_outside_the_span_is_ignored(self):
        canvas = F.panel_canvas(header_x=600)
        y = F.row_y(4)
        canvas[y + 10:y + 20, 590:605] = F.RED_TEXT
        canvas[y + 10:y + 20, 676:700] = F.RED_TEXT
        canvas[y:y + 4, 630:640] = F.RED_TEXT
        self.assertTrue(CANON.has_attempts(canvas, 4, CANON.attempts_span(canvas)))

    def test_attempts_follow_a_moved_panel(self):
        canvas = F.panel_canvas()
        canvas[F.row_y(4) + 10:F.row_y(4) + 20, 970:980] = F.RED_TEXT
        moved = F.place_panel(canvas, 1.0, 80, 50)
        geom = P.Geom(1.0, 80, 50)
        self.assertFalse(geom.has_attempts(moved, 4))
        self.assertFalse(geom.has_attempts(moved, 4, geom.attempts_span(geom.to_canonical(moved))))
        self.assertTrue(CANON.has_attempts(moved, 4))

    def test_rows_off_the_frame_have_no_attempts(self):
        canvas = F.panel_canvas()
        self.assertFalse(CANON.has_attempts(canvas, 20))
        self.assertFalse(CANON.has_attempts(canvas, 20, (945, 1011)))
        self.assertFalse(CANON.has_attempts(None, 0, (945, 1011)))

    def test_status_colours(self):
        canvas = F.panel_canvas()
        self.assertEqual(CANON.row_status(canvas, 1), "")
        canvas[F.row_y(1) + 8:F.row_y(1) + 20, 220:240] = F.RED_TEXT
        canvas[F.row_y(2) + 8:F.row_y(2) + 20, 220:240] = F.AMBER_TEXT
        self.assertEqual(CANON.row_status(canvas, 1), "red")
        self.assertEqual(CANON.row_status(canvas, 2), "amber")
        self.assertEqual(CANON.row_status(canvas, 3), "")

    def test_status_needs_more_than_twenty_pixels(self):
        canvas = F.panel_canvas()
        y = F.row_y(1)
        canvas[y + 8:y + 12, 220:225] = F.RED_TEXT             # 20 个
        self.assertEqual(CANON.row_status(canvas, 1), "")
        canvas[y + 8:y + 12, 220:226] = F.RED_TEXT             # 24 个
        self.assertEqual(CANON.row_status(canvas, 1), "red")
        canvas[y + 8:y + 12, 220:226] = F.AMBER_TEXT
        self.assertEqual(CANON.row_status(canvas, 1), "amber")
        canvas[y + 8:y + 12, 220:225] = 0
        canvas[y + 8:y + 12, 225:226] = F.AMBER_TEXT
        self.assertEqual(CANON.row_status(canvas, 1), "")

    def test_amber_boundaries(self):
        canvas = F.panel_canvas()
        y = F.row_y(1)
        canvas[y + 8:y + 11, 220:227] = F.AMBER_TEXT           # 21 个
        self.assertEqual(CANON.row_status(canvas, 1), "amber")
        canvas[y + 8:y + 11, 220:227] = 0
        canvas[y + 8:y + 20, 220:240] = (40, 105, 220)         # 偏红的橙色：不算红，也不算橙黄
        self.assertEqual(CANON.row_status(canvas, 1), "")
        canvas[y + 8:y + 20, 220:240] = (40, 220, 230)         # 黄色太亮
        self.assertEqual(CANON.row_status(canvas, 1), "")
        canvas[y + 8:y + 20, 220:240] = (120, 180, 224)        # 蓝色成分太多
        self.assertEqual(CANON.row_status(canvas, 1), "")

    def test_red_wins_over_amber(self):
        canvas = F.panel_canvas()
        y = F.row_y(1)
        canvas[y + 8:y + 20, 220:240] = F.AMBER_TEXT
        canvas[y + 8:y + 20, 250:270] = F.RED_TEXT
        self.assertEqual(CANON.row_status(canvas, 1), "red")

    def test_status_is_only_read_in_its_own_columns(self):
        canvas = F.panel_canvas()
        y = F.row_y(1)
        canvas[y + 8:y + 20, 100:190] = F.RED_TEXT
        canvas[y + 8:y + 20, 350:500] = F.RED_TEXT
        self.assertEqual(CANON.row_status(canvas, 1), "")
        self.assertEqual(CANON.row_status(canvas, 30), "")

    def test_current_row_has_the_gold_stripe(self):
        canvas = F.panel_canvas()
        self.assertIsNone(CANON.current_row(canvas))
        canvas[F.row_y(7) + 6:F.row_y(7) + 32, 70:320] = F.GOLD
        self.assertEqual(CANON.current_row(canvas), 7)
        moved = F.place_panel(canvas, 1.0, 80, 50)
        self.assertEqual(P.Geom(1.0, 80, 50).current_row(moved), 7)
        self.assertIsNone(CANON.current_row(None))

    def test_two_gold_rows_are_not_trusted(self):
        canvas = F.panel_canvas()
        for row in (2, 7):
            canvas[F.row_y(row) + 6:F.row_y(row) + 32, 70:320] = F.GOLD
        self.assertIsNone(CANON.current_row(canvas))

    def shade(self, canvas, row, colour):
        """给一行涂上底色。"""
        canvas[F.row_y(row):F.row_y(row) + 38, 22:1260] = colour

    def test_colours_measured_in_the_game(self):
        # (蓝, 绿, 红)，2026-12-23 录像和用户截图上量的
        cases = {"金色": ((30, 76, 86), 7), "鼠标压着的当前行": ((78, 95, 88), 7), "确认框弹出后变暗": ((13, 36, 41), 7),
                 "鼠标压着的普通行": ((126, 53, 0), None), "解雇审核中，红底": ((34, 25, 81), None), "鼠标压着的红底": ((96, 44, 81), None),
                 "普通行": ((47, 30, 0), None)}
        for label, (colour, row) in cases.items():
            canvas = F.panel_canvas()
            self.shade(canvas, 7, colour)
            self.assertEqual(CANON.current_row(canvas), row, label)

    def test_stripe_may_be_partly_covered(self):
        canvas = F.panel_canvas()
        y = F.row_y(7)
        self.shade(canvas, 7, F.GOLD)
        canvas[y + 6:y + 32, 150:230] = 255                    # 被昵称和状态字盖住一段
        self.assertEqual(CANON.current_row(canvas), 7)
        canvas[y + 6:y + 32, 130:260] = 0                      # 盖住一大半就不算
        self.assertIsNone(CANON.current_row(canvas))

    def test_thin_gold_line_is_not_a_stripe(self):
        canvas = F.panel_canvas()
        y = F.row_y(7)
        self.shade(canvas, 7, (47, 30, 0))
        canvas[y + 6:y + 17, 70:320] = F.GOLD                  # 26 行里只有 11 行
        self.assertIsNone(CANON.current_row(canvas))

    def test_row_under_the_mouse(self):
        for colour in ((126, 53, 0), (58, 25, 0)):             # 平时；确认框弹出、面板变暗以后
            canvas = F.panel_canvas()
            self.shade(canvas, 3, (29, 15, 0))
            self.shade(canvas, 4, (49, 30, 0))
            self.assertIsNone(CANON.hovered_row(canvas))
            self.shade(canvas, 7, F.GOLD)
            self.shade(canvas, 9, colour)
            self.assertEqual((CANON.hovered_row(canvas), CANON.current_row(canvas)), (9, 7))
            self.shade(canvas, 2, colour)
            self.assertIsNone(CANON.hovered_row(canvas))       # 不止一行就说不准
        self.assertIsNone(CANON.hovered_row(None))

    def test_same_portrait_in_a_darker_picture(self):
        canvas = F.panel_canvas()
        for row in (2, 3):
            noise = np.random.default_rng(row).integers(0, 256, (33, 36, 3), dtype=np.uint8)
            canvas[F.row_y(row):F.row_y(row) + 33, 24:60] = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 2), None, 0, 255, cv2.NORM_MINMAX)
        dark = canvas // 2
        moved = F.place_panel(dark, 1.0, 22, 9)
        self.assertTrue(P.same_portrait(canvas, CANON, dark, CANON, 2))
        self.assertTrue(P.same_portrait(canvas, CANON, moved, P.Geom(1.0, 22, 9), 2))
        # 开着 HDR：没弹确认框时亮的地方全截成白的，弹出来以后没有
        glare = np.clip(canvas.astype(float) * 1.6, 0, 255).astype(np.uint8)
        self.assertTrue(P.same_portrait(glare, CANON, dark, CANON, 2))
        dark[F.row_y(2):F.row_y(2) + 33, 24:60] = dark[F.row_y(3):F.row_y(3) + 33, 24:60]
        self.assertFalse(P.same_portrait(canvas, CANON, dark, CANON, 2))


class PushedOut(unittest.TestCase):
    """面板被一点一点拖出屏幕。"""

    def test_title_partly_outside_is_still_measured(self):
        for offset in (10, 16, 26, 30):
            geom = P.locate(F.place_panel(F.panel_canvas(), 1.0, 24 - offset, 10 - offset))
            self.assertEqual((geom.scale, geom.tx, geom.ty), (1.0, 24 - offset, 10 - offset))

    def test_never_a_made_up_scale(self):
        # 标题只剩一半时，缩小的模板也能对上几分：宁可说量不到，不能给出假的位置
        for offset in (12, 28, 33, 36, 45):
            for dx, dy in ((offset, offset), (0, offset), (offset, 0)):
                geom = P.locate(F.place_panel(F.panel_canvas(), 1.0, 24 - dx, 10 - dy))
                if geom is not None:
                    self.assertEqual(geom.scale, 1.0, (dx, dy))
                    self.assertLessEqual(max(abs(geom.tx - 24 + dx), abs(geom.ty - 10 + dy)), 2)

    def test_words_that_only_the_panel_has(self):
        def words(*texts):
            return [types.SimpleNamespace(text=text) for text in texts]
        self.assertTrue(P.title_lost(words("缤季", "重命名", "UNION每日任务")))
        self.assertTrue(P.title_lost(words("2组", "3组")))
        self.assertFalse(P.title_lost(words("重命名", "菜单")))
        self.assertFalse(P.title_lost([]))


class Footer(unittest.TestCase):
    """页脚的页码和翻页按钮。"""

    LIT, GREY = (56, 52, 25), (48, 47, 47)

    def footer(self, text, previous, following, level=1.0):
        canvas = np.zeros((720, 1280, 3), np.uint8)
        canvas[:] = (40, 15, 0)
        for x, lit in ((555, previous), (696, following)):
            canvas[656:676, x:x + 26] = self.LIT if lit else self.GREY
        strip = templates.template("ui/panel_digits.png", gray=True)
        x = 630
        for char in text:
            if char != " ":
                index = P.DIGIT_ORDER.index(char)
                cell = strip[:, index * 8:index * 8 + 8]
                area = canvas[660:672, x:x + 8]
                np.maximum(area, cell[..., None], out=area)
            x += 6
        return (canvas * level).astype(np.uint8)

    def read(self, canvas, reader=None):
        self.asked = []
        return P.read_pager(canvas, CANON, reader or types.SimpleNamespace(read=lambda image, scale: self.asked.append(scale) or []))

    def test_every_page(self):
        for total in range(1, 7):
            for page in range(1, total + 1):
                self.assertEqual(self.read(self.footer(f"{page} / {total}", page > 1, page < total)), P.Pager(page, total))
                self.assertEqual(self.asked, [])                              # 不用认字

    def test_digit_without_a_template_is_not_taken_for_another(self):
        real = templates.template("ui/panel_digits.png", gray=True)
        for digit in "23456":                                                 # 假装还没见过这个数字
            canvas = self.footer(f"1 / {digit}", False, True)
            strip = real.copy()
            strip[:, int(digit) * 8:int(digit) * 8 + 8] = 0
            with mock.patch.object(P, "template", return_value=strip):
                self.assertIsNone(self.read(canvas), digit)
            self.assertEqual(self.asked, [3])                                 # 改用文字识别

    def test_two_digits(self):
        self.assertEqual(self.read(self.footer("10 / 12", True, True)), P.Pager(10, 12))

    def test_darkened_by_the_dialog(self):
        self.assertEqual(self.read(self.footer("2 / 4", True, True, level=0.48)), P.Pager(2, 4))

    def test_follows_the_panel(self):
        moved = F.place_panel(self.footer("2 / 4", True, True), 1.0, 10, -4)
        self.assertEqual(P.read_pager(moved, P.Geom(1.0, 10, -4)), P.Pager(2, 4))

    def test_number_must_agree_with_the_buttons(self):
        for text, previous, following in (("1 / 4", True, True), ("2 / 4", False, True), ("4 / 4", True, True), ("3 / 4", True, False), ("4 / 3", True, False), ("0 / 4", False, True)):
            self.assertIsNone(self.read(self.footer(text, previous, following)), text)

    def test_button_that_is_neither(self):
        canvas = self.footer("2 / 4", True, True)
        canvas[656:676, 555:581] = (50, 48, 39)
        self.assertIsNone(self.read(canvas))

    def test_reading_the_words_instead(self):
        def reader(*items):
            return types.SimpleNamespace(read=lambda image, scale: [types.SimpleNamespace(x=x, text=text) for x, text in items])
        blank = self.footer("", True, True)
        self.assertIsNone(self.read(blank))
        self.assertEqual(self.read(blank, reader((20, "7/"), (43, "9"))), P.Pager(7, 9))
        self.assertEqual(self.read(blank, reader((20, "7;"), (43, "9"))), P.Pager(7, 9))
        for items in (((43, "9"),), ((20, "7/9"),), ((20, "71"), (43, "9")), ((20, "/"), (43, "9")), ((18, "7"), (25, "1"), (43, "9"))):
            self.assertIsNone(self.read(blank, reader(*items)), items)

    def test_no_picture(self):
        self.assertIsNone(P.read_pager(None, CANON))
        self.assertIsNone(P.read_pager(np.zeros((720, 1280, 3), np.uint8), P.Geom(1.0, 24, 900)))


class ConfirmButton(unittest.TestCase):
    def test_found_wherever_it_is_not_where_the_panel_says(self):
        button = templates.template("ui/leave_confirm_btn.png")
        height, width = button.shape[:2]
        canvas = F.panel_canvas()
        self.assertIsNone(P.confirm_button(canvas))
        canvas[311:311 + height, 552:552 + width] = button
        self.assertEqual(P.confirm_button(canvas), (585, 327))
        self.assertIsNone(P.confirm_button(None))


if __name__ == "__main__":
    unittest.main()
