import sys
import types
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.vision import fatigue as F  # noqa: E402

LEFT, TOP, RIGHT, BOTTOM = F.BAR
PURPLE, GRAY = (216, 92, 174), (82, 80, 81)         # 录像里量的


def bar(part, bright=1.0):
    """技能栏下面那一长条，还剩 `part` 成。"""
    image = np.full((720, 1280, 3), 24, np.uint8)
    end = LEFT + round((RIGHT - LEFT) * part)
    image[TOP:BOTTOM, LEFT:end], image[TOP:BOTTOM, end:RIGHT] = PURPLE, GRAY
    for line in (69, 138, 207, 276):                # 分格的细线
        image[TOP:BOTTOM, LEFT + line] = 8
    if not part:
        image[TOP:BOTTOM, LEFT:LEFT + 3] = ((109, 73, 101), (109, 73, 101), (90, 78, 85))       # 全灰时左端边框上的一点紫
    return (image * bright).astype(np.uint8)


class Reader:
    """说明里写着 `lines`，(x, y, 字)；单独读一行时按次序给 `single`，给完了一直用最后一个。"""

    def __init__(self, lines, *single):
        self.lines, self.single = lines, list(single)

    def read(self, image, scale=1.0, origin=(0, 0)):
        return [types.SimpleNamespace(x=x, y=y, text=text, score=0.9) for x, y, text in self.lines]

    def read_line(self, image):
        return (self.single.pop(0) if len(self.single) > 1 else self.single[0]), 0.9


class Bar(unittest.TestCase):
    def test_from_full_to_all_gray(self):
        """满的、一半的、全灰的都认得，画面压暗了也一样（用户 2026-12-31：打空的号整条是灰的）。"""
        for part in (1.0, 0.743, 0.5, 0.35, 0.063, 0.03, 0.0):
            for bright in (1.0, 0.65, 0.5):
                self.assertAlmostEqual(F.share(bar(part, bright)), part, delta=0.012, msg=(part, bright))

    def test_covered(self):
        flash = bar(0.6)
        flash[TOP:BOTTOM, 760:830] = (250, 220, 120)
        for image in (flash, np.zeros((720, 1280, 3), np.uint8), np.full((720, 1280, 3), (90, 40, 10), np.uint8), None):
            self.assertIsNone(F.share(image))


class Tip(unittest.TestCase):
    LINES = ((866, 547, "疲劳度230/310"), (852, 601, "疲劳度"), (890, 601, "+60"), (863, 691, "疲劳度会于每天凌晨4点初始化。"))

    def test_first_line(self):
        image = bar(0.743)
        self.assertEqual(F.tip(image, Reader(self.LINES, "疲劳度 230/310")), (230, 310))
        self.assertEqual(F.tip(image, Reader(self.LINES, "疲劳度 280/310", "疲劳度 230/310")), (230, 310))     # 换个倍数再读
        self.assertIsNone(F.tip(image, Reader(self.LINES, "疲劳度 280/310")))                                  # 两次对不上，不能信
        self.assertIsNone(F.tip(image, Reader(((800, 500, "230/310"),), "230/310")))                          # 别的东西的数
        self.assertIsNone(F.tip(image, Reader((), "")))

    def test_numbers(self):
        for text, wanted in (("疲劳度0/310", (0, 310)), ("疲劳度 O/310", (0, 310)), ("疲劳度 23O / 26O", (230, 260)), ("疲劳度+60", None), ("疲劳度 10/", None)):
            self.assertEqual(F._numbers(text), wanted, text)

    def test_checked_against_the_bar(self):
        self.assertTrue(F.agrees((230, 310), 0.743))
        self.assertFalse(F.agrees((30, 310), 0.743))
        self.assertTrue(F.agrees((330, 310), 1.0))
        self.assertTrue(F.agrees((30, 310), None))


if __name__ == "__main__":
    unittest.main()
