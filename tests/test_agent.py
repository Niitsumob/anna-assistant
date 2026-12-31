import contextlib
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import agent as A  # noqa: E402
from anna import records  # noqa: E402
from anna import runner  # noqa: E402
from anna.config import files, settings  # noqa: E402
from anna.config.files import Home  # noqa: E402
from anna.images import read_image, write_image  # noqa: E402
from anna.platform.window import GameWindow  # noqa: E402

CASE = "| 编号 | 类型 | 操作 | 预期 |\n|---|---|---|---|\n| C02-1 | 判定 | 做 | 好 |\n"
GAME = GameWindow(7, "CLOSERS", (1280, 720), False, False)


class Hotkeys:
    def __init__(self, free=True):
        self.free, self.bindings, self.stopped = free, {}, False

    def start(self, bindings):
        self.bindings = bindings
        return {text: self.free for text in bindings}

    def stop(self):
        self.stopped = True


class Agent(unittest.TestCase):
    """任务进程换成一小段自己写的程序，绝不碰真的游戏。"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.home, self.root = Home(self.folder / "用户数据"), self.folder / "实测"
        (self.root / "用例").mkdir(parents=True)
        (self.root / "用例/C02-一趟.md").write_text(CASE, encoding="utf-8")
        self.window, self.commands, self.released = GAME, [], []
        self.hotkeys = Hotkeys()
        self.program = "print('  [提示] 做完了')"
        for target, name, value in ((A.game_window, "find_game", lambda _windows: self.window), (A.game_window, "Win32Windows", mock.Mock()),
                                    (A.game_window, "enable_dpi_awareness", mock.Mock()), (A, "is_admin", lambda: True), (A, "spawn", self.spawn),
                                    (A.cloud, "fetch", lambda: b"core")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def spawn(self, command, cwd, core, notes):
        self.commands.append(command)
        return runner.spawn([sys.executable, "-X", "utf8", "-u", "-c", self.program], cwd)

    def call(self, *words, look=lambda hwnd: None):
        out, self.err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(self.err):
            code = A.main(["--home", str(self.home.root), "--root", str(self.root), *words], look=look,
                          devices=lambda: ((self.released.append, lambda: self.released.append("鼠标")), self.hotkeys))
        answer = json.loads(out.getvalue())             # 标准输出上只有一个 JSON
        self.assertEqual(code, 0 if answer["ok"] else 1)
        return answer

    def role(self, name="白"):
        files.write(self.home.role(name), {"_skill_schema": 1, "甲": {"steps": [{"key": "A"}]}, "_profiles": {"wavegate": {"loop": {"attack_cycle": ["甲"]}}}})


class Looking(Agent):
    def test_info(self):
        self.role()
        found = self.call("info")
        self.assertEqual((found["dungeons"], found["roles"]["白"], found["roles"]["J"], found["abort_hotkey"]), ({"wavegate": "波动门", "trio": "剪刀狐狸", "banquet": "巴力", "chamber": "懒惰博士的密室", "storage": "懒惰之储物舱", "ball": "深夜摩天大厦的舞会"}, True, False, "F9"))
        self.assertEqual((set(found["tasks"]), found["tasks"]["single"]["options"]["runs"]), (set(settings.TASKS), 1))

    def test_status(self):
        frame = np.full((720, 1280, 3), 30, np.uint8)
        found = self.call("status", "--role", "银河", "--shot", look=lambda hwnd: frame if hwnd == 7 else None)
        self.assertEqual((found["game"], found["admin"], found["window"], found["scene"]["name"]), (True, True, {"ok": True, "problem": ""}, "other"))
        self.assertEqual((found["skillbar"], Path(found["shot"]).is_file()), ({"on_screen": False, "unknown": [], "found": {}}, True))
        self.assertEqual(self.call("status")["error"], "截不到游戏画面")
        self.assertIn("没有这个职业", self.call("status", "--role", "张三", look=lambda hwnd: frame)["error"])
        self.window = GameWindow(7, "", (0, 0), True, False)
        self.assertNotIn("scene", self.call("status"))
        self.window = None
        self.assertEqual(self.call("status")["game"], False)


class Settings(Agent):
    def test_change_a_part(self):
        change = {"options": {"wavegate": {"characters": 5}}, "filter": {"max_refresh": 3}, "hotkey": "F10", "retries": 7, "keys": {"top": ["Q"], "bottom": []}}
        found = self.call("settings", "--set", json.dumps(change))
        self.assertEqual((found["settings"]["options"]["wavegate"]["characters"], found["settings"]["options"]["wavegate"]["fight_seconds"], found["settings"]["hotkey"]), (5, 200, "F10"))
        self.assertEqual((found["filter"]["max_refresh"], found["keys"]["top"][:2], found["keys"]["calibrated"]), (3, ["Q", ""], True))
        self.assertEqual(found["settings"]["retries"], 7)
        before = self.call("settings")["filter"]["accept_colors"]
        self.assertEqual(self.call("settings", "--set", '{"filter": {"max_refresh": 4}}')["filter"]["accept_colors"], before)
        self.assertEqual(self.call("settings")["settings"]["options"]["wavegate"]["characters"], 5)

    def test_potions(self):
        """每个任务各设各的；不说是哪个任务就都改。"""
        found = self.call("settings", "--set", '{"potions": {"heal": true, "pna": true}}')
        self.assertEqual({tuple(one["potions"].values()) for name, one in found["settings"]["options"].items() if name != "rewards"}, {(True, False, False, True)})
        self.assertIn("每个任务各设各的", found["notes"][0])
        found = self.call("settings", "--set", '{"options": {"banquet": {"potions": {"pna": false, "drop": true}}}, "fetch_potions": true}')
        self.assertEqual([tuple(found["settings"]["options"][name]["potions"].values()) for name in ("wavegate", "banquet")], [(True, False, False, True), (False, False, True, True)])
        self.assertIn("fetch_potions 已经没有了", found["notes"][0])
        self.assertIn("potions 里没有：血药", self.call("settings", "--set", '{"options": {"banquet": {"potions": {"血药": true}}}}')["error"])
        self.assertIn("potions 里没有：血药", self.call("settings", "--set", '{"potions": {"血药": true}}')["error"])

    def test_plans(self):
        found = self.call("settings", "--set", '{"plans": [{"time": "6:10", "tasks": ["mail"]}, {"time": "25:00", "tasks": ["mail"]}]}')
        self.assertEqual(found["settings"]["plans"], [{"time": "06:10", "days": [0, 1, 2, 3, 4, 5, 6], "tasks": ["mail"], "on": True, "interrupt": False}])

    def test_refused(self):
        for text, why in (("[1]", "JSON 对象"), ('{"乱写": 1}', "没有这些设置：乱写"), ('{"keys": {"top": ["没有这个键"], "bottom": []}}', "keys 要写成")):
            self.assertIn(why, self.call("settings", "--set", text)["error"])
        self.assertFalse(self.home.settings.exists() or self.home.skillbar.exists())


class Running(Agent):
    def test_good(self):
        found = self.call("run", "mail", "--by", "agent7", "--case", "C02")
        self.assertEqual((found["ok"], found["result"], found["reason"]), (True, "成功", ""))
        self.assertIn("做完了", self.err.getvalue())
        self.assertEqual(self.commands[0][-3:], ["mail", "--home", str(self.home.root)])
        info = files.read(Path(found["folder"]) / "运行.json")
        self.assertEqual((info["执行者"], info["用例"], info["环境"]["游戏窗口"]["画面"]), ("agent7", "C02", "1280×720"))
        self.assertTrue(self.hotkeys.stopped)
        pack, = self.call("packs")["packs"]
        self.assertEqual((pack["pack"], pack["result"]), (found["pack"], "成功"))

    def test_failed(self):
        self.program = "import sys; print('=== 中止原因：进不了波动门 ==='); sys.exit(1)"
        found = self.call("run", "mail")
        self.assertEqual((found["ok"], found["result"], found["reason"]), (False, "没做完", "进不了波动门"))

    def test_options_are_for_this_run_only(self):
        self.role()
        found = self.call("run", "wavegate", "--option", "characters=3", "--option", 'skip=["J"]')
        self.assertEqual(self.sent(), {"characters": 3, "per_role_limit": 0, "fight_seconds": 200, "training": False, "skip": ["J"], "check_power": False, "min_power": 10000, "potions": {"pna": False, "exp": False, "drop": False, "heal": False}, "rewards": False})
        info = files.read(Path(found["folder"]) / "运行.json")
        self.assertEqual((info["选项"]["wavegate"]["characters"], info["选项"]["wavegate"]["skip"]), (3, ["J"]))
        self.assertFalse(self.home.settings.exists())
        self.assertEqual(list(files.read(Path(found["folder"]) / "技能.json")), ["白"])
        self.assertIn("没有这些选项：字", self.call("run", "wavegate", "--option", "字=3")["error"])
        self.assertIn("有：无", self.call("run", "mail", "--option", "characters=3")["error"])
        self.call("run", "single", "--option", "role=白")
        self.assertEqual((self.sent()["role"], self.sent()["runs"]), ("白", 1))

    def sent(self):
        """最近一个任务进程收到的选项。"""
        command = self.commands[-1]
        self.assertEqual(command.count("--options"), 1)
        return json.loads(command[command.index("--options") + 1])

    def test_retries_only_when_asked(self):
        settings.save(self.home, {"retries": 5})                # 界面上设的不算数：实测要看到第一次失败的样子
        self.program = "import sys; print('=== 中止原因：进不了波动门 ==='); sys.exit(1)"
        self.assertFalse(self.call("run", "mail")["ok"])
        self.assertEqual(len(self.commands), 1)
        with mock.patch.object(runner, "RETRY_WAITS", (0,)):
            found = self.call("run", "mail", "--retries", "2")
        self.assertEqual((found["ok"], found["reason"], len(self.commands)), (False, "进不了波动门", 3))
        self.assertEqual([entry["原因"] for entry in files.read(Path(found["folder"]) / "运行.json")["任务"][0]["重试"]], ["进不了波动门"])

    def test_diagnose_only_when_asked(self):
        settings.save(self.home, {"diagnose": True})            # 界面上开着的不算数，和重试一样只看这次的参数
        found = self.call("run", "mail")
        self.assertNotIn("--diagnose", self.commands[-1])
        self.assertFalse(files.read(Path(found["folder"]) / "运行.json")["诊断"]["开着"])
        self.program = "import sys; sys.exit(1)"
        with mock.patch.object(runner, "RETRY_WAITS", (0,)):
            found = self.call("run", "mail", "--diagnose", "--retries", "2")
        wanted = ["--diagnose", str(Path(found["folder"]) / "诊断"), "--since"]
        self.assertEqual([command[-4:-1] for command in self.commands[-2:]], [wanted, wanted])      # 重试接着写同一个文件夹，零点也一样
        self.assertEqual(self.commands[-1][-1], self.commands[-2][-1])
        self.assertTrue(files.read(Path(found["folder"]) / "运行.json")["诊断"]["开着"])
        self.assertTrue(self.call("settings", "--set", '{"diagnose": true}')["settings"]["diagnose"])

    def test_training(self):
        self.role()
        settings.save(self.home, {"options": {"wavegate": {"training": True}}})
        self.call("run", "wavegate")
        self.assertNotIn("--train", self.commands[-1])          # 界面上开着训练场实测，不影响这里
        self.call("run", "wavegate", "--train", "白", "--option", "fight_seconds=30")
        self.assertEqual((self.commands[-1][-4:-1], self.sent()["fight_seconds"]), (["--train", "白", "--options"], 30))
        self.assertIn("没有这个职业", self.call("run", "wavegate", "--train", "张三")["error"])
        self.assertIn("--train 只能", self.call("run", "mail", "--train", "白")["error"])

    def test_obstacles(self):
        self.assertIn("还没有配置技能", self.call("run", "wavegate")["error"])
        self.window = GameWindow(7, "", (1600, 900), False, False)
        self.assertIn("--odd-size", self.call("run", "mail")["error"])
        self.assertTrue(self.call("run", "mail", "--odd-size")["ok"])
        self.window = None
        self.assertIn("没有找到游戏窗口", self.call("run", "mail", "--odd-size")["error"])
        with mock.patch.object(A, "is_admin", lambda: False):
            self.window = GAME
            self.assertIn("管理员", self.call("run", "mail")["error"])
        self.assertEqual(len(self.commands), 1)

    def test_resume(self):
        self.role()
        self.assertIn("没有可以接着做的断点", self.call("run", "wavegate", "--resume")["error"])
        files.write(self.home.progress("wavegate"), {})
        self.call("run", "wavegate", "--resume")
        self.assertIn("--resume", self.commands[-1])
        self.assertTrue(self.home.progress("wavegate").is_file())
        self.call("run", "wavegate")
        self.assertNotIn("--resume", self.commands[-1])
        self.assertEqual([path.name for path in self.home.progress("wavegate").parent.iterdir()], ["轮换断点-wavegate.上次.json"])

    #: 按住右方向键不放，一直跑下去
    ENDLESS = "import json,time\nprint('@anna ' + json.dumps({'kind': 'key', 'state': 'down', 'vk': 39}), flush=True)\nprint('开始了', flush=True)\ntime.sleep(60)"

    def halted(self, act, *more):
        """跑一个不会自己停的任务，等它开始以后做 `act`。"""
        self.program = self.ENDLESS
        started = time.monotonic()

        def wait():
            while "开始了" not in self.err.getvalue() and time.monotonic() - started < 20:
                time.sleep(0.02)
            act()
        self.err = io.StringIO()
        threading.Thread(target=wait, daemon=True).start()
        found = self.call("run", "mail", *more)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((found["ok"], found["result"], self.released), (False, "中途停止", [39]))
        return found["reason"]

    def test_stop_from_another_process(self):
        (self.home.root / A.STOP_FILE).parent.mkdir(parents=True)
        (self.home.root / A.STOP_FILE).touch()                  # 上次剩下的，不能一开始就停
        self.assertEqual(self.halted(lambda: A.stop(self.home, None)), "收到 stop 命令")
        self.assertFalse((self.home.root / A.STOP_FILE).exists())

    def test_abort_hotkey(self):
        self.assertEqual(self.halted(lambda: self.hotkeys.bindings["F9"]()), "按了中止热键 F9")

    def test_timeout(self):
        self.assertIn("--timeout 的 5 秒", self.halted(lambda: None, "--timeout", "5"))

    def test_taken_hotkey_is_mentioned(self):
        self.hotkeys = Hotkeys(free=False)
        self.call("run", "mail")
        self.assertIn("只能用 stop 命令", self.err.getvalue())


class Handing(Agent):
    def test_record(self):
        pack = self.call("run", "mail")["pack"]
        found = self.call("record", "--case", "C02", "--by", "agent7", "--pack", "last")
        again = self.call("record", "--case", "C02", "--by", "agent7")
        self.assertTrue(found["record"].endswith("-C02-agent7.md") and again["record"].endswith("-C02-agent7-2.md"))
        record = next(item for item in records.load_records(self.root) if item.packs)
        self.assertEqual((record.packs, record.errors, [check.id for check in record.checks]), ([pack], [], ["C02-1"]))
        self.assertIn("游戏 1280×720 窗口", record.fields["环境"])
        self.assertIn("没有用例 Z99。有：C02", self.call("record", "--case", "Z99", "--by", "x")["error"])
        self.assertIn("没有这个反馈包", self.call("record", "--case", "C02", "--by", "x", "--pack", "乱写")["error"])

    def test_problem(self):
        self.call("problem", "--by", "agent7", "--title", "进门后不动", "--text", "站了 20 秒")
        record, = records.load_records(self.root)
        self.assertEqual((record.errors, record.problems), ([], ["进门后不动：站了 20 秒"]))

    def test_no_project_here(self):
        self.root = self.folder / "别处"
        self.assertIn("--root", self.call("problem", "--by", "x", "--title", "a", "--text", "b")["error"])
        self.assertFalse(self.root.exists())

    def test_crop(self):
        image = np.arange(200 * 400 * 3, dtype=np.uint32).reshape(200, 400, 3).astype(np.uint8)
        write_image(self.home.shots / "a.png", image)
        found = self.call("crop", "--from", "a.png", "--box", "10,20,50,40", "--name", "../../C04-13")
        self.assertEqual(Path(found["image"]), self.root / "记录/图/C04-13.png")
        self.assertTrue(np.array_equal(read_image(found["image"]), image[20:60, 10:60]))
        for box, why in (("0,0,400,200", "四分之一"), ("390,0,20,20", "出界"), ("0,190,20,20", "出界")):
            self.assertIn(why, self.call("crop", "--from", "a.png", "--box", box, "--name", "x")["error"])
        self.assertIn("读不了", self.call("crop", "--from", "没有.png", "--box", "0,0,1,1", "--name", "x")["error"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            A.main(["crop", "--from", "a.png", "--box", "1,2,3", "--name", "x"])


if __name__ == "__main__":
    unittest.main()
