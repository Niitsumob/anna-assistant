import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_base import APP, UiTest, files, key, pump, skill  # noqa: E402

from PySide6.QtCore import QEvent, Qt  # noqa: E402

from anna import cloud  # noqa: E402
from anna.config import settings  # noqa: E402
from anna.config.files import program_folder  # noqa: E402
from anna.platform.window import GameWindow  # noqa: E402
from anna.runner import Job  # noqa: E402
from anna.ui import keys as K  # noqa: E402
from anna.ui import launch as L  # noqa: E402
from anna.ui import workers  # noqa: E402
from anna.ui.model import SkillModel  # noqa: E402
from anna.vision.roles import CLASS_BY_NAME  # noqa: E402

WINDOW = GameWindow(7, "CLOSERS", (1280, 720), False, False)


def chosen(*names, **options):
    result = settings.normalize({"tasks": list(settings.TASKS), "checked": list(names)})
    for task, values in options.items():
        result["options"][task].update(values)
    return result


class Launch(UiTest):
    def test_every_task_has_a_name(self):
        self.assertEqual(set(L.LABELS), {"mail", "sign_in", "reward", "wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes", "single", "check"})

    def test_trial_is_written_outside(self):
        """实验版写在任务清单的名字上；命令行和日志里的名字不变。"""
        self.assertEqual((L.LABELS["trio"][0], L.LABELS["banquet"][0]), ("剪刀狐狸", "巴力（实验版）"))
        self.assertTrue(L.LABELS["banquet"][1].endswith(L.TRIAL))
        self.assertEqual([name for name, words in L.LABELS.items() if "实验" in "".join(words)], ["banquet", "ball", "boxes"])

    def test_banquet_says_how_many_runs(self):
        def words(**chosen):
            return L.summary("banquet", settings.options("banquet", chosen))
        self.assertEqual(words(runs=3), "队长/单刷，打 3 趟，分身时放五大")
        self.assertEqual(words(runs=0, five_at="off"), "队长/单刷，打到门票用完，不留着五大")
        self.assertEqual(words(team="member", runs=0, five_at="meteor"), "队员，一直打，陨石时放五大")

    def test_boxes(self):
        def words(**given):
            return L.summary("boxes", settings.options("boxes", given))
        self.assertEqual(words(), "留 伤害量 ≥ 310 或 掉落率 ≥ 50，开完为止")
        self.assertEqual(words(damage=0, count=90), "留 掉落率 ≥ 50，开 90 箱")
        self.assertEqual(words(damage=0, drop=0), "还没填要留什么，开完为止")
        self.assertIsNone(self.problem(chosen("boxes")))
        self.assertIn("至少填一个", self.problem(chosen("boxes", boxes={"damage": 0, "drop": 0})).text)
        job, = L.jobs(self.home, {**chosen("boxes"), "retries": 5}, "")
        self.assertEqual((job.retries, job.pausable, json.loads(job.argv[-1])), (0, False, {"damage": 310, "drop": 50, "count": 0}))      # 停下来都要人看一眼，不自己重来

    def test_chamber_and_storage(self):
        def words(name, **given):
            return L.summary(name, settings.options(name, given))
        self.assertEqual(words("chamber"), "打到入场券用完")
        drinks = {"pna": True, "drop": True}
        self.assertEqual(words("chamber", runs=300, plan="trio", potions=drinks), "打 300 把，喝PNA、掉落（第二个 Boss 起）药")
        self.assertEqual(words("chamber", drop_from="first", potions=drinks), "打到入场券用完，喝PNA、掉落药")
        self.assertEqual(words("storage", characters=8, check_power=True, skip=["J"]), "打 8 个角色，22 种职业参加，战力不到 10000 万的跳过")
        chamber, storage = L.jobs(self.home, chosen("chamber", "storage"), "")
        self.assertEqual((chamber.skip_argv, storage.skip_argv), ([], ["--skip-current"]))        # 密室不换人，储物舱照常换

    def test_banquet_never_skips_to_another_role(self):
        job, = L.jobs(self.home, chosen("banquet"), "")
        self.assertEqual((job.skip_argv, job.resume_argv), ([], ["--resume"]))
        self.assertIn("技能", L.obstacle(self.home, chosen("banquet"), [job], WINDOW, True).text)       # 一个角色都没配过

    def test_command(self):
        self.assertEqual(L.task_command("mail", self.home, "--x"),
                         [sys.executable, "-u", "-X", "utf8", "-m", "anna.tasks", "mail", "--home", str(self.home.root), "--x"])
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(L.task_command("mail", self.home), [sys.executable, "--task", "mail", "--home", str(self.home.root)])

    def test_summary(self):
        options = chosen()["options"]
        self.assertEqual(L.summary("wavegate", options["wavegate"]), "打 2 个角色，23 种职业参加")
        self.assertEqual(L.summary("wavegate", {**options["wavegate"], "per_role_limit": 3, "skip": ["J"]}), "打 2 个角色，同名最多 3 个，22 种职业参加")
        self.assertEqual(L.summary("wavegate", {**options["wavegate"], "training": True}), "训练场实测")
        self.assertEqual(L.summary("trio", {**options["trio"], "ignore_counts": True}), "打 2 个角色，23 种职业参加，不看次数")
        self.assertEqual(L.summary("single", options["single"]), "还没选角色，1 趟")
        self.assertEqual(L.summary("single", {**options["single"], "role": "J", "fight_only": True}), "J，只测战斗循环")
        drinks = {"pna": True, "exp": False, "drop": True, "heal": False}
        self.assertEqual(L.summary("banquet", {**options["banquet"], "potions": drinks}), "队长/单刷，打 1 趟，分身时放五大，喝PNA、掉落药")
        self.assertEqual(L.summary("wavegate", {**options["wavegate"], "training": True, "potions": drinks}), "训练场实测")         # 实测不喝药
        self.assertEqual(L.summary("mail", {}), "打开邮件，把附件全部领掉，绝不点删除")

    def test_jobs(self):
        queue = L.jobs(self.home, chosen("wavegate", "mail"), "塞特")
        self.assertEqual([(job.key, job.label, job.pausable, job.resume_argv, job.has_progress()) for job in queue],
                         [("mail", "邮件领取", False, [], False), ("wavegate", "波动门", True, ["--resume"], False)])
        self.assertEqual(L.jobs(self.home, chosen(), "塞特"), [])
        files.write(self.home.progress("wavegate"), {})
        self.assertTrue(queue[1].has_progress())
        self.assertFalse(L.is_training(queue[1]))
        training, = L.jobs(self.home, chosen("wavegate", "mail", wavegate={"training": True}), "塞特")
        self.assertEqual((training.key, "wavegate" in training.argv), ("wavegate", True))
        self.assertEqual((training.label, training.argv[-4:-1], training.pausable, L.is_training(training)),
                         ("训练场实测 · 塞特", ["--train", "塞特", "--options"], False, True))
        self.assertEqual([job.key for job in L.jobs(self.home, chosen("mail", wavegate={"training": True}), "塞特")], ["mail"])

    def test_options_go_with_the_command(self):
        """跑到一半用户改了设置，续跑和重试还得用开始时的那一份，不然和断点对不上，一整天就停在那里。"""
        picked = chosen("wavegate", "single", "mail", wavegate={"characters": 5, "skip": ["J"]})
        queue = {job.key: job for job in L.jobs(self.home, picked, "塞特")}
        picked["options"]["wavegate"]["characters"] = 9
        self.assertEqual(json.loads(queue["wavegate"].argv[-1]), {"characters": 5, "per_role_limit": 0, "fight_seconds": 200, "training": False, "skip": ["J"], "check_power": False, "min_power": 10000, "potions": {"pna": False, "exp": False, "drop": False, "heal": False}, "rewards": False})
        self.assertEqual(json.loads(queue["single"].argv[-1])["runs"], 1)
        self.assertNotIn("--options", queue["mail"].argv)

    def test_rewards_follow_the_dungeons(self):
        """「自动领取每日、每周奖励」是一个开关，照选好的副本填进它们的选项；没开、没选的副本都不领。定时的也照这个开关。"""
        def asked(picked):
            return {job.key: json.loads(job.argv[-1])["rewards"] for job in L.jobs(self.home, picked, "塞特")}
        three = ("wavegate", "trio", "banquet")
        self.assertEqual(asked(chosen(*three)), dict.fromkeys(three, False))
        self.assertEqual(asked({**chosen(*three), "claim": True}), dict.fromkeys(three, True))
        picked = {**chosen(*three, rewards={"trio": False}), "claim": True}
        self.assertEqual(asked(picked), {"wavegate": True, "trio": False, "banquet": True})
        self.assertTrue(L.used_settings(self.home, picked, L.jobs(self.home, picked, "塞特"))[0]["wavegate"]["rewards"])
        self.assertEqual(asked(L.planned(picked, {"tasks": ["trio", "wavegate"]})), {"wavegate": True, "trio": False})
        self.assertEqual(L.obstacle(self.home, {**chosen(), "claim": True}, [], WINDOW, True).text, "还没有勾选任务")

    def test_two_ways_to_dance(self):
        """舞会：只打一个角色的没有别人可换，多角色的失败了能跳过，而且总在最后做。"""
        words = settings.options("ball")
        self.assertEqual([L.summary("ball", {**words, **more}) for more in ({}, {"runs": 30}, {"mode": "rotate", "characters": 5}, {"mode": "rotate", "keep": 50})],
                         ["单角色，打到疲劳药用完", "单角色，打 30 把", f"多角色清疲劳，5 个角色，疲劳刷空才换人，{len(L.CLASS_BY_NAME)} 种职业参加，不用疲劳药",
                          f"多角色清疲劳，10 个角色，剩 50 疲劳就换人，{len(L.CLASS_BY_NAME)} 种职业参加，不用疲劳药"])
        for mode, skip in (("same", []), ("rotate", ["--skip-current"])):
            picked = chosen("ball", "trio", ball={"mode": mode})
            queue = {job.key: job for job in L.jobs(self.home, picked, "塞特")}
            self.assertEqual((queue["ball"].skip_argv, json.loads(queue["ball"].argv[-1])["mode"]), (skip, mode))
            picked["tasks"] = ["ball", "trio"]
            self.assertEqual(L.planned(picked, {"tasks": ["mail", "ball", "trio"]})["tasks"], ["trio", "mail", "ball"] if mode == "rotate" else ["ball", "trio", "mail"])

    def test_together(self):
        """打完所有任务再换人：会换角色的合成一个，排在第一个的位置上；别的不动。默认关着（用户 2027-01-02）。"""
        picked = chosen("mail", "wavegate", "banquet", "trio", "storage", "ball", ball={"mode": "rotate"}, trio={"characters": 3}, wavegate={"potions": {"pna": True}})
        self.assertEqual([job.key for job in L.jobs(self.home, picked, "")], ["mail", "wavegate", "trio", "banquet", "storage", "ball"] if picked["tasks"].index("trio") < picked["tasks"].index("banquet")
                         else ["mail", "wavegate", "banquet", "trio", "storage", "ball"])
        picked["together"] = True
        queue = L.jobs(self.home, picked, "")
        self.assertEqual([job.key for job in queue], ["mail", L.TOGETHER, "banquet"])
        job = queue[1]
        self.assertEqual((job.members, job.label), (("wavegate", "trio", "storage", "ball"), "波动门、剪刀狐狸、储物舱、舞会 一起打"))
        self.assertEqual((job.retries, job.skip_argv, job.resume_argv, job.pausable), (3, ["--skip-current"], ["--resume"], True))
        self.assertIn(L.TOGETHER, job.argv)
        parts = json.loads(job.argv[-1])["parts"]
        self.assertEqual([(one["task"], one["options"]["characters"]) for one in parts], [("wavegate", 2), ("trio", 3), ("storage", 2), ("ball", 10)])
        self.assertTrue(parts[0]["options"]["potions"]["pna"])
        self.assertEqual({name for name, _label in L.members(queue)}, {"mail", "wavegate", "trio", "storage", "ball", "banquet"})
        options, _skills = L.used_settings(self.home, picked, queue)
        self.assertEqual(options["trio"]["characters"], 3)
        picked["options"]["ball"]["mode"] = "same"                      # 单角色连刷的不换人，不合着打
        self.assertEqual([job.key for job in L.jobs(self.home, picked, "")], ["mail", L.TOGETHER, "banquet", "ball"])
        only = {**chosen("wavegate", "banquet", "mail"), "together": True}
        self.assertNotIn(L.TOGETHER, [job.key for job in L.jobs(self.home, only, "")])          # 只有一个会换角色的：照旧
        planned = L.planned(picked, {"tasks": ["wavegate", "storage"]})
        self.assertEqual([job.key for job in L.jobs(self.home, planned, "")], [L.TOGETHER])     # 定时也照这个开关

    def test_together_cannot_start(self):
        picked = {**chosen("wavegate", "trio"), "together": True}
        found = L.obstacle(self.home, picked, L.jobs(self.home, picked, ""), WINDOW, True)
        self.assertIn("还没有配置技能", found.text)
        picked["options"]["trio"]["skip"] = list(L.CLASS_BY_NAME)
        self.home.role("白").parent.mkdir(parents=True, exist_ok=True)
        self.home.role("白").write_text("{}", encoding="utf-8")
        self.assertIn("剪刀狐狸没有参加的角色", L.obstacle(self.home, picked, L.jobs(self.home, picked, ""), WINDOW, True).text)

    def test_together_left_unfinished(self):
        state = {"completed": 1, "done": 3, "plan": {"characters": 4}, "current": [1, 0, "银河"], "pending": None, "label": "剪刀狐狸", "failed": [{"role": "白的波动门"}], "reason": "掉出来了"}
        files.write(self.home.progress(L.TOGETHER), state)
        self.assertEqual(L.stuck_role(self.home, L.TOGETHER), "银河的剪刀狐狸")
        text = L.unfinished(self.home, L.TOGETHER).text
        self.assertTrue("1 / 4" in text and "白的波动门" in text)

    def test_retries(self):
        picked = {**chosen("wavegate", "mail", "check", "single"), "retries": 5}
        queue = {job.key: job for job in L.jobs(self.home, picked, "塞特")}
        self.assertEqual({key: job.retries for key, job in queue.items()}, {"mail": 5, "wavegate": 5, "single": 5, "check": 0})
        self.assertEqual({job.key: job.retries for job in L.jobs(self.home, {**chosen("banquet", "trio"), "retries": 5}, "塞特")}, {"banquet": 5, "trio": 5})      # 巴力也照这个开关（用户 2027-01-01）
        picked["options"]["wavegate"]["training"] = True
        self.assertEqual(L.jobs(self.home, picked, "塞特")[0].retries, 0)
        job = queue["wavegate"]
        self.assertEqual((job.stuck(), job.skip_argv, queue["mail"].skip_argv), ("", ["--skip-current"], []))
        for state, role in (({"current": [0, 1, "银河"], "pending": None}, "银河"), ({"current": [0, 1, "银河"], "pending": [0, 2, "J"]}, "J"), ({}, ""), ([], "")):
            files.write(self.home.progress("wavegate"), state)
            self.assertEqual(job.stuck(), role)
        self.assertIsNone(job.mark())
        files.write(self.home.progress("wavegate"), {"current": [0, 1, "银河"], "pending": None, "used": [], "done": 3})
        self.assertIsNotNone(job.mark())

    def problem(self, picked, window=WINDOW, admin=True, editing="塞特"):
        return L.obstacle(self.home, picked, L.jobs(self.home, picked, editing), window, admin)

    def test_obstacles(self):
        self.assertEqual(self.problem(chosen()), L.Obstacle("还没有勾选任务"))
        self.assertIsNone(self.problem(chosen("check"), None, False))
        self.assertIn("没有找到游戏", self.problem(chosen("check", "mail"), None).text)
        self.assertIn("管理员", self.problem(chosen("mail"), admin=False).text)
        self.assertFalse(self.problem(chosen("mail"), admin=False).can_go_on)
        self.assertIsNone(self.problem(chosen("mail")))
        self.assertIsNone(self.problem(chosen("mail"), GameWindow(7, "", (0, 0), True, False)))
        small = self.problem(chosen("mail"), GameWindow(7, "", (1024, 576), False, False))
        self.assertTrue(small.can_go_on and "1024×576" in small.text)
        self.assertFalse(self.problem(chosen("mail"), GameWindow(7, "", (0, 0), False, False)).can_go_on)
        hdr = self.problem(chosen("mail"), GameWindow(7, "", (1280, 720), False, False, 3.0))
        self.assertTrue(hdr.can_go_on and "HDR" in hdr.text)

    def test_roles_must_be_ready(self):
        everyone = chosen("wavegate", wavegate={"skip": list(CLASS_BY_NAME)})
        self.assertIn("至少留一个", self.problem(everyone).text)
        self.assertEqual(self.problem(chosen("wavegate")).page, "skills")
        self.role("塞特")
        self.assertIsNone(self.problem(chosen("wavegate")))
        self.assertEqual(self.problem(chosen("wavegate", wavegate={"skip": ["塞特"]})).text, "参加的角色都还没有配置技能")
        self.assertIsNone(self.problem(chosen("wavegate", wavegate={"training": True})))
        self.assertEqual(self.problem(chosen("wavegate", wavegate={"training": True}), editing="J").page, "skills")
        self.assertEqual(self.problem(chosen("single")).text, "单角色调试还没选角色")
        self.assertIsNone(self.problem(chosen("single", single={"role": "塞特"})))
        self.assertEqual(self.problem(chosen("single", single={"role": "J"})).page, "skills")

    def test_unfinished(self):
        self.assertIsNone(L.unfinished(self.home, "wavegate"))
        state = {"completed": 1, "plan": {"characters": 4}, "done": 5, "current": [0, 1, "银河"], "refreshed": 2, "reason": ""}
        files.write(self.home.progress("wavegate"), state)
        left = L.unfinished(self.home, "wavegate")
        self.assertEqual((left.text, left.readable), ("已经打完 1 / 4 个角色，成功 5 趟。当前角色 银河，刷新过 2 次。\n上次中途停下了", True))
        files.write(self.home.progress("wavegate"), {**state, "reason": "卡住了"})
        self.assertTrue(L.unfinished(self.home, "wavegate").text.endswith("\n卡住了"))
        files.write(self.home.progress("wavegate"), {**state, "failed": [{"role": "J", "reason": "x"}, {"role": "白", "reason": "y"}]})
        self.assertIn("次。做不下去跳过了 J、白。\n", L.unfinished(self.home, "wavegate").text)
        for bad in ("{", "{}", "[]", json.dumps({**state, "current": []})):
            self.home.progress("wavegate").write_text(bad, encoding="utf-8")
            self.assertFalse(L.unfinished(self.home, "wavegate").readable)
        L.drop_progress(self.home, "wavegate")
        self.assertEqual([path.name for path in self.home.progress("wavegate").parent.iterdir()], ["轮换断点-wavegate.上次.json"])


class Model(UiTest):
    def setUp(self):
        super().setUp()
        self.role(triggers=[{"group": "乙", "when": "mana_below", "threshold": 0.3}], open_buff={"enabled": True, "group": "乙"})
        self.model = self.keep(SkillModel(self.home, "塞特"))
        self.seen = []
        self.model.changed.connect(lambda structure: self.seen.append(structure))
        self.model.dirty_changed.connect(lambda dirty: self.seen.append(f"改过={dirty}"))
        self.model.reloaded.connect(lambda: self.seen.append("重画"))

    def test_read(self):
        self.assertEqual((self.model.groups(), [step["key"] for step in self.model.steps("甲")], self.model.first_skill("甲"), self.model.opening()),
                         (["甲", "乙"], ["A", "D"], "A", (True, "乙")))
        self.assertTrue(self.model.configured and not self.model.dirty)

    def test_groups(self):
        for name, why in (("", "1 到 80"), ("   ", "1 到 80"), ("长" * 81, "1 到 80"), ("a\nb", "1 到 80"), ("_x", "保留"), ("loop", "保留"), ("甲", "已经有")):
            with self.assertRaisesRegex(ValueError, why):
                self.model.add_group(name)
        self.assertEqual(self.seen, [])
        self.model.add_group("长" * 80)
        self.model.add_group(" 丙 ")
        self.assertEqual((self.model.groups()[-1], self.model.steps("丙"), self.model.first_skill("丙")), ("丙", [], None))
        self.assertEqual(self.seen, ["改过=True", True, True])
        self.assertEqual(self.model.copy_group("甲"), "甲 2")
        self.assertEqual(self.model.copy_group("甲"), "甲 3")
        self.model.set_steps("甲 2", [])
        self.assertEqual(len(self.model.steps("甲")), 2)

    def test_rename_and_delete(self):
        self.model.rename_group("甲", " 甲 ")
        self.assertFalse(self.model.dirty)
        self.model.rename_group("乙", "丁")
        self.assertEqual((self.model.loop["attack_cycle"], self.model.triggers[0]["group"], self.model.opening()), (["甲", "丁"], "丁", (True, "丁")))
        self.model.delete_group("丁")
        self.assertEqual((self.model.groups(), self.model.loop["attack_cycle"], self.model.triggers, self.model.opening()), (["甲"], ["甲"], [], (False, "")))

    def test_what_each_change_reports(self):
        """每种改动都要标成没保存，并且说清楚组有没有增减。"""
        for change, structure in ((lambda: self.model.add_group("新"), True), (lambda: self.model.rename_group("甲", "甲乙"), True), (lambda: self.model.copy_group("乙"), True),
                                  (lambda: self.model.delete_group("乙"), True), (lambda: self.model.set_steps("甲", []), False), (lambda: self.model.set_opening(True, "甲"), False)):
            self.model.load()
            self.seen.clear()
            change()
            self.assertEqual(self.seen, ["改过=True", structure])
        self.model.load()
        self.assertEqual(self.seen[2:], ["改过=False", "重画"])
        self.model.replace({"丙": skill("A")})
        self.assertEqual((self.seen[4:], self.model.groups()), (["改过=True", "重画"], ["丙"]))
        self.assertEqual((self.model.loop, self.model.triggers), ({}, []))

    def test_new_and_copied_groups(self):
        self.model.add_group("新")
        self.assertEqual(self.model.cfg["新"], {"steps": [], "hold_dir": True, "cooldown": 0})
        self.model.cfg["甲"].update(enabled=False, group="乙", cooldown=4, keys=["A"])
        copy = self.model.cfg[self.model.copy_group("甲")]
        self.assertEqual((copy["cooldown"], "enabled" in copy, "group" in copy), (4, False, False))
        self.model.set_steps("甲", [{"key": "F"}])
        self.assertNotIn("keys", self.model.cfg["甲"])

    def test_deleting_leaves_no_trace(self):
        self.model.cfg["_profiles"] = {"别的副本": {"loop": {"attack_cycle": ["乙", "甲"]}, "triggers": []}}
        self.model.delete_group("甲")
        self.assertEqual((self.model.cfg["open_buff"], self.model.cfg["_profiles"]["别的副本"]["loop"]["attack_cycle"]), ({"enabled": True, "group": "乙"}, ["乙"]))
        self.model.delete_group("乙")
        self.assertEqual((self.model.cfg["open_buff"], self.model.cfg["_profiles"]["别的副本"]["loop"]["attack_cycle"]), ({"enabled": False}, []))

    def test_opening_in_old_files(self):
        """旧配置没写哪一组：找叫 open_buff 或 form 的那一组，开没开看它自己。"""
        for cfg, found in (({"form": skill("A")}, (True, "form")), ({"form": {**skill("A"), "enabled": False}}, (False, "form")),
                           ({"form": skill("A"), "open_buff": {"enabled": False}}, (False, "form")), ({"甲": skill("A")}, (False, "")),
                           ({"form": skill("A"), "open_buff": {"group": "form"}}, (True, "form")), ({"form": skill("A"), "open_buff": 3}, (True, "form"))):
            self.model.cfg = cfg
            self.assertEqual(self.model.opening(), found, cfg)
        self.model.set_opening(False, "form")
        self.assertEqual(self.model.cfg["open_buff"], {"enabled": False, "group": "form"})

    def test_opening(self):
        self.model.set_opening(True, "甲")
        self.assertEqual(self.model.opening(), (True, "甲"))
        self.model.set_opening(True, "")
        self.assertEqual(self.model.opening(), (False, "甲"))
        files.write(self.home.role("J"), {"open_buff": skill("A"), "loop": {"attack_cycle": []}})
        self.model.switch("J")
        self.assertEqual(self.model.opening()[1], "open_buff")

    def test_save_and_outside_change(self):
        self.model.set_steps("甲", [{"key": "F"}])
        self.assertTrue(self.model.dirty)
        self.model.save()
        self.assertEqual((self.model.dirty, self.model.changed_outside()), (False, False))
        self.assertEqual(files.read(self.home.role("塞特"))["甲"]["steps"], [{"key": "F"}])
        self.role("塞特")
        import os
        os.utime(self.home.role("塞特"), (1, 1))
        self.assertEqual((self.model.changed_outside(), self.model.changed_outside()), (True, False))

    def test_broken_file(self):
        self.home.role("J").write_text("{坏", encoding="utf-8")
        self.model.switch("J")
        self.assertIn("读不出来", self.model.broken)
        self.assertEqual((self.model.groups(), self.model.cfg), ([], {"loop": {"attack_cycle": []}, "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "_speeds": {}}))
        self.model.switch("塞特")
        self.assertEqual(self.model.broken, "")
        self.model.switch("J")
        self.model.add_group("新")
        self.model.save()
        self.assertEqual((self.model.broken, len(list(self.home.skills.glob("J.坏了-*.json"))), files.read(self.home.role("J"))["新"]["steps"]), ("", 1, []))


class Keys(UiTest):
    def test_names(self):
        for code, keypad, name in ((0x41, False, "A"), (0x31, False, "1"), (0x61, True, "NUMPAD_1"), (0x68, True, "NUMPAD_8"), (0x26, True, "NUMPAD_8"),
                                   (0x26, False, "UP"), (0x2E, True, "NUMPAD_DOT"), (0x2D, True, "NUMPAD_0"), (0x0C, True, "NUMPAD_5"), (0x6F, True, "NUMPAD_DIV"),
                                   (0x90, False, "NUMLOCK"), (0x20, False, "SPACE"), (0x09, False, "TAB"), (0xC0, False, "`"), (0x0D, False, "ENTER"), (0xE5, False, None)):
            self.assertEqual(K.key_name(key(code, keypad=keypad)), name)
        self.assertEqual([K.shown(name) for name in ("A", "NUMPAD_7", "SPACE", "NUMPAD_DIV")], ["A", "小7", "空格", "小/"])

    def test_hotkey_text(self):
        self.assertEqual(K.hotkey_text(key(0x78)), "F9")
        self.assertEqual(K.hotkey_text(key(0x79, ctrl=True, alt=True, shift=True)), "Ctrl+Alt+Shift+F10")
        self.assertEqual(K.hotkey_text(key(0x1B)), "ESC")
        for code in (0x10, 0x11, 0x12, 0x5B, 0x6F):
            self.assertIsNone(K.hotkey_text(key(code, ctrl=True)))

    def send(self, bar, *events):
        for event in events:
            cell = next(cell for cells in bar.cells.values() for cell in cells if cell.isChecked())
            APP.sendEvent(cell, event)

    def test_only_catches_while_waiting(self):
        """没按下去的时候是普通按钮：Tab 换焦点，不会当成要设置的键。"""
        button, got = self.keep(K.Catcher("F9")), []
        button.pressed_key.connect(got.append)
        APP.sendEvent(button, key(0x41))
        self.assertEqual(got, [])
        button.setChecked(True)
        for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
            event = key(0x41, kind=kind)
            event.ignore()
            self.assertTrue(APP.sendEvent(button, event) and event.isAccepted())
        self.assertEqual(len(got), 1)
        self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.StrongFocus)

    def test_fill_the_bar(self):
        bar = self.keep(K.SkillBarKeys())
        told = []
        bar.changed.connect(lambda: told.append(1))
        self.assertEqual((bar.blank(), [len(cells) for cells in bar.cells.values()]), (23, [11, 12, 3]))
        bar.cells["top"][0].click()
        self.send(bar, key(0x51), key(0x09), key(0x20), key(0x51, again=True), key(0x41, kind=QEvent.Type.KeyRelease), key(0xE5), key(0x25))
        self.assertEqual((bar.keys()["top"][:5], len(told)), (["Q", "TAB", "SPACE", "LEFT", ""], 4))
        self.send(bar, key(0x1B))
        self.assertFalse(any(cell.isChecked() for cells in bar.cells.values() for cell in cells))
        bar.select("top", 10)
        self.send(bar, key(0x57), key(0x57))
        self.assertEqual((bar.keys()["top"][10], bar.keys()["bottom"][0], bar.repeated(), bar.blank()), ("W", "W", ["W"], 17))
        bar.select("bottom", 11)
        self.send(bar, key(0x2E, keypad=True))
        self.assertEqual(bar.keys()["bottom"][11], "NUMPAD_DOT")
        self.assertFalse(bar.cells["bottom"][11].isChecked())
        self.assertTrue(bar.cells["extra"][0].isChecked())      # 技能栏填完了接着填普通攻击、跳跃
        self.send(bar, key(0x58), key(0x43))
        self.assertEqual((bar.extra(), bar.blank()), ({"attack": "X", "jump": "C", "dungeon": ""}, 16))
        bar.select("extra", 0)
        self.send(bar, key(0x57))
        self.assertEqual(bar.repeated(), ["W"])                 # 和技能的键撞了
        for row, index, code in (("bottom", 11, 0x2E), ("bottom", 0, 0x08)):
            bar.select(row, index)
            self.send(bar, key(code))
            self.assertEqual(bar.keys()[row][index], "")


def wait(condition, seconds=20):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)
    return condition()


class Workers(UiTest):
    def test_queue(self):
        code = "import json,sys; print('第一行'); print('@anna ' + json.dumps({'kind':'progress','n':3})); print('@anna ' + json.dumps({'kind':'key','state':'down','vk':37}))"
        released, seen = [], []
        thread = workers.QueueThread([Job("mail", "邮件", [sys.executable, "-X", "utf8", "-c", code])], self.home.logs, "v0", cwd=program_folder(),
                                     keys=(released.append, lambda: released.append("鼠标")), core=cloud.Shared(b""))
        thread.log.connect(lambda text: seen.append(text))
        thread.event.connect(lambda job, event: seen.append((job.key, event.kind, event.data)))
        thread.finished_job.connect(lambda job, ok, seconds: seen.append((job.key, ok, seconds > 0)))
        thread.done.connect(lambda ok, _seconds: seen.append(ok))
        thread.start()
        self.assertTrue(wait(lambda: True in seen))
        thread.wait()
        self.assertEqual((seen, released), (["\n===== 邮件 =====", "第一行", ("mail", "progress", {"n": 3}), ("mail", True, True), True], [37]))
        self.assertIn("第一行", (self.home.logs / "运行日志.log").read_text(encoding="utf-8"))

    def test_work(self):
        seen = []
        for job in (lambda report: (report(1), "好了")[1], lambda report: 1 / 0, lambda report: None):
            work = workers.Work(job)
            work.progress.connect(lambda at: seen.append(("到", at)))
            work.done.connect(lambda result: seen.append(("成", result)))
            work.failed.connect(lambda text: seen.append(("败", text)))
            work.start()
            work.wait()
            pump()
        self.assertEqual(seen, [("到", 1), ("成", "好了"), ("败", "division by zero"), ("成", None)])

    def camera(self, frames):
        class Camera:
            def __init__(self, _hwnd=0):
                self.left = list(frames)

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def frame(self):
                item = self.left.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        return Camera

    def test_preview(self):
        light, black = np.full((4, 6, 3), (10, 20, 30), np.uint8), np.zeros((4, 6, 3), np.uint8)
        for frames, words in (([light, black], "全黑"), ([light, None], "截不到"), ([light, RuntimeError("断了")], "RuntimeError")):
            got, bad = [], []
            thread = workers.PreviewThread(7, self.camera(frames))
            thread.frame.connect(got.append)
            thread.failed.connect(bad.append)
            thread.start()
            thread.wait()
            pump()
            self.assertEqual(len(got), 1)
            self.assertIn(words, bad[0])
            self.assertEqual((got[0].width(), got[0].height(), got[0].pixelColor(5, 3).getRgb()[:3]), (6, 4, (30, 20, 10)))

    def test_look_once(self):
        light = np.full((4, 6, 3), 9, np.uint8)
        for frames, found in (([light], True), ([None], False), ([RuntimeError()], False)):
            with mock.patch.object(workers, "viewer", self.camera(frames)):
                self.assertEqual(workers.look_once(7) is not None, found)


if __name__ == "__main__":
    unittest.main()
