import base64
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

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import update as U  # noqa: E402

PACKAGE = {"安娜小助手.exe": "新程序", "_internal/anna/data/a.txt": "新图", "_internal/anna/运行环境.txt": "abc", "_internal/base.dll": "新库"}
POWERSHELL = [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-NonInteractive"]
KEY = Ed25519PrivateKey.generate()          # 只在测试里用，每次现生成
API = "https://api.github.com/repos/Niitsumob/anna-assistant/releases/latest"
MANIFEST = {"version": "v3.0.0", "assets": [{"name": "a.zip", "url": "http://x/a.zip", "size": 9, "sha256": "F" * 64},
                                             {"name": "a-abc.annapatch", "url": "http://x/a.annapatch", "size": 5, "sha256": "e" * 64}]}
#: 发布页接口的回答。版本号、地址、大小、校验值故意写得和清单不一样：都不该用它们
PAGE = {"tag_name": "v9.9.9", "body": " 说明 ", "html_url": "page",
        "assets": [{"name": "a.zip", "browser_download_url": "http://bad/a.zip", "size": 1, "digest": "sha256:" + "0" * 64},
                   {"name": "manifest.json", "browser_download_url": "http://x/m"}, {"name": "manifest.sig", "browser_download_url": "http://x/s"}]}


def signed(manifest, key=KEY):
    """清单和它的签名，和发布页上的两个文件一样。"""
    data = manifest if isinstance(manifest, bytes) else json.dumps(manifest).encode()
    return data, key.sign(data).hex().encode() + b"\n"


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

    def setUp(self):
        patch = unittest.mock.patch.object(U, "UPDATE_KEY", KEY.public_key().public_bytes_raw().hex())
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, *replies, current="v2.0.9", runtime=""):
        """依次这样回答。返回 (结果, 问过哪些地址)。"""
        left, self.asked = list(replies), []

        def open_url(url, _seconds):
            self.asked.append(url)
            reply = left.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Reply(reply if isinstance(reply, bytes) else json.dumps(reply).encode())
        return U.check(current, runtime, open_url=open_url), self.asked

    def test_check(self):
        good = signed(MANIFEST)
        found, asked = self.check(PAGE, *good)
        self.assertEqual((found, asked), (U.Release("v3.0.0", "说明", "page", "http://x/a.zip", 9, "F" * 64), [API, "http://x/m", "http://x/s"]))
        self.assertEqual(self.check(PAGE, *good, runtime="abc")[0], U.Release("v3.0.0", "说明", "page", "http://x/a.annapatch", 5, "e" * 64))
        found, asked = self.check(b"<html>", PAGE, *good, current="v3.0.0")     # 接口说有 v9.9.9，清单说没有，听清单的
        self.assertEqual((found, len(asked)), (None, 4))
        self.assertEqual(self.check(PAGE, *signed({"version": "v3", "assets": []}))[0], U.Release("v3", "说明", "page", ""))
        with self.assertRaisesRegex(U.Failed, "连不上更新服务器（TimeoutError）"):
            self.check({}, TimeoutError())
        with self.assertRaisesRegex(U.Failed, "开发版"):
            self.check(current="开发版")

    def test_verify_manifest(self):
        data, signature = signed(MANIFEST)
        self.assertEqual(U.verify_manifest(data, signature.decode()), MANIFEST)
        for text in ("", "不是十六进制", "00" * 64, signature.decode()[:-3], signed(MANIFEST, Ed25519PrivateKey.generate())[1].decode()):
            with self.assertRaisesRegex(U.Failed, "签名不对"):
                U.verify_manifest(data, text)
        for content in (b"{", b"[]", {}, {"version": "v3"}, {"version": "乱写", "assets": []}):       # 签名对，内容不对
            data, signature = signed(content)
            with self.assertRaisesRegex(U.Failed, "读不出来|不全"):
                U.verify_manifest(data, signature.decode())

    def test_tampered_manifest_is_refused(self):
        data, signature = signed(MANIFEST)
        for what, old, new in (("校验值", b"F" * 64, b"0" * 64), ("地址", b"http://x/a.zip", b"http://y/a.zip"), ("版本号", b"v3.0.0", b"v3.0.1")):
            with self.subTest(what):
                bad = data.replace(old, new)
                self.assertNotEqual(bad, data)
                with self.assertRaisesRegex(U.Failed, "签名不对"):
                    U.verify_manifest(bad, signature.decode())
                with self.assertRaisesRegex(U.Failed, "签名不对"):
                    self.check(PAGE, *[bad, signature] * len(U.MIRRORS))

    def test_placeholder_key_accepts_nothing(self):
        data, signature = signed(MANIFEST)
        with unittest.mock.patch.object(U, "UPDATE_KEY", "待填写"), self.assertRaisesRegex(U.Failed, "签名不对"):
            U.verify_manifest(data, signature.decode())

    def test_manifest_from_mirrors(self):
        good = signed(MANIFEST)
        # 直连断了，第一个镜像给的是网页，第二个是好的
        found, asked = self.check(PAGE, TimeoutError(), b"<html>", b"<html>", *good)
        self.assertEqual((found.version, asked[1:]), ("v3.0.0", ["http://x/m", "https://gh-proxy.com/http://x/m", "https://gh-proxy.com/http://x/s",
                                                                 "https://ghproxy.net/http://x/m", "https://ghproxy.net/http://x/s"]))
        with self.assertRaisesRegex(U.Failed, "没下载到更新清单（TimeoutError）"):
            self.check(PAGE, *[TimeoutError()] * 3)
        with self.assertRaisesRegex(U.Failed, "签名不对"):                       # 有一处验签不过，就报这个，不说成断网
            self.check(PAGE, *signed(MANIFEST, Ed25519PrivateKey.generate()), TimeoutError(), TimeoutError())

    def test_release_without_a_complete_manifest(self):
        for assets in (None, [], PAGE["assets"][:1], PAGE["assets"][:2]):
            with self.assertRaisesRegex(U.Failed, "没有更新清单"):
                self.check({**PAGE, "assets": assets})
        for change in ({"sha256": ""}, {"sha256": "F"}, {"url": ""}, {"size": "9"}):
            with self.assertRaisesRegex(U.Failed, "不全"):
                self.check(PAGE, *signed({"version": "v3", "assets": [{**MANIFEST["assets"][0], **change}]}))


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
    def release(self, data, size=None, sha256=None):
        return U.Release("v3", "", "", "http://x/a.zip", len(data) if size is None else size, sha256 or hashlib.sha256(data).hexdigest())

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
        if release is None:                     # 没指定就照着最后一份好的写
            data = next(reply.getvalue() if isinstance(reply, Reply) else reply for reply in reversed(replies) if isinstance(reply, (bytes, Reply)))
            release = self.release(data)
        return U.download(release, self.app, lambda *at: self.reports.append(at), open_url=open_url, clock=clock)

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
            self.download(data, data, data, data, release=self.release(data, sha256="0" * 64))
        self.assertFalse((self.app / U.WORK).exists())
        with self.assertRaisesRegex(U.Failed, "没下全"):
            self.download(data, data, data, data, release=self.release(data, len(data) + 1))
        with self.assertRaisesRegex(U.Failed, "比清单里写的大"):
            self.download(data, data, data, data, release=self.release(data, len(data) - 1))

    def test_nothing_to_check_against(self):
        for release in (U.Release("v3", "", "", "http://x/a.zip"), self.release(b"x", 0), self.release(b"x", sha256="F")):
            with self.assertRaisesRegex(U.Failed, "没有写大小或校验值"):
                self.download(release=release)
            self.assertEqual(self.asked, [])

    def test_names_in_the_package(self):
        for name in ("../外面", "C:/a", "/a", "_internal/../a", "_internal/a:b", "_internal/con", "_internal/a.", "_internal/BASE.dll", "说明.txt", "安娜小助手.exe/a"):
            with self.subTest(name), self.assertRaisesRegex(U.Failed, "不该有的文件"):
                self.download(package({**PACKAGE, name: "x"}))
        with unittest.mock.patch.object(U, "UNPACKED_LIMIT", 10), self.assertRaisesRegex(U.Failed, "不该有的文件"):
            self.download(package())
        self.assertFalse((self.app.parent / "外面").exists() or (self.app / U.WORK).exists())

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
        self.download(Reply(data[:-5], {}), Reply(data, {}))
        self.assertEqual((len(self.asked), self.reports[-1]), (2, (len(data), len(data))))

    def test_wrong_packages(self):
        for data, why in ((b"no", "打不开"), (package({"readme": ""}), "不该有的文件"), (package({"安娜小助手.exe": "x"}), "没有程序"),
                          (package({"_internal/anna/a": "x"}), "没有程序")):
            with self.assertRaisesRegex(U.Failed, why):
                self.download(data)
            self.assertFalse((self.app / U.WORK).exists())
        with self.assertRaisesRegex(U.Failed, "发布页"):
            self.download(release=U.Release("v3", "", "page", ""))
        self.assertEqual(self.files()["安娜小助手.exe"], "旧程序")


class Command(InFolder):
    """启动脚本的命令行。不真的启动。"""

    def start(self, app=None, **more):
        with unittest.mock.patch.object(U.subprocess, "Popen") as popen:
            U.install(app or self.app, pid=321, **more)
        (arguments,), self.options = popen.call_args
        return arguments

    def test_script_is_in_the_command_line(self):
        before = {path for path in self.app.rglob("*")}
        arguments = self.start()
        self.assertEqual(arguments[:-1], [*POWERSHELL, "-EncodedCommand"])
        script = base64.b64decode(arguments[-1], validate=True).decode("utf-16-le")
        self.assertEqual(script, f"$WaitPid = 321\n$App = '{self.app}'\n$Exe = '安娜小助手.exe'\n{U.SCRIPT}")
        self.assertEqual(self.options["cwd"], str(self.app))
        self.assertLess(len(subprocess.list2cmdline(arguments)), U.COMMAND_LIMIT)
        self.assertEqual({path for path in self.app.rglob("*")}, before)        # 没有留下脚本文件

    def test_quotes_in_the_folder_name(self):
        self.assertEqual(U._quote("a'b\u2019c $x `"), "'a''b\u2019\u2019c $x `'")
        script = base64.b64decode(self.start(Path("D:/it's; exit"))[-1]).decode("utf-16-le")
        self.assertIn("$App = 'D:\\it''s; exit'\n", script)

    def long(self, **more):
        folder = self.app.parent / "临时"
        folder.mkdir()
        with unittest.mock.patch.object(U, "COMMAND_LIMIT", 100), unittest.mock.patch.object(U.tempfile, "tempdir", str(folder)):
            try:
                return self.start(**more)
            finally:
                self.left = list(folder.iterdir())

    def test_too_long_goes_to_a_private_file(self):
        arguments = self.long()
        self.assertEqual(arguments[:-1], [*POWERSHELL, "-ExecutionPolicy", "Bypass", "-File"])
        file = Path(arguments[-1])
        self.assertEqual([file.parent], self.left)
        text = file.read_text(encoding="utf-8-sig")
        self.assertIn(U._script(self.app, 321, U.EXE), text)
        self.assertIn("finally { Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force }", text)

    def test_changed_file_is_not_run(self):
        with unittest.mock.patch.object(Path, "read_bytes", return_value=b"changed"), self.assertRaisesRegex(U.Failed, "被改动过"):
            self.long()
        self.assertEqual(self.left, [])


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

    def test_swap_with_quotes_in_the_folder_name(self):
        self.app = self.app.rename(self.app.with_name("it's \u2019 $x"))
        self.install()
        self.assertEqual((self.files()["安娜小助手.exe"], U.last_result(self.app)), ("新程序", ""))

    def test_swap_with_a_script_too_long(self):
        folder = self.app.parent / "临时"
        folder.mkdir()
        with unittest.mock.patch.object(U, "COMMAND_LIMIT", 100), unittest.mock.patch.object(U.tempfile, "tempdir", str(folder)):
            self.install()
        self.assertEqual((self.files()["安娜小助手.exe"], U.last_result(self.app)), ("新程序", ""))
        end = time.monotonic() + 5
        while list(folder.iterdir()) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(list(folder.iterdir()), [])                             # 脚本把自己的文件夹删掉了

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
