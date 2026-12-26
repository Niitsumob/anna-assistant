import os
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.vision import entry as E  # noqa: E402
from anna.vision import ocr  # noqa: E402
from anna.vision.ocr import Text  # noqa: E402
from anna.vision.templates import template  # noqa: E402


def box(x, y, width=40, height=20):
    """文字框的四个角，左上角在 (x, y)。"""
    return [[x, y], [x + width, y], [x + width, y + height], [x, y + height]]


class FakeEngine:
    """假的识别引擎：记下每次收到的图和参数，按事先给的结果回答。"""

    def __init__(self, results=None, line=None, error=None):
        self.results, self.line, self.error = results, line, error
        self.calls = []

    def __call__(self, image, **options):
        self.calls.append((image, options))
        if self.error:
            raise self.error
        if options.get("use_det") is False:
            return self.line, [0.01]
        return self.results, [0.1, 0.0, 0.1]


IMAGE = np.zeros((100, 200, 3), np.uint8)


class Reading(unittest.TestCase):
    def test_gives_the_centre_of_each_text(self):
        engine = FakeEngine([[box(10, 20, 40, 20), "刷新", 0.9], [box(100, 50, 60, 10), "特殊", 0.75]])
        found = ocr.Reader(engine).read(IMAGE)
        self.assertEqual(found, [Text(30.0, 30.0, "刷新", 0.9), Text(130.0, 55.0, "特殊", 0.75)])
        self.assertIs(engine.calls[0][0], IMAGE)                       # 不放大时原图直接给引擎
        self.assertEqual(engine.calls[0][1], {})

    def test_enlarges_first_and_maps_positions_back(self):
        engine = FakeEngine([[box(20, 40, 80, 40), "刷新", 0.9]])
        found = ocr.Reader(engine).read(IMAGE, scale=2.0)
        self.assertEqual(engine.calls[0][0].shape, (200, 400, 3))
        self.assertEqual(found, [Text(30.0, 30.0, "刷新", 0.9)])

    def test_origin_is_added_after_scaling(self):
        engine = FakeEngine([[box(30, 60, 60, 30), "4 / 6", 0.8]])
        found = ocr.Reader(engine).read(IMAGE, scale=3, origin=(900, 480))
        self.assertEqual((found[0].x, found[0].y), (920.0, 505.0))

    def test_slanted_box_uses_the_mean_of_its_corners(self):
        engine = FakeEngine([[[[0, 0], [40, 4], [40, 24], [0, 20]], "字", 0.9]])
        self.assertEqual(ocr.Reader(engine).read(IMAGE), [Text(20.0, 12.0, "字", 0.9)])

    def test_weak_and_empty_results_are_dropped(self):
        engine = FakeEngine([[box(0, 0), "弱", 0.49], [box(0, 0), "", 0.99], [box(0, 0), None, 0.99],
                             [box(0, 0), "没分数", None], [box(0, 0), "刚好", 0.5]])
        self.assertEqual([item.text for item in ocr.Reader(engine).read(IMAGE)], ["刚好"])

    def test_values_are_plain_text_and_numbers(self):
        engine = FakeEngine([[box(0, 0), 123, np.float32(0.75)]])
        found = ocr.Reader(engine).read(IMAGE)[0]
        self.assertEqual((found.text, found.score), ("123", 0.75))
        self.assertIs(type(found.score), float)

    def test_nothing_found(self):
        self.assertEqual(ocr.Reader(FakeEngine(None)).read(IMAGE), [])
        self.assertEqual(ocr.Reader(FakeEngine([])).read(IMAGE), [])

    def test_engine_error_means_no_text(self):
        self.assertEqual(ocr.Reader(FakeEngine(error=RuntimeError("坏了"))).read(IMAGE), [])

    def test_not_an_image(self):
        engine = FakeEngine([[box(0, 0), "字", 0.9]])
        reader = ocr.Reader(engine)
        for image in (None, "x", np.zeros((0, 0, 3), np.uint8)):
            self.assertEqual(reader.read(image), [])
        self.assertEqual(engine.calls, [])


class Loading(unittest.TestCase):
    def test_engine_is_loaded_on_first_use_and_only_once(self):
        loads = []
        engine = FakeEngine([[box(0, 0), "字", 0.9]], line=[["字", 0.9]])

        def load():
            loads.append(1)
            return engine

        reader = ocr.Reader(load=load)
        self.assertEqual(loads, [])
        reader.read(IMAGE)
        reader.read(IMAGE)
        reader.read_line(IMAGE)
        self.assertTrue(reader.available)
        self.assertEqual(len(loads), 1)

    def test_failed_load_is_not_retried(self):
        loads = []

        def load():
            loads.append(1)
            raise ImportError("没有安装")

        reader = ocr.Reader(load=load)
        self.assertFalse(reader.available)
        self.assertEqual(reader.read(IMAGE), [])
        self.assertIsNone(reader.read_line(IMAGE))
        self.assertFalse(reader.available)
        self.assertEqual(len(loads), 1)

    def test_given_engine_is_used_as_is(self):
        reader = ocr.Reader(FakeEngine([]), load=lambda: self.fail("不该加载"))
        self.assertTrue(reader.available)
        reader.read(IMAGE)

    def test_shared_reader(self):
        self.assertIs(ocr.shared(), ocr.shared())
        self.assertIsInstance(ocr.shared(), ocr.Reader)


class ReadingOneLine(unittest.TestCase):
    def test_skips_text_detection(self):
        engine = FakeEngine(line=[["刷新次数3", np.float32(0.9)]])
        found = ocr.Reader(engine).read_line(IMAGE)
        self.assertEqual(found, ("刷新次数3", 0.8999999761581421))
        self.assertIs(type(found[1]), float)
        self.assertEqual(ocr.Reader(FakeEngine(line=[[7, 1]])).read_line(IMAGE), ("7", 1.0))
        self.assertIs(type(ocr.Reader(FakeEngine(line=[[7, 1]])).read_line(IMAGE)[0]), str)
        self.assertIs(engine.calls[0][0], IMAGE)
        self.assertEqual(engine.calls[0][1], {"use_det": False, "use_cls": False})

    def test_nothing_read(self):
        self.assertIsNone(ocr.Reader(FakeEngine(line=None)).read_line(IMAGE))
        self.assertIsNone(ocr.Reader(FakeEngine(line=[])).read_line(IMAGE))
        self.assertIsNone(ocr.Reader(FakeEngine(error=ValueError("坏了"))).read_line(IMAGE))


def entry_frame(scale=1.0, at=(40, 12), change=None, seed=1):
    frame = cv2.GaussianBlur(np.random.default_rng(seed).integers(10, 70, (720, 1280, 3), dtype=np.uint8), (0, 0), 3)
    title = template(E.TITLE)
    if scale != 1.0:
        title = cv2.resize(title, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if change:
        title = change(title)
    frame[at[1]:at[1] + title.shape[0], at[0]:at[0] + title.shape[1]] = title
    return frame


class EntryWindow(unittest.TestCase):
    def test_title_is_recognised(self):
        self.assertTrue(E.is_open(entry_frame()))
        self.assertGreater(E._title_score(entry_frame()), 0.99)

    def test_title_anywhere_on_the_frame(self):
        for at in ((0, 0), (600, 300), (1176, 700)):
            self.assertTrue(E.is_open(entry_frame(at=at)), at)

    def test_dark_maps_are_not_it(self):
        """暗色的地图里能凑出八成像的一块，在战斗里不能当成窗口开着。"""
        def noisy(title):
            return cv2.addWeighted(title, 0.5, np.random.default_rng(3).integers(0, 256, title.shape, dtype=np.uint8), 0.5, 0)
        self.assertFalse(E.is_open(entry_frame(at=(700, 400), change=noisy)))
        self.assertTrue(E.is_open(entry_frame(change=noisy)))

    def test_scaled_interface(self):
        for scale in (0.85, 0.9, 1.1, 1.15):
            self.assertTrue(E.is_open(entry_frame(scale)), scale)
            self.assertGreater(E._title_score(entry_frame(scale)), 0.98, scale)

    def test_far_too_large_or_small_is_not_it(self):
        self.assertFalse(E.is_open(entry_frame(0.6)))
        self.assertFalse(E.is_open(entry_frame(1.3)))
        self.assertFalse(E.is_open(entry_frame(1.6)))

    def test_other_screens(self):
        blank = cv2.GaussianBlur(np.random.default_rng(2).integers(10, 70, (720, 1280, 3), dtype=np.uint8), (0, 0), 3)
        self.assertFalse(E.is_open(blank))
        self.assertFalse(E.is_open(np.zeros((720, 1280, 3), np.uint8)))
        self.assertFalse(E.is_open(None))

    def test_badly_damaged_title_is_not_it(self):
        def noisy(strength):
            return lambda title: cv2.addWeighted(title, 1 - strength, np.random.default_rng(3).integers(
                0, 256, title.shape, dtype=np.uint8), strength, 0)
        self.assertTrue(0.70 < E._title_score(entry_frame(change=noisy(0.6))) < 0.78)
        self.assertFalse(E.is_open(entry_frame(change=noisy(0.6))))
        self.assertTrue(0.82 < E._title_score(entry_frame(change=noisy(0.5))) < 0.90)
        self.assertTrue(E.is_open(entry_frame(change=noisy(0.5))))

    def test_fullscreen_and_four_channel_frames(self):
        frame = entry_frame()
        self.assertTrue(E.is_open(cv2.resize(frame, (2560, 1440), interpolation=cv2.INTER_CUBIC)))
        self.assertTrue(E.is_open(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])))

    def test_seven_scales_from_085_to_115(self):
        scales = list(E._scales())
        self.assertEqual(len(scales), 7)
        self.assertEqual([round(scale, 2) for scale in scales], [0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15])


class ReadingTheScreen(unittest.TestCase):
    def test_whole_frame_is_read_at_double_size(self):
        engine = FakeEngine([[box(360, 40, 160, 40), "副本分类", 0.95]])
        found = E.texts(np.zeros((720, 1280, 3), np.uint8), ocr.Reader(engine))
        self.assertEqual(engine.calls[0][0].shape, (1440, 2560, 3))
        self.assertEqual(found, [Text(220.0, 30.0, "副本分类", 0.95)])

    def test_other_frame_sizes_are_brought_to_the_base_size_first(self):
        engine = FakeEngine([[box(360, 40, 160, 40), "副本分类", 0.95]])
        found = E.texts(np.zeros((1080, 1920, 3), np.uint8), ocr.Reader(engine))
        self.assertEqual(engine.calls[0][0].shape, (1440, 2560, 3))
        self.assertEqual((found[0].x, found[0].y), (220.0, 30.0))

    def test_no_frame(self):
        engine = FakeEngine([[box(0, 0), "字", 0.9]])
        self.assertEqual(E.texts(None, ocr.Reader(engine)), [])
        self.assertEqual(engine.calls, [])

    def test_shared_reader_is_the_default(self):
        engine = FakeEngine([[box(0, 0), "字", 0.9]])
        kept = ocr._shared
        ocr._shared = ocr.Reader(engine)
        try:
            self.assertEqual([item.text for item in E.texts(np.zeros((720, 1280, 3), np.uint8))], ["字"])
        finally:
            ocr._shared = kept


def item(text, x, y, score=0.9):
    return Text(x, y, text, score)


class Finding(unittest.TestCase):
    ITEMS = [item("整合入场系统", 90, 22), item("收藏夹组", 150, 80), item("副本分类", 260, 80),
             item("全部", 70, 150), item("特殊", 70, 210), item("特殊作战", 600, 300),
             item("操作：逆战波动", 480, 190.9), item("副本分类说明", 640, 400)]

    def test_first_text_containing_the_keyword(self):
        self.assertEqual(E.find(self.ITEMS, "特殊").x, 70)
        self.assertEqual(E.find(self.ITEMS, "作战").text, "特殊作战")
        self.assertIsNone(E.find(self.ITEMS, "不存在"))
        self.assertIsNone(E.find([], "特殊"))

    def test_region_limits(self):
        self.assertEqual(E.find(self.ITEMS, "特殊", x_min=100).text, "特殊作战")
        self.assertEqual(E.find(self.ITEMS, "副本分类", y_min=100).text, "副本分类说明")
        self.assertIsNone(E.find(self.ITEMS, "特殊", x_max=60))
        self.assertIsNone(E.find(self.ITEMS, "特殊", y_max=200, x_max=100))
        self.assertIsNone(E.find(self.ITEMS, "特殊", y_min=301))

    def test_limits_include_the_edge(self):
        for region in ({"x_min": 70}, {"x_max": 70}, {"y_min": 210}, {"y_max": 210}):
            self.assertEqual(E.find(self.ITEMS, "特殊", **region).y, 210, region)
        self.assertEqual(E.find(self.ITEMS, "特殊", x_min=70.5).text, "特殊作战")
        self.assertIsNone(E.find(self.ITEMS, "全部", y_max=149.5))

    def test_tab_is_only_looked_for_at_the_top(self):
        self.assertEqual(E.tab(self.ITEMS), self.ITEMS[2])
        self.assertIsNone(E.tab([item("副本分类", 260, 121)]))
        self.assertIsNotNone(E.tab([item("副本分类", 260, 120)]))

    def test_category_is_only_looked_for_in_the_left_column(self):
        self.assertEqual(E.category(self.ITEMS), self.ITEMS[4])
        self.assertIsNone(E.category([item("特殊作战", 600, 300)]))
        self.assertIsNone(E.category([item("特殊", 70, 99)]))             # 标签栏那一条不算
        self.assertIsNotNone(E.category([item("特殊", 260, 100)]))
        self.assertIsNone(E.category([item("特殊", 261, 100)]))

    def test_card_is_clicked_below_its_title(self):
        self.assertEqual(E.wavegate_card(self.ITEMS), (480, 260))
        self.assertIsNone(E.wavegate_card(self.ITEMS[:6]))
        self.assertIsNone(E.wavegate_card([item("逆戰波動", 480, 190)]))   # 只认简体，和旧版一样
        self.assertIsNone(E.wavegate_card([item("归来的九老地铁站", 480, 190)]))


class GateByText(unittest.TestCase):
    def test_two_of_three_anchors(self):
        both = [item("操作员变更", 100, 680), item("开始战斗F5", 1100, 680)]
        self.assertTrue(E.is_gate(both))
        self.assertEqual(E.gate_anchors(both), ["操作员变更", "开始战斗"])
        self.assertTrue(E.is_gate([item("刷新", 746, 511), item("开始战斗", 1100, 680)]))
        self.assertEqual(E.gate_anchors([item("刷新", 746, 511), item("开始战斗", 1100, 680)]), ["开始战斗", "刷新"])

    def test_one_anchor_is_not_enough(self):
        self.assertFalse(E.is_gate([item("刷新", 746, 511)]))
        self.assertFalse(E.is_gate([item("刷新", 746, 511), item("刷新次数3", 500, 400)]))
        self.assertFalse(E.is_gate([]))

    def test_need_can_be_changed(self):
        one = [item("刷新", 746, 511)]
        self.assertTrue(E.is_gate(one, need=1))
        self.assertFalse(E.is_gate([item("操作员变更", 1, 1), item("刷新", 2, 2)], need=3))
        self.assertTrue(E.is_gate([item("操作员变更 开始战斗 刷新", 1, 1)], need=3))


class Lines(ocr.Reader):
    """只会认单行：按裁下来的图的宽度回答。整帧识别一律算错。"""

    def __init__(self, answers):
        super().__init__(engine=object())
        self.answers, self.asked = answers, []

    def read(self, *_args, **_kwargs):
        raise AssertionError("认了整个画面")

    def read_line(self, image):
        self.asked.append(image.shape[:2])
        return self.answers.get(image.shape[1] // 2)


class UsualPlaces(unittest.TestCase):
    """知道字该在哪时只认那一行：整帧要好几秒，一行不到 20 毫秒。"""

    FRAME = np.zeros((720, 1280, 3), np.uint8)

    def test_text_at_its_place(self):
        found = E.at(self.FRAME, E.TAB_SPOT, Lines({96: ("副本分类", 0.99)}))
        self.assertEqual((found.x, found.y, found.text), (188, 93, "副本分类"))

    def test_one_wrong_letter_is_fine(self):
        # 都是真的识别引擎读出来过的
        self.assertIsNotNone(E.at(self.FRAME, E.TAB_SPOT, Lines({96: ("副本公类", 0.75)})))
        self.assertIsNotNone(E.at(self.FRAME, E.CARD_SPOT, Lines({230: ("操作： 战波动 ", 0.77)})))

    def test_something_else_is_there(self):
        for spot, width, text, score in ((E.CATEGORY_SPOT, 70, "收藏夹组3", 0.93), (E.CATEGORY_SPOT, 70, "特础", 0.9), (E.CARD_SPOT, 230, "极限项目： 黄金王玛门", 0.89),
                                         (E.TAB_SPOT, 96, "副本分类", 0.4), (E.TAB_SPOT, 96, "", 0.0)):
            self.assertIsNone(E.at(self.FRAME, spot, Lines({width: (text, score)})), text)
        self.assertIsNone(E.at(self.FRAME, E.TAB_SPOT, Lines({})))
        self.assertIsNone(E.at(None, E.TAB_SPOT, Lines({})))

    def test_gate_needs_two_of_three(self):
        good = {110: ("操作员变更", 0.99), 150: ("开始战斗F5", 1.0), 70: ("刷新", 0.8)}
        for missing in good:
            self.assertTrue(E.gate_at_usual_place(self.FRAME, Lines({width: line for width, line in good.items() if width != missing})))
            self.assertFalse(E.gate_at_usual_place(self.FRAME, Lines({missing: good[missing]})))
        reader = Lines({})
        E.gate_at_usual_place(self.FRAME, reader)
        self.assertEqual(len(reader.asked), 2)          # 前两处都没有，第三处就不用看了


@unittest.skipUnless(os.environ.get("ANNA_TEST_OCR") == "1", "要跑真的识别引擎：设 ANNA_TEST_OCR=1")
class RealEngine(unittest.TestCase):
    """用真的 RapidOCR 认一张画出来的中文画面。平时不跑：加载引擎要一两秒。"""

    def test_reads_rendered_chinese(self):
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 18)
        image = Image.new("RGB", (1280, 720), (25, 30, 45))
        draw = ImageDraw.Draw(image)
        for at, words in (((180, 20), "副本分类"), ((60, 210), "特殊"), ((420, 150), "操作：逆战波动"),
                          ((60, 660), "操作员变更"), ((1080, 660), "开始战斗F5")):
            draw.text(at, words, font=font, fill=(235, 235, 235))
        frame = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
        reader = ocr.Reader()
        self.assertTrue(reader.available)
        items = E.texts(frame, reader)
        self.assertLess(abs(E.tab(items).x - 216), 12)
        self.assertLess(abs(E.category(items).y - 222), 12)
        card = E.wavegate_card(items)
        self.assertTrue(abs(card[0] - 485) < 15 and abs(card[1] - 232) < 15, card)
        self.assertTrue(E.is_gate(items))
        line = reader.read_line(cv2.resize(frame[655:690, 55:160], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))
        self.assertEqual(line[0], "操作员变更")


if __name__ == "__main__":
    unittest.main()
