"""J 的技能图标：和游戏里的技能列表对过，两张旧图标不再给编辑器用。"""

import json
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_base import UiTest, skill  # noqa: E402

from anna.combat import skillpage  # noqa: E402
from anna.config import skills as configs  # noqa: E402
from anna.ui import skill_names, tiles  # noqa: E402
from anna.ui.page_skills import SkillsPage  # noqa: E402
from anna.vision import skillbar as B  # noqa: E402
from anna.vision import skills as K  # noqa: E402

RETIRED = {"FIGHTER_MYSTIC_MAGNESIUM_RUSH", "FIGHTER_MYSTIC_RED_CLAY_END"}
KICK = "FIGHTER_MYSTIC_ANION_PUNCH"


def bar_with(*paths):
    """上排从左到右放这些图标的画面。"""
    frame = np.zeros((720, 1280, 3), np.uint8)
    for col, path in enumerate(paths):
        x = B.slot_x(col, True)
        frame[B.TOP_Y:B.TOP_Y + B.SLOT, x:x + B.SLOT] = cv2.resize(B._read_icon(path), (B.SLOT, B.SLOT), interpolation=cv2.INTER_AREA)
    return frame


class Catalogue(unittest.TestCase):
    def test_every_skill_has_its_game_name(self):
        icons = [name for name in K.icons("FIGHTER") if name.startswith("FIGHTER_")]
        self.assertGreaterEqual(len(icons), 17)
        shown = [skill_names.name(name) for name in icons]
        self.assertEqual([name for name in shown if name.isascii()], [])
        self.assertEqual(len(set(shown)), len(shown))
        self.assertEqual(skill_names.name(KICK), "负离子飞踢")
        self.assertEqual(skill_names.name("FIGHTER_CLASS_3_STUN_PUNCH"), "头痛指压法")

    def test_potions_are_named_by_what_they_do(self):
        """只换显示的名字，配置里存的还是原来那个，老的技能组照样能用。"""
        from anna.vision.skills import POTIONS
        self.assertEqual([skill_names.name(name) for name in POTIONS],
                         ["经验药", "掉落药", "经验药（星光）", "掉落药（星光）", "PNA 药", "回血胶囊"])

    def test_retired_icons_only_rule_out_mistakes(self):
        self.assertEqual({path.stem for path in K.excluded_icons("FIGHTER")}, RETIRED)
        self.assertFalse(RETIRED & set(K.usable_icons("FIGHTER")))
        folder = K.FOLDER / "classes/FIGHTER"
        seen = B.recognize(bar_with(*(folder / f"{name}.PNG" for name in (*sorted(RETIRED), KICK))), "FIGHTER")["top"]
        self.assertEqual([slot.name or None for slot in seen[:3]], [None, None, KICK])

    def test_every_icon_is_told_apart(self):
        icons = K.icons("FIGHTER")
        for start in range(0, len(icons), 11):
            part = list(icons)[start:start + 11]
            seen = B.recognize(bar_with(*(icons[name] for name in part)), "FIGHTER")["top"]
            self.assertEqual([slot.name for slot in seen[:len(part)]], part)


class OldPreset(UiTest):
    """以前存下的预设里用了旧图标：打开时就去掉，说一声，别的步骤不动。留着的话没有图，像是坏了（2026-12-24 用户反馈）。"""

    def setUp(self):
        super().setUp()
        self.old = sorted(RETIRED)[0]
        self.role("J", 甲=skill(KICK, self.old, "A"), 乙=skill(*sorted(RETIRED)), _seconds=[0.03, 0.2, 0.4, 0.8, 1.2], _speeds={KICK: 2})
        self.page = self.keep(SkillsPage(self.home, "J"))

    def saved(self):
        return json.loads(self.home.role("J").read_text(encoding="utf-8"))

    def test_taken_out_when_opened(self):
        steps = self.page.groups._steps
        self.assertEqual([steps.item(row).data(tiles.KEY) for row in range(steps.count())], [KICK, "A"])
        self.assertIn("2 个游戏里已经没有的旧技能图标", self.page._warning.text())
        self.assertFalse(self.page.model.dirty)                 # 只是看看，不逼着保存
        self.assertEqual(len(self.saved()["甲"]["steps"]), 3)
        self.page.groups.insert("紧急闪避", 2)
        self.page.save()
        self.assertEqual([step["key"] for step in self.saved()["甲"]["steps"]], [KICK, "A", "紧急闪避"])
        self.assertNotIn("旧技能图标", self.page._warning.text())

    def test_other_roles_are_left_alone(self):
        cfg = {"甲": {"steps": [{"key": self.old}]}}
        self.assertEqual(configs.drop_retired(cfg, "塞特"), [])
        self.assertEqual(cfg, {"甲": {"steps": [{"key": self.old}]}})

    def test_the_task_does_not_look_for_it(self):
        cfg = {**configs.for_task(self.home, "J"), "_class_code": "FIGHTER"}
        self.assertEqual(skillpage.wanted(cfg), {KICK})


if __name__ == "__main__":
    unittest.main()
