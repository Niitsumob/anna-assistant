import os
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import numpy as np
import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
from image_io import read_image, write_image
from tools.ui import app
from tools.ui.reward_summary import totals
from tools.ui.runner import Job, QueueRunner


class PathTest(unittest.TestCase):
    def test_chinese_spaces_and_alpha(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "中文 路径 [测试] #①"
        file = folder / "复活 按钮.png"
        img = np.arange(8 * 8 * 4, dtype=np.uint8).reshape(8, 8, 4)
        self.assertTrue(write_image(file, img))
        np.testing.assert_array_equal(img, read_image(file, cv2.IMREAD_UNCHANGED))
        np.testing.assert_array_equal(img[:, :, :3], read_image(file))
        file.write_bytes(b"")
        with self.assertLogs("image_io", "WARNING") as logs:
            self.assertIsNone(read_image(file))
            self.assertIsNone(read_image(file))
        self.assertEqual(len(logs.output), 1)


class SidebarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = Mock()
        self.host.style.return_value = self.qt.style()
        self.card = app.MainWindow._build_log_card(self.host)
        self.card.resize(344, 390)
        self.card.show()
        self.qt.processEvents()
        self.addCleanup(self.card.close)

    def test_click_and_wrap(self):
        view = self.host.log
        view.append_line("长日志 " + "A"*240)
        self.qt.processEvents()
        QTest.mouseClick(view.viewport(), Qt.LeftButton)
        QTest.mouseClick(self.card, Qt.LeftButton)
        self.assertTrue(view.isVisible())
        self.assertFalse(view.horizontalScrollBar().isVisible())
        self.assertGreater(view.document().firstBlock().layout().lineCount(), 1)

    def test_distinct_duplicate_roles_and_unknown(self):
        panel = self.host.reward_summary
        for slot in (1, 2):
            data = dict(slot=slot, role="塞特", run=slot)
            panel.receive(dict(kind="start", **data))
            panel.receive(dict(kind="claim", item=dict(reward="PNA成长激活剂", color="green", qty=100), **data))
            panel.receive(dict(kind="clear", **data))
        panel.receive(dict(kind="claim", item=dict(reward="", qty=None), **data))
        self.assertEqual(panel.selector.count(), 3)
        self.assertIn("领奖 3 次", panel.summary.text())
        self.assertEqual(totals(panel.items[1]+panel.items[2])[("PNA成长激活剂", True)], 200)
        self.assertEqual(totals(panel.items[2])[("未识别奖励", False)], 1)
        panel.selector.setCurrentIndex(1)
        self.assertIn("通关 1 趟", panel.summary.text())
        self.assertIn("领奖 1 次", panel.summary.text())
        panel.reset()
        self.assertEqual(panel.selector.count(), 1)
        self.assertFalse(panel.items)

    def test_same_reward_different_gates(self):
        result = totals([dict(reward="普通强化燃料", color=color, qty=qty)
                         for color, qty in [("green", 5), ("yellow", 30), ("", None)]])
        self.assertEqual(result[("普通强化燃料", True)], 35)
        self.assertEqual(result[("普通强化燃料", False)], 1)

    def test_reward_stream_not_in_debug_log(self):
        job = Job("farm", "波动门", "farm_rotate.py", [])
        runner = QueueRunner([job])
        events, logs = [], []
        runner.reward.connect(events.append)
        runner.log.connect(logs.append)
        from io import StringIO
        proc = Mock(returncode=0)
        proc.stdout = StringIO('@anna-reward {"kind":"start","slot":1,"role":"塞特","run":1}\n[奖励] 原样保留\n')
        with patch.object(job, "command", return_value=["python"]), patch(
                "tools.ui.runner.subprocess.Popen", return_value=proc):
            self.assertTrue(runner._run_one(job))
        self.assertEqual(len(events), 1)
        self.assertEqual(logs, ["[奖励] 原样保留"])
