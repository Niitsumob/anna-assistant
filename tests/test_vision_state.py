import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import state as S  # noqa: E402
from anna.vision.templates import template  # noqa: E402

NAVY = F.hsv(115, 200, 90)
#: 每个状态的模板贴在它的搜索范围里的一个位置
SPOTS = {"bag": (900, 130), "entry": (60, 50), "mail": (20, 20), "quickmenu": (600, 500), "town": (1216, 658)}


def paste(frame, state, at=None, blend=1.0):
    """把一个状态的模板贴进画面。`blend` 小于 1 时掺进杂色，匹配分会降低。"""
    image = template(S.RULES[state][0])
    x, y = at or SPOTS[state]
    patch = image
    if blend < 1.0:
        noise = np.random.default_rng(3).integers(0, 256, image.shape, dtype=np.uint8)
        patch = cv2.addWeighted(image, blend, noise, 1 - blend, 0)
    frame[y:y + image.shape[0], x:x + image.shape[1]] = patch
    return frame


def navy(frame, share):
    """把画面顶部涂成深蓝，占整幅画面的 `share`。"""
    frame[:int(round(720 * share))] = NAVY
    return frame


class PanelMass(unittest.TestCase):
    def test_share_of_navy_pixels(self):
        self.assertEqual(S.panel_mass(F.plain()), 0.0)
        self.assertAlmostEqual(S.panel_mass(navy(F.plain(), 0.25)), 0.25, delta=0.002)
        self.assertAlmostEqual(S.panel_mass(navy(F.plain(), 1.0)), 1.0)

    def test_other_blues_do_not_count(self):
        frame = F.plain()
        frame[:240] = F.hsv(115, 200, 200)          # 太亮
        frame[240:480] = F.hsv(115, 60, 90)         # 太灰
        frame[480:] = F.hsv(60, 200, 90)            # 绿色
        self.assertEqual(S.panel_mass(frame), 0.0)

    def test_any_frame_format(self):
        frame = navy(F.plain(), 0.5)
        self.assertAlmostEqual(S.panel_mass(np.dstack([frame, frame[..., 0]])), 0.5, delta=0.002)
        self.assertAlmostEqual(S.panel_mass(frame.astype(np.float32)), 0.5, delta=0.002)
        self.assertEqual(S.panel_mass(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)), 0.0)

    def test_to_bgr(self):
        self.assertEqual(S.to_bgr(np.zeros((4, 5), np.uint8)).shape, (4, 5, 3))
        self.assertEqual(S.to_bgr(np.zeros((4, 5, 4), np.uint8)).shape, (4, 5, 3))
        converted = S.to_bgr(np.full((4, 5, 3), 300.7, np.float32))
        self.assertEqual((converted.dtype, int(converted.max())), (np.uint8, 255))


class Scores(unittest.TestCase):
    def test_one_score_per_state(self):
        self.assertEqual(list(S.scores(F.plain())), ["bag", "entry", "mail", "quickmenu", "town"])

    def test_template_in_its_area_scores_high(self):
        for state in S.RULES:
            found = S.scores(paste(F.plain(), state))
            self.assertGreater(found[state], 0.99, state)
            for other in S.RULES:
                if other != state:
                    self.assertLess(found[other], 0.6, (state, other))

    def test_template_outside_its_area_is_not_seen(self):
        for state, at in (("bag", (100, 400)), ("entry", (700, 300)), ("mail", (600, 300)),
                          ("quickmenu", (600, 100)), ("town", (300, 300))):
            self.assertLess(S.scores(paste(F.plain(), state, at))[state], 0.6, state)

    def test_brightness_does_not_matter(self):
        frame = paste(F.plain(), "town")
        x, y = SPOTS["town"]
        frame[y:y + 50, x:x + 50] = cv2.convertScaleAbs(frame[y:y + 50, x:x + 50], alpha=0.6, beta=10)
        self.assertGreater(S.scores(frame)["town"], 0.95)

    def test_town_icon_is_found_anywhere_in_the_corner(self):
        for at in ((1140, 540), (1230, 670), (1216, 658), (1180, 600)):
            self.assertGreater(S.scores(paste(F.plain(), "town", at))["town"], 0.99, at)

    def test_missing_template_scores_zero(self):
        with mock.patch.object(S, "template", return_value=None):
            self.assertEqual(set(S.scores(F.plain()).values()), {0.0})

    def test_area_scales_with_the_frame(self):
        big = np.zeros((1440, 2560, 3), np.uint8)
        image = template(S.RULES["town"][0])
        big[1300:1350, 2400:2450] = image                 # 放大后的搜索范围是 x 2280~2560、y 1080~1440
        self.assertGreater(S.scores(big)["town"], 0.99)
        big = np.zeros((1440, 2560, 3), np.uint8)
        big[1000:1050, 2400:2450] = image
        self.assertLess(S.scores(big)["town"], 0.6)

    def test_frame_smaller_than_a_template(self):
        self.assertEqual(set(S.scores(np.zeros((40, 60, 3), np.uint8)).values()), {0.0})


class Detecting(unittest.TestCase):
    def state(self, frame):
        return S.detect(frame)[0]

    def test_nothing_recognisable_is_the_world(self):
        state, found = S.detect(F.plain())
        self.assertEqual(state, "world")
        self.assertEqual(found["_mass"], 0.0)
        self.assertEqual(self.state(F.textured()), "world")

    def test_each_panel(self):
        for name in ("bag", "entry", "mail", "quickmenu"):
            self.assertEqual(self.state(paste(F.plain(), name)), name)
            self.assertEqual(self.state(paste(navy(F.plain(), 0.05), name)), name)

    def test_clean_town(self):
        self.assertEqual(self.state(paste(F.plain(), "town")), "town")
        self.assertEqual(self.state(paste(navy(F.plain(), 0.144), "town")), "town")

    def test_town_under_a_panel_is_not_town(self):
        self.assertEqual(self.state(paste(navy(F.plain(), 0.30), "town")), "panel")
        self.assertEqual(self.state(paste(navy(F.plain(), 0.19), "town")), "world")
        self.assertEqual(self.state(paste(navy(F.plain(), 0.175), "town")), "town")

    def test_unknown_panel(self):
        self.assertEqual(self.state(navy(F.plain(), 0.21)), "panel")
        self.assertEqual(self.state(navy(F.plain(), 0.19)), "world")

    def test_low_mass_without_the_town_icon_is_not_town(self):
        self.assertEqual(self.state(navy(F.plain(), 0.096)), "world")       # 副本里的面板占比

    def test_panels_win_over_town(self):
        for name in ("bag", "entry", "mail", "quickmenu"):
            self.assertEqual(self.state(paste(paste(F.plain(), "town"), name)), name)

    def test_order_between_panels(self):
        frame = paste(paste(paste(paste(F.plain(), "quickmenu"), "mail"), "entry"), "bag")
        self.assertEqual(self.state(frame), "bag")
        frame = paste(paste(paste(F.plain(), "quickmenu"), "mail"), "entry")
        self.assertEqual(self.state(frame), "entry")
        frame = paste(paste(F.plain(), "quickmenu"), "mail")
        self.assertEqual(self.state(frame), "mail")

    def test_town_accepts_a_weaker_match_than_the_panels(self):
        town = paste(F.plain(), "town", blend=0.62)
        score = S.scores(town)["town"]
        self.assertTrue(0.62 < score < 0.90, score)
        self.assertEqual(self.state(town), "town")
        menu = paste(F.plain(), "quickmenu", blend=0.62)
        score = S.scores(menu)["quickmenu"]
        self.assertTrue(0.62 < score < 0.90, score)
        self.assertEqual(self.state(menu), "world")

    def test_too_weak_a_town_icon(self):
        town = paste(F.plain(), "town", blend=0.35)
        self.assertLess(S.scores(town)["town"], 0.62)
        self.assertEqual(self.state(town), "world")

    def test_scores_come_back_with_the_state(self):
        state, found = S.detect(paste(navy(F.plain(), 0.1), "town"))
        self.assertEqual(state, "town")
        self.assertEqual(sorted(found), ["_mass", "bag", "entry", "mail", "quickmenu", "town"])
        self.assertAlmostEqual(found["_mass"], 0.1, delta=0.005)


if __name__ == "__main__":
    unittest.main()
