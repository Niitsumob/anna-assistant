"""发布之前的检查、更新清单。不打包，不联网。"""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import release as R  # noqa: E402

KEY = R.Ed25519PrivateKey.generate()        # 只在测试里用，每次现生成
PUBLIC = KEY.public_key().public_bytes_raw().hex()
SAME = {"URL": "https://license.test"}


class Checks(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.multiple(R.cloud, URL="https://license.test", VERIFY="aa", RELEASE_KEY="bb", from_source=lambda: False))
        self.enterContext(mock.patch.object(R.update, "UPDATE_KEY", PUBLIC))
        self.enterContext(mock.patch.object(R, "notes", return_value=("标题", "正文")))

    def test_ready(self):
        self.assertEqual(R.check("v1.2.3", "v1.2.3"), ("标题", "正文"))

    def test_not_ready(self):
        for version, tag, change, words in (("开发版", "", SAME, "不能发布"), ("v1.2.3", "v1.2.4", SAME, "对不上"), ("v1.2.3", "", {"URL": ""}, "还没填"),
                                            ("v1.2.3", "", {"URL": "http://127.0.0.1"}, "还没填"), ("v1.2.3", "", {"RELEASE_KEY": ""}, "还没填"),
                                            ("v1.2.3", "", {"from_source": lambda: True}, "源码")):
            with self.subTest(words=words, change=change), mock.patch.multiple(R.cloud, **change), self.assertRaisesRegex(SystemExit, words):
                R.check(version, tag)

    def test_update_key_must_be_filled_in(self):
        for value in ("待填写", "", "0" * 63, PUBLIC.upper() + "\n"):
            with mock.patch.object(R.update, "UPDATE_KEY", value), self.assertRaisesRegex(SystemExit, "UPDATE_KEY 还没填"):
                R.check("v1.2.3")


class Signing(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(R.update, "UPDATE_KEY", PUBLIC))
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, data in (("anna-assistant-v1.2.3.zip", b"full"), ("anna-v1.2.3-abc.annapatch", b"small")):
            (self.out / name).write_bytes(data)

    def test_the_key(self):
        with mock.patch.dict(os.environ, {R.KEY_ENV: KEY.private_bytes_raw().hex() + "\n"}):
            self.assertEqual(R.signing_key().private_bytes_raw(), KEY.private_bytes_raw())
            self.assertNotIn(R.KEY_ENV, os.environ)                             # 打包的程序看不到
        other = R.Ed25519PrivateKey.generate().private_bytes_raw().hex()
        for value, words in (("", "没有签更新清单的私钥"), ("乱写", "内容不对"), ("ab", "内容不对"), (other, "不是一对")):
            with mock.patch.dict(os.environ, {R.KEY_ENV: value}), self.assertRaisesRegex(SystemExit, words) as caught:
                R.signing_key()
            self.assertNotIn(other, str(caught.exception))

    def test_new_key(self):
        path = self.out / "新.key"
        public = R.new_key(path)
        text = path.read_text(encoding="ascii")
        with mock.patch.object(R.update, "UPDATE_KEY", public), mock.patch.dict(os.environ, {R.KEY_ENV: text}):
            R.signing_key()
        with self.assertRaisesRegex(SystemExit, "已经有了"):
            R.new_key(path)
        self.assertEqual(path.read_text(encoding="ascii"), text)
        with self.assertRaisesRegex(SystemExit, "不要放在仓库里"):
            R.new_key(ROOT / "x.key")

    def test_the_app_accepts_the_manifest(self):
        files = R.sign(self.out, KEY, "v1.2.3")
        self.assertEqual([path.name for path in files], ["anna-assistant-v1.2.3.zip", "anna-v1.2.3-abc.annapatch", "manifest.json", "manifest.sig"])
        base = "https://github.com/Niitsumob/anna-assistant/releases/download/v1.2.3/"
        online = {base + path.name: path.read_bytes() for path in files}
        online[R.update.CHECK_URLS[0].format(repo=R.update.REPO)] = json.dumps(
            {"body": "说明", "assets": [{"name": path.name, "browser_download_url": base + path.name} for path in files]}).encode()
        for runtime, name, data in (("abc", "anna-v1.2.3-abc.annapatch", b"small"), ("", "anna-assistant-v1.2.3.zip", b"full")):
            found = R.update.check("v1.2.2", runtime, open_url=lambda url, _seconds: io.BytesIO(online[url]))
            self.assertEqual(found, R.update.Release("v1.2.3", "说明", "", base + name, len(data), hashlib.sha256(data).hexdigest()))

    def test_wrong_packages(self):
        with self.assertRaisesRegex(SystemExit, "文件名不对"):                   # 包是别的版本的
            R.sign(self.out, KEY, "v1.2.4")
        (self.out / "多的.zip").write_bytes(b"")
        with self.assertRaisesRegex(SystemExit, "正好有一个"):
            R.sign(self.out, KEY, "v1.2.3")
        for path in self.out.iterdir():
            path.unlink()
        with self.assertRaisesRegex(SystemExit, "没有"):
            R.sign(self.out, KEY, "v1.2.3")

    def test_publish(self):
        ran = []

        def run(command, **_more):
            self.assertNotIn(R.KEY_ENV, os.environ)
            ran.append(command)
        (self.out / "out").mkdir()
        for path in [*self.out.glob("anna-*")]:
            path.rename(self.out / "out" / path.name)
        env = {R.KEY_ENV: KEY.private_bytes_raw().hex()}
        with mock.patch.multiple(R, ROOT=self.out, VERSION="v1.2.3", check=lambda tag: ("标题", "正文")), mock.patch.object(R.sys, "argv", ["release.py"]), \
                mock.patch.dict(os.environ, env), mock.patch.object(R.subprocess, "run", run):
            with mock.patch.object(R, "server_ready", side_effect=SystemExit("没放核心")), self.assertRaisesRegex(SystemExit, "没放核心"):
                R.main()
            self.assertEqual(ran, [])                                           # 服务器没准备好就不打包
            os.environ.update(env)
            with mock.patch.object(R, "server_ready"):
                self.assertEqual(R.main(), 0)
        self.assertEqual((len(ran), ran[1][:4]), (2, ["gh", "release", "create", "v1.2.3"]))
        self.assertEqual([Path(name).name for name in ran[1][4:8]], ["anna-assistant-v1.2.3.zip", "anna-v1.2.3-abc.annapatch", "manifest.json", "manifest.sig"])
        with mock.patch.multiple(R, check=lambda tag: ("标题", "正文")), mock.patch.object(R.sys, "argv", ["release.py"]), \
                mock.patch.dict(os.environ, {R.KEY_ENV: ""}), mock.patch.object(R.subprocess, "run", run), self.assertRaises(SystemExit):
            R.main()
        self.assertEqual(len(ran), 2)                                           # 没有私钥就不打包也不发布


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
