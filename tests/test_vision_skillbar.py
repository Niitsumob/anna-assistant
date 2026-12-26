import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.platform.keys import vk_of  # noqa: E402
from anna.vision import skillbar as B  # noqa: E402
from anna.vision import skills as K  # noqa: E402
from anna.vision.roles import CLASS_BY_NAME  # noqa: E402
from anna.vision.templates import template  # noqa: E402

CLASSES = K.FOLDER / "classes"
CELLS = [(col, True) for col in range(11)] + [(col, False) for col in range(12)]


def tile(path, change=None):
    """一张图标按技能格的大小画出来。"""
    image = cv2.resize(B._read_icon(path), (40, 40), interpolation=cv2.INTER_AREA)
    return change(image) if change else image


def grey(image):
    return cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)


def dim(image):
    return cv2.convertScaleAbs(image, alpha=0.35)


def labelled(image):
    """加上左上角的键位字和底部的等级字。"""
    image = image.copy()
    cv2.putText(image, "Q", (1, 10), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1)
    cv2.putText(image, "Lv20", (8, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (230, 230, 230), 1)
    return image


def blotched(image, strength):
    """掺进一层大块的色斑：画面变差，但还看得出是什么。"""
    blobs = np.random.default_rng(4).integers(0, 256, (5, 5, 3), dtype=np.uint8)
    blobs = cv2.resize(blobs, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_NEAREST)
    return cv2.addWeighted(image, 1 - strength, blobs, strength, 0)


def moved(image, dx, dy):
    return np.roll(np.roll(image, dx, axis=1), dy, axis=0)


def bar_frame(tiles, shift=(0, 0), background=30):
    """把这些格子从上排左边起依次画到技能栏上。None 是空格。"""
    frame = np.full((720, 1280, 3), background, np.uint8)
    for (col, top), image in zip(CELLS, tiles):
        if image is not None:
            x, y = B.slot_x(col, top) + shift[0], (B.TOP_Y if top else B.BOTTOM_Y) + shift[1]
            frame[y:y + 40, x:x + 40] = image
    return frame


def write_page(frame, letter, at=(0, 0)):
    """在技能栏左边写上「A槽」或「B槽」。"""
    label, mask = B._page_label(letter)
    x, y = {"A": 527, "B": 522}[letter] + at[0], 612 + at[1]
    np.copyto(frame[y:y + label.shape[0], x:x + label.shape[1]], label, where=mask.astype(bool))


def names(bar, count=None):
    return [slot.name for slot in (bar["top"] + bar["bottom"])[:count]]


class Catalogue(unittest.TestCase):
    def test_every_class_has_its_icons(self):
        codes = set(CLASS_BY_NAME.values())
        self.assertEqual(len(codes), 23)
        counts = {code: len(K.icons(code)) for code in codes}
        self.assertEqual(sum(counts.values()), 512)
        self.assertTrue(all(21 <= count <= 26 for count in counts.values()), counts)
        for code in codes:
            for name, path in K.icons(code).items():
                self.assertTrue(path.is_file(), path)
                self.assertEqual(name, path.stem)

    def test_seth_uses_the_named_icons(self):
        icons = K.icons("BEAST")
        self.assertEqual(len(icons), 22)
        self.assertIn("紧急闪避", icons)
        self.assertIn("必杀：九柱神的安慰", icons)
        self.assertEqual(icons["紧急闪避"].parent.name, "named")

    def test_other_classes_use_resource_names(self):
        icons = K.icons("ARMS")
        self.assertEqual(sorted(name for name in icons if not name.startswith("ARMS_")),
                         ["强制打断", "紧急闪避", "超能爆发"])          # 三个所有职业都有的技能
        self.assertEqual(len(icons), 22)
        self.assertEqual(icons["ARMS_CLASS_6_ULTIMATE"].parent.name, "ARMS")

    def test_unknown_class(self):
        for code in ("", "XX", "classes", "named", "beast", "arms", "KNIVES/echo", "NONAME/stances"):
            self.assertEqual(K.icons(code), {})
            self.assertEqual(K.usable_icons(code), {})
            self.assertEqual(K.excluded_icons(code), [])

    def test_old_icons_are_kept_out_of_the_editor(self):
        self.assertEqual(sorted(path.stem for path in K.excluded_icons("CASTER")),
                         ["CASTER_CHASE", "CASTER_COUNTER", "CASTER_FINAL_RAY",
                          "CASTER_HYPER_STAR_BURST", "CASTER_STACK_ATTACK_ON"])
        self.assertEqual(len(K.excluded_icons("RANGER")), 4)
        self.assertEqual(K.excluded_icons("NONAME"), [])
        self.assertEqual(K.excluded_icons("ARMS"), [])
        for code in ("CASTER", "RANGER", "NONAME"):
            self.assertFalse({path.stem for path in K.excluded_icons(code)} & set(K.icons(code)))
        self.assertEqual((len(K.icons("CASTER")), len(K.icons("RANGER")), len(K.icons("NONAME"))), (22, 22, 21))
        self.assertIn("CASTER_CLASS_6_ULTIMATE", K.icons("CASTER"))

    def test_variant_folders_are_not_listed_as_skills(self):
        for code in ("KNIVES", "DEVILISH", "NONAME"):
            self.assertFalse([name for name in K.icons(code) if name.endswith(("_STACK", "_P", "_POWER"))])

    def test_pets_potions_and_equipment(self):
        self.assertEqual(list(K.PETS)[:3], ["宠物·迷你红心女王", "宠物·格莫瑞", "宠物·ZeroTwo"])
        self.assertEqual(len(K.PETS), 10)
        self.assertEqual([K.PETS[name].name for name in list(K.PETS)[:3]],
                         ["HQ_ICON_SKILL_PET_MINI_REDQUEEN_ACTIVE.PNG", "HQ_ICON_SKILL_PET_ADULT_GREMORY_ACTIVE.PNG",
                          "HQ_ICON_SKILL_PET_ZEROTWO_ACTIVE.PNG"])
        self.assertEqual(K.PETS["宠物·GOMORY"].name, "HQ_ICON_SKILL_PET_GOMORY_ACTIVE.PNG")
        self.assertEqual((list(K.COMMON)[0], list(K.COMMON)[1:4], list(K.COMMON)[-1]),
                         ("装备技能", list(K.PETS)[:3], K.CURRENT_PET))
        self.assertEqual(list(K.COMMON)[11:17], list(K.POTIONS))
        self.assertIn("宠物·ASTAROTH", K.PETS)
        self.assertEqual(list(K.POTIONS), ["药水·金色 140041", "药水·绿色 140102", "药水·金色星光 140122",
                                           "药水·绿色星光 140123", "药水·紫色 140129", "药水·紫色胶囊"])
        self.assertEqual(list(K.EQUIPMENT), ["装备技能"])
        self.assertEqual(len(K.COMMON), 18)
        self.assertEqual(K.COMMON[K.CURRENT_PET], K.PETS["宠物·ZeroTwo"])
        self.assertEqual(len({path for path in K.PETS.values()}), 10)
        for path in K.COMMON.values():
            self.assertTrue(path.is_file(), path)

    def test_editor_list_is_class_skills_plus_common(self):
        usable = K.usable_icons("CASTER")
        self.assertEqual(len(usable), 22 + 12)
        self.assertEqual(list(usable)[:22], list(K.icons("CASTER")))
        self.assertEqual(list(usable)[22:], [name for name in K.COMMON if name not in K.POTIONS])     # 药水由设置里的开关管，不给编


class Geometry(unittest.TestCase):
    def test_slot_positions(self):
        self.assertEqual([B.slot_x(col, True) for col in range(11)],
                         [565, 610, 655, 700, 745, 790, 845, 890, 935, 980, 1025])
        self.assertEqual([B.slot_x(col, False) for col in range(12)],
                         [520, 565, 610, 655, 700, 745, 790, 845, 890, 935, 980, 1025])
        self.assertEqual((B.TOP_Y, B.BOTTOM_Y, B.SLOT), (612, 658, 40))

    def test_crop(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[612:652, 610:650] = 9
        frame[658:698, 845:885] = 7
        self.assertTrue((B.crop_slot(frame, 1, True) == 9).all())
        self.assertTrue((B.crop_slot(frame, 7, False) == 7).all())
        self.assertEqual(B.crop_slot(frame, 10, True).shape, (40, 40, 3))
        self.assertEqual(B.crop_slot(frame, 11, False).shape, (40, 40, 3))
        self.assertEqual(int(B.crop_slot(frame, 0, True).sum()), 0)

    def test_default_keys_can_all_be_pressed(self):
        layout = B.Layout()
        self.assertEqual((len(layout.top), len(layout.bottom)), (11, 12))
        self.assertEqual([layout.key(col, True) for col in range(11)],
                         ["Q", "W", "E", "R", "T", "G", "1", "2", "3", "4", "TAB"])
        self.assertEqual([layout.key(col, False) for col in range(12)],
                         ["SPACE", "A", "S", "D", "F", "C", "V", "5", "6", "`", "NUMLOCK", "NUMPAD_DIV"])
        for col, top in CELLS:
            self.assertIsInstance(vk_of(layout.key(col, top)), int)

    def test_classes_compared_in_colour(self):
        self.assertEqual(B.COLOR_CLASSES, {"DEVILISH", "KNIVES", "CASTER", "RANGER", "GATEKEEPER"})
        self.assertEqual({CLASS_BY_NAME[name] for name in ("艾莉", "银河", "李瑟钰", "尤莉", "莫娅")}, B.COLOR_CLASSES)

    def test_custom_layout(self):
        layout = B.Layout(top=("NUM0", "", "x"), bottom=("f1",))
        self.assertEqual([layout.key(col, True) for col in range(3)], ["NUMPAD_0", "", "X"])
        self.assertEqual(layout.key(0, False), "F1")
        self.assertEqual((layout.key(3, True), layout.key(-1, True), layout.key(1, False)), ("", "", ""))


class HasIcon(unittest.TestCase):
    def patch(self, hue, saturation, value):
        hsv = np.zeros((40, 40, 3), np.uint8)
        hsv[:] = (hue, saturation, value)
        return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    def test_bright_or_colourful_is_an_icon(self):
        self.assertTrue(B.has_icon(self.patch(10, 200, 200)))
        self.assertTrue(B.has_icon(self.patch(10, 0, 200)))            # 亮但是灰
        self.assertTrue(B.has_icon(self.patch(10, 200, 60)))           # 暗但是颜色浓

    def test_dark_and_grey_is_empty(self):
        self.assertFalse(B.has_icon(self.patch(10, 20, 60)))
        self.assertFalse(B.has_icon(np.zeros((40, 40, 3), np.uint8)))

    def test_thresholds(self):
        self.assertFalse(B.has_icon(self.patch(0, 0, 95)))
        self.assertTrue(B.has_icon(self.patch(0, 0, 96)))
        self.assertFalse(B.has_icon(self.patch(60, 40, 80)))           # 来回换算后饱和度是 41
        self.assertTrue(B.has_icon(self.patch(60, 44, 80)))            # 45

    def test_only_the_middle_counts(self):
        image = np.zeros((40, 40, 3), np.uint8)
        image[:6] = 255
        image[30:] = 255
        image[:, :6] = 255
        image[:, 38:] = 255
        self.assertFalse(B.has_icon(image))
        image[6:30, 6:38] = 255
        self.assertTrue(B.has_icon(image))

    def test_wrong_size(self):
        self.assertFalse(B.has_icon(np.full((40, 30, 3), 255, np.uint8)))
        self.assertFalse(B.has_icon(np.zeros((0, 0, 3), np.uint8)))


class Recognising(unittest.TestCase):
    def test_every_icon_of_every_class_is_recognised_in_place(self):
        # 索玛和米斯丁各有一个灰色图标会被当成空格，见 test_grey_icon_of_other_classes
        grey_icons = {"ASTRA_CLASS_5_TASKFORCE_SKILL_2", "LANCER_CLASS_5_TASKFORCE_SKILL_2"}
        for code in sorted(set(CLASS_BY_NAME.values())):
            items = list(K.icons(code).items())
            for start in range(0, len(items), 23):
                chunk = items[start:start + 23]
                bar = B.recognize(bar_frame([tile(path) for _name, path in chunk]), code)
                for (name, _path), slot in zip(chunk, bar["top"] + bar["bottom"]):
                    if name in grey_icons:
                        self.assertIsNone(slot.name, name)
                    else:
                        self.assertEqual(slot.name, name)
                        self.assertGreater(slot.score, 0.9, name)

    def test_slots_carry_row_column_and_key(self):
        bar = B.recognize(bar_frame([]), "ARMS")
        self.assertEqual([(slot.row, slot.col, slot.key) for slot in bar["top"]],
                         [("top", col, key) for col, key in enumerate(B.TOP_KEYS)])
        self.assertEqual([(slot.row, slot.col, slot.key) for slot in bar["bottom"]],
                         [("bottom", col, key) for col, key in enumerate(B.BOTTOM_KEYS)])
        self.assertEqual({(slot.name, slot.score, slot.ready) for slot in bar["top"] + bar["bottom"]}, {(None, 0.0, None)})

    def test_layout_decides_how_many_slots_are_read(self):
        icons = [tile(path) for path in list(K.icons("ARMS").values())[:3]]
        bar = B.recognize(bar_frame(icons), "ARMS", B.Layout(top=("Z", ""), bottom=()))
        self.assertEqual([(slot.key, slot.name) for slot in bar["top"]],
                         [("Z", list(K.icons("ARMS"))[0]), ("", list(K.icons("ARMS"))[1])])
        self.assertEqual(bar["bottom"], [])

    def test_skill_is_found_wherever_it_was_dragged(self):
        path = K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"]
        tiles = [None] * 23
        tiles[17] = tile(path)
        bar = B.recognize(bar_frame(tiles), "ARMS")
        found = [(slot.row, slot.col) for slot in bar["top"] + bar["bottom"] if slot.name]
        self.assertEqual(found, [("bottom", 6)])

    def test_icon_a_few_pixels_off_is_still_recognised(self):
        items = list(K.icons("ARMS").items())[:8]
        for shift in ((3, 0), (-3, 0), (2, 0), (4, 0), (3, 1), (3, -1), (0, 1)):
            bar = B.recognize(bar_frame([tile(path) for _name, path in items], shift), "ARMS")
            self.assertEqual(names(bar, 8), [name for name, _path in items], shift)

    def test_key_and_level_labels_do_not_matter(self):
        items = list(K.icons("BEAST").items())[:10]
        bar = B.recognize(bar_frame([labelled(tile(path)) for _name, path in items]), "BEAST")
        self.assertEqual(names(bar, 10), [name for name, _path in items])

    def test_skill_on_cooldown_is_still_recognised(self):
        items = list(K.icons("STRIKER").items())[:8]
        bar = B.recognize(bar_frame([dim(tile(path)) for _name, path in items], background=10), "STRIKER")
        recognised = names(bar, 8)
        self.assertGreaterEqual(sum(got == name for got, (name, _path) in zip(recognised, items)), 6)
        self.assertFalse([got for got, (name, _path) in zip(recognised, items) if got not in (None, name)])

    def test_empty_and_noise_slots_have_no_skill(self):
        noise = np.random.default_rng(3).integers(0, 256, (40, 40, 3), dtype=np.uint8)
        watermark = np.full((40, 40, 3), 70, np.uint8)
        cv2.putText(watermark, "A", (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (95, 95, 95), 2)
        for code in ("ARMS", "KNIVES"):
            bar = B.recognize(bar_frame([noise, watermark, None]), code)
            self.assertEqual(names(bar, 3), [None, None, None], code)

    def test_icons_of_another_class_score_lower_than_the_real_thing(self):
        # 灰度比对比较宽：别的职业的图标也会被套上一个名字，只是分数低。
        # 实际的技能栏上只会有本职业的技能和通用的宠物、药水，所以这不影响使用。
        tiles = [tile(path) for path in list(K.icons("AEGIS").values())[:10]]
        bar = B.recognize(bar_frame(tiles), "STRIKER")
        self.assertLess(max(slot.score for slot in bar["top"]), 0.9)
        self.assertFalse([slot for slot in bar["top"] if slot.name and slot.score < B.MIN_SCORE])

    def test_unknown_class_recognises_nothing(self):
        tiles = [tile(path) for path in list(K.PETS.values())[:3]] + [tile(K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"])]
        for code in ("", "XX"):
            self.assertEqual(names(B.recognize(bar_frame(tiles), code), 4), [None] * 4)

    def test_fullscreen_frame(self):
        items = list(K.icons("ARMS").items())[:6]
        big = cv2.resize(bar_frame([tile(path) for _name, path in items]), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertEqual(names(B.recognize(big, "ARMS"), 6), [name for name, _path in items])

    def test_scores_are_plain_numbers_with_three_decimals(self):
        tiles = [tile(path) for path in list(K.icons("ARMS").values())[:4]] + [tile(K.PETS["宠物·格莫瑞"])]
        for code, change in (("ARMS", labelled), ("KNIVES", None)):
            icons = [change(image) for image in tiles] if change else [tile(path) for path in list(K.icons(code).values())[:4]] + tiles[4:]
            for slot in (B.recognize(bar_frame([dim(image) for image in icons], background=10), code)["top"])[:5]:
                self.assertIs(type(slot.score), float)
                self.assertEqual(slot.score, round(slot.score, 3))

    def test_alignment_is_refined_when_the_first_tries_score_low(self):
        # 偏 4 像素：先试的三个位置最多对到差 1 像素，分数不到 0.7，再试邻点才对齐
        bank = B._class_bank("ARMS")
        name = "ARMS_CLASS_3_SNIPER"
        found = B._match_gray(moved(tile(K.icons("ARMS")[name]), 4, 0), bank)
        self.assertEqual(found[0], name)
        self.assertGreater(found[1], 0.9)

    def test_key_and_level_areas_are_ignored(self):
        clean = tile(K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"])
        painted = clean.copy()
        painted[0:6, 0:6] = 255                           # 键位字的位置
        painted[32:, :] = 255                             # 等级字的位置
        feature, mask = B._feature(painted)
        self.assertFalse(mask[0:14, 0:14].any())          # 边上一圈是模糊带进来的
        self.assertFalse(mask[47:, :].any())
        self.assertTrue(mask[20:40, 20:40].all())
        np.testing.assert_allclose(feature, B._feature(clean)[0], atol=1e-4)

    def test_old_icon_winning_means_no_skill(self):
        first, second = K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"], K.icons("ARMS")["ARMS_CLASS_3_SNIPER"]
        bank = B._gray_bank([("", first), ("留下的", second)])
        self.assertIsNone(B._match_gray(tile(first), bank))
        self.assertEqual(B._match_gray(tile(second), bank)[0], "留下的")

    def test_old_icons_join_the_class_bank(self):
        from unittest import mock
        old = K.icons("AEGIS")["AEGIS_CLASS_6_ULTIMATE"]
        B._class_bank.cache_clear()
        try:
            with mock.patch.object(K, "excluded_icons", return_value=[old]):
                bank = B._class_bank("ARMS")
                self.assertEqual(bank.names[-1], "")
                self.assertEqual(len(bank.names), len(K.icons("ARMS")) + 1)
                self.assertEqual(names(B.recognize(bar_frame([tile(old)]), "ARMS"), 1), [None])
        finally:
            B._class_bank.cache_clear()
        self.assertNotIn("", B._class_bank("ARMS").names)

    def test_named_icon_wins_a_close_call(self):
        # 两张图标一样时，中文名的那张因为加分胜出
        path = K.icons("BEAST")["紧急闪避"]
        bank = B._gray_bank([("RESOURCE_NAME", path), ("紧急闪避", path), ("OTHER", K.icons("BEAST")["强制打断"])])
        score, name = B._score(tile(path), bank)
        self.assertEqual(name, "紧急闪避")
        plain = B._score(tile(path), B._gray_bank([("RESOURCE_NAME", path)]))
        self.assertAlmostEqual(score - plain[0], B.NAMED_BONUS, places=6)


class Common(unittest.TestCase):
    def test_pets_potions_and_equipment_are_recognised_for_any_class(self):
        items = list({**K.PETS, **K.POTIONS, **K.EQUIPMENT}.items())
        self.assertEqual(len(items), 17)
        for code in ("ARMS", "KNIVES", "BEAST"):
            bar = B.recognize(bar_frame([tile(path) for _name, path in items]), code)
            self.assertEqual(names(bar, 17), [name for name, _path in items], code)

    def test_match_common_on_one_tile(self):
        found = B.match_common(tile(K.PETS["宠物·格莫瑞"]))
        self.assertEqual(found[0], "宠物·格莫瑞")
        self.assertGreater(found[1], 0.95)
        self.assertIsNone(B.match_common(np.full((40, 40, 3), 30, np.uint8)))
        self.assertIsNone(B.match_common(tile(K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"])))

    def test_scores_are_plain_numbers(self):
        found = B.match_common(tile(K.PETS["宠物·格莫瑞"]))
        self.assertIs(type(found[1]), float)
        self.assertEqual(found[1], round(found[1], 3))

    def test_worse_picture_is_still_recognised(self):
        for name, path in (("宠物·迷你红心女王", K.PETS["宠物·迷你红心女王"]), ("宠物·格莫瑞", K.PETS["宠物·格莫瑞"]),
                           ("药水·金色 140041", K.POTIONS["药水·金色 140041"]), ("药水·绿色 140102", K.POTIONS["药水·绿色 140102"])):
            found = B.match_common(blotched(tile(path), 0.2))
            self.assertEqual(found[0], name)
            self.assertTrue(0.8 < found[1] < 0.95, found)

    def test_bottle_colour_must_match_in_the_lower_half(self):
        # 整体变暗三成：外形还对得上，下半部的颜色差得太多，就不认。
        # 药水冷却时实机上是什么样、还认不认得出，记在实测用例 B02 里。
        for name in ("药水·金色 140041", "药水·绿色 140102"):
            darker = cv2.convertScaleAbs(tile(K.POTIONS[name]), alpha=0.7)
            self.assertIsNone(B.match_common(darker))

    def test_half_and_half_is_nobody(self):
        mixed = cv2.addWeighted(tile(K.PETS["宠物·迷你红心女王"]), 0.5, tile(K.PETS["宠物·ZeroTwo"]), 0.5, 0)
        self.assertIsNone(B.match_common(mixed))

    def test_pattern_may_sit_a_little_off(self):
        image = tile(K.POTIONS["药水·紫色 140129"])
        for dx, dy in ((4, 0), (-4, 0), (0, 3), (0, -3), (-3, 2)):
            moved = np.roll(np.roll(image, dx, axis=1), dy, axis=0)
            self.assertEqual(B.match_common(moved)[0], "药水·紫色 140129", (dx, dy))

    def test_gold_and_green_bottles_are_told_apart(self):
        for name in ("药水·金色 140041", "药水·绿色 140102", "药水·金色星光 140122", "药水·绿色星光 140123"):
            self.assertEqual(B.match_common(tile(K.POTIONS[name]))[0], name)

    def test_potions_as_they_look_on_the_bar(self):
        """格子上写着键位和数量，画面有明有暗、有点糊、被缩放过：普通的和星光的都要认对（2026-12-24 用户问到星光的）。"""
        for name, path in K.POTIONS.items():
            for bright, blur, scale in ((0.85, 1.1, 1.0), (1.15, 0.7, 0.7), (1.0, 0.7, 1.4)):
                image = tile(path)
                for text, at in (("NUM3", (2, 9)), ("1540", (8, 37))):
                    cv2.putText(image, text, at, 0, 0.34, (0, 0, 0), 3)
                    cv2.putText(image, text, at, 0, 0.34, (255, 255, 255), 1)
                image = cv2.GaussianBlur(image, (3, 3), blur)
                image = cv2.resize(cv2.resize(image, None, fx=scale, fy=scale), (40, 40))
                image = np.clip(image * bright, 0, 255).astype(np.uint8)
                self.assertEqual((B.match_common(image) or ("",))[0], name, (bright, blur, scale))

    def test_bottle_with_the_wrong_colour_is_nobody(self):
        # 瓶子的外形对得上，颜色完全不对：宁可不认
        self.assertIsNone(B.match_common(grey(tile(K.POTIONS["药水·金色 140041"]))))

    def test_pet_icon_drawn_smaller_is_still_recognised(self):
        small = cv2.resize(B._read_icon(K.PETS["宠物·ZeroTwo"]), (36, 36), interpolation=cv2.INTER_AREA)
        image = np.full((40, 40, 3), 30, np.uint8)
        image[2:38, 2:38] = small
        self.assertEqual(B.match_common(image)[0], "宠物·ZeroTwo")


class SpecialClasses(unittest.TestCase):
    def test_old_icons_leave_the_slot_empty(self):
        for code in ("CASTER", "RANGER"):
            old = K.excluded_icons(code)
            bar = B.recognize(bar_frame([tile(path) for path in old]), code)
            self.assertEqual(names(bar, len(old)), [None] * len(old), code)

    def test_empowered_icons_are_the_original_skill(self):
        paths = sorted((CLASSES / "DEVILISH/empowered").glob("*.PNG"))
        self.assertEqual(len(paths), 6)
        bar = B.recognize(bar_frame([tile(path) for path in paths]), "DEVILISH")
        self.assertEqual(names(bar, 6), [path.stem.removesuffix("_P") for path in paths])
        self.assertTrue(all(slot.score > 0.99 for slot in bar["top"][:6]))

    def test_colour_icon_may_sit_a_little_off(self):
        image = tile(K.icons("KNIVES")["KNIVES_CLASS_0_SKILL"])
        for dx, dy in ((4, 0), (-4, -3), (3, 2), (0, 3)):
            found = B._match_color(moved(image, dx, dy), "KNIVES")
            self.assertEqual(found[0], "KNIVES_CLASS_0_SKILL", (dx, dy))
            self.assertGreater(found[1], 0.99)

    def test_colour_icon_on_cooldown_is_still_recognised(self):
        found = B._match_color(cv2.convertScaleAbs(tile(K.icons("KNIVES")["KNIVES_CLASS_0_SKILL"]), alpha=0.5), "KNIVES")
        self.assertEqual(found[0], "KNIVES_CLASS_0_SKILL")
        self.assertTrue(0.7 < found[1] < 0.95, found)

    def test_colourless_slot_is_not_a_colour_skill(self):
        # 图案对得上但格子又暗又灰：当成空格
        washed = grey(tile(K.icons("KNIVES")["KNIVES_CLASS_1_SKILL1"]))
        self.assertFalse(B.has_icon(washed))
        self.assertIsNone(B._match_color(washed, "KNIVES"))

    def test_stance_icons_are_the_original_skill(self):
        paths = sorted((CLASSES / "NONAME/stances").glob("*.PNG"))
        self.assertEqual(len(paths), 3)
        bar = B.recognize(bar_frame([tile(path) for path in paths]), "NONAME")
        self.assertEqual(names(bar, 3), [path.stem.removesuffix("_POWER") for path in paths])
        self.assertTrue(all(slot.score > 0.99 for slot in bar["top"][:3]))

    def test_same_skill_twice_keeps_only_the_best_slot(self):
        name = "NONAME_CLASS_2_CALIBERBOMB"
        original = K.icons("NONAME")[name]
        clean, worse = tile(original), tile(original, labelled)
        self.assertLess(B._match_gray(worse, B._class_bank("NONAME"))[1], B._match_gray(clean, B._class_bank("NONAME"))[1])
        for tiles, expected in (([clean, worse], [name, None]), ([worse, clean], [None, name]),
                                ([worse, None, clean, worse], [None, None, name, None]),
                                ([clean, clean], [name, None])):
            slots = (B.recognize(bar_frame(tiles), "NONAME")["top"])[:len(tiles)]
            self.assertEqual([slot.name for slot in slots], expected)
            self.assertEqual([slot.score > 0 for slot in slots], [slot.name is not None for slot in slots])
        # 别的职业不做这一步
        twice = [tile(K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"])] * 2
        self.assertEqual(names(B.recognize(bar_frame(twice), "ARMS"), 2), ["ARMS_CLASS_6_ULTIMATE"] * 2)

    def test_shared_skills_may_repeat_for_noname(self):
        path = K.icons("NONAME")["紧急闪避"]
        bar = B.recognize(bar_frame([tile(path), tile(path)]), "NONAME")
        self.assertEqual(names(bar, 2), ["紧急闪避", "紧急闪避"])


class Echo(unittest.TestCase):
    def setUp(self):
        self.echoes = sorted((CLASSES / "KNIVES/echo").glob("*.PNG"))
        self.originals = [CLASSES / "KNIVES" / (path.stem.removesuffix("_STACK") + ".PNG") for path in self.echoes]

    def test_lit_echo(self):
        self.assertEqual(len(self.echoes), 6)
        bar = B.recognize(bar_frame([tile(path) for path in self.echoes]), "KNIVES")
        for slot in (bar["top"] + bar["bottom"])[:6]:
            self.assertEqual((slot.name, slot.ready), (B.ECHO, True))

    def test_original_skills_are_not_echo(self):
        bar = B.recognize(bar_frame([tile(path) for path in self.originals]), "KNIVES")
        slots = (bar["top"] + bar["bottom"])[:6]
        self.assertEqual([slot.name for slot in slots], [path.stem for path in self.originals])
        self.assertEqual({slot.ready for slot in slots}, {None})

    def test_darkened_echo_is_not_ready(self):
        bar = B.recognize(bar_frame([tile(path, dim) for path in self.echoes], background=10), "KNIVES")
        self.assertFalse([slot for slot in bar["top"] + bar["bottom"] if slot.ready])

    def test_echo_ready_on_one_tile(self):
        self.assertTrue(all(B.echo_ready(tile(path)) for path in self.echoes))
        self.assertFalse(any(B.echo_ready(tile(path)) for path in self.originals))
        self.assertFalse(any(B.echo_ready(tile(path, dim)) for path in self.echoes))
        self.assertFalse(B.echo_ready(np.zeros((40, 40, 3), np.uint8)))
        self.assertFalse(B.echo_ready(tile(self.echoes[0])[:30]))

    def test_other_classes_never_report_echo(self):
        bar = B.recognize(bar_frame([tile(path) for path in self.echoes]), "ARMS")
        self.assertEqual({slot.ready for slot in bar["top"] + bar["bottom"]}, {None})


class GreyIcon(unittest.TestCase):
    def setUp(self):
        self.grey = K.icons("WITCH")[B._WITCH_GRAY]
        self.other = K.icons("WITCH")["WITCH_CLASS_6_ULTIMATE"]

    def test_levia_grey_icon_is_recovered(self):
        self.assertFalse(B.has_icon(tile(self.grey)))                  # 普通流程会把它当空格
        bar = B.recognize(bar_frame([tile(self.other), None, tile(self.grey)]), "WITCH")
        self.assertEqual(names(bar, 3), ["WITCH_CLASS_6_ULTIMATE", None, B._WITCH_GRAY])
        self.assertGreater(bar["top"][2].score, 0.9)

    def test_nothing_is_recovered_when_the_skill_was_already_found(self):
        brighter = cv2.convertScaleAbs(tile(self.grey), alpha=1.2)     # 亮到不会被当成空格
        self.assertTrue(B.has_icon(brighter))
        bar = B.recognize(bar_frame([brighter, tile(self.grey)]), "WITCH")
        self.assertEqual(names(bar, 2), [B._WITCH_GRAY, None])

    def test_two_candidates_are_left_alone(self):
        bar = B.recognize(bar_frame([tile(self.grey), tile(self.grey)]), "WITCH")
        self.assertEqual(names(bar, 2), [None, None])

    def test_empty_bar_stays_empty(self):
        self.assertEqual(set(names(B.recognize(bar_frame([]), "WITCH"))), {None})

    def test_grey_icon_of_other_classes(self):
        # 索玛和米斯丁也各有一个同样的灰色图标，旧项目没有给它们补认，这里保持一样。
        # 实机上这个技能能不能被找到，记在实测用例里。
        for code in ("ASTRA", "LANCER"):
            path = K.icons(code)[f"{code}_CLASS_5_TASKFORCE_SKILL_2"]
            self.assertFalse(B.has_icon(tile(path)))
            self.assertEqual(names(B.recognize(bar_frame([tile(path)]), code), 1), [None])


class Brightness(unittest.TestCase):
    def test_one_value_per_slot(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[612:652, 565:605] = 200
        frame[658:698, 1025:1065] = (0, 0, 100)
        values = B.brightness(frame)
        self.assertEqual((len(values["top"]), len(values["bottom"])), (11, 12))
        self.assertEqual((values["top"][0], values["top"][1], values["bottom"][11]), (200.0, 0.0, 100.0))

    def test_border_and_level_text_are_left_out(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        slot = frame[612:652, 565:605]
        slot[:4] = 255
        slot[32:] = 255
        slot[:, :4] = 255
        slot[:, 36:] = 255
        self.assertEqual(B.brightness(frame)["top"][0], 0.0)
        slot[4:32, 4:36] = 90
        self.assertEqual(B.brightness(frame)["top"][0], 90.0)

    def test_cooldown_is_darker(self):
        path = K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"]
        ready = B.brightness(bar_frame([tile(path)]))["top"][0]
        cooling = B.brightness(bar_frame([tile(path, dim)]))["top"][0]
        self.assertLess(cooling / ready, 0.5)

    def test_rounded_to_one_decimal(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[616:644:3, 569:601] = 100
        value = B.brightness(frame)["top"][0]
        self.assertEqual(value, round(value, 1))
        self.assertTrue(30 < value < 40)

    def test_layout_length(self):
        values = B.brightness(np.zeros((720, 1280, 3), np.uint8), B.Layout(top=("Q",), bottom=()))
        self.assertEqual(values, {"top": [0.0], "bottom": []})


class ShiftLabel(unittest.TestCase):
    def frame(self, x=520, y=625, change=None):
        frame = np.full((720, 1280, 3), 30, np.uint8)
        label = template("ui/skillbar_shift.png")
        frame[y:y + label.shape[0], x:x + label.shape[1]] = change(label) if change else label
        return frame

    def test_visible(self):
        self.assertTrue(B.shift_visible(self.frame()))
        self.assertTrue(B.shift_visible(self.frame(x=503, y=621)))

    def test_absent(self):
        self.assertFalse(B.shift_visible(np.full((720, 1280, 3), 30, np.uint8)))
        self.assertFalse(B.shift_visible(np.random.default_rng(1).integers(0, 256, (720, 1280, 3), dtype=np.uint8)))
        self.assertFalse(B.shift_visible(self.frame(x=300)))           # 不在技能栏左边
        self.assertFalse(B.shift_visible(self.frame(y=560)))

    def test_fullscreen(self):
        big = cv2.resize(self.frame(), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertTrue(B.shift_visible(big))

    def test_something_only_roughly_like_it_does_not_count(self):
        def noisy(strength):
            noise = np.random.default_rng(4).integers(0, 256, template("ui/skillbar_shift.png").shape, dtype=np.uint8)
            return lambda label: cv2.addWeighted(label, 1 - strength, noise, strength, 0)
        self.assertFalse(B.shift_visible(self.frame(change=noisy(0.3))))
        self.assertFalse(B.shift_visible(self.frame(change=noisy(0.5))))
        self.assertTrue(B.shift_visible(self.frame(change=noisy(0.1))))

    def test_four_channel_frame(self):
        frame = self.frame()
        self.assertTrue(B.shift_visible(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)])))

    def test_not_a_frame(self):
        for odd in (None, "x", np.zeros((0, 0, 3), np.uint8), np.zeros((720, 1280), np.uint8)):
            self.assertFalse(B.shift_visible(odd))


class PageLabel(unittest.TestCase):
    def frame(self, letter=None, background=30, at=(0, 0)):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[:] = background
        if letter:
            write_page(frame, letter, at)
        return frame

    def test_a_and_b_on_any_background(self):
        noisy = np.random.default_rng(2).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        for letter in "AB":
            for background in (0, 30, 128, 240, (40, 180, 230), (230, 180, 40), noisy):
                self.assertEqual(B.page(self.frame(letter, background)), letter)
            self.assertEqual(B.page(self.frame(letter, at=(2, -2))), letter)
            self.assertEqual(B.page(cv2.convertScaleAbs(self.frame(letter), alpha=0.35)), letter)      # 暗了也读得出
            self.assertEqual(B.page(cv2.resize(self.frame(letter), (2560, 1440), interpolation=cv2.INTER_CUBIC)), letter)

    def test_cannot_tell(self):
        noisy = np.random.default_rng(2).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        covered = self.frame("A")
        covered[600:625] = 40                                                 # 被界面盖住了上半截
        for frame in (self.frame(), self.frame(background=(40, 180, 230)), noisy, covered, self.frame("B", at=(0, -13)), None, "x",
                      np.zeros((0, 0, 3), np.uint8)):
            self.assertIsNone(B.page(frame))


class BarBrightness(unittest.TestCase):
    def test_lit(self):
        frame = ShiftLabel().frame()
        self.assertTrue(B.lit(frame))
        self.assertTrue(B.lit(cv2.convertScaleAbs(frame, alpha=0.85)))
        for alpha in (0.6, 0.35):
            dark = cv2.convertScaleAbs(frame, alpha=alpha)
            self.assertTrue(B.shift_visible(dark))
            self.assertFalse(B.lit(dark))
        self.assertFalse(B.lit(np.full((720, 1280, 3), 30, np.uint8)))
        self.assertFalse(B.lit(None))


class GreySkills(unittest.TestCase):
    def test_counts_grey_cells_with_a_level(self):
        icons = [tile(path) for path in list(K.icons("STRIKER").values())[:5]]
        level = template("ui/skillbar_level.png")

        def put_level(image):
            image = image.copy()
            image[27:37, 6:18] = level
            return image
        dark = [put_level(grey(image) // 4) for image in icons]
        self.assertEqual(B.grey_skills(bar_frame(dark)), 5)
        self.assertEqual(B.grey_skills(bar_frame([None] * 11 + dark)), 5)
        self.assertEqual(B.grey_skills(bar_frame(dark), B.Layout(B.TOP_KEYS[:2], ())), 2)
        self.assertEqual(B.grey_skills(bar_frame([put_level(image) for image in icons])), 0)       # 亮着的不算
        self.assertEqual(B.grey_skills(bar_frame([grey(image) // 4 for image in icons])), 0)       # 变灰的药水没有等级字
        self.assertEqual(B.grey_skills(bar_frame([])), 0)


class Arithmetic(unittest.TestCase):
    """矩阵写法和逐张比对的写法算出来是同一个数。"""

    def reference_score(self, image, items):
        feature, mask = B._feature(image)
        best = (0.0, "")
        for name, path in items:
            other, other_mask = B._feature(B._read_icon(path))
            both = mask & other_mask
            if both.sum() < 150:
                continue
            a, b = feature[both], other[both]
            a = (a - a.mean()) / (a.std() + 1e-6)
            b = (b - b.mean()) / (b.std() + 1e-6)
            score = float((a * b).mean()) + (0 if name.isascii() else B.NAMED_BONUS)
            if score > best[0]:
                best = (score, name)
        return best

    def test_grey_scores(self):
        rng = np.random.default_rng(5)
        for code in ("BEAST", "ARMS", "WITCH"):
            items = list(K.icons(code).items())
            bank = B._gray_bank(items)
            probes = [tile(path) for _name, path in items[:6]]
            probes += [dim(probes[0]), labelled(probes[1]), rng.integers(0, 256, (40, 40, 3), dtype=np.uint8),
                       np.roll(probes[2], 3, axis=1)]
            for probe in probes:
                want, got = self.reference_score(probe, items), B._score(probe, bank)
                self.assertEqual(got[1], want[1])
                self.assertAlmostEqual(got[0], want[0], places=5)

    def test_grey_score_of_a_black_tile(self):
        bank = B._gray_bank(list(K.icons("ARMS").items()))
        self.assertEqual(B._score(np.zeros((40, 40, 3), np.uint8), bank), (0.0, ""))
        self.assertEqual(B._score(tile(K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"]), B._gray_bank([])), (0.0, ""))

    def test_too_little_overlap_is_not_scored(self):
        path = K.icons("ARMS")["ARMS_CLASS_6_ULTIMATE"]
        bank = B._gray_bank([("A", path)])
        speck = np.zeros((40, 40, 3), np.uint8)
        speck[16:22, 16:22] = tile(path)[16:22, 16:22]                 # 只有一小块，而且和图标一模一样
        _feature, mask = B._feature(speck)
        self.assertTrue(50 < mask.sum() < 150, mask.sum())
        self.assertEqual(B._score(speck, bank), (0.0, ""))
        bigger = np.zeros((40, 40, 3), np.uint8)
        bigger[10:26, 10:26] = tile(path)[10:26, 10:26]                # 大一点就会算分
        self.assertGreater(B._score(bigger, bank)[0], 0.5)

    def test_patch_positions_match_opencv(self):
        rng = np.random.default_rng(6)
        for bank, area_shape in ((B._common_bank(), (26, 34)), (B._color_bank("KNIVES"), (27, 36))):
            for index in range(6):
                area = rng.integers(0, 256, (*area_shape, 3), dtype=np.uint8)
                if index % 2:                                          # 贴一张真的图案进去
                    patch = bank.patches[index * 3]
                    area[2:2 + patch.shape[0], 3:3 + patch.shape[1]] = patch
                scores, xs, ys = B._best_positions(area, bank)
                for patch, score, x, y in zip(bank.patches, scores, xs, ys):
                    _low, want, _at, (want_x, want_y) = cv2.minMaxLoc(
                        cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED))
                    self.assertAlmostEqual(float(score), want, places=5)
                    self.assertEqual((int(x), int(y)), (want_x, want_y))

    def test_flat_area_matches_nothing(self):
        scores, _xs, _ys = B._best_positions(np.full((26, 34, 3), 77, np.uint8), B._common_bank())
        self.assertEqual(float(np.abs(scores).max()), 0.0)

    def test_banks_are_built_once(self):
        self.assertIs(B._class_bank("ARMS"), B._class_bank("ARMS"))
        self.assertIs(B._common_bank(), B._common_bank())
        self.assertIs(B._color_bank("KNIVES"), B._color_bank("KNIVES"))
        self.assertEqual(len(B._common_bank().names), 10 * 4 + 7 * 3)
        self.assertEqual(B._common_bank().patches.shape[1:], (20, 26, 3))
        self.assertEqual(B._color_bank("KNIVES").patches.shape[1:], (19, 28, 3))
        self.assertEqual(sum(B._color_bank("KNIVES").flags), 6)
        self.assertEqual(B._color_bank("ARMS").names, B._color_bank("ARMS").names)

    def test_icon_with_transparency_is_laid_on_dark_grey(self):
        import tempfile

        from anna.images import write_image
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "图标.png"
            image = np.zeros((4, 4, 4), np.uint8)
            image[:2] = (200, 100, 50, 255)
            write_image(path, image)
            read = B._read_icon(path)
            self.assertEqual(read.shape, (4, 4, 3))
            self.assertEqual(read[0, 0].tolist(), [200, 100, 50])
            self.assertEqual(read[3, 3].tolist(), [24, 24, 24])
            grey_path = Path(folder) / "灰.png"
            write_image(grey_path, np.full((4, 4), 9, np.uint8))
            self.assertEqual(B._read_icon(grey_path).shape, (4, 4, 3))
            self.assertIsNone(B._read_icon(Path(folder) / "没有.png"))


if __name__ == "__main__":
    unittest.main()
