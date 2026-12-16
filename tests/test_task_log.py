"""任务日志持久化、滚动和写入失败时的回退。"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.ui import runner


class TaskLogTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(runner, "user_root", return_value=self.root))

    def test_real_subprocess_output_and_failure(self):
        task = runner.Job("test", "模拟切号", "test.py", [])
        queue = runner.QueueRunner([task], version="test-version")
        messages = []
        queue.log.connect(messages.append)
        cmd = [sys.executable, "-c", "print('\\x1b[94m结算页 F3\\x1b[0m'); exit(2)"]
        with patch.object(runner.Job, "command", return_value=cmd):
            queue.run()
        log = (self.root / "poc/out/运行日志.log").read_text(encoding="utf-8")
        self.assertIn("test-version", log)
        self.assertIn("模拟切号", log)
        self.assertIn("[退出码 2]", log)
        self.assertIn("结算页 F3", log)
        self.assertIn("有任务未完成", log)
        self.assertNotIn("\x1b", log)
        self.assertTrue(any("\x1b" in line for line in messages))
        for line in log.splitlines():
            self.assertRegex(line, r"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\]")

    def test_rotation(self):
        log = runner.TaskLog(self.root)
        self.addCleanup(log.close)
        log.maxBytes = 120
        for i in range(24):
            log.write_line(f"第 {i} 次回城，确认画面")
        self.assertEqual({p.name for p in self.root.iterdir()},
                         {"运行日志.log", "运行日志.log.1", "运行日志.log.2"})
        text = (self.root / "运行日志.log").read_text(encoding="utf-8")
        self.assertIn("第 23 次", text)
        self.assertNotIn("第 0 次", text)

    def test_disk_error_does_not_stop_ui_logs(self):
        queue = runner.QueueRunner([])
        messages = []
        queue.log.connect(messages.append)
        queue._file_log = runner.TaskLog(self.root)
        with patch.object(queue._file_log, "shouldRollover", side_effect=OSError):
            queue._report("第一次")
            queue._report("第二次")
        self.assertIsNone(queue._file_log)
        self.assertEqual(messages, ["第一次", "[警告] 日志写入失败，后续仅显示在窗口中", "第二次"])
