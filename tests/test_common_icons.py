"""使用实机截图验证通用图标，所有发键均由模拟对象接管。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import cv2
import numpy as np
from PySide6.QtWidgets import QApplication
import skill_recognizer as sr
import skill_groups as sg
import skill_presets as presets
import hud_probe
from role_skills import COMMON, PETS, POTIONS, CLASS_BY_NAME, usable_icons, CURRENT_PET, CAPSULE
from tools.ui import skills, preset_io


def shot(name):
    path = Path(__file__).parent / "fixtures" / "skillbar" / (name + ".png")
    return sr._to_bgr(sr._imread(str(path)))


class CommonIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_live_crops_and_runtime(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        for i, name in enumerate(("redqueen", "gremory")):
            sr.crop_slot(frame, i, True)[:] = cv2.resize(shot(name), (40, 40), interpolation=cv2.INTER_AREA)
        x = sr.slot_x(9, False) - 13
        frame[650:709, x:x+144] = shot("potions")
        expected = list(PETS)[:2] + [list(POTIONS)[i] for i in (0, 1, 3)]
        for code in CLASS_BY_NAME.values():
            bar = sr.recognize_bar(frame, code)
            self.assertEqual([v["name"] for row in bar.values() for v in row if v["name"]], expected)
        cfg = {"_class_code": "BEAST", "_seconds": [.17,.3,.5,.8,1.2],
               "combo": {"steps": expected}}
        runner = sg.GroupRunner(None, cfg, skillbar_provider=lambda: frame)
        with patch.object(hud_probe, "hud_present", return_value=.4), patch.object(
                runner.bar, "wait") as wait, patch.object(sg.KB, "tap", return_value=True) as tap:
            self.assertEqual(runner.run("combo"), 5)
            self.assertEqual([c.args[0] for c in tap.call_args_list], sr.TOP_KEYS[:2] + sr.BOT_KEYS[9:12])
            self.assertEqual([c.args[0] for c in wait.call_args_list], [.17]*5)

    def test_pet_per_dungeon_and_capsule(self):
        for name, col in [("宠物·GOMORY", 10), ("宠物·ZeroTwo", 7), (CAPSULE, 11)]:
            frame = np.zeros((720, 1280, 3), np.uint8)
            img = sr._to_bgr(sr._imread(str(COMMON[name])))
            sr.crop_slot(frame, col, False)[:] = cv2.resize(img, (40, 40))
            bar = sg.SkillBar(lambda: frame, "WITCH")
            with patch.object(hud_probe, "hud_present", return_value=.4):
                expected = sr.slot_key(col, False)
                for alias in (CURRENT_PET, "宠物·ZeroTwo", "宠物·迷你红心女王"):
                    self.assertEqual(bar.resolve(alias, ready=True), expected if name in PETS else None)
                self.assertEqual(bar.resolve(CAPSULE, ready=True), expected if name == CAPSULE else None)
                bar.guards[("bottom", col)] = sg.CastGuard(sg.time.monotonic())
                self.assertIsNone(bar.resolve(CURRENT_PET, ready=True))

    def test_catalog_and_share(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "塞特.json"
            p.write_text(json.dumps({"combo":{"steps":["A"]}}), encoding="utf8")
            model = skills.SkillModel(p)
            e = skills.SkillGroupEditor(model)
            self.assertEqual((e.pets.count(), e.potions.count()), (1, len(POTIONS)))
            hint = e.pets.item(0).toolTip()
            self.assertIn("只需添加一次", hint)
            self.assertEqual(hint.count("<img "), len(PETS))
            for grid in (e.pets, e.potions):
                e.catalog.setCurrentIndex(1)
                grid.itemClicked.emit(grid.item(0))
                self.assertEqual(e.catalog.currentIndex(), 1)
            data = e._candidate(preset_io.export_data(model))
            self.assertEqual([st["key"] for st in data["combo"]["steps"]],
                             ["A", CURRENT_PET, next(iter(POTIONS))])
            self.assertTrue(model.save())
            self.assertEqual(sg.validate(p), [])
            for code in CLASS_BY_NAME.values():
                self.assertTrue(set(COMMON) <= set(usable_icons(code)))
            for name, path in COMMON.items():
                img = cv2.resize(sr._to_bgr(sr._imread(str(path))), (40,40))
                self.assertEqual(sr.match_common(img)[0], "宠物·ZeroTwo" if name == CURRENT_PET else name)
                st = {"key": name, "_legacy_delay": 2}
                self.assertEqual(presets.delay(model.cfg, st), model.cfg["_seconds"][0])
                self.assertIsNone(skills.StepDialog(e, st, character="塞特", cfg=model.cfg).speed)
