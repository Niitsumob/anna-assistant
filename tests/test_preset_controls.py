"""角色预设、奖励优先级与刷新用尽后的离线回归。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import farm_rotate as rotate
import gate_filter as gates
import skill_groups as sg
from tools.ui import characters, skills, preset_io
from tools.ui.gate_filter_panel import GateFilterPanel


class PresetControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.path = self.root / "skills" / "塞特.json"
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({
            "burst": {"steps": ["A", "Q"], "gap": 0.3},
            "loop": {"attack_cycle": ["burst"]}
        }), encoding="utf-8")

    def test_share_roundtrip_and_cancel(self):
        model = skills.SkillModel(self.path)
        editor = skills.SkillGroupEditor(model)
        model.cfg["burst"]["steps"][0]["casts"] = 10
        editor.speed.assign(["A"], 1)
        editor.speed.spins[1].setValue(0.45)
        model.cfg["loop"].update(attack_cycle=["burst", "burst"],
                                 priority={"enabled": True, "mode": "ready", "group": "burst"})
        model.cfg["open_buff"] = {"enabled": True, "group": "burst"}
        model.cfg["triggers"] = [{"group": "burst", "when": "hp_below", "threshold": .25,
                                  "enabled": False, "cooldown": 12}]
        out = self.root / "share.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(out), "")):
            editor._export_preset()
        data = preset_io.read_file(out)
        self.assertNotIn("loop", data)
        self.assertNotIn("_profiles", data)
        model.load()
        model.cfg["local"] = {"steps": [{"key": "D"}]}
        model.cfg["loop"]["attack_cycle"] = ["local"]
        before = self.path.read_bytes()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(out), "")):
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.Cancel):
                editor._import_preset()
                self.assertFalse(model.dirty)
            with patch.object(QMessageBox, "exec", return_value=QMessageBox.Ok):
                editor._import_preset()
        self.assertEqual(before, self.path.read_bytes())
        self.assertTrue(model.dirty)
        self.assertTrue(model.save())
        cfg = sg.load_config(self.path)
        self.assertEqual(cfg["loop"]["attack_cycle"], ["burst", "burst"])
        self.assertEqual(cfg["loop"]["priority"]["group"], "burst")
        self.assertEqual(cfg["open_buff"]["group"], "burst")
        self.assertEqual(cfg["triggers"], [{"group": "burst", "when": "hp_below",
                                            "threshold": .25, "enabled": False}])
        self.assertIn("local", cfg)
        self.assertEqual(cfg["burst"]["steps"][0]["casts"], 10)
        self.assertNotIn("casts", cfg["burst"]["steps"][1])
        self.assertEqual(cfg["_seconds"][1], 0.45)

    def test_legacy_rules_and_bad_reference(self):
        model = skills.SkillModel(self.path)
        editor = skills.SkillGroupEditor(model)
        data = preset_io.export_data(model)
        data["wavegate"]["attack_cycle"] = ["unknown"]
        with self.assertRaises(ValueError):
            editor._candidate(data)
        data.pop("wavegate")
        data["format"] = "role-skill-preset/2"
        self.assertEqual(editor._candidate(data)["loop"], model.cfg["loop"])

    def test_trigger_editor(self):
        dlg = skills.TriggerDialog(None, {"when": "hp_below", "cooldown": 12}, ["burst"])
        dlg.percent.setValue(38)
        dlg.accept()
        self.assertEqual(dlg.result_rule, {"group": "burst", "enabled": True,
                                          "threshold": .38, "when": "hp_below"})

    def test_reject_invalid_preset(self):
        model = skills.SkillModel(self.path)
        editor = skills.SkillGroupEditor(model)
        for field, bad in (("character", "莫娅"), ("casts", {"A": 100}),
                           ("casts", {"A": 0}), ("casts", {"A": 3.5}),
                           ("speeds", {"A": -1}), ("seconds", [float("nan")]*5),
                           ("groups", {"loop": {"steps": []}}),
                           ("groups", {"bad": {"steps": [{"key": "unknown"}]}})):
            data = preset_io.export_data(model)
            data[field] = bad
            with self.assertRaises(ValueError):
                editor._candidate(data)
        self.assertFalse(model.dirty)

    def test_import_shared_casts_only_for_incoming_steps(self):
        model = skills.SkillModel(self.path)
        editor = skills.SkillGroupEditor(model)
        data = preset_io.export_data(model)
        data["format"] = "role-skill-preset/1"
        data["casts"] = {"A": 3}
        model.cfg["local"] = {"steps": [{"key": "A", "casts": 8}]}
        incoming = editor._candidate(data)
        self.assertEqual(incoming["local"]["steps"][0]["casts"], 8)
        self.assertEqual(incoming["burst"]["steps"][0]["casts"], 3)
        self.assertNotIn("_casts", incoming)
        data["groups"]["burst"]["steps"][0]["casts"] = 100
        with self.assertRaises(ValueError):
            editor._candidate(data)

    def test_hold_in_editor_and_preset(self):
        model = skills.SkillModel(self.path)
        editor = skills.SkillGroupEditor(model)
        step = model.cfg["burst"]["steps"][0]
        dlg = skills.StepDialog(None, step, character="塞特", cfg=model.cfg)
        dlg.press_mode.button(1).click()
        dlg.hold.setValue(1.25)
        dlg.casts.button(1).click()
        dlg.apply(model, step)
        data = preset_io.export_data(model)
        steps = editor._candidate(data)["burst"]["steps"]
        self.assertEqual(steps[0]["hold_seconds"], 1.25)
        self.assertEqual(steps[0]["casts"], 2)
        self.assertNotIn("hold_seconds", steps[1])
        data["groups"]["burst"]["steps"][0]["hold_seconds"] = 300
        self.assertRaises(ValueError, editor._candidate, data)
        dlg.press_mode.button(0).click()
        dlg.apply(model, step)
        self.assertNotIn("hold_seconds", step)

    def test_unchecked_order_and_old_blacklist(self):
        path = self.root / "filter.json"
        path.write_text(json.dumps({"accept_colors": ["red"], "reject_rewards": ["强化槽类型变更工具"],
                                    "burn_to_three": True, "other": 7}), encoding="utf8")
        panel = GateFilterPanel(path)
        migrated = json.loads(path.read_text(encoding="utf8"))
        self.assertNotIn("reject_rewards", migrated)
        self.assertEqual(migrated["other"], 7)
        self.assertIn("未勾选", panel.burn_hint.text())
        green = panel._groups["green"]
        child = green.child(1)
        name = child.data(0, Qt.UserRole)
        panel.tree.setCurrentItem(child)
        panel._move_selected(-1)
        self.assertTrue(panel.save())
        cfg = GateFilterPanel(path).config()
        self.assertNotIn("green", cfg["accept_colors"])
        self.assertEqual(cfg["rewards_by_color"]["green"], [])
        self.assertEqual(cfg["order_by_color"]["green"][0], name)
        self.assertEqual(gates.fallback_config(cfg)["order_by_color"]["green"][0], name)

    def test_multiple_casts(self):
        cfg = sg.load_config(self.path)
        for count in (1, 2, 3, 10, 99):
            cfg["burst"]["steps"][0] = {"key":"A", "casts":count}
            with patch.object(sg.KB, "tap") as tap, patch.object(sg.time, "sleep") as sleep:
                self.assertEqual(sg.GroupRunner(None, cfg).run("burst"), count + 1)
                self.assertEqual([c.args[0] for c in tap.call_args_list], ["A"]*count + ["Q"])
                self.assertEqual([c.args[0] for c in sleep.call_args_list], [0.3]*(count+1))

    def test_role_click_vs_skip(self):
        picker = characters.CharacterPicker([])
        row = picker._rows["塞特"]
        focus = Mock()
        picker.focusRequested.connect(focus)
        QTest.mouseClick(row.avatar, Qt.LeftButton)
        focus.assert_called_once_with("塞特")
        self.assertEqual(picker.value(), [])
        QTest.mouseClick(row.check, Qt.LeftButton)
        self.assertEqual(picker.value(), ["塞特"])
        self.assertEqual(focus.call_count, 1)

    def test_color_specific_priority(self):
        path = self.root / "filters.json"
        panel = GateFilterPanel(path)
        panel.set_config({"burn_to_three": True, "max_refresh": 4})
        self.assertEqual(panel.sp_target.value(), 3)
        panel.sp_target.setValue(1)
        blue = panel._groups["blue"]
        name = next(n for color, n in panel._items if color == "blue" and ("yellow", n) in panel._items)
        item = panel._items["blue", name]
        item.setCheckState(0, Qt.Checked)
        other = next(blue.child(i) for i in range(blue.childCount()) if blue.child(i) is not item)
        other.setCheckState(0, Qt.Checked)
        panel.tree.setCurrentItem(item)
        for _ in range(blue.indexOfChild(item)):
            panel._move_selected(-1)
        self.assertTrue(panel.save())
        cfg = GateFilterPanel(path).config()
        self.assertEqual(cfg["burn_target"], 1)
        self.assertTrue(cfg["burn_to_three"])
        self.assertEqual(cfg["rewards_by_color"]["blue"][0], name)
        self.assertNotIn(name, cfg["rewards_by_color"]["yellow"])
        nodes = [{"color": c, "rewards": [name]} for c in ("yellow", "blue")]
        self.assertEqual(gates.filter_nodes(nodes, cfg)[0], nodes[1:])

    def test_exhaustion_and_remaining_attempts(self):
        self.assertEqual(gates.normalize({"burn_target": -1})["burn_target"], 0)
        self.assertEqual(gates.normalize({"burn_target": 99})["burn_target"], 6)
        cfg = gates.normalize({"accept_colors": ["red"], "max_refresh": 0})
        nodes = [{"color": "blue", "rewards": []}]
        self.assertTrue(gates.choose(nodes, cfg, refreshes_used=0)["exhausted"])
        for target, values, count in [(2, [4,3,2], 2), (0, [1,0], 1), (5, [4], 0),
                                      (1, [4,4], 1), (2, [None], 0)]:
            with patch.object(rotate.GS, "read_attempts", side_effect=[(n,6) for n in values]), \
                    patch.object(rotate.F, "run_once") as run, patch.object(rotate.time, "sleep"):
                self.assertEqual(rotate.burn_attempts(Mock(), target=target, verbose=False), count)
                self.assertEqual(run.call_count, count)

    def test_reward_catalog(self):
        import catalog_lib as catalog
        import gate_scan
        from tools.ui.gate_filter_panel import load_tiers, catalog_pixmap
        tiers = load_tiers()
        names = {(c, item["name"]) for c in tiers for item in tiers[c]}
        self.assertEqual(len(names), 49)
        self.assertEqual(len(tiers["yellow"]), 11)
        self.assertEqual(len(tiers["red"]), 7)
        self.assertEqual(gate_scan.reward_qty("灿烂超能纤维", "yellow"), 30)
        self.assertIsNone(gate_scan.reward_qty("灿烂超能纤维", "red"))
        self.assertEqual({(t.color, t.name) for t in catalog.CatalogMatcher().templates}, names)
        for color, name in names:
            self.assertIsNotNone(catalog_pixmap(color, name, 26), name)
        moved = gates.normalize({"rewards_by_color": {"red": ["灿烂超能纤维"]}})
        self.assertEqual(moved["rewards_by_color"]["yellow"], ["灿烂超能纤维"])
        self.assertEqual(moved["rewards_by_color"]["red"], [])

    def test_upgrade_discards_old_rotations_only(self):
        from skill_presets import reset_old_skills
        from role_skills import CLASS_BY_NAME
        common = self.root / "skill_groups.json"
        common.write_text("{}", encoding="utf-8")
        extra = self.path.parent / "角色.preset.json"
        extra.write_text("{}", encoding="utf-8")
        for file in ("wavegate_filter.json", "ui_config.json", "skillbar.json"):
            (self.root / file).write_text("{}", encoding="utf-8")
        self.assertEqual(set(reset_old_skills(self.root, CLASS_BY_NAME)), {common.name, self.path.name})
        model = skills.SkillModel(self.path)
        self.assertFalse(model.group_names())
        self.assertFalse(model.cfg["loop"]["attack_cycle"])
        model.cfg["new"] = {"steps": [{"key": "Q"}]}
        model.cfg["loop"]["attack_cycle"] = ["new"]
        self.assertTrue(model.save())
        self.assertEqual(reset_old_skills(self.root, CLASS_BY_NAME), [])
        self.assertEqual(sg.load_config(self.path)["loop"]["attack_cycle"], ["new"])
        self.assertTrue(extra.exists())
        for file in ("wavegate_filter.json", "ui_config.json", "skillbar.json"):
            self.assertEqual((self.root / file).read_text(), "{}")

    def test_group_strip_and_opening(self):
        model = skills.SkillModel(self.path)
        model.cfg["other"] = {"steps": [{"key": "D"}]}
        editor = skills.SkillGroupEditor(model)
        order = skills.SkillOrderEditor(model)
        editor.resize(460, 800)
        order.resize(540, 400)
        editor.show()
        order.show()
        self.app.processEvents()
        self.assertFalse(order.chk_buff.isChecked())
        self.assertTrue(order.cb_buff.isEnabled())
        order.cb_buff.setCurrentIndex(1)
        target = order.cb_buff.currentData()
        self.assertFalse(model.cfg["open_buff"]["enabled"])
        self.assertTrue(model.save())
        model.load()
        self.assertEqual(order.cb_buff.currentData(), target)
        self.assertFalse(order.chk_buff.isChecked())
        self.assertIsNone(sg.GroupRunner(None, sg.load_config(self.path)).open_buff_name())
        order.add_button.click()
        self.app.processEvents()
        self.assertTrue(order.chooser.isVisible())
        order.chooser.search.setText("other")
        self.assertTrue(order.chooser.cards["burst"].isHidden())
        order.chooser.cards["other"].click()
        order.chooser.cards["other"].click()
        self.app.processEvents()
        strip = order.attack_list
        lib = editor.group_list
        lib.drag_row = next(i for i in range(lib.count()) if lib.item(i).text() == "burst")
        event = Mock()
        event.source.return_value = lib
        event.position.return_value.toPoint.return_value = strip.visualItemRect(strip.item(1)).bottomRight()
        strip.dropEvent(event)
        self.assertEqual(model.cfg["loop"]["attack_cycle"], ["burst","other","burst","other"])
        self.assertEqual(lib.count(), 2)
        self.app.processEvents()
        strip.drag_row = 3
        event.source.return_value = strip
        event.position.return_value.toPoint.return_value = strip.visualItemRect(strip.item(0)).topLeft()
        strip.dropEvent(event)
        self.assertEqual(model.cfg["loop"]["attack_cycle"], ["other","burst","other","burst"])
        editor.close()
        order.close()

    def test_reward_drop_never_nests(self):
        from tools.ui.gate_filter_panel import gate_icon
        panel = GateFilterPanel(self.root / "filter.json")
        panel.resize(620, 490)
        panel.show()
        tree = panel.tree
        tree.collapseAll()
        group = panel._groups["blue"]
        group.setExpanded(True)
        tree.scrollToItem(group.child(2))
        self.app.processEvents()
        for color in panel._groups:
            self.assertFalse(gate_icon(color).isNull())
        source, target = group.child(0), group.child(2)
        tree._dragged = source
        event = Mock()
        event.source.return_value = tree
        event.position.return_value.toPoint.return_value = tree.visualItemRect(target).center()
        tree.dragMoveEvent(event)
        tree.dropEvent(event)
        self.assertIs(group.child(2), source)
        self.assertEqual(target.childCount(), 0)
        self.assertEqual(source.childCount(), 0)
        self.assertIs(source.parent(), group)
        tree._dragged = panel._groups["green"].child(0)
        tree.dropEvent(event)
        event.ignore.assert_called()
        self.assertEqual(group.childCount(), 5)
        self.assertEqual(panel._groups["green"].childCount(), 7)
        panel.close()
