"""离线检查角色切换、技能模板和按键映射，不向游戏发键。"""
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

import farm_rotate
import skill_groups as sg
import skill_recognizer as sr
from role_skills import CLASS_BY_NAME, icons
from tools.ui import characters, skills


def config(key):
    return {"burst": {"steps": [key]}, "loop": {"attack_cycle": ["burst"]}}


class RoleSkillsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_picker_matches_recognizer(self):
        self.assertEqual(set(characters.all_names()), set(CLASS_BY_NAME))
        self.assertEqual(CLASS_BY_NAME["莫娅"], "GATEKEEPER")
        for role, code in CLASS_BY_NAME.items():
            with self.subTest(role=role):
                picker = skills.SkillPicker(character=role)
                templates = sr._load_templates(code)
                self.assertTrue(templates)
                self.assertEqual(set(picker._buttons), {t[0] for t in templates})
                for key, btn in picker._buttons.items():
                    self.assertFalse(btn.icon().isNull(), key)
                    if key.isascii():
                        self.assertTrue(key.startswith(code + "_"), key)
                picker.deleteLater()
        self.assertEqual(sr._load_templates(""), [])

    def test_switch_same_group_and_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second, missing = [Path(tmp) / f"{n}.json" for n in ("塞特", "莫娅", "白")]
            key = next(k for k in icons("GATEKEEPER") if k.isascii())
            first.write_text(json.dumps(config("A")), encoding="utf-8")
            second.write_text(json.dumps(config(key)), encoding="utf-8")
            model = skills.SkillModel(first)
            groups = skills.SkillGroupEditor(model)
            order = skills.SkillOrderEditor(model)
            self.assertTrue(model.switch_to(second, ask=False))
            self.assertFalse(groups.step_list.item(0).icon().isNull())
            self.assertFalse(model._problems())
            self.assertTrue(skills.problems_of(config(key), "塞特"))
            self.assertTrue(model.switch_to(missing, ask=False))
            self.assertEqual(groups.step_list.count(), 0)
            self.assertEqual(order.attack_list.count(), 0)
            self.assertFalse(missing.exists())
            self.assertTrue(model.switch_to(first, ask=False))
            self.assertEqual(groups.step_list.item(0).data(skills.Qt.UserRole)["key"], "A")
            self.assertEqual(order.attack_list.count(), 1)

    def test_rotate_and_resolve_slot(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            farm_rotate, "SKILLS_DIR", Path(tmp)
        ), patch.object(sg, "CONFIG", None):
            for role, code, col in [("缇娜", "ARMS", 2), ("莫娅", "GATEKEEPER", 3)]:
                key = next(k for k in icons(code) if k.isascii())
                path = Path(tmp) / f"{role}.json"
                path.write_text(json.dumps(config(key)), encoding="utf-8")
                farm_rotate.use_skills_for(role, verbose=False)
                self.assertFalse(sg.validate())
                frame = np.zeros((720, 1280, 3), dtype=np.uint8)
                img = sr._to_bgr(sr._imread(str(icons(code)[key])))
                sr.crop_slot(frame, col, True)[:] = cv2.resize(img, (sr.SLOT, sr.SLOT))
                runner = sg.GroupRunner(None, skillbar_provider=lambda: frame)
                self.assertEqual(runner.resolve_key(key), sr.slot_key(col, True))
                self.assertEqual(runner.resolve_key("A"), "A")
                self.assertIsNone(runner.resolve_key("missing"))
            for role in ("白", None):
                farm_rotate.use_skills_for(role, verbose=False)
                self.assertFalse(sg.GroupRunner(None).groups)

    def test_profiles_share_groups_not_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "塞特.json"
            old = config("A")
            old.update({"open_buff": {"enabled": True, "steps": ["Q"]},
                        "triggers": [{"when": "mana_below", "group": "burst"}]})
            path.write_text(json.dumps(old), encoding="utf-8")
            model = skills.SkillModel(path, dungeon="trial")
            self.assertFalse(model.cfg["loop"])
            self.assertFalse(model.cfg["triggers"])
            self.assertFalse(model.cfg["open_buff"]["enabled"])
            model.cfg["loop"]["attack_cycle"] = ["burst", "burst"]
            model.cfg["burst"]["steps"].append({"key": "W"})
            model.cfg["_seconds"][1] = 0.44
            self.assertFalse(model._problems())
            self.assertTrue(model.save())
            wave = sg.load_config(path)
            trial = sg.load_config(path, dungeon="trial")
            self.assertEqual(wave["burst"], trial["burst"])
            self.assertEqual(wave["_seconds"][1], 0.44)
            self.assertEqual(wave["loop"]["attack_cycle"], ["burst"])
            self.assertEqual(trial["loop"]["attack_cycle"], ["burst", "burst"])
            self.assertEqual(len(wave["triggers"]), 1)
            self.assertFalse(trial["triggers"])
            self.assertEqual(sg.GroupRunner(None, wave).open_buff_name(), "open_buff")
            self.assertIsNone(sg.GroupRunner(None, trial).open_buff_name())

    def test_speed_migration_and_multi_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "塞特.json"
            old = config("A")
            old["burst"].update(gap=0.3, steps=[{"key":"A","after":0.05}, "W"])
            old["slow"] = {"steps":[{"key":"A","after":0.7}], "gap":0.3}
            path.write_text(json.dumps(old), encoding="utf-8")
            model = skills.SkillModel(path)
            groups = skills.SkillGroupEditor(model)
            self.assertEqual(skills.presets.delay(model.cfg, model.cfg["burst"]["steps"][0]), 0.35)
            self.assertEqual(skills.presets.delay(model.cfg, model.cfg["slow"]["steps"][0]), 1)
            groups.speed.bins[3].moved.emit(["A", "W"], 0)
            groups.speed.spins[3].setValue(0.95)
            self.assertTrue(model.save())
            runner = sg.GroupRunner(None, sg.load_config(path))
            with patch.object(runner, "_press", return_value=True) as press:
                runner.run("burst")
                runner.run("slow")
                self.assertEqual([(c.args[0]["key"], c.args[1]) for c in press.call_args_list],
                                 [("A", 0.95), ("W", 0.95), ("A", 0.95)])

    def test_graphical_editor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "塞特.json"
            path.write_text(json.dumps(config("A")), encoding="utf-8")
            model = skills.SkillModel(path)
            editor = skills.SkillGroupEditor(model)
            order = skills.SkillOrderEditor(model)
            key = editor.library.item(0).data(skills.Qt.UserRole)
            for i in range(2):
                editor.library.itemClicked.emit(editor.library.item(0))
            editor.step_list.setCurrentRow(0)
            editor._reorder([], 3)
            self.assertEqual([s["key"] for s in model.cfg["burst"]["steps"]], [key, key, "A"])
            editor.step_list.setCurrentRow(1)
            editor._direction("DOWN")
            self.assertEqual(model.cfg["burst"]["steps"][1]["dir"], "DOWN")
            self.assertNotIn("dir", model.cfg["burst"]["steps"][0])
            self.assertFalse(order.rules.isHidden())
            self.assertTrue(model.save())
            self.assertEqual(sg.load_config(path)["burst"]["steps"], model.cfg["burst"]["steps"])
