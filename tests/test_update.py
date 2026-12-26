import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import update as U  # noqa: E402

PACKAGE = {"安娜小助手.exe": "新程序", "_internal/anna/data/a.txt": "新图", "_internal/anna/运行环境.txt": "abc", "_internal/base.dll": "新库"}


class Reply(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))} if headers is None else headers


def package(files=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in (PACKAGE if files is None else files).items():
            archive.writestr(name, text)
    return buffer.getvalue()


class Check(unittest.TestCase):
    def test_newer(self):
        for latest, current, answer in (("v1.0.1", "v1.0.0", True), ("v1.0.0", "v1.0.0", False), ("v1.0", "v1.0.0", False), ("v2", "v1.9.9", True),
                                        ("v1.10", "v1.9", True), ("v1.0.0.1", "v1.0", True), ("v1.9", "v2", False), ("乱写", "v1", False), ("v1", "开发版", False), ("v1", "v1.0.1", False)):
            self.assertEqual(U.newer(latest, current), answer, (latest, current))
        self.assertEqual((U.numbers("v1.2.3-beta"), U.numbers(""), U.numbers(None)), ((1, 2, 3), (), ()))

    def test_which_package(self):
        assets = [{"name": "anna-v3-abc.annapatch"}, {"name": "说明.txt"}, {"name": "安娜小助手-v3.ZIP"}, "乱的"]
        self.assertEqual(U.pick(assets, "abc")["name"], "anna-v3-abc.annapatch")
        self.assertEqual(U.pick(assets, "bc")["name"], "安娜小助手-v3.ZIP")
        self.assertEqual(U.pick(assets, "")["name"], "安娜小助手-v3.ZIP")
        self.assertEqual((U.pick(assets[:2], "x"), U.pick(None, "x")), ({}, {}))

    def check(self, *replies, current="v2.0.9", runtime=""):
        """依次这样回答。返回 (结果, 问过哪些地址)。"""
        left, asked = list(replies), []

        def open_url(url, _seconds):
            asked.append(url)
            reply = left.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Reply(reply if isinstance(reply, bytes) else json.dumps(reply).encode())
        return U.check(current, runtime, open_url=open_url), asked

    def test_check(self):
        from tools import sign_update
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key = Ed25519PrivateKey.generate()
        self.enterContext(unittest.mock.patch.object(U.manifest,"UPDATE_KEY",key.public_key().public_bytes_raw().hex()))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        packages = [root/"anna-assistant-v3.0.0.zip", root/"anna-v3.0.0-1234567890.annapatch"]
        for p in packages:
            p.write_bytes(p.name.encode())
        tag = {"tag_name":"v3.0.0","assets":[{"name":"wrong.zip","browser_download_url":"http://wrong"}]}
        raw,sig = [p.read_bytes() for p in sign_update.sign(root,"v3.0.0","说明",packages,key)]
        for runtime,index in [("",0),("1234567890",1)]:
            item,asked = self.check(tag,raw,sig,runtime=runtime)
            self.assertEqual(item.url,U.manifest.prefix("v3.0.0")+packages[index].name)
            self.assertEqual(item.sha256,hashlib.sha256(packages[index].read_bytes()).hexdigest())
            self.assertEqual(len(asked),3)
        doc=json.loads(raw)
        del doc["assets"][0]["sha256"]
        missing=json.dumps(doc).encode()
        for data,signature in [(raw,b"x"*64),(missing,key.sign(missing)),(raw+b" ",sig)]:
            with self.assertRaises(U.Failed):
                self.check(tag,data,signature)
        self.assertEqual(self.check(b"<html>",{"tag_name":"v2.0.9"})[0],None)
        with self.assertRaisesRegex(U.Failed, "连不上更新服务器（TimeoutError）"):
            self.check({}, TimeoutError())
        with self.assertRaisesRegex(U.Failed, "开发版"):
            self.check(current="开发版")


class InFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name) / "安娜 小助手"
        self.put({"安娜小助手.exe": "旧程序", "_internal/anna/data/a.txt": "旧图", "_internal/anna/data/删掉的.txt": "旧", "_internal/base.dll": "旧库",
                  "_internal/别的.dll": "没变", "用户数据/设置.json": "我的"})

    def put(self, files, root=None):
        for name, text in files.items():
            path = (root or self.app) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def files(self):
        return {path.relative_to(self.app).as_posix(): path.read_text(encoding="utf-8") for path in self.app.rglob("*") if path.is_file()
                and U.WORK not in path.parts}


class Download(InFolder):
    def download(self, *replies, release=None, seconds=0.0):
        left, self.asked, self.reports = list(replies), [], []
        now = [0.0]

        def clock():
            now[0] += seconds
            return now[0]

        def open_url(url, _seconds):
            self.asked.append(url)
            reply = left.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, Reply) else Reply(reply)
        if release is None:
            data = next(x for x in reversed(replies) if isinstance(x,(bytes,Reply)))
            data = data.getvalue() if isinstance(data,Reply) else data
            release = U.Release("v3","","","http://x/a.zip",len(data),hashlib.sha256(data).hexdigest())
        return U.download(release,self.app,lambda *at: self.reports.append(at),open_url=open_url,clock=clock)

    def test_unsafe(self):
        with self.assertRaises(U.Failed):
            self.download(package(),release=U.Release("v3","","","url",1))
        for name in ("../outside","C:/bad","/bad","_internal/../bad","_internal/a:stream","_internal/con","_internal/\\bad"):
            with self.subTest(name=name),self.assertRaises(U.Failed):
                self.download(package({**PACKAGE,name:"bad"}))
        self.assertFalse((self.app / "outside").exists())

    def test_good(self):
        data = package()
        fresh = self.download(data, release=U.Release("v3", "", "", "http://x/a.zip", len(data), hashlib.sha256(data).hexdigest().upper()))
        self.assertEqual(fresh, self.app / "更新临时/新")
        self.assertEqual((fresh / "_internal/base.dll").read_text(encoding="utf-8"), "新库")
        self.assertEqual((self.asked, self.reports), (["http://x/a.zip"], [(len(data), len(data))]))
        self.assertFalse((self.app / "更新临时/包.zip").exists())

    def test_falls_back_to_mirrors(self):
        data = package()
        self.download(OSError("断了"), Reply(data[:-5], {"Content-Length": str(len(data))}), data)
        self.assertEqual(self.asked, ["http://x/a.zip", "https://gh-proxy.com/http://x/a.zip", "https://ghproxy.net/http://x/a.zip"])

    def test_tampered_package_is_refused(self):
        data = package()
        with self.assertRaisesRegex(U.Failed, "校验值对不上"):
            self.download(data, data, data, data, release=U.Release("v3", "", "", "http://x/a.zip", len(data), "0" * 64))
        self.assertFalse((self.app / U.WORK).exists())
        with self.assertRaisesRegex(U.Failed, "没下全"):
            self.download(data, data, data, data, release=U.Release("v3", "", "", "http://x/a.zip", len(data) + 1, hashlib.sha256(data).hexdigest()))

    def test_slow_direct_link(self):
        data = package()
        self.download(data, data, seconds=7.0)                                  # 直连慢，换镜像
        self.assertEqual(len(self.asked), 2)
        self.download(data, OSError(), OSError(), data, seconds=7.0)            # 镜像都不通，慢也认了
        self.assertEqual(self.asked[-1], "http://x/a.zip")

    def test_long_but_fast_download_is_not_dropped(self):
        with unittest.mock.patch.object(U, "SLOW_SPEED", 1):
            self.download(package(), seconds=7.0)
        self.assertEqual(len(self.asked), 1)

    def test_server_does_not_say_the_size(self):
        data = package()
        self.download(Reply(data, {}))
        self.assertEqual(self.reports, [(len(data), len(data))])
        self.download(Reply(data[:-5], {}), Reply(data, {}), release=U.Release("v3", "", "", "http://x/a.zip", len(data),hashlib.sha256(data).hexdigest()))
        self.assertEqual((len(self.asked), self.reports[-1]), (2, (len(data), len(data))))

    def test_wrong_packages(self):
        for data, why in ((b"no", "打不开"), (package({"readme": ""}), "不安全"), (package({"安娜小助手.exe": "x"}), "没有程序"),
                          (package({"_internal/anna/a": "x"}), "没有程序")):
            with self.assertRaisesRegex(U.Failed, why):
                self.download(data)
            self.assertFalse((self.app / U.WORK).exists())
        with self.assertRaisesRegex(U.Failed, "发布页"):
            self.download(release=U.Release("v3", "", "page", ""))
        self.assertEqual(self.files()["安娜小助手.exe"], "旧程序")


@unittest.skipUnless(shutil.which("powershell"), "没有 PowerShell")
class Install(InFolder):
    """真的运行换文件的脚本，在临时文件夹里换。"""

    def setUp(self):
        super().setUp()
        self.put({"start.cmd": "@echo 1>\"%~dp0started\"\r\n"})
        self.put(PACKAGE, self.app / U.WORK / "新")

    def install(self):
        waiting = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        process = U.install(self.app, pid=waiting.pid, exe="start.cmd")
        time.sleep(1.5)
        untouched = self.files()["安娜小助手.exe"] == "旧程序"
        waiting.communicate(b"\n")
        process.wait(60)
        end = time.monotonic() + 10
        while not (self.app / "started").exists() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(untouched, "没等助手退出就动手了")
        self.assertTrue((self.app / "started").exists(), "没有重新打开")
        time.sleep(0.2)
        (self.app / "started").unlink()

    def test_swap(self):
        self.install()
        self.assertEqual(self.files(), {**PACKAGE, "_internal/别的.dll": "没变", "用户数据/设置.json": "我的", "start.cmd": self.files()["start.cmd"]})
        self.assertEqual((U.runtime_of(self.app), U.last_result(self.app), U.last_result(self.app)), ("abc", "", None))
        self.assertFalse((self.app / U.WORK).exists())

    def test_roll_back(self):
        before = self.files()
        # 新包里的 base.dll 在这边是个文件夹：换到这里会出错
        (self.app / "_internal/base.dll").unlink()
        self.put({"base.dll/里面": "占着"}, self.app / "_internal")
        script = U.SCRIPT
        with unittest.mock.patch.object(U, "SCRIPT", script.replace("-ge 30", "-ge 1").replace("if (Test-Path -LiteralPath $target) {", "if (Test-Path -LiteralPath $target -PathType Leaf) {")
                                        .replace("Move-Safely $file.FullName $target", "if (Test-Path -LiteralPath $target) { throw '挡住了' }; Move-Safely $file.FullName $target")):
            self.install()
        del before["_internal/base.dll"]
        self.assertEqual(self.files(), {**before, "_internal/base.dll/里面": "占着"})
        self.assertIn("挡住了", U.last_result(self.app))


if __name__ == "__main__":
    unittest.main()
