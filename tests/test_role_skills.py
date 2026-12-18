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
from role_skills import CLASS_BY_NAME, icons, excluded_icons
from tools.ui import characters, skills


def config(key):
    return {"burst": {"steps": [key]}, "loop": {"attack_cycle": ["burst"]}}


class RoleSkillsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_curated_roles_and_rejected_icons(self):
        for role, code, count, ignored in [
                ("哲秀", "NONAME", 21, 0), ("李瑟钰", "CASTER", 22, 5),
                ("尤莉", "RANGER", 22, 4), ("塞特", "BEAST", 22, 0),
                ("缇娜", "ARMS", 22, 0), ("艾莉", "DEVILISH", 21, 0),
                ("银河", "KNIVES", 21, 0), ("莫娅", "GATEKEEPER", 22, 0)]:
            self.assertEqual(CLASS_BY_NAME[role], code)
            active = icons(code)
            self.assertEqual(len(active), count)
            rejected = excluded_icons(code)
            self.assertEqual(len(rejected), ignored)
            cases = list(active.items()) + [(None, path) for path in rejected]
            top = len(sr.TOP_KEYS)
            size = top + len(sr.BOT_KEYS)
            for start in range(0, len(cases), size):
                batch = cases[start:start+size]
                frame = np.zeros((720, 1280, 3), np.uint8)
                for i, (_, path) in enumerate(batch):
                    tile = sr.crop_slot(frame, i if i < top else i-top, i < top, 0, 0)
                    icon = sr._to_bgr(sr._imread(str(path)))
                    tile[:] = cv2.resize(icon, (sr.SLOT, sr.SLOT), interpolation=cv2.INTER_AREA)
                result = sr.recognize_bar(frame, code, use_offset=False)
                observed = result["top"] + result["bottom"]
                for (expected, path), item in zip(batch, observed[:len(batch)], strict=True):
                    self.assertEqual(item["name"], expected, path.name)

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

    def test_chinese_skill_names_preserve_ids(self):
        from tools.ui.skill_names import skill_name, skill_role_label
        from tools.ui.skill_tiles import tile
        for role in ("尤莉", "李瑟钰", "艾莉", "银河", "哲秀", "莫娅"):
            self.assertEqual(skill_role_label(role), role)
            picker = skills.SkillPicker(character=role)
            for key, path in icons(CLASS_BY_NAME[role]).items():
                name = skill_name(key)
                self.assertRegex(name, r"[一-龥]")
                self.assertEqual(picker._buttons[key].toolTip(), name)
                item = tile(key, path, 1)
                self.assertTrue(item.toolTip().startswith(name))
                self.assertEqual(item.data(skills.Qt.UserRole), key)
            picker.deleteLater()
        self.assertEqual(skill_name("RANGER_HISIGHT_FIRE"), "棱镜射手")
        self.assertEqual(skill_name("Q"), "Q")
        self.assertEqual(skill_role_label("塞特"), "塞特")
        self.assertEqual(skill_role_label("缇娜"), "缇娜")
        self.assertEqual(skill_role_label("露娜"), "露娜 · 待确定")
        self.assertEqual(skill_name("GATEKEEPER_COMMON"), "特殊技能：警戒圆舞")

    def test_echo_is_a_separate_conditional_slot(self):
        active = icons("KNIVES")
        variants = sorted((active[sr.ECHO].parent / "echo").glob("*_STACK.PNG"))
        self.assertEqual(len(variants), 6)

        def icon(path):
            return cv2.resize(sr._to_bgr(sr._imread(str(path))),
                              (sr.SLOT, sr.SLOT), interpolation=cv2.INTER_AREA)

        frame = np.zeros((720, 1280, 3), np.uint8)
        # 换到非默认键，灰色状态也要能定位，亮起后无须等下次全栏扫描。
        special = sr.crop_slot(frame, 4, True, 0, 0)
        normal = sr.crop_slot(frame, 3, False, 0, 0)
        gray = cv2.cvtColor(cv2.cvtColor(icon(active[sr.ECHO]), cv2.COLOR_BGR2GRAY)//2,
                            cv2.COLOR_GRAY2BGR)
        with patch.object(sr, "_OFFSET", [0, 0]), patch("hud_probe.hud_present", return_value=1):
            for path in variants:
                base = path.stem.removesuffix("_STACK")
                self.assertNotIn(path.stem, active)
                normal[:] = icon(active[base])
                special[:] = gray
                tracker = sg.SkillBar(lambda: frame, "KNIVES")
                self.assertIsNone(tracker.resolve(sr.ECHO, ready=True))
                self.assertEqual(tracker.slots[sr.ECHO], ("top", 4))
                special[:] = icon(path)
                self.assertEqual(tracker.resolve(sr.ECHO, ready=True), sr.TOP_KEYS[4])
                self.assertEqual(tracker.resolve(base, ready=True), sr.BOT_KEYS[3])
                bar = sr.recognize_bar(frame, "KNIVES")
                self.assertTrue(bar["top"][4]["ready"])
                self.assertEqual(bar["bottom"][3]["name"], base)
                for off in (gray, normal, icon(active[sr.ECHO]), icon(path)//3):
                    special[:] = off
                    self.assertIsNone(tracker.resolve(sr.ECHO, ready=True))

    def test_aeri_green_icons_share_blue_keys_and_cooldown(self):
        active = icons("DEVILISH")
        variants = sorted((next(iter(active.values())).parent / "empowered").glob("*_P.PNG"))
        self.assertEqual(len(variants), 6)
        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(sr, "_OFFSET", [0, 0]), patch("hud_probe.hud_present", return_value=1):
            tracker = sg.SkillBar(lambda: frame, "DEVILISH")
            for green in (False, True, False):
                for col, variant in enumerate(variants):
                    base = variant.stem.removesuffix("_P")
                    self.assertNotIn(variant.stem, active)
                    path = variant if green else active[base]
                    tile = sr.crop_slot(frame, col, True, 0, 0)
                    icon = sr._to_bgr(sr._imread(str(path)))
                    tile[:] = cv2.resize(icon, (sr.SLOT, sr.SLOT), interpolation=cv2.INTER_AREA)
                tracker.sample_at = 0
                bar = sr.recognize_bar(frame, "DEVILISH")
                for col, variant in enumerate(variants):
                    base = variant.stem.removesuffix("_P")
                    self.assertEqual(bar["top"][col]["name"], base)
                    self.assertEqual(tracker.resolve(base, ready=True), sr.TOP_KEYS[col])
            tile[:] = 0
            tracker.sample_at = 0
            self.assertIsNone(tracker.resolve(base, ready=True))

    def test_noname_cooldown_and_empowered_variants(self):
        variants = sorted(sr._STANCE_DIR.glob("*_POWER.PNG"))
        self.assertEqual(len(variants), 3)
        special = "NONAME_ANGRY_MODE"
        icon = sr._to_bgr(sr._imread(str(icons("NONAME")[special])))
        ready = cv2.resize(icon, (sr.SLOT, sr.SLOT), interpolation=cv2.INTER_AREA)
        dark = cv2.cvtColor(cv2.cvtColor(ready, cv2.COLOR_BGR2GRAY)//3, cv2.COLOR_GRAY2BGR)
        frame = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(sr, "_OFFSET", [0, 0]), patch("hud_probe.hud_present", return_value=1):
            tile = sr.crop_slot(frame, 3, True, 0, 0)
            tile[:] = ready
            tracker = sg.SkillBar(lambda: frame, "NONAME")
            self.assertEqual(tracker.resolve(special, ready=True), sr.TOP_KEYS[3])
            tile[:] = dark
            tracker.sample_at = 0
            self.assertIsNone(tracker.resolve(special, ready=True))
            cold = sg.SkillBar(lambda: frame, "NONAME")
            self.assertIsNone(cold.resolve(special, ready=True))
            tile[:] = ready
            for bar in (tracker, cold):
                bar.sample_at = bar.scan_at = 0
                self.assertEqual(bar.resolve(special, ready=True), sr.TOP_KEYS[3])
            for col, path in enumerate(variants):
                tile = sr.crop_slot(frame, col, True, 0, 0)
                tile[:] = cv2.resize(sr._to_bgr(sr._imread(str(path))),
                                     (sr.SLOT, sr.SLOT), interpolation=cv2.INTER_AREA)
            bar = sr.recognize_bar(frame, "NONAME", use_offset=False)
            self.assertEqual(bar["top"][3]["name"], "NONAME_ANGRY_MODE")
            for col, path in enumerate(variants):
                self.assertEqual(bar["top"][col]["name"], path.stem.removesuffix("_POWER"))
            self.assertIsNone(bar["bottom"][6]["name"])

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
