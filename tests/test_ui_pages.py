import json
import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_base import APP, Button, UiTest, config, files, key, pump, skill  # noqa: E402

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QFileDialog, QInputDialog  # noqa: E402

from anna.combat import presets  # noqa: E402
from anna.config import settings, share  # noqa: E402
from anna.ui import launch, page_run, skill_names, theme, tiles  # noqa: E402
from anna.ui.page_gates import GatesPage  # noqa: E402
from anna.ui.page_run import LogView, PotionChips, RunPage  # noqa: E402
from anna.ui.page_settings import SettingsPage, hotkey_problem  # noqa: E402
from anna.ui.page_skills import SkillsPage, step_marks  # noqa: E402
from anna.ui.widgets import Switch  # noqa: E402
from anna.vision import skillbar, skills  # noqa: E402
from anna.vision.gate import COLORS  # noqa: E402
from anna.vision.rewards import shared_tiers  # noqa: E402
from anna.vision.roles import CLASS_BY_NAME  # noqa: E402
from anna.vision.skillbar import BOTTOM_KEYS, BOTTOM_Y, SLOT, TOP_KEYS, TOP_Y, Layout, read_bar, slot_x  # noqa: E402


def reward(step, run, slot=1, role="银河", **item):
    return {"step": step, "run": run, "slot": slot, "role": role, **({"item": item} if step == "claim" else {})}


def page_skills_yes():
    from PySide6.QtWidgets import QMessageBox
    return QMessageBox.StandardButton.Yes


class RunPageTest(UiTest):
    def setUp(self):
        super().setUp()
        self.settings = settings.normalize({})
        self.page = self.keep(RunPage(self.settings))
        self.changes = []
        self.page.changed.connect(lambda: self.changes.append(1))

    def test_effects_have_to_be_off(self):
        """点开巴力先说要关掉所有技能特效：自己的、队友的、敌人的。"""
        self.page.rows["banquet"].open_options()
        text = self.page._tip.text()
        self.assertTrue(all(words in text for words in ("关掉所有技能特效", "自己的、队友的、敌人的都要关")), text)
        self.page._tip.close()

    def test_potions_of_each_task(self):
        """每个任务的选项里一排四个小图标，点一下开关，各记各的；收起来也看得到喝哪几种。"""
        off = {"pna": False, "exp": False, "drop": False, "heal": False}
        for name, kind in (("wavegate", "pna"), ("banquet", "drop")):
            row = self.page.rows[name]
            row.open_options()
            chips, = row.findChildren(PotionChips)
            self.assertEqual([(chip.text(), chip.accessibleName(), chip.icon().isNull()) for chip in chips.chips.values()],
                             [("PNA", "喝PNA 药", False), ("经验", "喝经验药", False), ("掉落", "喝掉落药", False), ("回血", "喝回血胶囊", False)])
            chips.chips["heal"].click()
            chips.chips[kind].click()
            chips.chips["heal"].click()
            self.assertEqual(self.settings["options"][name]["potions"], {**off, kind: True})
        self.assertIn("喝PNA药", self.page.rows["wavegate"]._summary.text())
        self.assertIn("喝掉落药", self.page.rows["banquet"]._summary.text())
        self.assertEqual(self.settings["options"]["trio"]["potions"], off)

    def test_rewards_switch(self):
        """不是任务，是下面的一个开关；打完哪些副本去领在菜单里勾。"""
        claim = self.page.claim
        self.assertNotIn("rewards", self.page.rows)
        self.assertEqual((claim.switch.isChecked(), claim.pick.text(), claim.pick.isEnabled()), (False, "所有副本", False))
        claim.switch.click()
        self.assertEqual((self.settings["claim"], claim.pick.isEnabled(), len(self.changes)), (True, True, 1))
        self.assertEqual([action.text() for action in claim.menu.actions()], ["波动门", "剪刀狐狸", "巴力", "懒惰博士的密室", "懒惰之储物舱", "深夜摩天大厦的舞会"])
        claim.picks["trio"].trigger()
        self.assertEqual((self.settings["options"]["rewards"]["trio"], claim.pick.text(), len(self.changes)), (False, "5 种副本", 2))
        for key in ("wavegate", "banquet", "chamber", "storage", "ball"):
            claim.picks[key].trigger()
        self.assertEqual(claim.pick.text(), "没选副本")
        self.settings.update(settings.normalize({"claim": False}))
        self.page.rebuild()                                                 # 从旧版搬来设置以后
        self.assertEqual((claim.switch.isChecked(), claim.pick.text()), (False, "所有副本"))

    def test_task_list(self):
        self.assertEqual(list(self.page.rows), ["wavegate", "trio", "banquet", "chamber", "storage", "ball", "boxes"])
        for name in ("banquet", "chamber", "storage", "ball", "boxes"):
            self.page.remove(name)
        self.page.rows["trio"].switch.setChecked(True)
        self.page.rows["wavegate"].switch.setChecked(False)
        self.assertEqual(self.settings["checked"], ["trio"])
        self.page.add("check")
        self.assertEqual((self.settings["tasks"], self.settings["checked"], list(self.page.rows)), (["wavegate", "trio", "check"], ["trio", "check"], ["wavegate", "trio", "check"]))
        for name in ("wavegate", "trio", "check"):
            self.page.remove(name)
        self.assertEqual((self.settings["tasks"], self.settings["checked"], self.page.rows, len(self.changes)), ([], [], {}, 11))

    def test_ball_has_two_ways(self):
        """单角色连刷可以随便排；多角色清疲劳固定在最下面，选项也不一样（用户 2026-12-31）。"""
        page, row = self.page, self.page.rows["ball"]
        page._nudge("ball", -1)
        self.assertEqual(self.settings["tasks"][-3:], ["ball", "storage", "boxes"])
        row.open_options()
        words = lambda: {one.text() for one in row.findChildren(page_run.QLabel) if not one.isHidden() and one.parent().parent() is row._body}      # noqa: E731
        self.assertTrue("打几把" in words() and "打几个角色" not in words())
        next(button for button in row.findChildren(page_run.QPushButton) if button.text() == "多角色清疲劳").click()
        pump()
        self.assertTrue({"打几个角色", "剩多少疲劳就换人"} <= words() and "打几把" not in words())
        keep = next(box for box in row.findChildren(page_run.Number) if box.suffix() == " 疲劳")
        keep.stepUp()
        self.assertEqual(self.settings["options"]["ball"]["keep"], 10)
        keep.lineEdit().setText("57 疲劳")                                  # 只收 10 的倍数
        keep.interpretText()
        self.assertEqual((keep.value(), self.settings["options"]["ball"]["keep"]), (50, 50))
        self.assertIn("剩 50 疲劳就换人", row._summary.text())
        self.assertEqual((self.settings["options"]["ball"]["mode"], self.settings["tasks"][-1], row.movable), ("rotate", "ball", False))
        self.assertIn("多角色清疲劳，10 个角色", row._summary.text())
        page._nudge("ball", -1) if row.movable else None
        page._nudge("storage", 1)                                           # 别的也越不过它
        page.add("check")
        self.assertEqual(self.settings["tasks"][-3:], ["storage", "check", "ball"])
        self.assertEqual(self.order()[-1], "ball")
        page.rows["ball"].set_movable(True)                                 # 跑完一轮还是固定着
        self.assertFalse(page.rows["ball"].movable)

    def test_wavegate_can_skip_the_weak(self):
        """波动门也能按战力换人，默认关着（用户 2026-12-31：和剪刀狐狸一样）。"""
        row = self.page.rows["wavegate"]
        row.open_options()
        self.assertIn("战力不够就换人", [one.text() for one in row.findChildren(page_run.QLabel)])
        least = next(box for box in row.findChildren(page_run.Number) if box.suffix() == " 万")
        self.assertFalse(least.isEnabled() or self.settings["options"]["wavegate"]["check_power"])
        switch = least.parent().findChild(page_run.Switch)
        switch.setChecked(True)
        least.setValue(20000)
        self.assertTrue(least.isEnabled())
        self.assertIn("战力不到 20000 万的跳过", row._summary.text())

    def test_tip_before_the_first_use(self):
        """点开剪刀狐狸时说清楚收藏夹和状态面板怎么摆；勾了「不再提示」以后不再弹。"""
        page = self.page
        page.rows["wavegate"].open_options()
        self.assertIsNone(page._tip)
        page.rows["trio"].open_options()
        for words in ("收藏夹组", "第一组", "1组", "玛格娜的悲剧", "杜格娜的喜剧", "一族最后的火焰狐狸"):
            self.assertIn(words, page._tip.text())
        page._tip.accept()                                  # 没勾：下次点开还提示
        self.assertEqual((page._tip, self.settings["tips_off"]), (None, []))
        page.rows["trio"].switch.setChecked(True)           # 刚提示过，打开开关时不重复弹
        self.assertIsNone(page._tip)
        page.rows["trio"]._open.setChecked(False)
        page.rows["trio"].open_options()
        self.assertTrue(page._never.isVisible())            # 真的看得见、点得到
        page._never.click()
        page._tip.accept()
        self.assertEqual(settings.normalize(self.settings)["tips_off"], ["trio"])
        page.rebuild()
        page.rows["trio"].open_options()
        self.assertIsNone(page._tip)

    def test_boxes(self):
        """开箱筛选：两个条件按 5 加减；点开时说清楚开始前要准备什么。"""
        row = self.page.rows["boxes"]
        row.open_options()
        for words in ("开箱筛选", "拿不回来", "没戴触发器的小号", "个人仓库", "克里斯蒂"):
            self.assertIn(words, self.page._tip.windowTitle() + self.page._tip.text())
        self.page._tip.accept()
        boxes = {box.accessibleName(): box for box in row.findChildren(page_run.Number)}
        damage = boxes["伤害量至少"]
        damage.stepUp()
        boxes["掉落率至少"].setValue(0)
        self.assertEqual(self.settings["options"]["boxes"], {"damage": 315, "drop": 0, "count": 0})
        self.assertEqual(row._summary.text(), "留 伤害量 ≥ 315，开完为止")

    def test_tip_when_switched_on_without_opening(self):
        self.page.rows["trio"].switch.setChecked(True)
        self.assertIsNotNone(self.page._tip)
        self.page._tip.accept()

    def test_banquet_options(self):
        row = self.page.rows["banquet"]
        wanted = []
        self.page.plan_wanted.connect(wanted.append)
        row.open_options()
        texts = [label.text() for label in row.findChildren(page_run.QLabel)]
        for text in ("你是", "打几趟", "五大在哪放", "一场最多打"):
            self.assertIn(text, texts)
        for text in ("训练场实测", "打几个角色", "同名角色最多", "战力不够就换人"):
            self.assertNotIn(text, texts)
        self.assertEqual(row.findChildren(page_run.RoleChips), [])
        team, five = row.findChildren(page_run.Segments)
        self.assertEqual((team.value(), five.value()), ("leader", "clones"))
        team.button("member").click()
        self.assertFalse(team.button("leader").isChecked())             # 选了这个就不是那个
        five.button("meteor").click()
        kept = self.settings["options"]["banquet"]
        self.assertEqual((kept["team"], kept["five_at"], row._summary.text()), ("member", "meteor", "队员，打 1 趟，陨石时放五大"))
        self.assertFalse(kept["solo_again"])                            # 单人重进要花门票，默认关着（用户 2027-01-01）

    def test_chamber_options(self):
        row = self.page.rows["chamber"]
        row.open_options()
        self.assertIn("不用放收藏夹", self.page._tip.text())
        self.page._tip.accept()
        self.assertEqual(row.findChildren(page_run.RoleChips), [])
        drop, = row.findChildren(page_run.Segments)                         # 沿用哪个副本的释放策略在「技能」页选
        self.assertEqual(drop.value(), "second")
        drop.button("third").click()
        self.assertEqual(self.settings["options"]["chamber"]["drop_from"], "third")

    def test_storage_options(self):
        """点开先说状态面板第一页和收藏夹都要放上；能选职业、能按战力排除（用户 2026-12-29）。"""
        row = self.page.rows["storage"]
        row.open_options()
        for words in ("副本状态面板", "1组", "第一页", "收藏夹组", "懒惰之储物舱"):
            self.assertIn(words, self.page._tip.text())
        self.page._tip.accept()
        words = {one.text() for one in row.findChildren(page_run.QLabel)}
        self.assertTrue({"打几个角色", "同名角色最多", "战力不够就换人"} <= words)
        self.assertFalse({"技能沿用哪个副本的", "训练场实测", "检查 PNA", "开局五大"} & words)
        row.findChild(page_run.RoleChips)._chips["J"].click()
        self.assertEqual(self.settings["options"]["storage"]["skip"], ["J"])

    def test_trio_has_no_training_ground(self):
        row = self.page.rows["trio"]
        row.open_options()
        self.page._tip.accept()
        words = {one.text() for one in row.findChildren(page_run.QLabel)}
        self.assertTrue("不看次数直接进" in words and "训练场实测" not in words)

    def test_goes_to_the_plan_of_the_dungeon(self):
        wanted = []
        self.page.plan_wanted.connect(wanted.append)
        row = self.page.rows["trio"]
        row.open_options()
        next(button for button in row.findChildren(page_run.Button) if button.text() == "去设置").click()
        self.assertEqual(wanted, ["trio"])

    def test_options(self):
        row = self.page.rows["wavegate"]
        row.open_options()
        boxes = {box.accessibleName(): box for box in row.findChildren(page_run.Number)}
        self.assertEqual(list(boxes), ["打几个角色", "同名角色最多", "一场最多打", "最低战力"])
        self.assertEqual([(box.minimum(), box.maximum(), box.value()) for box in boxes.values()], [(1, 99, 2), (0, 99, 0), (30, 900, 200), (1, 9999999, 10000)])
        boxes["打几个角色"].setValue(5)
        chips = row.findChild(page_run.RoleChips)
        chips._chips["塞特"].click()
        self.assertEqual((self.settings["options"]["wavegate"]["characters"], self.settings["options"]["wavegate"]["skip"]), (5, ["塞特"]))
        self.assertEqual(row._summary.text(), "打 5 个角色，22 种职业参加")
        chips._all(lambda on: not on)
        self.assertEqual(len(self.settings["options"]["wavegate"]["skip"]), 22)
        chips._all(lambda _on: True)
        self.assertEqual(self.settings["options"]["wavegate"]["skip"], [])
        row._open.setChecked(False)
        self.assertTrue(row._body.isHidden())

    def test_retries(self):
        box = self.page.retries
        self.assertEqual((box.minimum(), box.maximum(), box.value()), (0, 99, 3))
        box.setValue(7)
        self.assertEqual((self.settings["retries"], len(self.changes)), (7, 1))
        self.settings["retries"] = 4                            # 从旧版搬来以后重新显示，不算用户改的
        self.page.rebuild()
        self.assertEqual((box.value(), len(self.changes)), (4, 1))

    def test_together(self):
        self.assertFalse(self.page.together.isChecked())
        self.page.together.setChecked(True)
        self.assertEqual((self.settings["together"], len(self.changes)), (True, 1))
        self.settings["together"] = False
        self.page.rebuild()
        self.assertEqual((self.page.together.isChecked(), len(self.changes)), (False, 1))
        page = self.page
        page.show_running()
        page.show_job("together", "波动门、剪刀狐狸 一起打", pausable=True, members=("wavegate", "trio"))
        page.show_job_done("together", True, 65)
        states = [page.rows[name].state.text() for name in ("wavegate", "trio")]
        self.assertEqual(states, ["做完了，1 分 05 秒"] * 2)

    def test_single_options(self):
        self.page.add("single")
        row = self.page.rows["single"]
        row.open_options()
        role = next(box for box in row.findChildren(page_run.Choice))
        role.setCurrentIndex(role.findData("J"))
        switches = {box.accessibleName(): box for box in row.findChildren(page_run.Switch)}
        switches["只测战斗循环"].setChecked(True)
        switches["写出撞墙读数"].setChecked(True)
        self.assertEqual(self.settings["options"]["single"], {"role": "J", "runs": 1, "fight_seconds": 200, "fight_only": True, "stuck_debug": True,
                                                                 "potions": {"pna": False, "exp": False, "drop": False, "heal": False}})

    def test_running(self):
        page = self.page
        page.show_running()
        page.show_job("wavegate", "波动门", pausable=True)
        self.assertEqual((page._start.isHidden(), page._pause.isHidden(), page._stop.isHidden(), page._add.isEnabled()), (True, False, False, False))
        page.show_progress({"completed": 1, "characters": 3, "role": "银河", "runs": 5})
        self.assertIn("银河，打完 1 / 3 个角色，成功 5 趟，已运行 0 秒", page._detail.text())
        self.assertEqual((page._bar.value(), page._bar.maximum()), (1, 3))
        page.show_paused(True)
        self.assertEqual(page._pause.text(), "继续")
        self.assertIn("已暂停", page._detail.text())
        page._paused_at -= 100
        page._started -= 107
        self.assertIn("已暂停 7 秒", (page._tick(), page._detail.text())[1])
        page.show_paused(False)
        self.assertIn("已运行", page._detail.text())
        page.show_job_done("wavegate", True, 3700)
        self.assertEqual(page.rows["wavegate"].state.text(), "做完了，1 小时 01 分")
        page.show_job("mail", "邮件", pausable=False)
        self.assertTrue(page._pause.isHidden())
        page.show_idle("全部做完了", "")
        self.assertEqual((page._start.isHidden(), page._stop.isHidden(), page._add.isEnabled()), (False, True, True))
        self.assertEqual([page_run.duration(value) for value in (59.9, 61, 3600)], ["59 秒", "1 分 01 秒", "1 小时 00 分"])

    def test_rewards(self):
        page = self.page
        for event in (reward("start", 1), reward("claim", 1, color="blue", reward="宠物核心", qty=20), reward("clear", 1), reward("start", 2),
                      reward("claim", 2, color="blue", reward="宠物核心", qty=5), reward("claim", 2, color="purple", reward="", qty=None),
                      reward("start", 3, 2, "J"), reward("claim", 3, 2, "J", color="", reward="强化剂", qty=0), reward("clear", 3, 2, "J")):
            page.receive(event)
        self.assertEqual(page.strip.runs, {1: {"color": "blue", "clear": True, "role": "银河"}, 2: {"color": "purple", "clear": False, "role": "银河"},
                                           3: {"color": None, "clear": True, "role": "J"}})
        rewards = page.rewards
        self.assertEqual(rewards._total.text(), "2 个角色，通关 2 趟，领奖 4 次")
        self.assertEqual(page_run.totals([item for items in rewards.items.values() for item in items]),
                         [("blue", "宠物核心", "× 25"), ("purple", "没认出的奖励", "1 次"), ("", "强化剂", "1 次")])
        rewards._who.setCurrentIndex(2)
        self.assertEqual(rewards._total.text(), "1 个角色，通关 1 趟，领奖 1 次")
        page.show_running()
        self.assertEqual((page.strip.runs, rewards.items, rewards._who.count()), ({}, {}, 1))

    def test_two_tasks_do_not_overwrite_each_other(self):
        """波动门打完接着打剪刀狐狸：两边都从第 1 趟数起，后一个不能把前一个的奖励盖掉（2026-12-24 反馈）。"""
        page = self.page
        page.show_running()
        page.show_job("wavegate", "波动门", pausable=True)
        for event in (reward("start", 1), reward("claim", 1, color="blue", reward="彩虹次元精髓", qty=300), reward("clear", 1),
                      reward("start", 2, 2, "J"), reward("claim", 2, 2, "J", color="green", reward="普通强化燃料", qty=5), reward("clear", 2, 2, "J")):
            page.receive(event)
        page.show_job("trio", "剪刀狐狸", pausable=True)
        for _ in range(2):                                  # 重试时会把断点里的从头再报一遍，不能加两次
            for event in (reward("start", 1), reward("claim", 1, color="", reward="玛格娜 额外奖励", qty=None), reward("clear", 1)):
                page.receive(event)
        self.assertEqual(page.rewards._total.text(), "3 个角色，通关 3 趟，领奖 3 次")
        self.assertEqual([page.rewards._who.itemText(row) for row in range(4)], ["全部角色", "1. 银河", "2. J", "3. 银河（剪刀狐狸）"])
        self.assertEqual((sorted(page.strip.runs), page.strip.runs[1]["color"]), ([1, 2, 3], "blue"))
        page.show_running()
        page.show_job("trio", "剪刀狐狸", pausable=True)
        page.receive(reward("start", 1))
        self.assertEqual(list(page.strip.runs), [1])        # 下一次运行重新数

    def test_every_reward_has_a_picture(self):
        from anna.vision import rewards
        for color, items in rewards.shared_tiers().items():
            for item in items:
                for seen in (color, "", "?"):               # 门色没认出来、认错了也照样有
                    self.assertIsNotNone(page_run.reward_picture(seen, item["name"]), (seen, item["name"]))
        self.assertIsNone(page_run.reward_picture("", "玛格娜 额外奖励"))

    def test_a_colour_seen_once_is_kept(self):
        items = [{"color": color, "reward": "宠物核心", "qty": 20} for color in ("", "yellow", "")]
        self.assertEqual(page_run.totals(items), [("yellow", "宠物核心", "× 60")])

    # ------------------------------------------------------------ 换任务的次序
    def mouse(self, row, kind, at):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        point = row.mapToGlobal(row.rect().center())
        point.setY(at)
        button = Qt.MouseButton.LeftButton
        QApplication.sendEvent(row, QMouseEvent(kind, QPointF(row.mapFromGlobal(point)), QPointF(point), button, button, Qt.KeyboardModifier.NoModifier))

    def order(self):
        body = self.page._list.body
        return [body.itemAt(index).widget().name for index in range(body.count()) if body.itemAt(index).widget()]

    def test_drag_changes_the_order_of_the_tasks(self):
        from PySide6.QtCore import QEvent
        page, (press, move, release) = self.page, (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease)
        for name in ("banquet", "chamber", "storage", "boxes"):
            page.remove(name)
        self.settings["options"]["ball"]["mode"] = "rotate"
        page.rebuild()
        self.changes.clear()
        page.resize(1100, 760)
        page.show()
        row = page.rows["trio"]
        centre = lambda name: page.rows[name].mapToGlobal(page.rows[name].rect().center()).y()  # noqa: E731
        self.mouse(row, press, centre("trio"))
        self.mouse(row, move, centre("trio") - 2)
        self.assertEqual(self.order(), ["wavegate", "trio", "ball"])        # 手抖一下不算拖
        self.mouse(row, move, centre("wavegate") - 6)
        self.assertEqual((self.order(), self.changes), (["trio", "wavegate", "ball"], []))
        self.mouse(row, move, centre("ball") + 6)                           # 最下面那张固定着，越不过去
        self.assertEqual(self.order(), ["wavegate", "trio", "ball"])
        self.mouse(row, move, centre("wavegate") - 6)
        self.mouse(row, release, centre("wavegate"))
        self.assertEqual((self.order(), self.settings["tasks"], len(self.changes)), (["trio", "wavegate", "ball"], ["trio", "wavegate", "ball"], 1))
        last = page.rows["ball"]                                            # 它自己也拖不动，跑完一轮还是
        page.show_running()
        page.show_idle()
        self.mouse(last, press, centre("ball"))
        self.mouse(last, move, centre("trio") - 6)
        self.mouse(last, release, centre("trio"))
        self.assertEqual((self.order()[-1], last.movable, last.grip.isVisible()), ("ball", False, False))
        for each in page.rows.values():
            each.set_movable(True)
        self.assertIs(page.rows["trio"], row)                               # 没有重画，展开着的选项还在
        self.mouse(row, press, centre("trio"))
        self.mouse(row, move, centre("wavegate") + 6)
        self.mouse(row, release, centre("trio"))
        self.assertEqual(self.settings["tasks"], ["wavegate", "trio", "ball"])
        self.settings["checked"] = ["trio", "ball", "wavegate"]
        page._nudge("trio", -1)
        page._nudge("trio", -1)
        page._nudge("trio", -1)
        self.assertEqual([job.key for job in launch.jobs(self.home, self.settings, "")], ["trio", "wavegate", "ball"])      # 真的照这个次序做
        page.show_running()
        self.mouse(row, press, centre("trio"))
        self.mouse(row, move, centre("wavegate") + 6)
        self.assertEqual(self.order()[0], "trio")                           # 正在做的时候不能换

    def test_one_gate_for_each_real_run(self):
        """没挑到门的不画：以前每个角色都先有一个空框，像是漏打了。进门时就有颜色，通关了填实。"""
        strip = self.keep(page_run.RunStrip())
        strip.resize(300, 28)

        def tell(step, run, **more):
            strip.receive({"step": step, "run": run, "role": "银河", "slot": 1, **more})
        tell("start", 1)
        self.assertEqual(strip.tip(5), "第 1 趟，银河，没认出门色，还没打完，或者没打过")
        tell("void", 1)
        self.assertEqual((strip.runs, strip.tip(5)), ({}, ""))
        tell("start", 2)
        tell("gate", 2, color="green")
        self.assertEqual((strip.runs[2]["color"], strip.runs[2]["clear"]), ("green", False))
        tell("clear", 2)
        tell("start", 3)
        self.assertEqual((strip.tip(5), strip.tip(60)), ("第 1 趟，银河，绿门，通关", ""))
        self.assertIn("第 2 趟", strip.tip(30))
        self.assertFalse(strip.grab().isNull())


    def test_log(self):
        for line, piece in (("  [奖励] 蓝门 宠物核心×20  紫门 强化剂×3", f'color:{theme.GATES["blue"]}">蓝门 宠物核心×20<'), ("[警告] 小心", theme.LIGHT.warn),
                            ("[退出码 1]", theme.LIGHT.bad), ("===== 邮件 =====", theme.LIGHT.accent), ("<b>&", "&lt;b&gt;&amp;")):
            self.assertIn(piece, LogView.markup(line))
        log = self.page.log
        log.write("第一行\n  第二行 <x>")
        self.assertEqual(log.toPlainText().replace("\xa0", " "), "第一行\n  第二行 <x>")
        log.write("===== 邮件 =====")
        self.addCleanup(theme.apply, APP, False)
        theme.apply(APP, True)
        self.assertIn(theme.DARK.accent.lower(), log.toHtml().lower())
        self.assertNotIn(theme.LIGHT.accent.lower(), log.toHtml().lower())
        self.assertEqual(log.toPlainText().count("\n"), 2)
        log.clear()
        log.theme_changed()
        self.assertEqual(log.toPlainText(), "")

    def test_tabs(self):
        seen = []
        self.page.preview.connect(seen.append)
        self.page.show_tab("picture")
        self.assertEqual((self.page.tabs.value(), seen, self.page._shot.isHidden(), self.page._clear.isHidden()), ("picture", [True], False, True))
        self.page.show_game("最小化了", "warn", minimized=True)
        self.assertFalse(self.page._restore.isHidden())


class SkillsPageTest(UiTest):
    def setUp(self):
        super().setUp()
        self.role("银河", triggers=[{"enabled": True, "when": "mana_below", "threshold": 0.3, "group": "乙"}])
        self.page = self.keep(SkillsPage(self.home, "银河"))
        self.page._watch.stop()
        self.model, self.groups = self.page.model, self.page.groups
        self.said = []
        self.page.say.connect(lambda text, bad: self.said.append((text, bad)))
        self.own = [name for name in self.model.icons if name.isascii() and not name.startswith(("PET", "POTION"))][:3]

    def steps(self, group="甲"):
        return [step["key"] for step in self.model.steps(group)]

    def test_marks(self):
        cfg = {"_seconds": [0.2, 0.3, 0.5, 0.8, 1.2], "_speeds": {"A": 3}}
        self.assertEqual(step_marks(cfg, {"key": "A"}), {"note": "0.8 秒", "badge": "", "hold": ""})
        self.assertEqual({**step_marks(cfg, {"key": "A", "casts": 3, "dir": "UP", "hold_seconds": 1.5}), "note": ""}, {"note": "", "badge": "×3↑", "hold": "按 1.5"})

    def test_edit_steps(self):
        a, b, c = self.own
        self.groups.insert(a, 0)
        self.groups.insert(b, 1)
        self.groups.insert("没有这个技能", 0)
        self.assertEqual(self.steps(), [a, b, "A", "D"])
        self.groups._steps.setCurrentRow(1)
        self.groups._steps.drop("", 0, own=True)
        self.assertEqual((self.steps(), self.groups._steps.currentRow()), ([b, a, "A", "D"], 0))
        self.groups._steps.drop("", 4, own=True)
        self.assertEqual((self.steps(), self.groups._steps.currentRow()), ([a, "A", "D", b], 3))
        self.groups._steps.drop(c, 1, own=False)
        self.assertEqual(self.steps(), [a, c, "A", "D", b])
        self.groups._copy(1)
        self.groups._steps.setCurrentRow(0)
        self.groups.remove()
        self.assertEqual(self.steps(), [c, c, "A", "D", b])
        self.groups._catalog.itemClicked.emit(self.groups._catalog.item(0))
        self.assertEqual(self.steps()[-1], self.groups._catalog.item(0).data(tiles.KEY))
        self.assertTrue(self.model.dirty)

    def test_dropping_in_place_changes_nothing(self):
        moves = []
        self.groups._steps.moved.connect(lambda old, new: moves.append((old, new)))
        self.groups._steps.setCurrentRow(1)
        self.groups._steps.drop("", 1, own=True)
        self.groups._steps.drop("", 2, own=True)
        self.assertEqual((moves, self.model.dirty), ([], False))

    def test_step_settings(self):
        panel = self.groups._panel
        self.assertFalse(panel._casts.isEnabled())
        self.groups._steps.setCurrentRow(1)
        panel._casts.setValue(3)
        panel._long.setChecked(True)
        panel._hold.setValue(1.25)
        panel._dir.button("DOWN").click()
        self.assertEqual(self.model.steps("甲")[1], {"key": "D", "casts": 3, "hold_seconds": 1.25, "dir": "DOWN"})
        self.assertEqual(self.groups._steps.item(1).data(tiles.BADGE), "×3↓")
        panel._casts.setValue(1)
        panel._long.setChecked(False)
        panel._dir.button("").click()
        self.assertEqual(self.model.steps("甲"), [{"key": "A"}, {"key": "D"}])
        self.groups._steps.setCurrentRow(0)
        self.assertEqual((panel._casts.value(), self.model.steps("甲")), (1, [{"key": "A"}, {"key": "D"}]))

    def test_groups(self):
        with mock.patch.object(QInputDialog, "getText", side_effect=[("丙", True), ("丁", True), ("x", False), ("甲", True)]):
            self.groups.new()
            self.assertEqual((self.groups.group, self.model.groups()), ("丙", ["甲", "乙", "丙"]))
            self.groups.rename()
            self.assertEqual((self.groups.group, self.model.groups()), ("丁", ["甲", "乙", "丁"]))
            self.groups.new()
            self.answer(None, kind="warning")
            self.groups.new()
        self.assertEqual((self.asked, self.model.groups()), ([("名字不能用", "已经有一个叫「甲」的组了")], ["甲", "乙", "丁"]))
        self.groups._copy_group("甲")
        self.assertEqual(self.groups.group, "甲 2")
        self.answer(Button.No, Button.Yes)
        self.groups.delete()
        self.assertIn("甲 2", self.model.groups())
        self.groups.delete()
        self.assertEqual((self.model.groups(), self.groups.group), (["甲", "乙", "丁"], "甲"))

    def test_catalog(self):
        def shown():
            return [self.groups._catalog.item(row).data(tiles.KEY) for row in range(self.groups._catalog.count())]
        own = shown()
        self.groups._kind.button("common").click()
        common = shown()
        from anna.vision.skills import CURRENT_PET, PETS
        self.assertFalse(set(own) & set(common))
        self.assertEqual([name for name in common if name in PETS or name == CURRENT_PET], [CURRENT_PET])
        self.assertFalse([name for name in own + common if name.startswith("药水")])

    def test_potions_in_an_old_preset(self):
        path = self.home.role(self.model.role)
        data = files.read(path)
        data["药"] = {"steps": [{"key": "药水·紫色胶囊"}]}
        files.write(path, data)
        self.model.load()
        self.assertNotIn("药", self.model.groups())
        self.assertIn("「喝药」", self.page._warning.text())
        self.model.touch()
        self.model.save()
        self.page._refresh_state()
        self.assertNotIn("自动喝药", self.page._warning.text())
        self.assertNotIn("药水", path.read_text(encoding="utf-8"))

    def test_plan(self):
        plan, loop = self.page.plan, self.model.loop
        plan._append("甲")
        self.assertEqual((loop["attack_cycle"], plan._cycle.currentRow()), (["甲", "乙", "甲"], 2))
        plan._drop(0)
        plan._drop(-1)
        self.assertEqual(loop["attack_cycle"], ["乙", "甲"])
        plan._cycle.insertItem(1, plan._cycle.takeItem(0))
        plan._save_cycle()
        self.assertEqual(loop["attack_cycle"], ["甲", "乙"])
        self.assertTrue(plan._interval.isHidden())
        plan._priority.setCurrentIndex(plan._priority.findData("乙"))
        plan._priority_on.setChecked(True)
        plan._mode.setCurrentIndex(1)
        plan._interval.setValue(3.5)
        self.assertEqual((loop["priority"], plan._interval.isHidden()), ({"enabled": True, "group": "乙", "mode": "timer", "interval": 3.5}, False))
        plan._opening.setCurrentIndex(plan._opening.findData("甲"))
        plan._opening_on.setChecked(True)
        self.assertEqual(self.model.opening(), (True, "甲"))

    def test_triggers(self):
        plan = self.page.plan
        plan._add_rule()
        self.assertEqual(self.model.triggers[1], {"enabled": True, "when": "mana_below", "threshold": 0.5, "group": "甲"})
        row = plan._rules.itemAt(1).widget()
        row._percent.setValue(35)
        row._kind.setCurrentIndex(row._kind.findData("hp_below"))
        row._group.setCurrentIndex(row._group.findData("乙"))
        row._on.setChecked(False)
        self.assertEqual(self.model.triggers[1], {"enabled": False, "when": "hp_below", "threshold": 0.35, "group": "乙"})
        plan._drop_rule(0)
        self.assertEqual((len(self.model.triggers), plan._rules.count()), (1, 1))
        plan._drop_rule(0)
        self.assertEqual((self.model.triggers, plan._rules.count()), ([], 1))

    def test_dungeons_that_borrow_a_plan(self):
        """密室、储物舱、舞会没有自己的一套：切过去是选沿用哪个副本的，选了马上算数，别的都收起来（用户 2026-12-31）。"""
        plan, told = self.page.plan, []
        plan.borrowed.connect(lambda: told.append(1))
        self.page._show_tab("plan")
        self.assertEqual([plan.dungeons.button(key).text() for key in ("wavegate", "trio", "banquet", "chamber", "storage", "ball")], ["波动门", "剪刀狐狸", "巴力", "密室", "储物舱", "舞会"])
        for dungeon in ("chamber", "ball"):
            plan.dungeons.button(dungeon).click()
            self.assertEqual((plan._borrow.isHidden(), plan._scroll.isHidden(), plan._forget.isHidden(), plan.source.value()), (False, True, True, "wavegate"))
            plan.source.button("trio").click()
            self.assertEqual(plan.options[dungeon]["plan"], "trio")
        self.assertEqual((len(told), plan.options["storage"]["plan"], self.page.model.dirty), (2, "wavegate", False))
        self.page.choose("J")                                               # 换个角色看，还停在这个副本上
        self.assertEqual((plan.showing, plan.source.value(), plan._scroll.isHidden()), ("ball", "trio", True))
        next(button for button in plan._borrow.findChildren(page_run.Button) if button.text() == "去看那一套").click()
        self.assertEqual((plan.showing, self.page.model.dungeon, plan._borrow.isHidden(), plan._scroll.isHidden()), ("trio", "trio", True, False))

    def test_each_dungeon_has_its_own_plan(self):
        """剪刀狐狸没编过时照波动门的显示和放；一改就有自己的一套，波动门不变；能改回去。"""
        from anna.config import skills
        plan, model = self.page.plan, self.model
        for name in ("清怪", "打王"):
            if name not in model.cfg:
                model.add_group(name)
                model.set_steps(name, [{"key": "强制打断"}])
        model.loop["attack_cycle"] = ["清怪"]
        rules = len(model.triggers)
        model.save()
        role = model.role
        cycle = lambda dungeon: skills.for_task(self.home, role, dungeon)["loop"]["attack_cycle"]  # noqa: E731
        self.page.show_plan("trio")
        self.assertEqual((self.page.tabs.value(), plan.dungeons.value(), plan._five.isHidden()), ("plan", "trio", False))
        self.assertEqual((model.own_plan, model.dirty, model.loop["attack_cycle"], cycle("trio")), (False, False, ["清怪"], ["清怪"]))
        self.assertTrue(plan._forget.isHidden())
        plan._append("打王")
        plan._add_rule()
        self.assertEqual((model.own_plan, model.dirty, plan._forget.isHidden()), (True, True, False))
        model.save()
        model.load()
        self.assertEqual((cycle("trio"), cycle("wavegate")), (["清怪", "打王"], ["清怪"]))
        self.assertEqual((len(skills.for_task(self.home, role, "trio")["triggers"]), len(skills.for_task(self.home, role, "wavegate")["triggers"])), (rules + 1, rules))
        self.assertEqual(plan._cycle.count(), 2)            # 重新载入以后还停在剪刀狐狸这一套
        plan.show_dungeon("wavegate")
        self.assertEqual((plan._cycle.count(), plan._five.isHidden(), plan._forget.isHidden()), (1, True, True))
        model.rename_group("打王", "打首领")                 # 改名删组，两套都跟着改
        plan.show_dungeon("trio")
        self.assertEqual(model.loop["attack_cycle"], ["清怪", "打首领"])
        model.delete_group("清怪")
        self.assertEqual(model.loop["attack_cycle"], ["打首领"])
        model.loop["attack_cycle"] = ["没有"]
        self.assertIn("剪刀狐狸的输出循环用了不存在的组「没有」", model.problems())
        with mock.patch("anna.ui.page_skills.QMessageBox.question", return_value=page_skills_yes()):
            plan._forget_plan()
        self.assertEqual((model.own_plan, model.loop["attack_cycle"]), (False, []))

    def test_opening_of_a_dungeon(self):
        from anna.config import skills
        model, plan = self.model, self.page.plan
        model.add_group("开场")
        model.set_steps("开场", [{"key": "超能爆发"}])
        model.loop["attack_cycle"] = ["开场"]
        plan.show_dungeon("trio")
        before = model._main_opening()
        plan._opening.setCurrentIndex(plan._opening.findData("开场"))
        plan._opening_on.setChecked(True)
        self.assertEqual((model.opening(), model._main_opening()), ((True, "开场"), before))
        model.save()
        self.assertEqual(skills.for_task(self.home, model.role, "trio")["open_buff"], {"enabled": True, "group": "开场"})

    def test_editing_a_rule_after_changing_the_ultimate(self):
        """换终结技不算改释放策略，但是之后改的条件触发不能丢。"""
        model, plan = self.model, self.page.plan
        model.add_group("回蓝")
        model.cfg["triggers"] = [{"enabled": True, "when": "mana_below", "threshold": 0.5, "group": "回蓝"}]
        plan.show_dungeon("trio")
        plan._ultimate_menu().actions()[1].trigger()
        self.assertFalse(model.own_plan)
        plan._rules.itemAt(0).widget()._percent.setValue(30)
        self.assertTrue(model.own_plan)
        self.assertEqual((model.triggers[0]["threshold"], model.cfg["triggers"][0]["threshold"]), (0.3, 0.5))

    def test_auto_strong_is_for_one_role(self):
        """自动强普只有银河有，开关存在角色的预设里，所有副本共用。"""
        plan = self.page.plan
        self.model.switch("塞特")
        self.assertTrue(plan._strike.isHidden())
        self.model.switch("银河")
        self.assertFalse(plan._strike.isHidden())
        self.assertFalse(plan._strong.isChecked())
        plan._strong.click()
        self.assertEqual((self.model.cfg.get("_auto_strong"), self.model.auto_strong), (True, True))
        plan._strong.click()
        self.assertNotIn("_auto_strong", self.model.cfg)

    def test_time_after_the_strike(self):
        """后摇：开关和秒数都能改，存得住；没碰过的不往配置里写。"""
        plan = self.page.plan
        self.model.switch("银河")
        self.assertEqual((plan._after_on.isChecked(), plan._after.value(), plan._after_row.isEnabled()), (True, 0.5, False))
        plan._strong.click()
        self.assertTrue(plan._after_row.isEnabled())
        self.assertNotIn("_strong_after", self.model.cfg)
        plan._after.setValue(0.8)
        self.assertEqual(self.model.cfg["_strong_after"], {"on": True, "seconds": 0.8})
        plan._after_on.click()
        self.assertEqual((self.model.cfg["_strong_after"], plan._after.isEnabled()), ({"on": False, "seconds": 0.8}, False))
        self.assertEqual(presets.unpack(presets.pack(self.model.cfg))["_strong_after"], {"on": False, "seconds": 0.8})

    def test_only_the_ultimate_is_kept_for_baal(self):
        """强制打断、超能爆发、宠物是剪刀狐狸的流程，巴力只留终结技（用户 2026-12-24）。"""
        plan = self.page.plan
        for dungeon, hidden in (("trio", False), ("banquet", True)):
            plan.show_dungeon(dungeon)
            self.assertEqual((plan._five.isHidden(), {part.isHidden() for part in plan._before}), (False, {hidden}))

    def test_ultimate_can_be_changed(self):
        """「开局五大」：前三个固定，终结技能换，换了记在这个角色的配置里，再选默认的就去掉。"""
        plan = self.page.plan
        self.assertEqual((len(plan._fixed), plan._ultimate.text(), self.model.dirty), (3, "终结技（默认）", False))
        menu = plan._ultimate_menu()
        texts = [action.text() for action in menu.actions()]
        self.assertEqual(texts[0], "默认的终结技　✓")
        self.assertFalse({"强制打断", "超能爆发"} & set(texts))
        menu.actions()[1].trigger()
        chosen = self.model.cfg["_ultimate"]
        self.assertEqual((self.model.ultimate(), self.model.dirty), (chosen, True))
        self.assertNotEqual(plan._ultimate.text(), "终结技（默认）")
        self.model.save()
        self.model.load()
        self.assertEqual(self.model.ultimate(), chosen)
        plan._ultimate_menu().actions()[0].trigger()
        self.assertNotIn("_ultimate", self.model.cfg)

    def test_opening_the_page_changes_nothing(self):
        before = json.dumps(self.model.cfg, ensure_ascii=False, sort_keys=True)
        for name in ("plan", "speed", "groups"):
            self.page._show_tab(name)
            pump()
        self.assertEqual((json.dumps(self.model.cfg, ensure_ascii=False, sort_keys=True), self.model.dirty), (before, False))

    def test_speed(self):
        speed, name = self.page.speed, self.own[0]
        speed._boxes[4].setValue(2.5)
        speed.assign(name, 4)
        pump()
        self.assertEqual(self.model.cfg["_seconds"][4], 2.5)
        self.assertIn(name, [speed._lists[4].item(row).data(tiles.KEY) for row in range(speed._lists[4].count())])
        self.assertEqual(step_marks(self.model.cfg, {"key": name})["note"], "2.5 秒")

    def test_switch_role(self):
        self.page.roles.choose("J")
        self.assertEqual(self.model.role, "银河")
        self.groups.insert(self.own[0], 0)
        self.answer(Button.Cancel, Button.Discard, Button.Save)
        self.page.choose("J")
        self.assertEqual(self.model.role, "银河")
        self.page.choose("J")
        self.assertEqual((self.model.role, self.model.dirty, self.model.configured), ("J", False, False))
        self.model.add_group("新")
        self.page.choose("银河")
        self.assertEqual((self.model.role, self.steps(), self.home.role("J").is_file()), ("银河", ["A", "D"], True))

    def test_save_failure_keeps_the_changes(self):
        self.groups.insert(self.own[0], 0)
        with mock.patch.object(files, "write", side_effect=OSError("磁盘满了")):
            self.assertFalse(self.page.save())
        self.assertEqual((self.model.dirty, self.said), (True, [("没保存上：磁盘满了", True)]))
        self.assertTrue(self.page.save())
        self.assertEqual(self.page._state.text(), "已保存")

    def test_changed_outside(self):
        files.write(self.home.role("银河"), config(丙=skill("A")))
        self.model._stamp = 0
        self.page._look_outside()
        self.assertEqual((self.model.groups(), self.said[-1][1]), (["甲", "乙", "丙"], False))
        self.model.touch()
        self.model._stamp = 0
        self.page._look_outside()
        self.assertTrue(self.said[-1][1] and self.model.dirty)

    def test_warning(self):
        self.assertTrue(self.page._warning.isHidden())
        self.model.loop["attack_cycle"].append("没有的组")
        self.model.touch()
        self.assertIn("没有的组", self.page._warning.text())

    def test_presets(self):
        place = self.folder / "预设.json"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(place), "")):
            self.page.export_preset()
        self.assertEqual(share.read_file(place)["format"], share.FORMAT)
        self.model.set_steps("甲", [])
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(place), "")):
            self.answer(Button.No, Button.Yes)
            self.page.import_preset()
            self.assertEqual(self.steps(), [])
            self.page.import_preset()
        self.assertEqual((self.steps(), self.model.dirty), (["A", "D"], True))
        text = self.asked[0][1]
        self.assertIn("「银河」导入 2 个技能组：甲、乙", text)
        self.assertIn("其中 2 个会换掉同名的组：甲、乙", text)
        self.assertIn("预设里有直接按的键：A、D、F", text)

    def test_bad_presets(self):
        place = self.folder / "坏.json"
        place.write_text("{", encoding="utf-8")
        self.answer(None, None, kind="warning")
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(place), "")):
            self.page.import_preset()
        self.model.loop["attack_cycle"] = ["没有的组"]
        with mock.patch.object(QFileDialog, "getSaveFileName") as chooser:
            self.page.export_preset()
        chooser.assert_not_called()
        self.assertEqual([title for title, _text in self.asked], ["这个预设不能用", "现在还不能导出"])


class GatesPageTest(UiTest):
    def setUp(self):
        super().setUp()
        self.page = self.keep(GatesPage(self.home))

    def test_what_is_shown_is_what_is_saved(self):
        tiers = shared_tiers()
        names = [item["name"] for item in tiers["purple"]]
        cfg = settings.filters.normalize({
            "accept_colors": ["purple", "red"], "rewards_by_color": {**{color: [] for color in COLORS}, "purple": [names[3], names[0]]},
            "order_by_color": {"purple": [names[3], names[0]]}, "color_priority": ["red", "purple", "rainbow", "yellow", "green", "blue"],
            "max_refresh": 7, "burn_to_three": True, "burn_target": 1, "burn_mode": "quick"})
        self.page.show_filter(cfg)
        shown = self.page.filter()
        for name in ("accept_colors", "color_priority", "max_refresh", "burn_to_three", "burn_target", "burn_mode", "rewards_by_color"):
            self.assertEqual(shown[name], cfg[name], name)
        self.assertEqual(shown["order_by_color"]["purple"], [names[3], names[0], *[name for name in names if name not in (names[0], names[3])]])

    def test_never_chosen_means_everything(self):
        shown = self.page.filter()
        self.assertEqual({color: len(names) for color, names in shown["rewards_by_color"].items()}, {color: len(items) for color, items in shared_tiers().items()})
        self.assertFalse(self.page._later.isActive())

    def test_order(self):
        first, second = self.page.order[:2]
        self.page.shift(first, -1)
        self.assertEqual(self.page.order[:2], [first, second])
        self.page.shift(first, 1)
        self.assertEqual(self.page.order[:2], [second, first])
        self.assertEqual([self.page._board.itemAt(index).widget().color for index in range(6)], self.page.order)
        rewards = self.page.columns["purple"].list
        before = rewards.names()
        rewards.setCurrentRow(0)
        rewards.nudge(-1)
        rewards.nudge(1)
        self.assertEqual((rewards.names()[:2], rewards.currentRow()), ([before[1], before[0]], 1))
        rewards.search(before[2].lower())
        rewards.nudge(1)
        self.assertEqual(rewards.names()[1], before[0])         # 只看到一部分的时候不让排

    def test_order_by_keyboard(self):
        rewards, told = self.page.columns["purple"].list, []
        rewards.changed.connect(lambda: told.append(1))
        a, b, c = rewards.names()[:3]
        rewards.setCurrentRow(-1)
        rewards.nudge(1)
        self.assertEqual((rewards.names()[:3], told), ([a, b, c], []))
        rewards.setCurrentRow(0)
        QTest.keyClick(rewards, Qt.Key.Key_Down)                    # 不按 Ctrl 只是换选中的
        self.assertEqual((rewards.names()[:3], rewards.currentRow(), told), ([a, b, c], 1, []))
        QTest.keyClick(rewards, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual((rewards.names()[:3], rewards.currentRow(), told), ([a, c, b], 2, [1]))
        QTest.keyClick(rewards, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual((rewards.names()[:3], told), ([a, b, c], [1, 1]))
        rewards.tick_all(False)
        self.assertEqual(len(told), 3)                              # 一次全改只报一次

    def test_ticks_and_search(self):
        column = self.page.columns["blue"]
        name = column.list.item(1).text()
        self.page._search.setText(name)
        column.list.tick_all(False)
        self.assertEqual(len(column.list.chosen()), column.list.count() - 1)        # 只动看得见的
        self.assertNotIn(name, column.list.chosen())
        self.page._search.setText("")
        column.list.tick_all(False)
        self.assertEqual((column.list.chosen(), column._count.text()), ([], "没勾"))
        column.switch.setChecked(False)
        self.assertEqual((column._count.text(), column.list.isEnabled(), "blue" in self.page.filter()["accept_colors"]), ("不进", True, False))    # 还要能拖去低优先级

    def test_saves_by_itself(self):
        self.page._limit.setValue(4)
        self.assertTrue(self.page._later.isActive() and not self.home.filter.exists())
        self.page.flush()
        self.assertEqual((settings.load_filter(self.home)["max_refresh"], self.page._later.isActive()), (4, False))
        said = []
        self.page.say.connect(lambda text, bad: said.append(bad))
        with mock.patch.object(files, "write", side_effect=OSError("满了")):
            self.page.save()
        self.assertEqual(said, [True])

    def test_hint(self):
        self.assertTrue(self.page._burn_note.isHidden())
        self.page._burn.setChecked(True)
        self.assertIn("没勾的颜色和奖励也会进", self.page._burn_note.text())
        self.page._mode.setCurrentIndex(1)
        self.assertIn("随便进一个", self.page._burn_note.text())
        for column in self.page.columns.values():
            column.switch.setChecked(False)
        self.assertIn("一扇门都不会进", self.page._burn_note.text())


class SettingsPageTest(UiTest):
    def setUp(self):
        super().setUp()
        self.settings = settings.normalize({})
        self.page = self.keep(SettingsPage(self.home, self.settings))
        self.said = []
        self.page.say.connect(lambda text, bad: self.said.append((text, bad)))

    def test_hotkey_rules(self):
        layout = Layout(("Q", "NUM/", ""), ("F9",))
        for text, words in (("F10", ""), ("Ctrl+Q", ""), ("Q", "打怪"), ("F9", "打怪"), ("UP", "不能当"), ("Ctrl+F8", "暂停"), ("ESC", "打怪"), ("Ctrl+", "不能当")):
            problem = hotkey_problem(text, layout)
            self.assertTrue(words in problem and bool(words) == bool(problem), (text, problem))

    def test_change_hotkey(self):
        told = []
        self.page.hotkey_changed.connect(told.append)
        button = self.page._hotkey
        button.click()
        self.assertEqual(button.text(), "按新的键…")
        for event in (key(0x11, ctrl=True), key(0x79, ctrl=True)):
            APP.sendEvent(button, event)
        self.assertEqual((told, self.settings["hotkey"], button.text(), button.isChecked()), (["Ctrl+F10"], "Ctrl+F10", "Ctrl+F10", False))
        for code in (0x1B, 0x51):
            button.click()
            APP.sendEvent(button, key(code))
        self.assertEqual((told, button.text(), len(self.said)), (["Ctrl+F10"], "Ctrl+F10", 1))
        self.page.show_hotkey_state({"Ctrl+F10": True, "Ctrl+F8": False})
        self.assertTrue("Ctrl+F8" in self.page._hotkey_state.text() and not self.page._hotkey_state.isHidden())
        self.page.show_hotkey_state({"Ctrl+F10": True})
        self.assertTrue(self.page._hotkey_state.isHidden())

    def test_keys(self):
        self.assertEqual((self.page.calibrated, self.page.keys.blank(), self.page._keys_save.isEnabled()), (False, 23, False))
        self.page.fill_usual()
        self.assertTrue(self.page._keys_save.isEnabled())
        self.page.keys.show_keys(["Q", "Q", *TOP_KEYS[2:]], BOTTOM_KEYS)
        self.page._keys_touched()
        self.assertEqual((self.page._keys_save.isEnabled(), self.page._keys_state.text()), (False, "Q 填了不止一格"))
        self.page.keys.show_keys(["", *TOP_KEYS[1:]], BOTTOM_KEYS)
        self.page._keys_touched()
        self.assertIn("还有 1 格空着", self.page._keys_state.text())
        self.page.save_keys()
        self.assertEqual((self.page.calibrated, settings.load_layout(self.home).top, self.said), (True, ("", *TOP_KEYS[1:]), [("技能栏键位已保存", False)]))
        self.settings["hotkey"] = "Q"
        self.page.fill_usual()
        self.page.save_keys()
        self.assertTrue(self.said[-1][1])

    def test_attack_and_jump(self):
        """老用户存的键位里没有这两个：提醒补上，补完不再提；不想填的存一次也不再提。"""
        settings.files.write(self.home.skillbar, {"top": list(TOP_KEYS), "bottom": list(BOTTOM_KEYS)})
        self.page.reload_keys()
        self.assertTrue(self.page.extra_missing)
        self.assertIn("普通攻击、跳跃键还没填，自动强普要用；副本技键还没填，巴力里回血要用", self.page._keys_state.text())
        self.page.ask_extra()
        self.assertTrue(self.page.keys.cells["extra"][0].isChecked())
        self.page.keys.show_keys(TOP_KEYS, BOTTOM_KEYS, {"attack": "F1", "jump": "F2", "dungeon": "F3"})
        self.page._keys_touched()
        self.page.save_keys()
        layout = settings.load_layout(self.home)
        self.assertEqual((self.page.extra_missing, layout.attack, layout.jump, layout.top, self.page._keys_state.text()), (False, "F1", "F2", TOP_KEYS, "已保存"))
        self.assertEqual(layout.dungeon_key, "F3")
        self.assertIn("自己停掉", hotkey_problem("F1", layout))
        self.assertIn("自己停掉", hotkey_problem("F3", layout))
        self.page.keys.show_keys(TOP_KEYS, BOTTOM_KEYS, {})
        self.page._keys_touched()
        self.page.save_keys()
        self.assertFalse(self.page.extra_missing)

    def test_dungeon_skill_key_is_new(self):
        """填过普通攻击和跳跃的老用户：只差副本技，直接选中那一格。"""
        settings.files.write(self.home.skillbar, {"top": list(TOP_KEYS), "bottom": list(BOTTOM_KEYS), "attack": "F1", "jump": "F2"})
        self.page.reload_keys()
        self.assertEqual((self.page.extra_missing, self.page.new_keys), (True, ["dungeon"]))
        self.assertIn("已保存。副本技键还没填，巴力里回血要用", self.page._keys_state.text())
        self.page.ask_keys()
        self.assertEqual([cell.isChecked() for cell in self.page.keys.cells["extra"]], [False, False, True])
        self.assertTrue(self.page._keys_save.isEnabled())                       # 用不上的：空着直接存一次
        self.page._keys_save.click()
        self.assertEqual((self.page.extra_missing, self.page._keys_save.isEnabled()), (False, False))
        layout = settings.load_layout(self.home)
        self.assertEqual((layout.attack, layout.dungeon, layout.dungeon_key), ("F1", "", ""))

    def test_diagnose_switch(self):
        told = []
        self.page.changed.connect(lambda: told.append(self.settings["diagnose"]))
        switch, = (item for item in self.page.findChildren(Switch) if item.accessibleName() == "记下游戏画面和助手的判断")
        self.assertFalse(switch.isChecked())
        switch.click()
        switch.click()
        self.assertEqual(told, [True, False])

    def test_read_the_bar_from_the_game(self):
        """技能栏上放两个技能、一个乱画的图标，其他格子是空的。"""
        code = CLASS_BY_NAME["银河"]
        frame = np.full((720, 1280, 3), 20, np.uint8)
        names = list(skills.icons(code))[:2]
        for col, name in enumerate(names):
            x = slot_x(col, True)
            frame[TOP_Y:TOP_Y + SLOT, x:x + SLOT] = cv2.resize(skillbar._read_icon(skills.icons(code)[name]), (SLOT, SLOT), interpolation=cv2.INTER_AREA)
        x = slot_x(4, False)
        frame[BOTTOM_Y:BOTTOM_Y + SLOT, x:x + SLOT] = np.random.default_rng(1).integers(0, 256, (SLOT, SLOT, 3))
        bar = read_bar(cv2.resize(frame, (1280, 720)), "银河")
        self.assertEqual((bar.found, bar.unknown, bar.on_screen, len(bar.tiles)), ({("top", 0): names[0], ("top", 1): names[1]}, {("bottom", 4)}, False, 23))
        self.page.keys.show_keys(["Q", "", *TOP_KEYS[2:]], BOTTOM_KEYS)
        self.page.show_bar(bar)
        text = self.page._bar_seen.text()
        self.assertIn(f"按「银河」认出 2 格：Q {skill_names.name(names[0])}、上2 {skill_names.name(names[1])}", text)
        self.assertIn("认不出 1 格：F", text)
        self.assertIn("没看到技能栏", text)
        cells = self.page.keys.cells
        self.assertEqual((cells["bottom"][4].doubtful, cells["top"][0].doubtful, cells["top"][5].picture.width()), (True, False, SLOT))

    def test_bring_from_the_old_version(self):
        old = self.folder / "旧版"
        files.write(old / "poc/skills/塞特.json", config())
        files.write(old / "poc/wavegate_filter.json", {"max_refresh": 3})
        told = []
        self.page.legacy_brought.connect(lambda: told.append(1))
        with mock.patch.object(QFileDialog, "getExistingDirectory", side_effect=["", str(self.folder / "没有"), str(old), str(old)]), \
                mock.patch("anna.ui.page_settings.QMessageBox.exec") as shown:
            self.answer(None, kind="warning")
            self.page.bring_legacy()
            self.page.bring_legacy()
            self.assertEqual((len(self.asked), told), (1, []))
            self.page.bring_legacy()
            self.assertEqual((told, self.home.role("塞特").is_file(), settings.load_filter(self.home)["max_refresh"]), ([1], True, 3))
            settings.save_filter(self.home, {"max_refresh": 9})
            self.answer(Button.Cancel)
            self.page.bring_legacy()
        self.assertEqual((told, settings.load_filter(self.home)["max_refresh"], shown.call_count), ([1], 9, 1))
        self.answer(Button.Yes)
        with mock.patch("anna.ui.page_settings.QMessageBox.exec"):
            self.page.bring(old / "poc")
        self.assertEqual(settings.load_filter(self.home)["max_refresh"], 3)


class Assets(unittest.TestCase):
    def test_every_role_has_a_portrait(self):
        self.assertEqual([name for name in CLASS_BY_NAME if page_run.portrait(name).isNull()], [])

    def test_every_reward_has_a_picture(self):
        self.assertEqual([(color, item["name"]) for color, items in shared_tiers().items() for item in items if page_run.reward_picture(color, item["name"]) is None], [])


if __name__ == "__main__":
    unittest.main()
