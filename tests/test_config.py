import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.config import files, legacy, settings, share, skills  # noqa: E402
from anna.config.files import Home  # noqa: E402
from anna.vision.skillbar import BOTTOM_KEYS, TOP_KEYS, Layout  # noqa: E402


class InFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.home = Home(self.folder / "用户数据")
        self.notes = []

    def put(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return path


class Files(InFolder):
    def test_places(self):
        root = self.home.root
        self.assertEqual([self.home.settings, self.home.skillbar, self.home.filter, self.home.role("塞特"), self.home.progress("wavegate"), self.home.claims,
                          self.home.logs, self.home.shots],
                         [root / "设置.json", root / "技能栏键位.json", root / "波动门筛选.json", root / "技能/塞特.json", root / "记录/轮换断点-wavegate.json",
                          root / "记录/领奖记录.jsonl", root / "日志", root / "截图"])
        project = Path(__file__).resolve().parent.parent
        self.assertEqual(Home.default().root, project / "用户数据")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(self.folder / "安娜小助手.exe")):
            self.assertEqual(files.program_folder(), self.folder.resolve())

    def test_write_and_read(self):
        path = self.home.role("塞特")
        files.write(path, {"名字": [1, None]})
        self.assertEqual(files.read(path), {"名字": [1, None]})
        self.assertIn("名字", path.read_text(encoding="utf-8"))
        self.assertEqual([item.name for item in path.parent.iterdir()], ["塞特.json"])
        self.assertIsNone(files.read(path.with_name("没有.json")))
        self.assertEqual(files.read(self.put(path, "\ufeff[1]")), [1])        # 记事本存的带标记

    def test_failed_write_leaves_the_old_file(self):
        path = self.home.settings
        files.write(path, {"a": 1})
        with self.assertRaises(TypeError):
            files.write(path, {"a": object()})
        with mock.patch.object(Path, "replace", side_effect=OSError("占用")), self.assertRaises(OSError):
            files.write(path, {"a": 2})
        self.assertEqual(files.read(path), {"a": 1})

    def test_broken_file_is_kept(self):
        path = self.put(self.home.settings, "{写坏了")
        with self.assertRaisesRegex(files.Broken, "设置.json 读不出来"):
            files.read(path)
        self.assertIsNone(files.read_or_reset(path, self.notes.append))
        kept, = path.parent.iterdir()
        self.assertRegex(kept.name, r"^设置\.坏了-\d{8}-\d{6}\.json$")
        self.assertEqual(kept.read_text(encoding="utf-8"), "{写坏了")
        self.assertIn(kept.name, self.notes[0])

    def test_kept_files_do_not_overwrite_each_other(self):
        import time
        now = lambda: time.struct_time((2026, 12, 22, 9, 5, 7, 0, 0, 0))  # noqa: E731
        names = [files.set_aside(self.put(self.home.settings, str(index)), now).name for index in range(3)]
        self.assertEqual(names, ["设置.坏了-20261222-090507.json", "设置.坏了-20261222-090507-1.json", "设置.坏了-20261222-090507-2.json"])

    def test_broken_file_that_cannot_be_renamed(self):
        path = self.put(self.home.settings, "x")
        with mock.patch.object(files, "set_aside", side_effect=OSError("占用")):
            self.assertIsNone(files.read_or_reset(path, self.notes.append))
        self.assertTrue(path.exists())
        self.assertIn("原文件没有动", self.notes[0])


class Settings(InFolder):
    def test_defaults(self):
        expected = {"tasks": ["wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes"], "shown": ["trio", "banquet", "chamber", "storage", "ball", "boxes"], "checked": ["wavegate"], "plans": [], "hotkey": "F9", "window": None, "dark": None, "check_updates": True, "diagnose": False, "tips_off": [], "tips_version": 2, "keys_asked": 0, "retries": 3, "claim": False, "together": False,
                    "options": {**{name: {"characters": 2, "per_role_limit": 0, "fight_seconds": 200, "training": False, "skip": []} for name in ("wavegate", "trio")},
                                "single": {"role": "", "runs": 1, "fight_seconds": 200, "fight_only": False, "stuck_debug": False}}}
        expected["options"]["wavegate"] = {**expected["options"]["wavegate"], "check_power": False, "min_power": 10000}
        expected["options"]["trio"] = {**expected["options"]["trio"], "check_power": False, "min_power": 10000, "check_pna": False, "big_five": True, "ignore_counts": False}
        expected["options"]["banquet"] = {"team": "leader", "runs": 1, "fight_seconds": 900, "five_at": "clones", "solo_again": False}
        del expected["options"]["trio"]["training"]         # 直接进去打就行，不用训练场
        expected["options"]["chamber"] = {"runs": 0, "fight_seconds": 120, "drop_from": "second", "plan": "wavegate"}
        expected["options"]["storage"] = {"characters": 2, "per_role_limit": 0, "fight_seconds": 120, "skip": [], "check_power": False, "min_power": 10000, "plan": "wavegate"}
        expected["options"]["ball"] = {"mode": "same", "runs": 0, "characters": 10, "keep": 0, "fight_seconds": 60, "skip": [], "big_five": False, "plan": "wavegate"}
        for one in expected["options"].values():
            one["potions"] = {"pna": False, "exp": False, "drop": False, "heal": False}
        for name in ("wavegate", "trio", "banquet", "chamber", "storage", "ball"):
            expected["options"][name]["rewards"] = False
        expected["options"]["boxes"] = {"damage": 310, "drop": 50, "count": 0}
        expected["options"]["rewards"] = {"wavegate": True, "trio": True, "banquet": True, "chamber": True, "storage": True, "ball": True}
        for raw in ({}, None, [], {"options": 3, "tasks": 3, "checked": 3, "hotkey": 3, "window": 3, "dark": 3}):
            result = settings.normalize(raw)
            self.assertEqual(result, {**expected, "checked": [] if raw and raw["checked"] == 3 else ["wavegate"]})
        self.assertEqual(settings.load(self.home), expected)

    def test_potions_follow_the_old_presets_the_first_time(self):
        """刚升级：原来的预设里编了哪种药就先开着哪种。存过一次以后只看自己存的。"""
        self.put(self.home.role("白"), {"甲": {"steps": [{"key": "药水·金色星光 140122"}, {"key": "A"}]}})
        self.put(self.home.role("塞特"), {"_profiles": {}, "药": {"steps": ["药水·紫色胶囊"]}})
        self.put(self.home.role("缇娜"), "{")
        self.put(self.home.settings, {"fetch_potions": True})
        chosen = settings.load(self.home)
        self.assertEqual([one["potions"] for name, one in chosen["options"].items() if name not in ("rewards", "boxes")], [{"pna": False, "exp": True, "drop": False, "heal": True}] * (len(settings.OPTIONS) - 2))
        chosen["options"]["banquet"]["potions"] = {"pna": True, "heal": 1, "没有": True}
        settings.save(self.home, chosen)
        chosen = settings.load(self.home)["options"]
        self.assertEqual(chosen["banquet"]["potions"], {"pna": True, "exp": False, "drop": False, "heal": False})
        self.assertEqual(chosen["wavegate"]["potions"], {"pna": False, "exp": True, "drop": False, "heal": True})      # 各记各的
        self.assertNotIn("fetch_potions", files.read(self.home.settings))

    def test_one_set_of_potions_goes_to_every_task(self):
        """v3.2.6 以前所有任务共用一套：原样带到每个任务里，已经单独设过的不动。"""
        shared = {"pna": True, "exp": False, "drop": False, "heal": True}
        self.put(self.home.settings, {"potions": shared, "options": {"wavegate": {"characters": 5}, "banquet": {"potions": {"drop": True}}}})
        chosen = settings.load(self.home)["options"]
        self.assertEqual((chosen["wavegate"]["characters"], chosen["wavegate"]["potions"], chosen["trio"]["potions"], chosen["single"]["potions"]), (5, shared, shared, shared))
        self.assertEqual(chosen["banquet"]["potions"], {"pna": False, "exp": False, "drop": True, "heal": False})
        settings.save(self.home, settings.load(self.home))
        self.assertNotIn("potions", files.read(self.home.settings))
        self.assertEqual(settings.load(self.home)["options"], chosen)

    def test_changed_tip_is_shown_again(self):
        """巴力的说明加了要关特效：以前勾过「不再提示」的再弹一次，别的任务不动；这次再勾就真的不弹了。"""
        chosen = settings.normalize({"tips_off": ["trio", "banquet"]})
        self.assertEqual(chosen["tips_off"], ["trio"])
        chosen["tips_off"].append("banquet")
        settings.save(self.home, chosen)
        self.assertEqual(settings.load(self.home)["tips_off"], ["trio", "banquet"])

    def test_defaults_are_not_shared(self):
        settings.normalize({})["options"]["wavegate"]["skip"].append("白")
        self.assertEqual(settings.normalize({})["options"]["wavegate"]["skip"], [])

    def test_task_list(self):
        result = settings.normalize({"tasks": ["mail", "没有", "wavegate", "mail"], "checked": ["wavegate", "reward", "mail"]})
        self.assertEqual((result["tasks"], result["checked"]), (["mail", "wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes"], ["wavegate", "mail"]))
        self.assertEqual(settings.normalize({"tasks": [], "shown": ["trio", "banquet", "chamber", "storage", "ball", "boxes"]})["tasks"], [])      # 全移除了就是空的，不补回来

    def test_rewards_card_became_a_switch(self):
        """以前清单里的「日常奖励领取」（更早叫「全套日常」）换成一个开关：在清单里又勾着的、哪个定时里选了它的，开关是开的（用户 2026-12-31）。"""
        for tasks, checked, planned, wanted in ((["rewards", "wavegate"], ["rewards"], [], True), (["rewards", "wavegate"], ["wavegate"], [], False), (["wavegate"], ["rewards"], [], False),
                                                (["mail", "daily", "wavegate"], ["daily"], [], True), (["wavegate"], [], ["rewards", "trio"], True), (["wavegate"], [], ["trio"], False)):
            result = settings.normalize({"tasks": tasks, "checked": checked, "plans": [{"tasks": planned, "time": "04:00"}]})
            self.assertEqual(result["claim"], wanted, (tasks, checked, planned))
            self.assertFalse({"rewards", "daily"} & {*result["tasks"], *result["checked"], *result["plans"][0]["tasks"]})
        self.assertFalse(settings.normalize({"tasks": ["rewards"], "checked": ["rewards"], "claim": False})["claim"])         # 新版存过的照存的
        result = settings.normalize({"plans": [{"tasks": ["daily", "wavegate"], "time": "04:00"}]})
        self.assertEqual([plan["tasks"] for plan in result["plans"]], [["mail", "sign_in", "reward", "wavegate"]])
        self.assertEqual(settings.options("rewards", {"trio": False, "banquet": "x"}), {"wavegate": True, "trio": False, "banquet": True, "chamber": True, "storage": True, "ball": True})
        settings.turn_on(result, ["pna"])                       # 没有喝药选项的任务不管它

    def test_burning_fatigue_goes_last(self):
        """轮换着清疲劳度的固定在最后做；只打一个角色的随便放。"""
        for mode, wanted in (("rotate", ["trio", "wavegate", "ball"]), ("same", ["ball", "trio", "wavegate"])):
            result = settings.normalize({"tasks": ["ball", "trio", "wavegate"], "shown": list(settings.NEWER), "options": {"ball": {"mode": mode}}})
            self.assertEqual(result["tasks"], wanted, mode)

    def test_fatigue_to_keep_is_a_multiple_of_ten(self):
        for given, wanted in ((0, 0), (50, 50), (57, 50), (9, 0), (-3, 0), (5000, 990), ("x", 0)):
            self.assertEqual(settings.options("ball", {"keep": given})["keep"], wanted, given)

    def test_boxes(self):
        """开箱筛选：伤害量、掉落率只能是 5 的倍数；要人先把背包清空，不能定时做。"""
        for given, wanted in (({"damage": 313, "drop": 49}, (310, 45)), ({"damage": 0, "drop": 3}, (0, 0)), ({"damage": 999, "drop": -5}, (360, 0)), ({"damage": "x"}, (310, 50))):
            found = settings.options("boxes", given)
            self.assertEqual((found["damage"], found["drop"]), wanted, given)
        self.assertNotIn("boxes", settings.PLANNABLE)

    def test_newer_task_is_shown_once(self):
        """新任务在老用户的清单里也默认显示、不勾；自己移走以后不再回来。"""
        old = settings.normalize({"tasks": ["wavegate", "check"], "checked": ["wavegate"]})
        self.assertEqual((old["tasks"], old["checked"]), (["wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes", "check"], ["wavegate"]))
        self.assertEqual(settings.normalize({"tasks": ["trio", "wavegate", "check"], "shown": ["trio"]})["tasks"], ["trio", "wavegate", "banquet", "chamber", "storage", "ball", "boxes", "check"])
        old["tasks"].remove("trio")
        for name in ("banquet", "chamber", "storage", "ball", "boxes"):
            old["tasks"].remove(name)
        settings.save(self.home, old)
        self.assertEqual(settings.load(self.home)["tasks"], ["wavegate", "check"])
        mine = settings.normalize({"tasks": ["trio", "wavegate"], "checked": ["trio"]})     # 已经自己加过的不动
        self.assertEqual((mine["tasks"], mine["checked"]), (["trio", "wavegate", "banquet", "chamber", "storage", "ball", "boxes"], ["trio"]))

    def test_options(self):
        given = {"characters": 100, "per_role_limit": -1, "fight_seconds": "45", "training": 1, "skip": ["白", "没有", "塞特"]}
        self.assertEqual(settings.options("wavegate", given),
                         {"characters": 99, "per_role_limit": 0, "fight_seconds": 45, "training": False, "skip": ["塞特", "白"], "check_power": False, "min_power": 10000, "potions": dict.fromkeys(settings.POTION_KINDS, False), "rewards": False})
        self.assertEqual(settings.options("wavegate", {"characters": "x", "skip": "白", "training": True}),
                         {"characters": 2, "per_role_limit": 0, "fight_seconds": 200, "training": True, "skip": [], "check_power": False, "min_power": 10000, "potions": dict.fromkeys(settings.POTION_KINDS, False), "rewards": False})
        self.assertEqual(settings.options("single", {"role": "白", "runs": 0, "fight_seconds": 9999})["role"], "白")
        self.assertEqual(settings.options("single", {"role": "没有"})["role"], "")
        self.assertEqual(settings.options("mail", {"x": 1}), {})

    def test_one_of_a_few(self):
        """几个里选一个的：不认识的用默认。巴力以前的开关和挑角色的那几项丢掉，关掉过五大的还是不留。"""
        default = {"team": "leader", "runs": 1, "fight_seconds": 900, "five_at": "clones", "solo_again": False, "potions": dict.fromkeys(settings.POTION_KINDS, False), "rewards": False}
        for given, kept in (({"team": "member", "five_at": "meteor"}, {"team": "member", "five_at": "meteor"}), ({"team": "谁", "five_at": ["off"], "solo_again": "x"}, {}), ({"solo_again": True}, {"solo_again": True}),
                            ({"team": None, "five_at": True}, {}), ({"big_five": True, "check_power": True, "characters": 5, "skip": ["白"]}, {}),
                            ({"big_five": False}, {"five_at": "off"}), ({"big_five": False, "five_at": "meteor"}, {"five_at": "meteor"})):
            self.assertEqual(settings.options("banquet", given), {**default, **kept}, given)

    def test_ranges(self):
        """每个数字的下限和上限都能存，再多一点就被拉回来。"""
        self.assertEqual(settings.TASKS, ("mail", "sign_in", "reward", "wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes", "single", "check"))
        for task, name, low, high in (("wavegate", "characters", 1, 99), ("wavegate", "per_role_limit", 0, 99), ("wavegate", "fight_seconds", 30, 900),
                                      ("single", "runs", 1, 99), ("chamber", "runs", 0, 9999), ("single", "fight_seconds", 30, 900)):
            for value, kept in ((low, low), (low - 1, low), (high, high), (high + 1, high)):
                self.assertEqual(settings.options(task, {name: value})[name], kept, (task, name, value))

    def test_whose_plan(self):
        """密室和储物舱没有自己的释放策略，沿用选好的那个副本的；别的用自己的。"""
        self.assertEqual([settings.plan_of(name, settings.options(name, {"plan": "banquet"})) for name in ("wavegate", "trio", "chamber", "storage", "ball")],
                         ["wavegate", "trio", "banquet", "banquet", "banquet"])
        self.assertEqual(settings.options("chamber", {"plan": "storage"})["plan"], "wavegate")

    def test_others(self):
        result = settings.normalize({"hotkey": "Ctrl+F8", "window": [1, 2, 3, 4], "dark": True, "check_updates": False})
        self.assertEqual((result["hotkey"], result["window"], result["dark"], result["check_updates"]), ("Ctrl+F8", [1, 2, 3, 4], True, False))
        self.assertEqual([settings.normalize({"diagnose": value})["diagnose"] for value in (True, 1, "x", None)], [True, False, False, False])
        for window in ([1, 2, 3], [1, 2, 3, "4"], [1, 2, 3, True]):
            self.assertIsNone(settings.normalize({"window": window})["window"])
        self.assertEqual(settings.normalize({"hotkey": "不是键"})["hotkey"], "F9")
        self.assertEqual([settings.normalize({"retries": value})["retries"] for value in (0, 99, 100, -1, "x", None)], [0, 99, 99, 0, 3, 3])

    def test_round_trip(self):
        settings.save(self.home, {"tasks": ["check"], "多余": 1})
        self.assertEqual(settings.load(self.home)["tasks"], ["check", "trio", "banquet", "chamber", "storage", "ball", "boxes"])
        self.assertNotIn("多余", files.read(self.home.settings))
        self.put(self.home.settings, "{")
        self.assertEqual(settings.load(self.home, self.notes.append)["tasks"], ["wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes"])
        self.assertEqual(len(self.notes), 1)

    def test_filter(self):
        self.assertEqual(settings.load_filter(self.home)["max_refresh"], 10)
        settings.save_filter(self.home, {"max_refresh": 3, "accept_colors": ["blue"]})
        self.assertEqual((settings.load_filter(self.home)["max_refresh"], files.read(self.home.filter)["accept_colors"]), (3, ["blue"]))
        self.put(self.home.filter, "{")
        self.assertEqual(settings.load_filter(self.home, self.notes.append)["max_refresh"], 10)
        self.assertEqual(len(self.notes), 1)

    def test_layout(self):
        self.assertEqual(settings.load_layout(self.home), Layout())
        layout = Layout(("Q", "") + TOP_KEYS[2:], BOTTOM_KEYS)
        settings.save_layout(self.home, layout)
        self.assertEqual((settings.load_layout(self.home, self.notes.append), self.notes), (layout, []))
        self.assertEqual(settings.layout_of({"top": ["Q", None], "bottom": ["NUM/"]}), Layout(("Q",) + ("",) * 10, ("NUM/",) + ("",) * 11))
        for wrong in (None, {}, {"top": ["Q"]}, {"top": ["Q"] * 12, "bottom": []}, {"top": ["没有这个键"], "bottom": []}, {"top": "Q", "bottom": []}):
            self.assertIsNone(settings.layout_of(wrong))
        self.put(self.home.skillbar, {"top": 1})
        self.assertEqual(settings.load_layout(self.home, self.notes.append), Layout())
        self.assertEqual(self.notes, ["技能栏键位.json 的内容不对，先用默认键位"])
        self.put(self.home.skillbar, "{")
        self.assertEqual((settings.load_layout(self.home, self.notes.append), len(self.notes)), (Layout(), 2))


GOOD = {"甲": {"steps": [{"key": "A"}]}, "乙": {"steps": ["S"]}, "loop": {"attack_cycle": ["甲", "乙"]}}


class Skills(InFolder):
    def test_round_trip(self):
        skills.save(self.home, "白", {**GOOD, "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "_speeds": {}})
        self.assertEqual(files.read(self.home.role("白"))["_skill_schema"], 1)
        cfg = skills.load(self.home, "白")
        self.assertEqual((cfg["loop"], list(skills.group_names(cfg))), ({"attack_cycle": ["甲", "乙"]}, ["甲", "乙"]))
        running = skills.for_task(self.home, "白")
        self.assertEqual((running["loop"]["attack_cycle"], running["_class_code"]), (["甲", "乙"], "MYSTIC"))

    def test_new_role(self):
        cfg = skills.load(self.home, "白")
        self.assertEqual((cfg["loop"], cfg["_seconds"]), ({"attack_cycle": []}, [0.2, 0.3, 0.5, 0.8, 1.2]))
        self.assertFalse(self.home.root.exists())                             # 只是看看，不建文件
        self.assertEqual([skills.for_task(self.home, name) for name in ("白", None, "../设置")], [{}, {}, {}])

    def test_broken(self):
        for text in ("{", "[1]"):
            self.put(self.home.role("白"), text)
            with self.assertRaises(files.Broken):
                skills.load(self.home, "白")

    def test_file_without_a_loop(self):
        self.put(self.home.role("塞特"), {"_skill_schema": 3, "甲": {"steps": [{"key": "A"}]}})
        self.assertEqual(skills.load(self.home, "塞特")["loop"], {})

    def test_groups(self):
        cfg = {"open_buff": {"enabled": False, "steps": []}, "_x": {"steps": []}, "loop": {}, "甲": {"keys": ["A"]}}
        self.assertEqual(skills.group_names(cfg), ["甲"])
        cfg["open_buff"]["enabled"] = True
        self.assertEqual(skills.group_names(cfg), ["open_buff", "甲"])
        self.assertEqual(skills.group_names({"open_buff": {"enabled": False, "steps": ["A"]}}), ["open_buff"])

    def test_problems(self):
        self.assertEqual(skills.problems(GOOD, "白"), [])
        bad = {"甲": {"steps": [{"key": "不认识"}, {"key": "A", "dir": "LEFT"}]}, "空": {"steps": []}, "open_buff": {"enabled": True, "group": "丙", "steps": []},
               "loop": {"attack_cycle": ["甲", "丁", "丁"], "priority": {"enabled": True, "group": "戊"}},
               "triggers": [3, {"group": "己", "when": "x"}, {"group": "甲", "when": "hp_below"}, {"group": "甲", "when": []}]}
        self.assertEqual(skills.problems(bad, "白"), [
            "「甲」里有认不出的技能：不认识", "「甲」里有不能用的方向：LEFT", "「空」一个步骤都没有", "输出循环用了不存在的组「丁」", "第 1 条条件触发的格式不对",
            "第 2 条条件触发用了不存在的组「己」", "第 2 条条件触发的条件认不出：x", "第 4 条条件触发的条件认不出：[]", "最优先的组用了不存在的组「戊」",
            "开局用了不存在的组「丙」"])
        off = {**GOOD, "open_buff": {"enabled": False, "group": "丙"}, "loop": {"attack_cycle": ["甲"], "priority": {"enabled": False, "group": "戊"}}}
        self.assertEqual(skills.problems(off, "白"), [])
        self.assertEqual(skills.problems({**GOOD, "open_buff": {"enabled": True}}, "白"), [])
        own = "MYSTIC_CLASS_1_SKILL_1"
        with mock.patch.object(skills, "usable_icons", lambda code: {own: 1} if code == "MYSTIC" else {}):
            cfg = {"甲": {"steps": [{"key": own}]}}
            self.assertEqual((skills.problems(cfg, "白"), len(skills.problems(cfg, "塞特"))), ([], 1))

    def test_ready(self):
        self.assertIsNone(skills.ready(GOOD, "白"))
        for cfg in ({}, {"loop": None}, {"loop": {"attack_cycle": []}}):
            self.assertEqual(skills.ready(cfg, "白"), "白 没有配置输出循环，请先在技能页设置")
        self.assertEqual(skills.ready({**GOOD, "loop": {"attack_cycle": ["甲", "丙", "丁", "丙", "loop"]}}, "白"), "白 的输出循环用了不存在的组：丙、丁、loop")


CFG = {**GOOD, "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "_speeds": {"A": 2}}


class Share(InFolder):
    def preset(self, **changes):
        return {**share.export(CFG, "白"), **changes}

    def test_export(self):
        self.assertEqual(share.export(CFG, "白"), {
            "format": "role-skill-preset/3", "character": "白", "seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "speeds": {"A": 2}, "custom": {},
            "groups": {"甲": {"hold_dir": True, "repeat": 1, "cooldown": 0, "steps": [{"key": "A"}]}, "乙": {"hold_dir": True, "repeat": 1, "cooldown": 0, "steps": [{"key": "S"}]}},
            "wavegate": {"attack_cycle": ["甲", "乙"], "priority": {"enabled": False, "group": "", "mode": "ready", "interval": 2},
                         "opening": {"enabled": False, "group": ""}, "triggers": []}})

    def test_ultimate_goes_along(self):
        """换过的终结技跟着预设走；别的职业的、不认识的不要。"""
        mine = "MYSTIC_CLASS_6_SKILL_1"
        shared = share.export({**CFG, "_ultimate": mine}, "白")
        self.assertEqual((shared["ultimate"], share.merge({"loop": {}}, "白", shared)["_ultimate"]), (mine, mine))
        for wrong in ("BEAST_X", None, 3):
            self.assertNotIn("_ultimate", share.merge({"loop": {}}, "白", {**shared, "ultimate": wrong}))

    def test_auto_strong_goes_along(self):
        shared = share.export({**CFG, "_auto_strong": True}, "银河")
        self.assertIs(share.merge({"loop": {}}, "银河", shared)["_auto_strong"], True)
        self.assertNotIn("auto_strong", share.export(CFG, "银河"))
        self.assertNotIn("_auto_strong", share.merge({"loop": {}}, "银河", {**shared, "auto_strong": "是"}))

    def test_time_after_the_strike_goes_along(self):
        mine = {"on": False, "seconds": 0.8}
        shared = share.export({**CFG, "_strong_after": mine}, "银河")
        self.assertEqual(share.merge({"loop": {}}, "银河", shared)["_strong_after"], mine)
        self.assertNotIn("strong_after", share.export(CFG, "银河"))
        for wrong in ({"seconds": 99}, {"on": True, "seconds": "x"}, {"seconds": True}):
            self.assertEqual(share.merge({"loop": {}}, "银河", {**shared, "strong_after": wrong})["_strong_after"], {"on": True, "seconds": 0.5})
        self.assertNotIn("_strong_after", share.merge({"loop": {}}, "银河", {**shared, "strong_after": 3}))

    def test_other_dungeons_go_along(self):
        """单独编过的副本也带上；没编过的不带，导入时也不动自己的。"""
        self.assertNotIn("plans", share.export(CFG, "白"))
        group = next(iter(share.export(CFG, "白")["groups"]))
        plan = {"loop": {"attack_cycle": [group, group]}, "triggers": [], "opening": {"enabled": False}}
        shared = share.export({**CFG, "_profiles": {"trio": plan}}, "白")
        merged = share.merge({"loop": {}}, "白", shared)["_profiles"]["trio"]
        self.assertEqual((merged["loop"]["attack_cycle"], merged["opening"]["enabled"]), ([group, group], False))
        kept = share.merge({"loop": {}, "_profiles": {"trio": plan}}, "白", share.export(CFG, "白"))
        self.assertEqual(kept["_profiles"]["trio"], plan)
        shared["plans"]["以后才有的"] = {}
        self.assertEqual(set(share.merge({"loop": {}}, "白", shared)["_profiles"]), {"trio"})
        shared["plans"]["trio"]["attack_cycle"] = ["没有这组"]
        with self.assertRaises(share.Refused):
            share.merge({"loop": {}}, "白", shared)

    def test_import_into_an_empty_role(self):
        data = json.loads(json.dumps(share.export({**CFG, "乙": {"steps": [{"key": "S", "casts": 2, "hold_seconds": 1.5, "dir": "UP"}], "cooldown": 5}}, "白")))
        merged = share.merge(skills.load(self.home, "白"), "白", data)
        self.assertEqual(merged["乙"], {"steps": [{"key": "S", "casts": 2, "hold_seconds": 1.5, "dir": "UP"}], "hold_dir": True, "cooldown": 5, "repeat": 1})
        self.assertEqual((merged["loop"]["attack_cycle"], merged["_speeds"], skills.problems(merged, "白")), (["甲", "乙"], {"A": 2}, []))

    def test_mine_is_kept(self):
        mine = {"我的": {"steps": [{"key": "D"}]}, "甲": {"steps": [{"key": "D"}]}, "loop": {"stuck": {"x": 1}}, "_profiles": {"别的副本": {}},
                "open_buff": {"enabled": True, "group": "我的", "steps": [{"key": "D"}]}}
        old = self.preset(format="role-skill-preset/2", groups={"甲": {"steps": [{"key": "A", "dir": "LEFT"}]}, "open_buff": {"steps": []}})
        merged = share.merge(mine, "白", old)
        self.assertEqual((merged["甲"]["steps"], merged["我的"], merged["loop"], merged["_profiles"]), ([{"key": "A"}], mine["我的"], {"stuck": {"x": 1}}, {"别的副本": {}}))
        self.assertEqual({key: merged["open_buff"][key] for key in ("enabled", "group", "steps")}, {"enabled": True, "group": "我的", "steps": []})
        self.assertEqual(mine["甲"], {"steps": [{"key": "D"}]})

    def test_oldest_format_keeps_casts_outside(self):
        merged = share.merge({}, "白", self.preset(format="role-skill-preset/1", casts={"A": 3}, groups={"甲": {"steps": [{"key": "A"}, {"key": "A", "casts": 2}, {"key": "S"}]}}))
        self.assertEqual(merged["甲"]["steps"], [{"key": "A", "casts": 3}, {"key": "A", "casts": 2}, {"key": "S"}])
        self.assertNotIn("_casts", merged)

    def test_refused(self):
        group = lambda **changes: {"甲": {"steps": [{"key": "A"}], **changes}}  # noqa: E731
        plan = self.preset()["wavegate"]
        cases = [(3, "无法识别"), (self.preset(format="role-skill-preset/9"), "无法识别"), (self.preset(character="塞特"), "塞特"), (self.preset(groups={}), "1 到 256"),
                 (self.preset(seconds=[1, 2]), "五档"), (self.preset(seconds=[0.2, 0.3, 0.5, 0.8, 11]), "数值"), (self.preset(speeds={"A": 5}), "数值"),
                 (self.preset(speeds={"A": 1.0}), "整数"), (self.preset(speeds={"没有": 1}), "没有技能"), (self.preset(speeds=[]), "参数格式"),
                 (self.preset(groups={"_x": {"steps": [{"key": "A"}]}}), "名称"), (self.preset(groups={"loop": {"steps": [{"key": "A"}]}}), "名称"),
                 (self.preset(groups={"字" * 81: {"steps": [{"key": "A"}]}}), "名称"), (self.preset(groups={"甲": 3}), "格式不正确"),
                 (self.preset(groups=group(steps=[])), "步骤为空"), (self.preset(groups=group(steps=[{"key": "没有"}])), "未识别"),
                 (self.preset(groups=group(steps=[{"key": "A", "casts": 100}])), "连按"), (self.preset(groups=group(steps=[{"key": "A", "hold_seconds": 11}])), "数值"),
                 (self.preset(groups=group(steps=[{"key": "A", "dir": "X"}])), "方向"), (self.preset(groups=group(hold_dir=1)), "方向设置"),
                 (self.preset(groups=group(repeat=21)), "重复"), (self.preset(groups=group(cooldown=float("nan"))), "数值"),
                 (self.preset(wavegate=None), "释放策略"), (self.preset(wavegate={**plan, "attack_cycle": ["丙"]}), "未知技能组"),
                 (self.preset(wavegate={**plan, "triggers": [{"group": "甲", "when": [], "threshold": 0.5}]}), "触发条件"),
                 (self.preset(wavegate={**plan, "triggers": [{"group": "甲", "when": "hp_below", "threshold": 2}]}), "数值"),
                 (self.preset(wavegate={**plan, "priority": {"enabled": True, "group": "", "mode": "ready"}}), "未知技能组"),
                 (self.preset(wavegate={**plan, "priority": {"enabled": False, "mode": "x"}}), "模式"),
                 (self.preset(wavegate={**plan, "opening": {"enabled": 1}}), "布尔")]
        for data, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(share.Refused, reason):
                share.merge(CFG, "白", data)

    def test_preset_with_potions_in_it(self):
        """以前导出的预设里编着药水：照样能导入，药水去掉。"""
        red, step = "药水·紫色胶囊", {"key": "药水·金色 140041"}
        old = self.preset(speeds={"A": 2, red: 1}, plans={"trio": {"attack_cycle": ["甲", "药"], "priority": {"enabled": True, "group": "药"},
                                                                     "opening": {"enabled": True, "group": "药"}, "triggers": []}})
        old["groups"] |= {"药": {"steps": [{"key": red}]}, "混": {"steps": [step, {"key": "A"}]}, "open_buff": {"steps": [step]}}
        old["wavegate"] = {**old["wavegate"], "attack_cycle": ["甲", "药", "混"], "triggers": [{"when": "hp_below", "threshold": 0.5, "group": "药"}]}
        merged = share.merge({"loop": {}}, "白", self.preset() | old)
        self.assertEqual((merged["loop"]["attack_cycle"], merged["混"]["steps"], merged["triggers"], merged["_speeds"]), (["甲", "混"], [{"key": "A"}], [], {"A": 2}))
        self.assertEqual((merged["_profiles"]["trio"]["loop"]["attack_cycle"], merged["_profiles"]["trio"]["opening"]["enabled"], "药" in merged), (["甲"], False, False))
        self.assertIn("药", old["groups"])                                     # 传进来的那份没动
        self.assertNotIn("药", share.read_file(self.put(self.folder / "旧.json", old))["groups"])
        self.assertEqual([share.without_potions(raw) for raw in (None, [], {"groups": 3}, {"groups": {"甲": 3}})], [None, [], {"groups": 3}, {"groups": {"甲": 3}}])

    def test_file(self):
        path = self.put(self.folder / "预设.json", {"a": 1})
        self.assertEqual(share.read_file(path), {"a": 1})
        self.put(path, "{")
        with self.assertRaises(share.Refused):
            share.read_file(path)
        self.put(path, "1" * (1024 * 1024 + 1))
        with self.assertRaisesRegex(share.Refused, "1 MB"):
            share.read_file(path)


class Legacy(InFolder):
    def old(self):
        place = self.folder / "旧版" / "poc"
        self.put(place / "skills/白.json", {**CFG, "_skill_schema": 1, "甲": {"steps": [{"key": "A", "dir": "LEFT"}]}})
        self.put(place / "skills/塞特.json", {"甲": {"steps": ["A"]}})
        self.put(place / "skills/缇娜.json", "{")
        self.put(place / "skillbar.json", {"top": list(TOP_KEYS), "bottom": ["", *BOTTOM_KEYS[1:]]})
        self.put(place / "wavegate_filter.json", {"max_refresh": 4, "reject_rewards": ["x"]})
        self.put(place / "ui_config.json", {"hotkey": "F8", "options": {"farm": {"characters": 5, "dry_run": True, "skip": ["白"]},
                                                                      "farm_single": {"character": "白", "test": True}}})
        return place

    def test_everything(self):
        place = self.old()
        before = {path: path.read_bytes() for path in place.rglob("*.json")}
        report = legacy.bring(place, self.home)
        self.assertEqual(report.copied, ["白 的技能", "技能栏键位", "波动门筛选", "任务选项和热键"])
        self.assertEqual([line[:5] for line in report.skipped], ["塞特 的技", "缇娜 的技"])
        self.assertIn("v1.3.0", report.skipped[0])
        self.assertEqual(skills.for_task(self.home, "白")["甲"], {"steps": [{"key": "A"}]})
        self.assertEqual((settings.load_layout(self.home).bottom[0], settings.load_filter(self.home)["max_refresh"]), ("", 4))
        found = settings.load(self.home)
        self.assertEqual((found["hotkey"], found["options"]["wavegate"]), ("F8", {"characters": 5, "per_role_limit": 0, "fight_seconds": 200, "training": True, "skip": ["白"], "check_power": False, "min_power": 10000, "potions": dict.fromkeys(settings.POTION_KINDS, False), "rewards": False}))
        self.assertEqual((found["options"]["single"]["role"], found["options"]["single"]["fight_only"]), ("白", True))
        self.assertEqual({path: path.read_bytes() for path in place.rglob("*.json")}, before)

    def test_potions_become_switches(self):
        place = self.old()
        self.put(place / "skills/白.json", {**CFG, "_skill_schema": 1, "药": {"steps": [{"key": "药水·绿色 140102"}]}})
        settings.save(self.home, {"hotkey": "F10"})
        legacy.bring(place, self.home)
        found = settings.load(self.home)
        self.assertEqual((found["options"]["wavegate"]["potions"], found["hotkey"]), ({"pna": False, "exp": False, "drop": True, "heal": False}, "F10"))
        self.assertNotIn("药", skills.load(self.home, "白"))

    def test_every_option_comes_along(self):
        place = self.old()
        self.put(place / "ui_config.json", {"options": {
            "farm": {"characters": 5, "per_role_limit": 2, "fight_seconds": 150, "dry_run": True, "skip": ["白"]},
            "farm_single": {"character": "白", "runs": 4, "fight_seconds": 160, "test": True, "stuck_debug": True}}})
        legacy.bring(place, self.home)
        self.assertEqual(settings.load(self.home)["options"], {
            "wavegate": {"characters": 5, "per_role_limit": 2, "fight_seconds": 150, "training": True, "skip": ["白"], "check_power": False, "min_power": 10000, "potions": dict.fromkeys(settings.POTION_KINDS, False), "rewards": False},
            "trio": settings.options("trio"),
            "banquet": settings.options("banquet"),
            "chamber": settings.options("chamber"),
            "storage": settings.options("storage"),
            "ball": settings.options("ball"),
            "boxes": settings.options("boxes"),
            "rewards": {"wavegate": True, "trio": True, "banquet": True, "chamber": True, "storage": True, "ball": True},
            "single": {"role": "白", "runs": 4, "fight_seconds": 160, "fight_only": True, "stuck_debug": True, "potions": dict.fromkeys(settings.POTION_KINDS, False)}})

    def test_sideways_steps_lose_the_direction(self):
        place = self.old()
        self.put(place / "skills/白.json", {"_skill_schema": 3, "甲": {"steps": [{"key": "A", "dir": "LEFT"}, {"key": "D", "dir": "UP"}]}, "loop": {"attack_cycle": ["甲"]}})
        self.put(place / "skills/J.json", [1])
        report = legacy.bring(place, self.home)
        self.assertEqual(files.read(self.home.role("白"))["甲"]["steps"], [{"key": "A"}, {"key": "D", "dir": "UP"}])
        self.assertTrue(any(line.startswith("J 的技能") for line in report.skipped))

    def test_only_skills_is_enough(self):
        self.put(self.folder / "只有技能/skills/白.json", {})
        self.assertEqual(legacy.find(self.folder / "只有技能"), self.folder / "只有技能")

    def test_what_is_here_already_stays(self):
        place = self.old()
        files.write(self.home.filter, {"max_refresh": 9})
        report = legacy.bring(place, self.home)
        self.assertIn("波动门筛选：这边已经有了，没有动", report.skipped)
        self.assertEqual(settings.load_filter(self.home)["max_refresh"], 9)
        legacy.bring(place, self.home, replace=True)
        self.assertEqual(settings.load_filter(self.home)["max_refresh"], 4)

    def test_wrong_layout(self):
        place = self.old()
        self.put(place / "skillbar.json", {"top": ["没有这个键"], "bottom": []})
        self.assertIn("技能栏键位：内容不对", legacy.bring(place, self.home).skipped)

    def test_find(self):
        place = self.old()
        self.assertEqual((legacy.find(place.parent), legacy.find(place), legacy.find(self.folder)), (place, place, None))
        self.put(self.folder / "别的/wavegate_filter.json", {})
        self.assertEqual(legacy.find(self.folder / "别的"), self.folder / "别的")

    def test_source_checkout(self):
        place = self.old()
        (place / "ui_config.json").unlink()
        self.assertNotIn("任务选项和热键", legacy.bring(place, Home(self.folder / "一")).copied)
        self.put(place.parent / "tools/ui/ui_config.json", {"options": {"farm": {"characters": 7}, "farm_single": 3}})
        legacy.bring(place, self.home)
        self.assertEqual((settings.load(self.home)["options"]["wavegate"]["characters"], settings.load(self.home)["hotkey"]), (7, "F9"))


if __name__ == "__main__":
    unittest.main()
