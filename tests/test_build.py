"""运行环境的编号：环境没变就不能变，不然用户每次都要下完整包。不真的打包。"""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import build as B  # noqa: E402


class RuntimeId(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name)
        for name, text in (("some.dll", "一"), ("numpy-1.dist-info/RECORD", "甲"), ("numpy-1.dist-info/METADATA", "1"), ("anna/x.png", "图")):
            self.write(name, text)
        self.pack("时间一")
        self.first = B.runtime_id(self.app)

    def write(self, name, text):
        path = self.app / "_internal" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def pack(self, comment, text="码"):
        with zipfile.ZipFile(self.app / "_internal/base_library.zip", "w") as archive:
            archive.writestr("os.pyc", text)
            archive.comment = comment.encode()

    def test_not_changed(self):
        for change in (lambda: self.write("numpy-1.dist-info/RECORD", "乙"), lambda: self.write("anna/x.png", "新图"), lambda: self.pack("时间二")):
            change()
            self.assertEqual(B.runtime_id(self.app), self.first)

    def test_changed(self):
        for change in (lambda: self.write("some.dll", "二"), lambda: self.write("new.dll", ""), lambda: self.pack("时间一", "新码"),
                       lambda: self.write("numpy-1.dist-info/METADATA", "2"), lambda: self.write("other/RECORD", "乙")):
            before = B.runtime_id(self.app)
            change()
            self.assertNotEqual(B.runtime_id(self.app), before)

    def test_goes_on_from_the_old_number(self):
        with mock.patch.object(B, "SAME_AS", {self.first: "old"}):
            self.assertEqual(B.runtime_id(self.app), "old")
            self.write("some.dll", "二")
            self.assertNotEqual(B.runtime_id(self.app), "old")


if __name__ == "__main__":
    unittest.main()
