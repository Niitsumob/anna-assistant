"""从技能栏录入到 Windows 发键参数，拦截真实输入。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication
import keys
import skill_groups as sg
import skill_recognizer as sr
from tools.ui.skillbar_page import SkillBarCanvas, _qt_key_to_name


class Numpad(unittest.TestCase):
    def test_numlock_uses_plain_scan_for_press_and_release(self):
        events = []

        def capture(count, ptr, size):
            key = ptr._obj.ki
            events.append((key.wVk, key.wScan, key.dwFlags))
            return 1

        with patch.object(keys, "ensure_focus"), patch.object(keys, "_SendInput", side_effect=capture):
            self.assertTrue(keys.tap("NUMLOCK", hold_ms=0))
            self.assertTrue(keys.up(0x90))
            self.assertTrue(keys.tap("NUMPAD_DIV", hold_ms=0))
        self.assertEqual(events, [(0, 0x45, 8), (0, 0x45, 10), (0, 0x45, 10),
                                  (0x6F, 0x35, 1), (0x6F, 0x35, 3)])

    def test_binding_to_input(self):
        labels = [_qt_key_to_name(QKeyEvent(QEvent.KeyPress, Qt.Key_0 + i,
                                            Qt.KeypadModifier)) for i in range(10)]
        self.assertEqual(labels, [f"NUM{i}" for i in range(10)])
        runner = sg.GroupRunner(None, {})
        bar = runner.bar = sg.SkillBar(None, "BEAST")
        bar.valid = True
        events = []

        def capture(count, ptr, size):
            key = ptr._obj.ki
            events.append((key.wVk, key.wScan, key.dwFlags))
            return 1

        with tempfile.TemporaryDirectory() as tmp, patch.object(sr, "TOP_KEYS"), patch.object(
                sr, "BOT_KEYS"), patch.object(bar, "sample"), patch.object(runner, "wait"), patch.object(
                keys, "ensure_focus"), patch.object(keys, "_SendInput", side_effect=capture):
            sr.TOP_KEYS = [""] * 11
            sr.BOT_KEYS = [""] * 12
            path = sr.save_binding(["Q"] * 11, ["A", "S"] + labels, Path(tmp) / "skillbar.json")
            self.assertEqual(sr.load_binding(path)["bottom"][2:], labels)
            for i, scan in enumerate([0x52, 0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49]):
                slot = ("bottom", i + 2)
                bar.slots["skill"] = slot
                bar.bright[slot] = True
                self.assertEqual(runner._press({"key": "skill"}, 0), 1)
                self.assertEqual(events[-2:], [(0x60 + i, scan, 0),
                                               (0x60 + i, scan, keys.KEYEVENTF_KEYUP)])
                main = _qt_key_to_name(QKeyEvent(QEvent.KeyPress, Qt.Key_0 + i, Qt.NoModifier))
                self.assertEqual(keys._vk(main), 0x30 + i)

    def test_keypad_navigation(self):
        app = QApplication.instance() or QApplication([])
        canvas = SkillBarCanvas()
        canvas.selected = ("bottom", 0)
        labels = []
        canvas.keyTyped.connect(labels.append)
        for key in (Qt.Key_Insert, Qt.Key_End, Qt.Key_Down, Qt.Key_PageDown,
                    Qt.Key_Left, Qt.Key_Clear, Qt.Key_Right, Qt.Key_Home,
                    Qt.Key_Up, Qt.Key_PageUp, Qt.Key_Delete):
            app.sendEvent(canvas, QKeyEvent(QEvent.KeyPress, key, Qt.KeypadModifier))
        for key in (Qt.Key_Up, Qt.Key_Delete):
            app.sendEvent(canvas, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
        self.assertEqual(labels, [f"NUM{i}" for i in range(10)] + ["NUM.", "UP", ""])

    def test_operators(self):
        for key, vk in [(Qt.Key_Plus, 0x6B), (Qt.Key_Minus, 0x6D), (Qt.Key_Period, 0x6E),
                        (Qt.Key_Asterisk, 0x6A), (Qt.Key_Slash, 0x6F)]:
            label = _qt_key_to_name(QKeyEvent(QEvent.KeyPress, key, Qt.KeypadModifier))
            self.assertEqual(keys._vk(label), vk)
            self.assertEqual(vk in keys._EXTENDED, vk == 0x6F)
