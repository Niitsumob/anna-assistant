"""离线验证正向角色勾选、技能属性和释放顺序菜单。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tools.ui import characters, skills


class EditorInteractions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "塞特.json"
        self.keys = list(skills.icons(skills.CLASS_BY_NAME["塞特"]))
        self.path.write_text(json.dumps({
            "alpha": {"steps": [{"key": self.keys[0], "dir": "UP"}, self.keys[0]]},
            "beta": {"steps": [self.keys[0]]},
            "loop": {"attack_cycle": ["alpha", "beta", "alpha"]},
        }), encoding="utf8")
        self.model = skills.SkillModel(self.path)

    def test_positive_picker(self):
        picker = characters.CharacterPicker(["白"])
        picker.resize(720, 400)
        picker.show()
        self.addCleanup(picker.close)
        self.app.processEvents()
        row = picker._rows["白"]
        self.assertFalse(row.isChecked())
        focus = []
        picker.focusRequested.connect(focus.append)
        QTest.mouseClick(row, Qt.LeftButton, pos=row.avatar.geometry().center())
        self.assertEqual(focus, ["白"])
        self.assertEqual(picker.value(), ["白"])
        QTest.mouseClick(row, Qt.LeftButton, pos=row.lbl_name.geometry().center())
        self.assertEqual(picker.value(), [])
        QTest.mouseClick(row.check, Qt.LeftButton)
        self.assertEqual(picker.value(), ["白"])
        picker._set_all(False)
        self.assertFalse(picker.has_selection())
        picker._invert()
        self.assertEqual(picker.extra_options(), {"skip": []})

    def test_order_menu(self):
        order = skills.SkillOrderEditor(self.model)
        order.resize(720, 400)
        order.show()
        self.addCleanup(order.close)
        self.app.processEvents()
        strip = order.attack_list
        strip.setCurrentRow(0)
        def pick_first():
            menu = self.app.activePopupWidget()
            menu.actions()[0].trigger()
            menu.close()

        QTimer.singleShot(0, pick_first)
        strip.customContextMenuRequested.emit(strip.visualItemRect(strip.item(2)).center())
        self.assertEqual(self.model.cfg["loop"]["attack_cycle"], ["alpha", "beta"])
        self.assertIn("alpha", self.model.group_names())
        QTimer.singleShot(0, pick_first)
        strip.customContextMenuRequested.emit(QPoint(strip.viewport().width()-4, 10))
        self.assertTrue(order.chooser.isVisible())
        order.chooser.cards["beta"].click()
        self.assertEqual(self.model.cfg["loop"]["attack_cycle"], ["alpha", "beta", "beta"])
        self.assertTrue(self.model.save())
        self.assertEqual(skills.SkillModel(self.path).cfg["loop"]["attack_cycle"], ["alpha", "beta", "beta"])

    def test_properties(self):
        editor = skills.SkillGroupEditor(self.model)
        editor._select("alpha")
        editor.step_list.setCurrentRow(0)
        key = self.keys[0]
        before = json.dumps(self.model.cfg)
        def edit(accept):
            dialog = self.app.activeModalWidget()
            dialog.casts.button(2).click()
            dialog.speed.button(3).click()
            dialog.direction.button(2).click()
            dialog.accept() if accept else dialog.reject()
        QTimer.singleShot(0, lambda: edit(False))
        editor._edit_step()
        self.assertEqual(json.dumps(self.model.cfg), before)
        QTimer.singleShot(0, lambda: edit(True))
        editor._edit_step()
        cfg = self.model.cfg
        self.assertEqual(cfg["alpha"]["steps"][0]["casts"], 3)
        self.assertNotIn("casts", cfg["alpha"]["steps"][1])
        self.assertEqual(cfg["_speeds"][key], 3)
        self.assertEqual(cfg["alpha"]["steps"][0]["dir"], "DOWN")
        self.assertNotIn("dir", cfg["alpha"]["steps"][1])
        editor._select("beta")
        self.assertNotIn("连按", editor.step_list.item(0).toolTip())
        self.assertTrue(self.model.save())
        self.assertTrue(self.model.switch_to(self.path.with_name("白.json"), ask=False))
        self.assertNotIn("alpha", self.model.cfg)
        self.assertTrue(self.model.switch_to(self.path, ask=False))
        self.assertEqual(skills.presets.casts(self.model.cfg["alpha"]["steps"][0]), 3)

    def test_custom_casts(self):
        editor = skills.SkillGroupEditor(self.model)
        editor._select("alpha")
        editor.step_list.setCurrentRow(0)
        key = self.keys[0]

        def edit_count():
            dialog = self.app.activeModalWidget()
            dialog.casts.button(2).click()
            dialog.custom_count.setValue(10)
            dialog.accept()

        QTimer.singleShot(0, edit_count)
        editor._edit_step()
        step = self.model.cfg["alpha"]["steps"][0]
        self.assertEqual(step["casts"], 10)
        dialog = skills.StepDialog(editor, step, character="塞特", cfg=self.model.cfg)
        self.assertEqual(dialog.casts.checkedId(), 2)
        self.assertEqual(dialog.custom_count.value(), 10)
        editor._append(key)
        self.assertNotIn("casts", self.model.cfg["alpha"]["steps"][-1])
        editor._place_skill(self.keys[1], 0, True)
        self.assertNotIn("casts", self.model.cfg["alpha"]["steps"][0])

    def test_drop_targets_after_refresh(self):
        editor = skills.SkillGroupEditor(self.model)
        editor.tabs.setCurrentIndex(1)
        editor.speed.refresh()
        for grid in editor.speed.bins[:5] + [editor.step_list]:
            self.assertTrue(grid.viewport().acceptDrops())
        self.assertFalse(editor.speed.bins[5].viewport().acceptDrops())

    def test_drop_and_batch(self):
        editor = skills.SkillGroupEditor(self.model)
        editor._select("alpha")
        steps = editor.step_list
        steps.doItemsLayout()
        rect = steps.visualItemRect(steps.item(0))
        self.assertEqual(steps._placement(rect.center(), True)[:2], (0, True))
        self.assertFalse(steps._placement(rect.center(), False)[1])
        self.assertEqual(steps._placement(rect.topRight(), True)[:2], (1, False))
        steps.placed.emit(self.keys[1], 0, True)
        steps.placed.emit(self.keys[2], 1, False)
        group = self.model.cfg["alpha"]["steps"]
        self.assertEqual(group[0], {"key": self.keys[1], "dir": "UP"})
        self.assertEqual([s["key"] for s in group], [self.keys[1], self.keys[2], self.keys[0]])
        editor.speed.assign(self.keys[1:3], 2)
        self.assertEqual(self.model.cfg["_speeds"], dict.fromkeys(self.keys[1:3], 2))
