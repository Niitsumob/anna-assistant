"""发布之前的检查。不打包，不联网。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import release as R  # noqa: E402

SAME = {"URL": "https://license.test"}


class Checks(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.multiple(R.cloud, URL="https://license.test", VERIFY="aa", RELEASE_KEY="bb", from_source=lambda: False))
        self.enterContext(mock.patch.object(R, "notes", return_value=("标题", "正文")))

    def test_ready(self):
        self.assertEqual(R.check("v1.2.3", "v1.2.3"), ("标题", "正文"))

    def test_not_ready(self):
        for version, tag, change, words in (("开发版", "", SAME, "不能发布"), ("v1.2.3", "v1.2.4", SAME, "对不上"), ("v1.2.3", "", {"URL": ""}, "还没填"),
                                            ("v1.2.3", "", {"URL": "http://127.0.0.1"}, "还没填"), ("v1.2.3", "", {"RELEASE_KEY": ""}, "还没填"),
                                            ("v1.2.3", "", {"from_source": lambda: True}, "源码")):
            with self.subTest(words=words, change=change), mock.patch.multiple(R.cloud, **change), self.assertRaisesRegex(SystemExit, words):
                R.check(version, tag)


class Server(unittest.TestCase):
    def ask(self, result):
        with mock.patch.object(R.cloud, "fetch", side_effect=result):
            R.server_ready()

    def test_has_the_core(self):
        self.ask(R.cloud.NotActivated("x"))

    def test_not_yet(self):
        for problem in (R.cloud.Refused("已经停用"), R.cloud.Offline("连不上")):
            with self.assertRaisesRegex(SystemExit, str(problem)):
                self.ask(problem)
        with self.assertRaisesRegex(SystemExit, "不对劲"):
            self.ask([b"core"])


class Notes(unittest.TestCase):
    def test_title_and_body(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "v1.2.3.md"
            for text in ("", "只有标题\n"):
                path.write_text(text, encoding="utf-8")
                self.assertRaises(SystemExit, R.notes, "v1.2.3", Path(folder))
            path.write_text("# 修好了\n\n第一句。\n第二句。\n", encoding="utf-8")
            self.assertEqual(R.notes("v1.2.3", Path(folder)), ("v1.2.3 · 修好了", "第一句。\n第二句。\n"))
            self.assertRaises(SystemExit, R.notes, "v9.9.9", Path(folder))


if __name__ == "__main__":
    unittest.main()
