import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import panel as P  # noqa: E402
from anna.vision import roles as R  # noqa: E402
from anna.vision.templates import template  # noqa: E402

CANON = P.Geom(1.0, 24, 10, 1.0)


def face(name):
    return template(f"characters/{name}.png").copy()


def padded(name, dx=6, dy=6, pad=6):
    """头像放在一块更大的暗底上，像带余量裁出来的那样。"""
    patch = np.random.default_rng(1).integers(0, 50, (33 + 2 * pad, 36 + 2 * pad, 3), dtype=np.uint8)
    patch[dy:dy + 33, dx:dx + 36] = face(name)
    return patch


def weakened(image, strength):
    """掺进一层大块的色斑。和细碎的杂色不同，这种干扰模糊之后还在，匹配分会明显下降。"""
    blobs = np.random.default_rng(4).integers(0, 256, (5, 5, 3), dtype=np.uint8)
    blobs = cv2.resize(blobs, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_NEAREST)
    return cv2.addWeighted(image, 1 - strength, blobs, strength, 0)


def roster(names, current=None, header_x=937):
    """一页面板，前几行依次是这些角色。"""
    canvas = F.panel_canvas(header_x=header_x)
    for row, name in enumerate(names):
        y = F.row_y(row)
        if row == current:
            canvas[y + 6:y + 32, 70:320] = F.GOLD
        if name:
            canvas[y:y + 33, 24:60] = face(name)
    return canvas


class Catalogue(unittest.TestCase):
    def test_every_character_has_a_template_and_a_class(self):
        self.assertEqual(len(R.names()), 23)
        self.assertEqual(set(R.names()), set(R.CLASS_BY_NAME))
        self.assertEqual(len(set(R.CLASS_BY_NAME.values())), 23)
        self.assertEqual((R.CLASS_BY_NAME["塞特"], R.CLASS_BY_NAME["李瑟钰"], R.CLASS_BY_NAME["哲秀"]),
                         ("BEAST", "CASTER", "NONAME"))

    def test_templates_are_portrait_sized(self):
        for name in R.names():
            self.assertEqual(face(name).shape, (33, 36, 3), name)

    def test_only_moya_is_cut_from_a_screenshot(self):
        self.assertEqual(set(R.names()) - R._from_artwork(), {"莫娅"})


class Identifying(unittest.TestCase):
    def test_every_character_is_recognised_from_its_own_portrait(self):
        for name in R.names():
            found, score = R.identify(padded(name))
            self.assertEqual(found, name)
            self.assertGreater(score, 0.85, name)        # 模糊会把四周的暗底带进头像边缘，所以不到 1
            self.assertGreater(R.identify(face(name))[1], 0.999, name)

    def test_portrait_may_sit_anywhere_in_the_padded_patch(self):
        for dx, dy in ((0, 0), (12, 12), (3, 9), (10, 1)):
            self.assertEqual(R.identify(padded("塞特", dx, dy))[0], "塞特", (dx, dy))

    def test_exact_size_patch(self):
        self.assertEqual(R.identify(face("尤莉"))[0], "尤莉")

    def test_brightness_change_is_tolerated(self):
        dim = cv2.convertScaleAbs(padded("未来"), alpha=0.7, beta=5)
        self.assertEqual(R.identify(dim)[0], "未来")

    def test_noise_is_nobody(self):
        noise = np.random.default_rng(2).integers(0, 256, (45, 48, 3), dtype=np.uint8)
        found, score = R.identify(noise)
        self.assertIsNone(found)
        self.assertLess(score, 0.8)

    def test_no_patch(self):
        self.assertEqual(R.identify(None), (None, 0.0))
        self.assertEqual(R.identify(np.zeros((0, 0, 3), np.uint8)), (None, 0.0))

    def test_candidates_limit_the_search(self):
        patch = padded("塞特")
        self.assertEqual(R.identify(patch, ["塞特", "尤莉"])[0], "塞特")
        found, score = R.identify(patch, ["尤莉", "未来"])
        self.assertIsNone(found)
        self.assertLess(score, 0.8)
        self.assertEqual(R.identify(patch, []), (None, -1.0))
        self.assertEqual(R.identify(patch, ["没有这个角色"]), (None, -1.0))
        self.assertEqual(R.identify(patch, ["没有这个角色", "塞特"])[0], "塞特")

    def test_threshold_can_be_lowered_for_the_highlighted_row(self):
        tinted = next(patch for patch in (weakened(face("塞特"), s / 100) for s in range(10, 90, 2))
                      if 0.70 < R.identify(patch, ["塞特"])[1] < 0.78)
        self.assertIsNone(R.identify(tinted)[0])
        self.assertEqual(R.identify(tinted, threshold=0.68)[0], "塞特")
        self.assertIsNone(R.identify(padded("塞特"), threshold=1.01)[0])

    def test_four_channel_and_grey_patches_are_accepted(self):
        patch = padded("塞特")
        with_alpha = np.dstack([patch, np.full(patch.shape[:2], 255, np.uint8)])
        self.assertEqual(R.identify(with_alpha)[0], "塞特")
        grey = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        self.assertIsInstance(R.identify(grey)[1], float)

    def test_patch_smaller_than_the_template_still_gives_a_score(self):
        small = cv2.resize(face("塞特"), (30, 28), interpolation=cv2.INTER_AREA)
        found, score = R.identify(small)
        self.assertGreater(score, 0.5)
        self.assertIn(found, (None, "塞特"))

    def test_moya_is_compared_sharp(self):
        self.assertEqual(R.identify(padded("莫娅"))[0], "莫娅")
        self.assertAlmostEqual(R.identify(padded("莫娅"), ["莫娅"])[1], 1.0, delta=1e-6)
        # 模糊过的头像和她的锐利模板对不上满分，和立绘模板的角色则不受影响
        blurred = cv2.GaussianBlur(padded("莫娅"), (9, 9), 0)
        self.assertLess(R.identify(blurred, ["莫娅"])[1], 0.97)

    def test_artwork_templates_are_blurred_and_moya_is_not(self):
        np.testing.assert_array_equal(R._prepared("塞特"), cv2.GaussianBlur(face("塞特"), (9, 9), 0))
        np.testing.assert_array_equal(R._prepared("莫娅"), face("莫娅"))

    def test_patch_narrower_in_only_one_direction(self):
        tall = cv2.resize(face("塞特"), (30, 40), interpolation=cv2.INTER_AREA)     # 比模板窄、比模板高
        wide = cv2.resize(face("塞特"), (48, 28), interpolation=cv2.INTER_AREA)     # 比模板宽、比模板矮
        for patch in (tall, wide):
            for name in ("塞特", "莫娅"):
                self.assertGreater(R.identify(patch, [name])[1], -1.0)

    def test_templates_are_prepared_once(self):
        self.assertIs(R._prepared("塞特"), R._prepared("塞特"))
        self.assertIsNone(R._prepared("没有这个角色"))


class Blank(unittest.TestCase):
    def test_empty_slot(self):
        canvas = roster(["塞特", None, "尤莉"])
        self.assertFalse(P.is_blank(canvas, CANON, 0))
        self.assertTrue(P.is_blank(canvas, CANON, 1))
        self.assertFalse(P.is_blank(canvas, CANON, 2))
        self.assertTrue(P.is_blank(canvas, CANON, 11))

    def test_nearly_dark_slot_counts_as_empty(self):
        canvas = roster([])
        y = F.row_y(0)
        canvas[y:y + 3, 24:60] = 200                      # 33 行里 3 行亮，占 9%
        self.assertTrue(P.is_blank(canvas, CANON, 0))
        canvas[y:y + 4, 24:60] = 200                      # 4 行，占 12%
        self.assertFalse(P.is_blank(canvas, CANON, 0))

    def test_row_off_the_frame(self):
        self.assertTrue(P.is_blank(roster(["塞特"]), CANON, 40))
        self.assertTrue(P.is_blank(None, CANON, 0))


class Reading(unittest.TestCase):
    def test_reads_who_is_on_each_row(self):
        rows = P.read_rows(roster(["塞特", "尤莉", "莫娅"]), CANON)
        self.assertEqual([(r.row, r.name) for r in rows], [(0, "塞特"), (1, "尤莉"), (2, "莫娅")])
        for row in rows:
            self.assertEqual((row.page, row.attempts, row.status, row.blocked, row.current), (1, True, "", False, False))
            self.assertGreater(row.score, 0.9)

    def test_portrait_a_few_pixels_off_is_still_recognised(self):
        # 面板内部的行距会变（实测 38.5~39），头像不一定正好在算出来的位置上
        canvas = F.panel_canvas()
        placed = (("塞特", 6, 6), ("尤莉", -6, -6), ("未来", 6, -6), ("露娜", 9, 9))
        for index, (name, dx, dy) in enumerate(placed):
            y = F.row_y(index * 2) + dy                   # 隔一行放一个，偏移后互相不压
            canvas[y:y + 33, 24 + dx:60 + dx] = face(name)
        rows = P.read_rows(canvas, CANON)
        self.assertEqual([(r.row, r.name) for r in rows], [(0, "塞特"), (2, "尤莉"), (4, "未来"), (6, None)])
        for row in rows[:3]:
            self.assertGreater(row.score, 0.9)            # 偏 6 像素以内和不偏一样认得准

    def test_empty_slots_are_skipped_but_row_numbers_are_kept(self):
        rows = P.read_rows(roster(["塞特", None, None, "尤莉"]), CANON, page=4)
        self.assertEqual([(r.page, r.row, r.name) for r in rows], [(4, 0, "塞特"), (4, 3, "尤莉")])

    def test_empty_panel(self):
        self.assertEqual(P.read_rows(roster([]), CANON), [])

    def test_current_row_is_marked(self):
        rows = P.read_rows(roster(["塞特", "尤莉", "未来"], current=1), CANON)
        self.assertEqual([r.current for r in rows], [False, True, False])

    def test_highlighted_row_gets_the_lower_threshold(self):
        def page(strength):
            canvas = roster(["塞特", "尤莉"], current=1)
            for row in (0, 1):
                y = F.row_y(row)
                canvas[y:y + 33, 24:60] = weakened(canvas[y:y + 33, 24:60], strength)
            return P.read_rows(canvas, CANON)

        rows = next(rows for rows in (page(s / 100) for s in range(10, 90, 2))
                    if all(0.69 < row.score < 0.79 for row in rows))
        self.assertEqual([r.name for r in rows], [None, "尤莉"])

    def test_attempts_and_status(self):
        canvas = roster(["塞特", "尤莉", "未来"])
        canvas[F.row_y(0) + 10:F.row_y(0) + 20, 970:980] = F.RED_TEXT
        canvas[F.row_y(1) + 8:F.row_y(1) + 20, 220:245] = F.AMBER_TEXT
        canvas[F.row_y(2) + 8:F.row_y(2) + 20, 220:245] = F.RED_TEXT
        rows = P.read_rows(canvas, CANON)
        self.assertEqual([r.attempts for r in rows], [False, True, True])
        self.assertEqual([r.status for r in rows], ["", "amber", "red"])
        self.assertEqual([r.blocked for r in rows], [False, True, True])

    def test_attempts_follow_the_header(self):
        canvas = roster(["塞特", "尤莉"], header_x=600)
        canvas[F.row_y(0) + 10:F.row_y(0) + 20, 630:640] = F.RED_TEXT      # 新的列位置
        canvas[F.row_y(1) + 10:F.row_y(1) + 20, 970:980] = F.RED_TEXT      # 旧的列位置，这里已经不是次数了
        self.assertEqual([r.attempts for r in P.read_rows(canvas, CANON)], [False, True])

    def test_candidates_are_passed_on(self):
        rows = P.read_rows(roster(["塞特", "尤莉"]), CANON, candidates=["尤莉"])
        self.assertEqual([r.name for r in rows], [None, "尤莉"])

    def test_nickname_is_kept_as_dots(self):
        canvas = roster(["塞特", "尤莉"])
        canvas[F.row_y(0):F.row_y(0) + 38, 60:200] = (47, 30, 0)
        canvas[191:206, 61] = 255                         # 第一列整列白
        canvas[193, 100:103] = 255                        # 三列，各在第 3 行
        canvas[205, 194] = 255                            # 最后一列的最后一行
        canvas[191:206, 150] = (90, 200, 90)              # 绿色粒子不算
        canvas[191:206, 151] = (230, 115, 140)            # 紫色经验条不算
        canvas[191:206, 152] = (20, 190, 220)             # 黄色等级不算
        canvas[185:191, 120] = canvas[206:212, 120] = 255  # 昵称的上方和下方不算
        signature = P.read_rows(canvas, CANON)[0].signature
        self.assertEqual({column: dots for column, dots in enumerate(signature) if dots}, {0: 2 ** 15 - 1, 39: 4, 40: 4, 41: 4, 133: 2 ** 14})
        self.assertEqual(len(signature), 134)
        canvas[191 + 426:206 + 426, 61] = 255             # 昵称的行距是 38.7，第 12 行比头像的行距高 3 像素
        self.assertEqual(P.read_nickname(canvas, 11)[0], 2 ** 15 - 1)

    def test_moved_and_scaled_panel_reads_the_same(self):
        canvas = roster(["塞特", "尤莉", "未来", "露娜"], current=2)
        canvas[F.row_y(3) + 10:F.row_y(3) + 20, 970:980] = F.RED_TEXT
        moved = F.place_panel(canvas, 0.92, 70, 45)
        rows = P.read_rows(moved, P.locate(moved))
        self.assertEqual([(r.row, r.name, r.current, r.attempts) for r in rows],
                         [(0, "塞特", False, True), (1, "尤莉", False, True),
                          (2, "未来", True, True), (3, "露娜", False, False)])


class Similarity(unittest.TestCase):
    def test_similarity(self):
        a, b = face("塞特"), face("尤莉")
        self.assertAlmostEqual(P.similarity(a, a), 1.0, places=5)
        self.assertLess(P.similarity(a, b), 0.9)
        self.assertEqual(P.similarity(a, None), 0.0)
        self.assertEqual(P.similarity(a, a[:10]), 0.0)
        self.assertEqual(P.similarity(np.zeros((0, 0, 3), np.uint8), a), 0.0)
        grey = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
        self.assertAlmostEqual(P.similarity(grey, a), 1.0, places=5)

    def test_similarity_of_plain_pictures(self):
        a = cv2.GaussianBlur(np.random.default_rng(5).integers(0, 256, (40, 40, 3), dtype=np.uint8), (0, 0), 2)
        plain, other = np.full((40, 40, 3), 77, np.uint8), np.full((40, 40, 3), 200, np.uint8)
        self.assertEqual(P.similarity(a, plain), 0.0)                 # 纯色的图和谁都不像
        self.assertEqual(P.similarity(plain, a), 0.0)
        self.assertEqual(P.similarity(plain, other), 0.0)
        self.assertEqual(P.similarity(plain, plain.copy()), 1.0)      # 除非一模一样
        almost = plain.copy()
        almost[0, 0] = 78
        self.assertLess(P.similarity(a, almost), 0.5)                 # 有一点图案就照常比


if __name__ == "__main__":
    unittest.main()
