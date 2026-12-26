import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import entry, ocr, state  # noqa: E402
from anna.vision import scene as S  # noqa: E402
from anna.vision.templates import template  # noqa: E402


def weak(image, strength, seed=1):
    """掺进杂色。掺得越多，匹配分越低。"""
    if not strength:
        return image
    noise = np.random.default_rng(seed).integers(0, 256, image.shape, dtype=np.uint8)
    return cv2.addWeighted(image, 1 - strength, noise, strength, 0)


def put(frame, rule, at, strength=0.0):
    return F.paste(frame, weak(template(rule[0]), strength), *at)


def quickmenu_text(strength=0.0, at=(500, 100)):
    return put(F.plain(3), S.QUICKMENU_TEXT, at, strength)


def quickmenu_title(strength=0.0, at=(540, 90)):
    return put(F.plain(3), S.QUICKMENU_TITLE, at, strength)


def damaged_title(width):
    """完整的标题，字的左边 `width` 像素被杂色盖住。紧贴文字的那张受的影响比完整标题大。"""
    frame = quickmenu_title()
    frame[94:120, 590:590 + width] = np.random.default_rng(5).integers(0, 256, (26, width, 3), dtype=np.uint8)
    return frame


def result_move(strength=0.0, at=(1100, 480)):
    return put(F.plain(3), S.RESULT_MOVE, at, strength)


def result_title(strength=0.0, at=(1090, 400)):
    return put(F.plain(3), S.RESULT_TITLE, at, strength)


def town_photo(frame=None, strength=0.0):
    frame = F.plain(3) if frame is None else frame
    return F.paste(frame, weak(template(state.RULES["town"][0]), strength), 1200, 640)


#: 三枚按钮在画面上的中心和颜色（色相）：紫色面板、橙色入口、青色拍照
BUTTONS = ((1187, 615, 151), (1195, 660, 9), (1230, 623, 89))


def town_corner(frame=None, shift=0, skip=None, hues=None, skill_bar=0.5):
    """右下角的三枚按钮，整排上下移动 `shift`。"""
    frame = F.plain(3) if frame is None else frame
    for index, (x, y, own_hue) in enumerate(BUTTONS):
        if index == skip:
            continue
        hue = hues[index] if hues else own_hue
        cx, cy = x, y + shift
        cv2.rectangle(frame, (cx - 16, cy - 16), (cx + 16, cy + 16), F.hsv(hue, 210, 210), -1)
    if skill_bar:
        F.draw_skill_bar(frame, skill_bar)
    return frame


def text_box(x, y):
    return [[x - 20, y - 10], [x + 20, y - 10], [x + 20, y + 10], [x - 20, y + 10]]


class Engine:
    """假的识别引擎：整帧和右上角那一小条分别给事先定好的字。"""

    def __init__(self, title=(), full=()):
        self.title, self.full = list(title), list(full)
        self.sizes, self.shapes = [], []

    def __call__(self, image, **options):
        self.sizes.append(image.shape[:2])
        self.shapes.append(image.shape)
        texts = self.full if image.shape[0] > 400 else self.title
        return [[text_box(60 + 90 * index, 40), text, 0.9] for index, text in enumerate(texts)] or None, None

    @property
    def title_reads(self):
        return sum(1 for size in self.sizes if size == (96, 480))

    @property
    def full_reads(self):
        return sum(1 for size in self.sizes if size == (1440, 2560))


def reading(title=(), full=()):
    engine = Engine(title, full)
    reader = ocr.Reader(engine)
    return engine, reader, S.TownTitle(reader, clock=lambda: 0.0)


def where(frame, title=(), full=()):
    engine, reader, town_title = reading(title, full)
    details = []
    return S.where(frame, details, reader, town_title), details, engine


class QuickMenu(unittest.TestCase):
    def test_text_title_anywhere_in_its_area(self):
        for at in ((500, 100), (185, 0), (995, 319), (700, 200)):
            details = []
            self.assertTrue(S.quickmenu_open(quickmenu_text(at=at), details), at)
            self.assertEqual(details, ["快捷菜单文字 1.000"])

    def test_text_title_outside_its_area(self):
        for at in ((500, 330), (150, 100), (1010, 100), (500, 500)):
            self.assertFalse(S.quickmenu_open(quickmenu_text(at=at)), at)

    def test_text_title_needs_090(self):
        # 放在完整标题的范围外面，只看紧贴文字的这一张
        details = []
        self.assertTrue(S.quickmenu_open(quickmenu_text(0.40, at=(700, 250)), details))
        self.assertEqual(details, ["快捷菜单文字 0.918"])
        details = []
        self.assertFalse(S.quickmenu_open(quickmenu_text(0.45, at=(700, 250)), details))
        self.assertEqual(details, ["快捷菜单文字 0.883 标题 0.031"])

    def test_the_two_titles_show_the_same_words(self):
        # 紧贴文字的那张就是完整标题中间的一块，所以放在标题的位置上时两张都对得上
        details = []
        self.assertTrue(S.quickmenu_open(quickmenu_text(0.45), details))
        self.assertEqual(details, ["快捷菜单文字 0.883 标题 0.865"])
        details = []
        self.assertFalse(S.quickmenu_open(quickmenu_text(0.50), details))
        self.assertEqual(details, ["快捷菜单文字 0.838 标题 0.831"])

    def test_text_is_noted_from_080(self):
        details = []
        self.assertFalse(S.quickmenu_open(quickmenu_text(0.50, at=(700, 250)), details))
        self.assertEqual(details, ["快捷菜单文字 0.838 标题 0.031"])
        details = []
        self.assertFalse(S.quickmenu_open(quickmenu_text(0.55, at=(700, 250)), details))     # 0.782
        self.assertEqual(details, [])

    def test_weak_text_is_not_worth_a_note(self):
        details = []
        self.assertFalse(S.quickmenu_open(quickmenu_text(0.60), details))     # 0.715
        self.assertEqual(details, [])
        self.assertFalse(S.quickmenu_open(F.plain(3), details))
        self.assertEqual(details, [])

    def test_full_title(self):
        details = []
        self.assertTrue(S.quickmenu_open(quickmenu_title(), details))
        self.assertEqual(details, ["快捷菜单文字 1.000"])                      # 字完好时用不到完整标题

    def test_full_title_takes_over_when_the_words_are_damaged(self):
        details = []
        self.assertTrue(S.quickmenu_open(damaged_title(16), details))
        self.assertEqual(details, ["快捷菜单文字 0.859 标题 0.886"])
        details = []
        self.assertTrue(S.quickmenu_open(damaged_title(22), details))
        self.assertEqual(details, ["快捷菜单文字 0.825 标题 0.859"])

    def test_full_title_needs_085(self):
        details = []
        self.assertFalse(S.quickmenu_open(damaged_title(28), details))
        self.assertEqual(details, ["快捷菜单文字 0.770 标题 0.820"])
        details = []
        self.assertFalse(S.quickmenu_open(damaged_title(40), details))         # 0.66 和 0.74：不值得记
        self.assertEqual(details, [])

    def test_full_title_only_in_its_own_area(self):
        score, at = S._match(quickmenu_title(), S.QUICKMENU_TITLE)
        self.assertGreater(score, 0.99)
        self.assertEqual(at, (640, 109))
        for at in ((540, 150), (700, 90), (380, 90)):
            self.assertLess(S._match(quickmenu_title(at=at), S.QUICKMENU_TITLE)[0], 0.85, at)
        self.assertGreater(S._match(quickmenu_title(at=(448, 72)), S.QUICKMENU_TITLE)[0], 0.99)
        self.assertGreater(S._match(quickmenu_title(at=(632, 106)), S.QUICKMENU_TITLE)[0], 0.99)

    def test_other_frames(self):
        self.assertFalse(S.quickmenu_open(None))
        self.assertFalse(S.quickmenu_open(np.zeros((720, 1280), np.uint8)))
        frame = quickmenu_text()
        self.assertTrue(S.quickmenu_open(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])))
        self.assertTrue(S.quickmenu_open(cv2.resize(frame, (2560, 1440), interpolation=cv2.INTER_CUBIC)))


class ResultPage(unittest.TestCase):
    def test_move_button_gives_its_centre(self):
        details = []
        self.assertEqual(S.result_move_point(result_move(), details), (1162, 493))
        self.assertEqual(details, ["F3 1.000"])
        self.assertEqual(S.result_move_point(result_move(at=(1150, 505))), (1212, 518))

    def test_move_button_needs_078(self):
        self.assertIsNotNone(S.result_move_point(result_move(0.45)))          # 0.814
        details = []
        self.assertIsNone(S.result_move_point(result_move(0.50), details))    # 0.752
        self.assertEqual(len(details), 1)
        self.assertTrue(details[0].startswith("F3 0.75"), details)

    def test_move_button_only_in_its_area(self):
        for at in ((1100, 420), (1100, 520), (900, 480)):
            self.assertIsNone(S.result_move_point(result_move(at=at)), at)
        self.assertEqual(S.result_move_point(result_move(at=(1040, 455))), (1102, 468))
        self.assertEqual(S.result_move_point(result_move(at=(1156, 509))), (1218, 522))

    def test_open_by_the_move_button(self):
        details = []
        self.assertTrue(S.result_open(result_move(), details))
        self.assertEqual(details, ["F3 1.000"])

    def test_open_by_the_title(self):
        details = []
        self.assertTrue(S.result_open(result_title(), details))
        self.assertEqual(len(details), 2)
        self.assertTrue(details[0].startswith("F3 "))
        self.assertEqual(details[1], "结算标题 1.000")

    def test_title_needs_085(self):
        self.assertTrue(S.result_open(result_title(0.40)))                    # 0.89
        details = []
        self.assertFalse(S.result_open(result_title(0.45), details))          # 0.846
        self.assertTrue(details[1].startswith("结算标题 0.84"), details)
        details = []
        self.assertFalse(S.result_open(result_title(0.60), details))          # 0.65：不值得记
        self.assertEqual(len(details), 1)

    def test_title_only_in_its_area(self):
        for at in ((1090, 340), (1090, 440), (880, 400)):
            self.assertFalse(S.result_open(result_title(at=at)), at)
        for at in ((1040, 370), (1140, 426)):                                  # 贴着范围的两个角
            self.assertGreater(S._match(result_title(at=at), S.RESULT_TITLE)[0], 0.99, at)
            self.assertTrue(S.result_open(result_title(at=at)))

    def test_other_frames(self):
        self.assertFalse(S.result_open(None))
        self.assertIsNone(S.result_move_point(None))
        self.assertFalse(S.result_open(F.plain(3)))
        big = cv2.resize(result_move(), (1920, 1080), interpolation=cv2.INTER_CUBIC)
        self.assertTrue(S.result_open(big))
        x, y = S.result_move_point(big)
        self.assertTrue(abs(x - 1162) <= 1 and abs(y - 493) <= 1, (x, y))


class TownButtons(unittest.TestCase):
    def test_three_buttons_in_place(self):
        self.assertTrue(S.town_buttons(town_corner()))

    def test_whole_row_may_move_up_and_down(self):
        for shift in (-90, -60, -30, 20, 35, 60):
            self.assertTrue(S.town_buttons(town_corner(shift=shift)), shift)
        for shift in (-100, 70):
            self.assertFalse(S.town_buttons(town_corner(shift=shift)), shift)

    def test_whole_row_may_move_a_little_sideways(self):
        def moved(dx):
            frame = F.draw_skill_bar(F.plain(3), 0.5)
            for cx, cy, hue in BUTTONS:
                cv2.rectangle(frame, (cx + dx - 16, cy - 16), (cx + dx + 16, cy + 16), F.hsv(hue, 210, 210), -1)
            return S.town_buttons(frame)
        for dx in (-44, -20, 20, 44):
            self.assertTrue(moved(dx), dx)
        for dx in (-48, 48):
            self.assertFalse(moved(dx), dx)

    def test_all_three_are_needed(self):
        for skip in range(3):
            self.assertFalse(S.town_buttons(town_corner(skip=skip)), skip)

    def test_they_must_move_together(self):
        frame = F.draw_skill_bar(F.plain(3), 0.5)
        for index, (x, y, hue) in enumerate(BUTTONS):
            cx, cy = x, y + (-50 if index == 0 else 30)
            cv2.rectangle(frame, (cx - 16, cy - 16), (cx + 16, cy + 16), F.hsv(hue, 210, 210), -1)
        self.assertFalse(S.town_buttons(frame))

    def test_colours_matter(self):
        self.assertTrue(S.town_buttons(town_corner(hues=(150, 10, 90))))
        self.assertFalse(S.town_buttons(town_corner(hues=(120, 10, 90))))      # 紫色的那枚成了蓝色
        self.assertFalse(S.town_buttons(town_corner(hues=(150, 40, 90))))      # 橙色的那枚成了黄绿
        self.assertFalse(S.town_buttons(town_corner(hues=(150, 10, 60))))      # 青色的那枚成了绿色

    def test_dull_or_dark_buttons_do_not_count(self):
        def corner(saturation, value):
            frame = F.draw_skill_bar(F.plain(3), 0.5)
            for cx, cy, hue in BUTTONS:
                cv2.rectangle(frame, (cx - 16, cy - 16), (cx + 16, cy + 16), F.hsv(hue, saturation, value), -1)
            return S.town_buttons(frame)
        self.assertTrue(corner(210, 210))
        self.assertFalse(corner(80, 210))
        self.assertFalse(corner(210, 100))

    def test_small_specks_do_not_count(self):
        frame = F.draw_skill_bar(F.plain(3), 0.5)
        for cx, cy, hue in BUTTONS:
            cv2.rectangle(frame, (cx - 7, cy - 7), (cx + 7, cy + 7), F.hsv(hue, 210, 210), -1)
        self.assertFalse(S.town_buttons(frame))                                # 15×15：占不到四分之一

    def test_needs_the_skill_bar_or_the_shift_mark(self):
        self.assertFalse(S.town_buttons(town_corner(skill_bar=0)))
        self.assertFalse(S.town_buttons(town_corner(skill_bar=0.1)))           # 占比 0.10，不到 0.15
        self.assertTrue(S.town_buttons(town_corner(skill_bar=0.2)))
        with_mark = town_corner(skill_bar=0)
        F.paste(with_mark, template("ui/skillbar_shift.png"), 520, 630)
        self.assertTrue(S.town_buttons(with_mark))

    def test_other_frames(self):
        self.assertFalse(S.town_buttons(None))
        self.assertFalse(S.town_buttons(F.draw_skill_bar(F.plain(3), 0.5)))
        frame = town_corner()
        self.assertTrue(S.town_buttons(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])))
        self.assertTrue(S.town_buttons(cv2.resize(frame, (2560, 1440), interpolation=cv2.INTER_NEAREST)))


class TitleText(unittest.TestCase):
    def test_reads_the_top_right_corner_at_double_size(self):
        engine, reader, _title = reading(title=["诺亚的博物馆", "ch1. 第1季"])
        frame = F.plain(3)
        frame[0:48, 1040:1280] = 200
        self.assertEqual(S.town_title_text(frame, reader), ["诺亚的博物馆", "ch1. 第1季"])
        self.assertEqual(engine.sizes, [(96, 480)])
        self.assertEqual(int(engine_image_mean(frame, reader)), 200)

    def test_transparency_is_dropped_before_reading(self):
        engine, reader, _title = reading(title=["ch1"])
        frame = F.plain(3)
        S.town_title_text(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)]), reader)
        self.assertEqual(engine.shapes, [(96, 480, 3)])

    def test_nothing_to_read(self):
        _engine, reader, _title = reading()
        self.assertEqual(S.town_title_text(F.plain(3), reader), [])
        self.assertEqual(S.town_title_text(None, reader), [])


def engine_image_mean(frame, reader):
    """识别引擎收到的那张图的平均亮度：用来确认裁的是右上角那一块。"""
    seen = []

    class Recorder:
        def __call__(self, image, **options):
            seen.append(float(image.mean()))
            return None, None

    S.town_title_text(frame, ocr.Reader(Recorder()))
    return seen[0]


class TitleLines(unittest.TestCase):
    """右上角两行字直接认，不先找字：十几毫秒对一秒多。"""

    class Reader(ocr.Reader):
        def __init__(self, lines, careful=()):
            super().__init__(engine=object())
            self.lines, self.careful, self.careful_reads = list(lines), careful, 0

        def read_line(self, image):
            return (self.lines.pop(0), 0.9) if self.lines else None

        def read(self, image, scale=1.0, origin=(0, 0)):
            self.careful_reads += 1
            return [ocr.Text(0, 0, text, 0.9) for text in self.careful]

    def check(self, lines, careful=(), **options):
        reader = self.Reader(lines, careful)
        return S.TownTitle(reader, clock=lambda: 0.0).check(F.plain(3), **options), reader.careful_reads

    def test_clear_enough(self):
        self.assertEqual(self.check(["诺亚的博物馆", "ch4. 第2季"]), (True, 0))
        self.assertEqual(self.check(["新首尔设计广场", "进攻（普通）"]), (False, 0))

    def test_looks_again_only_when_asked(self):
        self.assertEqual(self.check(["X"], ["诺亚的博物馆", "ch4. 第2季"]), (True, 1))
        self.assertEqual(self.check(["X"], ["诺亚的博物馆", "ch4. 第2季"], thorough=False), (None, 0))
        self.assertEqual(self.check([], []), (None, 1))


class TownByTitle(unittest.TestCase):
    def check(self, *texts):
        _engine, _reader, title = reading(title=texts)
        return title.check(F.plain(3))

    def test_subtitle_of_a_town(self):
        for text in ("ch1. 第1季", "chs. 第2章", "CH3", "ch 12", "第 1 季", "第2章"):
            self.assertIs(self.check(text), True, text)
        self.assertIs(self.check("诺亚的博物馆", "ch1. 第1季"), True)

    def test_exact_town_names(self):
        for name in ("诺亚的博物馆", "博物馆", "新首尔", "首尔", "九老", "永登浦", "江南", "新 首尔"):
            self.assertIs(self.check(name), True, name)

    def test_names_that_only_contain_a_town_name(self):
        for text in ("归来的九老地铁站", "首尔市", "训练场", "chapter", "第季", "第一季"):
            self.assertIs(self.check(text), False, text)
        self.assertIs(self.check("九老", "江南"), False)                       # 连起来不是一个地名

    def test_dungeon_subtitle_wins(self):
        self.assertIs(self.check("进攻（困难）"), False)
        self.assertIs(self.check("ch1. 第1季", "进攻（困难）"), False)
        self.assertIs(self.check("九老", "进 攻"), False)

    def test_nothing_read(self):
        self.assertIsNone(self.check())
        self.assertIsNone(self.check("   "))
        _engine, _reader, title = reading(title=["ch1"])
        self.assertIsNone(title.check(None))

    def test_texts_are_kept_for_the_log(self):
        _engine, _reader, title = reading(title=["诺亚的博物馆", "ch1. 第1季"])
        self.assertEqual(title.texts, [])
        title.check(F.plain(3))
        self.assertEqual(title.texts, ["诺亚的博物馆", "ch1. 第1季"])

    def test_result_is_reused_for_three_seconds(self):
        engine, _reader, title = reading(title=["ch1. 第1季"])
        frame = F.plain(3)
        self.assertIs(title.check(frame, now=10.0), True)
        engine.title = ["进攻（困难）"]
        self.assertIs(title.check(frame, now=12.9), True)                      # 还是上一次的
        self.assertEqual(engine.title_reads, 1)
        self.assertIs(title.check(frame, now=13.0), False)                     # 满 3 秒重读
        self.assertEqual(engine.title_reads, 2)
        self.assertIs(title.check(frame, now=15.9), False)
        self.assertEqual(engine.title_reads, 2)                                # 从重读那一刻起再算 3 秒

    def test_changed_corner_is_read_again_at_once(self):
        engine, _reader, title = reading(title=["ch1. 第1季"])
        frame = F.plain(3)
        self.assertIs(title.check(frame, now=10.0), True)
        other = frame.copy()
        other[700, 100] = 255                                                  # 别处变了不算
        self.assertIs(title.check(other, now=10.5), True)
        self.assertEqual(engine.title_reads, 1)
        for x, y in ((1040, 0), (1279, 47)):
            changed = frame.copy()
            changed[y, x] = 255
            title.check(changed, now=10.6)
        self.assertEqual(engine.title_reads, 3)
        for x, y in ((1039, 0), (1279, 48)):                                   # 刚好在范围外
            outside = changed.copy()
            outside[y, x] = 255
            title.check(outside, now=10.7)
        self.assertEqual(engine.title_reads, 3)

    def test_unreadable_result_is_reused_too(self):
        engine, _reader, title = reading()
        frame = F.plain(3)
        self.assertIsNone(title.check(frame, now=1.0))
        self.assertIsNone(title.check(frame, now=2.0))
        self.assertEqual(engine.title_reads, 1)

    def test_clock_is_used_when_no_time_is_given(self):
        now = [50.0]
        engine = Engine(title=["ch1"])
        title = S.TownTitle(ocr.Reader(engine), clock=lambda: now[0])
        frame = F.plain(3)
        title.check(frame)
        now[0] = 52.0
        title.check(frame)
        self.assertEqual(engine.title_reads, 1)
        now[0] = 53.5
        title.check(frame)
        self.assertEqual(engine.title_reads, 2)


def gate_frame():
    return F.gate_canvas(F.FIVE_NODES)


def panel_frame():
    return np.ascontiguousarray(F.place_panel(F.panel_canvas(1))[..., :3])


def entry_frame():
    return F.paste(F.textured(1), template(entry.TITLE), 40, 12)


class Where(unittest.TestCase):
    def test_no_frame(self):
        details = []
        self.assertEqual(S.where(None, details), "other")
        self.assertEqual(details, ["未获取到画面"])
        self.assertEqual(S.where(None), "other")
        details = []
        self.assertEqual(S.where(np.zeros((720, 1280), np.uint8), details), "other")       # 不是彩色画面
        self.assertEqual(details, ["未获取到画面"])

    def test_quickmenu(self):
        place, details, engine = where(quickmenu_text())
        self.assertEqual((place, details, engine.sizes), ("quickmenu", ["快捷菜单文字 1.000"], []))

    def test_result_page(self):
        place, details, engine = where(result_move())
        self.assertEqual(place, "result")
        self.assertEqual(details[-1], "F3 1.000")
        self.assertEqual(engine.sizes, [])

    def test_panel(self):
        place, details, engine = where(panel_frame())
        self.assertEqual(place, "panel")
        self.assertEqual(details[-1], "副本状态面板标题")
        self.assertEqual(engine.sizes, [])

    def test_gate_by_template(self):
        place, details, engine = where(gate_frame())
        self.assertEqual(place, "gate")
        self.assertEqual(details[-1], "选图模板")
        self.assertEqual(engine.sizes, [])                                     # 模板认得出就不用认字

    def test_gate_by_text_when_the_template_fails(self):
        place, details, engine = where(F.plain(3), full=["操作员变更", "开始战斗"])
        self.assertEqual(place, "gate")
        self.assertEqual(details[-1], "选图 OCR")
        self.assertEqual((engine.full_reads, engine.title_reads), (1, 0))
        self.assertEqual(where(F.plain(3), full=["开始战斗"])[0], "other")     # 只对上一个词不算

    def test_entry(self):
        place, details, engine = where(entry_frame())
        self.assertEqual(place, "entry")
        self.assertEqual(details[-1], "整合入场标题")

    def test_town_by_the_photo_button(self):
        place, details, engine = where(town_photo())
        self.assertEqual((place, details[-1]), ("town", "城镇 HUD 1.00/0.50"))
        self.assertEqual(engine.title_reads, 0)
        self.assertEqual(where(town_photo(strength=0.55))[0], "town")          # 0.51
        place, details, _engine = where(town_photo(strength=0.60))             # 0.44
        self.assertEqual(place, "other")
        self.assertIn("城镇 HUD 0.44/0.50", details)

    def test_town_by_the_three_buttons(self):
        place, details, engine = where(town_corner())
        self.assertEqual((place, details[-1]), ("town", "城镇按钮组合"))
        self.assertEqual(engine.title_reads, 0)

    def test_town_by_the_title(self):
        place, details, engine = where(F.plain(3), title=["诺亚的博物馆", "ch1. 第1季"])
        self.assertEqual(place, "town")
        self.assertEqual(details[-1], "城镇 OCR「诺亚的博物馆 ch1. 第1季」")
        self.assertEqual((engine.full_reads, engine.title_reads), (1, 1))

    def test_other(self):
        place, details, _engine = where(F.plain(3))
        self.assertEqual(place, "other")
        self.assertEqual(details[-2:], ["城镇 HUD 0.00/0.50" if details[-2].endswith("0.00/0.50") else details[-2],
                                        "城镇 OCR「未读到文字」"])
        place, details, _engine = where(F.plain(3), title=["进攻（困难）"])
        self.assertEqual((place, details[-1]), ("other", "城镇 OCR「进攻（困难）」"))

    def test_long_title_is_cut_in_the_log(self):
        _place, details, _engine = where(F.plain(3), title=["很" * 80])
        self.assertEqual(details[-1], "城镇 OCR「" + "很" * 60 + "」")

    def test_overlays_come_before_what_is_behind_them(self):
        town = town_photo(town_corner())
        self.assertEqual(where(town)[0], "town")
        # 选门界面盖在城镇上，城镇的按钮还看得见
        gate = town_photo(town_corner(gate_frame()))
        self.assertEqual(where(gate)[0], "gate")
        dimmed = (town * 0.45).astype(np.uint8)                               # 盖着的时候后面是暗的，按钮认不出
        self.assertEqual(where(dimmed, full=["刷新", "开始战斗"])[0], "gate")  # 过渡帧：只认得出字
        over_gate = put(gate.copy(), S.RESULT_MOVE, (1100, 480))
        self.assertEqual(where(over_gate)[0], "result")
        self.assertEqual(where(put(over_gate.copy(), S.QUICKMENU_TEXT, (500, 100)))[0], "quickmenu")
        entry_over_town = F.paste(town.copy(), template(entry.TITLE), 40, 12)
        self.assertEqual(where(entry_over_town)[0], "entry")

    def test_whole_screen_is_not_read_when_the_place_is_plain(self):
        """认整帧的字要好几秒。以前每次都先认一遍，回城后光确认就要十几秒。"""
        for frame, expected in ((town_photo(town_corner()), "town"), (F.battle(hp=1.0, seed=1), "other")):
            engine, reader, title = reading(title=["新首尔设计广场", "进攻（普通）"], full=["刷新", "开始战斗"])
            self.assertEqual(S.where(frame, None, reader, title), expected)
            self.assertEqual(engine.full_reads, 0, expected)

    def test_panel_comes_before_the_gate(self):
        frame = panel_frame()
        self.assertEqual(where(frame, full=["操作员变更", "刷新", "开始战斗"])[0], "panel")
        self.assertEqual(where(put(frame.copy(), S.RESULT_TITLE, (1090, 400)))[0], "result")

    def test_details_are_optional(self):
        engine, reader, title = reading(title=["ch1"])
        self.assertEqual(S.where(F.plain(3), None, reader, title), "town")
        self.assertEqual(S.where(quickmenu_text(0.50), None, reader, title), "town")
        self.assertEqual(S.where(result_title(0.45), None, reader, title), "town")

    def test_shared_title_reader_is_the_default(self):
        engine = Engine(title=["ch1. 第1季"])
        saved = S._title
        S._title = S.TownTitle(ocr.Reader(engine))
        try:
            self.assertEqual(S.where(F.plain(3), reader=ocr.Reader(Engine())), "town")
            self.assertEqual(engine.title_reads, 1)
        finally:
            S._title = saved

    def test_fullscreen_frame(self):
        big = cv2.resize(town_photo(), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertEqual(where(big)[0], "town")


if __name__ == "__main__":
    unittest.main()
