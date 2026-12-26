import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.images import read_image, write_image  # noqa: E402
from anna.vision import gate as G  # noqa: E402
from anna.vision import rewards as R  # noqa: E402

CATALOG = sorted(R.CATALOG_FOLDER.glob("*.png"))
CATALOG_MIN = R.CATALOG_MIN_SCORE
SLOT_CENTRE = (870, 338)        # 第一格的中心：(846 + 24.5, 315 + 23.5) 取整


def game_slot(icon, dark=1.0):
    """把一张干净的图标画成游戏里奖励格的样子：带边框，可以调暗。"""
    slot = np.full((47, 49, 3), (70, 60, 50), np.uint8)
    cv2.rectangle(slot, (0, 0), (48, 46), (140, 130, 120), 1)
    slot[3:44, 3:46] = cv2.resize(icon, (43, 41), interpolation=cv2.INTER_AREA)
    return cv2.convertScaleAbs(slot, alpha=dark) if dark != 1.0 else slot


def frame_with(slot=None, at=(846, 315), title=(838, 286)):
    frame = F.gate_canvas(F.FIVE_NODES, title=title)
    if slot is not None:
        F.paste(frame, slot, *at)
    return frame


def icon(stem):
    return read_image(R.CATALOG_FOLDER / f"{stem}.png")


class CatalogIcons(unittest.TestCase):
    def test_every_colour_has_icons(self):
        catalog = R.shared_catalog()
        self.assertEqual(len(CATALOG), 49)
        self.assertEqual(len(catalog.icons), 49)
        counts = {color: sum(1 for _name, c, _f in catalog.icons if c == color) for color in G.COLORS}
        self.assertEqual(counts, {"blue": 5, "green": 7, "yellow": 11, "red": 7, "purple": 15, "rainbow": 4})

    def test_names_come_from_the_file_names(self):
        names = {(color, name) for name, color, _feature in R.shared_catalog().icons}
        self.assertIn(("blue", "原始芯片箱"), names)
        self.assertFalse([name for _color, name in names if "Lv.95-100" in name or name.endswith(".png")])
        self.assertTrue(any(path.stem.endswith("(Lv.95-100)") for path in CATALOG))

    def test_features_are_padded_once(self):
        for _name, _color, feature in R.shared_catalog().icons:
            self.assertEqual(feature.shape, (84, 84))
        self.assertIs(R.shared_catalog(), R.shared_catalog())

    def test_old_red_fibre_icon_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            picture = np.random.default_rng(1).integers(0, 256, (34, 34, 3), dtype=np.uint8)
            for stem in ("red_灿烂超能纤维", "yellow_灿烂超能纤维", "red_别的", "purple_自选箱(Lv.95-100)"):
                write_image(Path(folder) / f"{stem}.png", picture)
            (Path(folder) / "说明.txt").write_text("不是图", encoding="utf-8")
            catalog = R.Catalog(folder)
            self.assertEqual(sorted((color, name) for name, color, _f in catalog.icons),
                             [("purple", "自选箱"), ("red", "别的"), ("yellow", "灿烂超能纤维")])

    def test_missing_folder(self):
        catalog = R.Catalog(Path(tempfile.gettempdir()) / "没有这个目录")
        self.assertEqual(catalog.icons, [])
        self.assertEqual(catalog.best(np.zeros((60, 60, 3), np.uint8)), (None, 0.0))

    def test_transparent_and_grey_icons_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            picture = np.random.default_rng(2).integers(0, 256, (34, 34, 4), dtype=np.uint8)
            write_image(Path(folder) / "blue_透明.png", picture)
            write_image(Path(folder) / "blue_灰.png", picture[..., 0])
            write_image(Path(folder) / "blue_纯色.png", np.full((34, 34, 3), 90, np.uint8))    # 没有图案的不收
            self.assertEqual(sorted(name for name, _c, _f in R.Catalog(folder).icons), ["灰", "透明"])
        opaque = R._opaque(np.array([[[200, 100, 50, 255], [200, 100, 50, 0]]], np.uint8))
        self.assertEqual(opaque.tolist(), [[[200, 100, 50], [20, 20, 20]]])
        self.assertIsNone(R._opaque(None))


class CatalogMatching(unittest.TestCase):
    def test_every_icon_is_recognised_in_a_game_slot(self):
        catalog = R.shared_catalog()
        for path in CATALOG:
            color, _sep, name = path.stem.partition("_")
            found, score = catalog.best(game_slot(read_image(path)), 0.78, color)
            self.assertEqual(found, name.removesuffix("(Lv.95-100)"), path.stem)
            self.assertGreater(score, 0.85, path.stem)

    def test_darker_slot_scores_the_same(self):
        catalog = R.shared_catalog()
        path = CATALOG[0]
        color, _sep, name = path.stem.partition("_")
        bright = catalog.best(game_slot(read_image(path)), 0.78, color)
        dark = catalog.best(game_slot(read_image(path), dark=0.5), 0.78, color)
        self.assertEqual(dark[0], name)
        self.assertLess(abs(bright[1] - dark[1]), 0.05)

    def test_colour_limits_the_search(self):
        catalog = R.shared_catalog()
        slot = game_slot(icon("blue_原始芯片箱"))
        self.assertEqual(catalog.best(slot, 0.78, "blue")[0], "原始芯片箱")
        self.assertEqual(catalog.best(slot, 0.78)[0], "原始芯片箱")
        # 别的门色里有长得很像的箱子，分数过得了门槛。所以要先认出门色，只在那一档里找。
        self.assertEqual(catalog.best(slot, 0.78, "rainbow")[0], "T4铂金芯片随机箱")
        self.assertEqual(catalog.best(slot, 0.78, "purple")[0], "T4颜色芯片随机箱")
        # 没有相像的那几档：给得出最像的一个，但分数过不了门槛
        for color in ("green", "red"):
            name, score = catalog.best(slot, 0.0, color)
            self.assertIn(name, {n for n, c, _f in catalog.icons if c == color})
            self.assertLess(score, 0.78)
            self.assertIsNone(catalog.best(slot, 0.78, color)[0])

    def test_unknown_colour_searches_everything(self):
        catalog = R.shared_catalog()
        slot = game_slot(icon("blue_原始芯片箱"))
        self.assertEqual(catalog.best(slot, 0.78, "?")[0], "原始芯片箱")
        self.assertEqual(catalog.best(slot, 0.78, "")[0], "原始芯片箱")

    def test_below_the_minimum_there_is_no_name_but_still_a_score(self):
        noise = np.random.default_rng(3).integers(0, 256, (60, 60, 3), dtype=np.uint8)
        name, score = R.shared_catalog().best(noise, 0.78)
        self.assertIsNone(name)
        self.assertTrue(-1.0 < score < 0.78)
        self.assertIsNotNone(R.shared_catalog().best(noise, -1.0)[0])
        self.assertIsNotNone(R.shared_catalog().best(noise, score)[0])            # 正好到门槛算认出来
        self.assertEqual(R.shared_catalog().best(None), (None, 0.0))

    def test_frame_is_trimmed_before_comparing(self):
        # 格子外面再包一圈别的东西：切掉边之后才对得上
        slot = game_slot(icon("blue_原始芯片箱"))
        wrapped = cv2.copyMakeBorder(slot, 7, 7, 6, 6, cv2.BORDER_CONSTANT, value=(30, 200, 30))
        self.assertEqual(R.shared_catalog().best(wrapped, 0.78, "blue")[0], "原始芯片箱")
        self.assertEqual(R._trim(np.zeros((60, 50, 3), np.uint8), 0.1).shape, (48, 40, 3))
        self.assertEqual(R._trim(np.zeros((12, 12, 3), np.uint8), 0.1).shape, (10, 10, 3))
        self.assertEqual(R._trim(np.zeros((11, 40, 3), np.uint8), 0.1).shape, (11, 40, 3))      # 切完不到 10 就不切
        self.assertEqual(R._trim(np.zeros((40, 11, 3), np.uint8), 0.1).shape, (40, 11, 3))

    def test_grey_and_transparent_crops(self):
        slot = game_slot(icon("blue_原始芯片箱"))
        expected = R.shared_catalog().best(slot, 0.78, "blue")
        opaque = np.dstack([slot, np.full(slot.shape[:2], 255, np.uint8)])
        self.assertEqual(R.shared_catalog().best(opaque, 0.78, "blue"), expected)
        hidden = np.dstack([slot, np.zeros(slot.shape[:2], np.uint8)])             # 全透明：什么都看不见
        self.assertEqual(R.shared_catalog().best(hidden, 0.0, "blue"), (None, 0.0))
        gray = cv2.cvtColor(slot, cv2.COLOR_BGR2GRAY)
        self.assertEqual(R.shared_catalog().best(gray, 0.78, "blue")[0], "原始芯片箱")

    def test_slot_without_a_picture_is_not_a_reward(self):
        # 纯色的图和谁比都是满分 1.0（相关系数的假象），不能当成认出来了
        catalog = R.shared_catalog()
        for flat in (np.zeros((60, 60, 3), np.uint8), np.full((60, 60, 3), (70, 60, 50), np.uint8)):
            for color in (None, "blue", "purple"):
                self.assertEqual(catalog.best(flat, 0.0, color), (None, 0.0))
        empty = np.full((60, 60, 3), (40, 35, 30), np.uint8)                      # 空格子：只有一圈边框
        cv2.rectangle(empty, (5, 6), (53, 52), (140, 130, 120), 1)
        empty[7:52, 6:53] = (70, 60, 50)
        name, score = catalog.best(empty, CATALOG_MIN, "blue")
        self.assertIsNone(name)
        self.assertTrue(-0.2 < score < 0.3 and score != 0.0, score)

    def test_almost_flat_slot_is_still_compared(self):
        faint = np.full((60, 60, 3), 60, np.uint8)
        faint[::2] += 3                                                           # 起伏 1.5 个灰度级
        name, score = R.shared_catalog().best(faint, CATALOG_MIN, "blue")
        self.assertIsNone(name)
        self.assertNotEqual(score, 0.0)
        fainter = np.full((60, 60, 3), 60, np.uint8)
        fainter[::2] += 1                                                         # 起伏 0.5 个灰度级：算没有图案
        self.assertEqual(R.shared_catalog().best(fainter, 0.0, "blue"), (None, 0.0))

    def test_position_may_be_a_little_off(self):
        slot = game_slot(icon("blue_原始芯片箱"))
        moved = np.roll(np.roll(slot, 3, axis=1), -2, axis=0)
        self.assertEqual(R.shared_catalog().best(moved, 0.78, "blue")[0], "原始芯片箱")


def write_library(folder, pictures, tiers):
    for stem, picture in pictures.items():
        write_image(Path(folder) / f"{stem}.png", picture)
    path = Path(folder) / "tiers.json"
    path.write_text(json.dumps(tiers, ensure_ascii=False), encoding="utf-8")
    return R.Library(folder, path)


def picture(seed, size=51):
    return cv2.GaussianBlur(np.random.default_rng(seed).integers(0, 256, (size, size, 3), dtype=np.uint8), (0, 0), 2)


class CapturedLibrary(unittest.TestCase):
    def test_shipped_library(self):
        library = R.shared_library()
        self.assertEqual(len(library.items), 19)
        self.assertEqual(len(library.names()), 17)                     # 两个奖励在两种门色里都有
        self.assertEqual({(item.width, item.height) for item in library.items}, {(60, 60), (51, 51)})
        self.assertEqual({item.patch.shape for item in library.items}, {(48, 48, 3)})
        self.assertIn(("green", "普通D重铸零件：装备"), {(item.color, item.name) for item in library.items})

    def test_only_listed_rewards_with_a_picture_are_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            library = write_library(folder, {"blue_甲": picture(1), "blue_多余": picture(2), "red_丙": picture(3)},
                                    {"_meta": {"rounds": 1}, "blue": [{"name": "甲"}, {"name": "乙"}, {"name": ""}, {}, "坏的"],
                                     "red": [{"name": "丙"}, {"name": "丙"}], "green": "坏的"})
            self.assertEqual([(item.color, item.name) for item in library.items], [("blue", "甲"), ("red", "丙")])

    def test_picture_is_found_by_its_cleaned_name(self):
        with tempfile.TemporaryDirectory() as folder:
            library = write_library(
                folder, {"green_当前普通D重铸零件装备": picture(1), "blue_当前原始芯片": picture(2), "red_原始芯片箱": picture(3)},
                {"green": [{"name": "普通D重铸零件：装备"}], "blue": [{"name": "原始芯片箱"}, {"name": "原始芯片"}]})
            # 标点和「当前」不影响；名字不一样的、别的门色的不算
            self.assertEqual([(item.color, item.name) for item in library.items],
                             [("green", "普通D重铸零件：装备"), ("blue", "原始芯片")])

    def test_exact_file_name_comes_first(self):
        with tempfile.TemporaryDirectory() as folder:
            # 名字里带 x：清洗时会被当成数量切掉，只有按原名才找得到
            library = write_library(folder, {"blue_强化x核心剂": picture(1)}, {"blue": [{"name": "强化x核心剂"}]})
            self.assertEqual([item.name for item in library.items], ["强化x核心剂"])

    def test_capture_that_is_not_square(self):
        with tempfile.TemporaryDirectory() as folder:
            image = cv2.resize(picture(1, 60), (60, 20))
            library = write_library(folder, {"blue_扁的": image}, {"blue": [{"name": "扁的"}]})
            frame = F.plain()
            F.paste(frame, image, 370, 290)
            self.assertEqual(library.identify_at(frame, 400, 300), (None, -1.0))    # 缩完比模板还小，比不了

    def test_recorded_file_name_is_not_used(self):
        with tempfile.TemporaryDirectory() as folder:
            library = write_library(folder, {"blue_别的名字": picture(1)},
                                    {"blue": [{"name": "甲", "icon": "blue_别的名字.png"}]})
            self.assertEqual(library.items, [])

    def test_missing_folder_or_list(self):
        self.assertEqual(R.Library(Path(tempfile.gettempdir()) / "没有这个目录").items, [])
        with tempfile.TemporaryDirectory() as folder:
            write_image(Path(folder) / "blue_甲.png", picture(1))
            self.assertEqual(R.Library(folder, Path(folder) / "没有.json").items, [])
            (Path(folder) / "坏.json").write_text("{坏的", encoding="utf-8")
            self.assertEqual(R.Library(folder, Path(folder) / "坏.json").items, [])
        self.assertEqual(R.Library(Path(tempfile.gettempdir()) / "没有这个目录").identify_at(F.plain(), 100, 100), (None, 0.0))

    def test_recognises_a_captured_slot_at_its_own_size(self):
        with tempfile.TemporaryDirectory() as folder:
            early, late = picture(1, 60), picture(2, 51)
            library = write_library(folder, {"blue_早期": early, "red_后来": late},
                                    {"blue": [{"name": "早期"}], "red": [{"name": "后来"}]})
            for image, name in ((early, "早期"), (late, "后来")):
                frame = F.plain()
                size = image.shape[0]
                F.paste(frame, image, 400 - size // 2, 300 - size // 2)
                found, score = library.identify_at(frame, 400, 300)
                self.assertEqual(found, name)
                self.assertGreater(score, 0.98)

    def test_small_offsets_are_tolerated(self):
        with tempfile.TemporaryDirectory() as folder:
            image = picture(2, 51)
            library = write_library(folder, {"red_后来": image}, {"red": [{"name": "后来"}]})
            frame = F.plain()
            F.paste(frame, image, 400 - 25, 300 - 25)
            self.assertEqual(library.identify_at(frame, 403, 298)[0], "后来")
            name, score = library.identify_at(frame, 406, 300)                # 偏 6 像素还认得出
            self.assertEqual(name, "后来")
            self.assertGreater(score, 0.9)
            self.assertIsNone(library.identify_at(frame, 409, 300)[0])
            self.assertIsNone(library.identify_at(frame, 430, 300)[0])

    def test_templates_are_slightly_blurred(self):
        with tempfile.TemporaryDirectory() as folder:
            checks = np.zeros((48, 48, 3), np.uint8)
            checks[::2, ::2] = 255
            checks[1::2, 1::2] = 255                                          # 一个像素一格的棋盘
            library = write_library(folder, {"red_棋盘": checks}, {"red": [{"name": "棋盘"}]})
            patch = library.items[0].patch
            self.assertEqual(patch.shape, (48, 48, 3))
            self.assertLess(float(patch[4:-4, 4:-4].std()), 20)               # 模糊后黑白格混在一起了

    def test_minimum_score(self):
        with tempfile.TemporaryDirectory() as folder:
            image = picture(2, 51)
            library = write_library(folder, {"red_后来": image}, {"red": [{"name": "后来"}]})
            frame = F.plain()
            noise = np.random.default_rng(9).integers(0, 256, image.shape, dtype=np.uint8)
            F.paste(frame, cv2.addWeighted(image, 0.75, noise, 0.25, 0), 375, 275)
            name, score = library.identify_at(frame, 400, 300)
            self.assertTrue(0.72 <= score < 0.80, score)
            self.assertEqual(name, "后来")
            self.assertIsNone(library.identify_at(frame, 400, 300, min_score=0.80)[0])
            F.paste(frame, cv2.addWeighted(image, 0.7, noise, 0.3, 0), 375, 275)
            name, score = library.identify_at(frame, 400, 300)
            self.assertTrue(0.6 < score < 0.72, score)
            self.assertIsNone(name)
            self.assertIsNone(library.identify_at(F.plain(), 400, 300)[0])

    def test_slot_too_close_to_the_edge_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            library = write_library(folder, {"red_后来": picture(2, 51)}, {"red": [{"name": "后来"}]})
            frame = F.plain()
            for at in ((20, 300), (300, 20), (1260, 300), (300, 700)):
                self.assertEqual(library.identify_at(frame, *at), (None, -1.0), at)
            self.assertNotEqual(library.identify_at(frame, 25, 25)[1], -1.0)
            self.assertEqual(library.identify_at(None, 300, 300), (None, 0.0))


class Names(unittest.TestCase):
    def test_clean_name(self):
        for text, expected in (("原始芯片箱", "原始芯片箱"), ("当前原始芯片", "原始芯片"), ("前丨宠物核心", "宠物核心"),
                               ("|：灿烂重铸零件", "灿烂重铸零件"), ("当前当前宠物核心", "宠物核心"),
                               ("当前：原始芯片", "原始芯片"), ("当前·核心碎片", "核心碎片"),
                               ("宠物核心x30", "宠物核心"), ("宠物核心×300", "宠物核心"), ("宠物核心 X5", "宠物核心"),
                               ("原始芯片280", "原始芯片"), ("灿烂重铸零件（Lv.95100）", "灿烂重铸零件"),
                               ("觉醒机制自选箱(Lv.20)", "觉醒机制自选箱"), ("  核心碎片  ", "核心碎片"),
                               ("自选箱Lv.95", "自选箱Lv.95"), ("普通D重铸零件：装备", "普通D重铸零件：装备"),
                               ("芯片", "芯片"), ("甲乙X丙x丁", "甲乙X丙"), ("甲乙x丙×丁", "甲乙x丙"),
                               ("芯片Lv核心280", "芯片Lv核心280"), ("芯片lv核心280", "芯片lv核心280")):
            self.assertEqual(R.clean_name(text), expected, text)

    def test_not_a_name(self):
        for text in ("", None, "   ", "刷新", "领取奖励", "操作员变更", "280", "片", "A1", "x30", "当前"):
            self.assertIsNone(R.clean_name(text), text)

    def test_digits_are_only_stripped_after_chinese(self):
        self.assertEqual(R.clean_name("原始芯片2"), "原始芯片2")               # 一位数是名字的一部分
        self.assertEqual(R.clean_name("原始芯片12345"), "原始芯片12345")       # 五位数不是等级
        self.assertEqual(R.clean_name("芯片A280"), "芯片A280")
        self.assertEqual(R.clean_name("x芯片核心"), "x芯片核心")               # 数量前面什么都没有时不切

    def test_bare_name(self):
        self.assertEqual(R._bare("普通D重铸零件：装备"), "普通d重铸零件装备")
        self.assertEqual(R._bare(" A-b（1）·二 "), "ab1二")
        self.assertEqual(R._bare(None), "")


TIERS = {"blue": [{"name": "原始芯片箱", "qty": 10}, {"name": "宠物核心", "qty": 20.0}, {"name": "没数量"}],
         "yellow": [{"name": "宠物核心", "qty": 50}, {"name": "怪数量", "qty": "很多"},
                    {"name": "合约"}, {"name": "当前合约"}]}


class TiersAndClaims(unittest.TestCase):
    def test_shipped_list(self):
        tiers = R.shared_tiers()
        self.assertEqual({color: len(entries) for color, entries in tiers.items()},
                         {"blue": 5, "green": 7, "yellow": 11, "red": 7, "purple": 15, "rainbow": 4})
        self.assertEqual(R.quantity("原始芯片箱", "blue", tiers), 10)
        self.assertIs(R.shared_tiers(), R.shared_tiers())

    def test_loading(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.json"
            path.write_text(json.dumps({"_meta": [1], "blue": [{"name": "甲"}, "坏的", 3], "red": "坏的", "green": []}),
                            encoding="utf-8")
            self.assertEqual(R.load_tiers(path), {"blue": [{"name": "甲"}], "green": []})
            path.write_text("[1, 2]", encoding="utf-8")
            self.assertEqual(R.load_tiers(path), {})
            path.write_text("{坏的", encoding="utf-8")
            self.assertEqual(R.load_tiers(path), {})
            self.assertEqual(R.load_tiers(Path(folder) / "没有.json"), {})

    def test_short_name(self):
        for raw, expected in (("blue_原始芯片箱", "原始芯片箱"), ("yellow_宠物核心级", "宠物核心"), ("宠物核心", "宠物核心"),
                              ("yellow_当前宠物核心级", "宠物核心"), ("当前原始芯片箱", "原始芯片箱"),
                              ("blue_清单里没有的", "清单里没有的"), ("当前清单里没有的", "当前清单里没有的"),
                              ("pink_宠物核心", "pink_宠物核心"), ("  blue_宠物核心 ", "宠物核心"),
                              ("", "?"), (None, "?"), ("blue_", "?"), ("级", "?")):
            self.assertEqual(R.short_name(raw, TIERS), expected, raw)

    def test_names_that_really_start_with_the_prefix(self):
        self.assertEqual(R.short_name("当前合约", TIERS), "当前合约")              # 清单里就有这个名字
        nameless = {"blue": [{"qty": 3}, {"name": ""}, {"name": "合约"}]}
        self.assertEqual(R.short_name("当前", nameless), "当前")                   # 清单里没名字的条目不算

    def test_only_one_colour_prefix_is_removed(self):
        self.assertEqual(R.short_name("blue_red_宠物核心", TIERS), "red_宠物核心")

    def test_quantity(self):
        self.assertEqual(R.quantity("宠物核心", "blue", TIERS), 20)
        self.assertIs(type(R.quantity("宠物核心", "blue", TIERS)), int)
        self.assertEqual(R.quantity("宠物核心", "yellow", TIERS), 50)
        self.assertEqual(R.quantity("宠物核心", "", TIERS), 20)                # 不知道门色：第一个找到的
        self.assertIsNone(R.quantity("宠物核心", "red", TIERS))
        self.assertIsNone(R.quantity("不存在", "blue", TIERS))
        self.assertIsNone(R.quantity("没数量", "blue", TIERS))
        self.assertIsNone(R.quantity("怪数量", "yellow", TIERS))

    def test_claim_record(self):
        self.assertEqual(R.claim_record("yellow_当前宠物核心级", "", TIERS), {"color": "yellow", "reward": "宠物核心", "qty": 50})
        self.assertEqual(R.claim_record("宠物核心", "blue", TIERS), {"color": "blue", "reward": "宠物核心", "qty": 20})
        self.assertEqual(R.claim_record("yellow_宠物核心", "blue", TIERS), {"color": "blue", "reward": "宠物核心", "qty": 20})
        self.assertEqual(R.claim_record("宠物核心", "", TIERS), {"color": "", "reward": "宠物核心", "qty": 20})
        self.assertEqual(R.claim_record("", "red", TIERS), {"color": "red", "reward": "", "qty": None})
        self.assertEqual(R.claim_record(None, None, TIERS), {"color": "", "reward": "", "qty": None})
        self.assertEqual(R.claim_record("blue_原始芯片箱")["qty"], 10)        # 不给清单就用随程序带的那份


class ReadingANode(unittest.TestCase):
    def test_catalog_icon_in_the_first_slot(self):
        frame = frame_with(game_slot(icon("purple_强化防护剂")))
        self.assertEqual(R.read(frame, color="purple"), ["强化防护剂"])
        self.assertEqual(R.read(frame, G.locate_reward_panel(frame), "purple"), ["强化防护剂"])
        self.assertEqual(R.read(frame), ["强化防护剂"])

    def test_the_node_colour_is_trusted(self):
        # 别的门色里有长得很像的箱子：给了门色就只在那一档里认
        frame = frame_with(game_slot(icon("blue_原始芯片箱")))
        self.assertEqual(R.read(frame, color="blue"), ["原始芯片箱"])
        self.assertEqual(R.read(frame, color="rainbow"), ["T4铂金芯片随机箱"])
        self.assertEqual(R.read(frame, color="green"), [])                         # 那一档里没有像的（最高 0.61）

    def test_follows_the_panel_when_it_has_moved(self):
        frame = frame_with(game_slot(icon("purple_强化防护剂")), at=(846 + 30, 315 + 12), title=(868, 298))
        self.assertEqual(R.read(frame, color="purple"), ["强化防护剂"])
        self.assertEqual(R.read(frame, G.Geom(1.0, 838, 286), "purple"), [])       # 给错了位置：那里是空的

    def test_empty_or_unknown_slot_is_an_empty_list(self):
        self.assertEqual(R.read(frame_with(), color="blue"), [])
        flat = frame_with()
        flat[300:380, 830:910] = (60, 50, 40)                                     # 格子那一片是纯色
        self.assertEqual(R.read(flat, color="blue"), [])
        noise = np.random.default_rng(4).integers(0, 256, (47, 49, 3), dtype=np.uint8)
        self.assertEqual(R.read(frame_with(noise), color="blue"), [])

    def test_no_panel_or_no_frame(self):
        self.assertEqual(R.read(frame_with(game_slot(icon("purple_强化防护剂")), title=None), color="purple"), [])
        self.assertEqual(R.read(None), [])

    def test_captured_library_is_the_second_choice(self):
        with tempfile.TemporaryDirectory() as folder:
            image = picture(5, 51)
            library = write_library(folder, {"red_只在采集库里": image}, {"red": [{"name": "只在采集库里"}]})
            frame = frame_with()
            F.paste(frame, image, SLOT_CENTRE[0] - 25, SLOT_CENTRE[1] - 25)
            self.assertEqual(R.read(frame, color="red", library=library), ["只在采集库里"])
            self.assertEqual(R.read(frame, color="red", library=R.Library(Path(folder) / "空")), [])
            # 图标包认得出时不问采集库
            catalog_frame = frame_with(game_slot(icon("purple_强化防护剂")))

            class Never(R.Library):
                def identify_at(self, *args, **kwargs):
                    raise AssertionError("不该问采集库")

            self.assertEqual(R.read(catalog_frame, color="purple", library=Never(Path(folder) / "空")), ["强化防护剂"])

    def test_the_slot_is_a_60_pixel_square_around_its_centre(self):
        seen = []

        class Spy(R.Catalog):
            def best(self, crop, min_score=0.0, color=None):
                seen.append((crop.copy(), min_score, color))
                return None, 0.0

        frame = frame_with(game_slot(icon("purple_强化防护剂")))
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(R.read(frame, color="purple", catalog=Spy(folder), library=R.Library(folder)), [])
        crop, min_score, color = seen[0]
        x, y = SLOT_CENTRE
        self.assertTrue(np.array_equal(crop, frame[y - 30:y + 30, x - 30:x + 30]))
        self.assertEqual((min_score, color), (0.78, "purple"))

    def test_catalog_can_be_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            source = icon("purple_强化防护剂")
            write_image(Path(folder) / "purple_换了名字.png", source)
            frame = frame_with(game_slot(source))
            self.assertEqual(R.read(frame, color="purple", catalog=R.Catalog(folder)), ["换了名字"])

    def test_fullscreen_frame(self):
        frame = cv2.resize(frame_with(game_slot(icon("purple_强化防护剂"))), (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertEqual(R.read(frame, color="purple"), ["强化防护剂"])


if __name__ == "__main__":
    unittest.main()
