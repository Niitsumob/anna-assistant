import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_base import APP, Button, Hotkeys, UiTest, Windows, config, files, pump  # noqa: E402

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QLabel, QMessageBox  # noqa: E402

from anna import events, update  # noqa: E402
from anna.config import settings  # noqa: E402
from anna.vision.skillbar import BOTTOM_KEYS, TOP_KEYS  # noqa: E402
from anna.ui import app as app_module  # noqa: E402
from anna.ui import launch, theme  # noqa: E402
from anna.ui import window as W  # noqa: E402


class Queue(QObject):
    """替身：记下收到的任务和命令，由测试发信号。"""

    log, event = Signal(str), Signal(object, object)
    started_job, resumed_job = Signal(object), Signal(object)
    finished_job, done = Signal(object, bool, float), Signal(bool, float)

    def __init__(self, jobs, folder, version, *, cwd, recorder, core, called_off):
        super().__init__()
        self.jobs, self.folder, self.cwd, self.recorder, self.core = jobs, folder, cwd, recorder, core
        self.calls, self.paused, self.stopped, self.wrapped, self.called_off = [], False, False, False, called_off
        self.queue = self

    def start(self):
        self.calls.append("start")

    def wait(self, _limit=0):
        return True

    def pause(self):
        self.calls.append("pause")
        self.paused = self.jobs[0].pausable
        return self.paused

    def resume(self):
        self.calls.append("resume")
        self.paused = False

    def wrap_up(self):
        if self.wrapped or self.paused:
            return False
        self.wrapped = True
        self.calls.append("收工")
        return True

    def stop(self, hard=False):
        self.calls.append("kill" if hard else "stop")
        self.stopped = True


class WindowTest(UiTest):
    def setUp(self):
        self.prompt = self.enterContext(mock.patch("anna.ui.activation.activate", return_value=b"core"))
        super().setUp()
        patch = mock.patch.object(W, "PreviewThread")
        self.preview = patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(W, "power")
        self.power = patch.start()
        self.power.locked.return_value = False
        self.addCleanup(patch.stop)
        self.now = datetime(2026, 12, 22, 19, 0)

    def open(self, *, windows=None, admin=True, hotkeys=None, **saved):
        if saved:
            settings.save(self.home, {**settings.load(self.home), **saved})
        self.windows, self.hotkeys = windows or Windows(), hotkeys or Hotkeys()
        self.window = W.MainWindow(self.home, windows=self.windows, hotkeys=self.hotkeys, admin=admin, relaunch=lambda: True, spawn_queue=Queue,
                                   clock=lambda: self.now)
        self.window._look.stop()
        self.window._plans.stop()
        self.window.skills_page._watch.stop()
        return self.keep(self.window)

    def test_first_look(self):
        window = self.open()
        self.assertEqual((window._banner_button.text(), window.run_page._game.text()), ("去填键位", "已找到游戏，窗口 1280×720"))
        window._banner_button.click()
        self.assertTrue(window._stack.currentWidget() is window.settings_page and window._banner.isHidden())
        window.settings_page.fill_usual()
        window.settings_page.save_keys()
        window.show_page("run")
        self.assertTrue(window._banner.isHidden())

    def test_new_keys_for_old_users(self):
        """以前填过键位的：提醒把普通攻击键、跳跃键补上，点一下就选中那一格。"""
        window = self.open()
        settings.files.write(self.home.skillbar, {"top": ["Q"], "bottom": ["A"]})
        window.settings_page.reload_keys()
        window.refresh_banner()
        self.assertIn("新加了普通攻击键、跳跃键、副本技键", window._banner_text.text())
        window._banner_button.click()
        self.assertTrue(window.settings_page.keys.cells["extra"][0].isChecked())

    def test_game_state(self):
        window = self.open()
        self.windows.minimized = True
        window.look_for_game()
        self.assertFalse(window.run_page._restore.isHidden())
        self.windows.minimized, self.windows.client = False, (1024, 576)
        window.look_for_game()
        self.assertTrue("1024×576" in window.run_page._game.text() and window.run_page._restore.isHidden())
        self.windows.client = (1920, 1080)
        window.look_for_game()
        self.assertEqual(window.run_page._game.text(), "已找到游戏，全屏 1920×1080")
        self.windows.there = False
        window.look_for_game()
        self.assertIn("没有找到游戏", window.run_page._game.text())

    def test_no_admin(self):
        window = self.open(admin=False)
        self.assertIn("管理员", window._banner_text.text())
        with mock.patch.object(window, "close") as close:
            window._banner_button.click()
        close.assert_called_once()

    def startup(self):
        with mock.patch.object(app_module, "only_one", return_value=True), \
                mock.patch.object(app_module.game_window, "enable_dpi_awareness"), \
                mock.patch("PySide6.QtWidgets.QApplication") as application, \
                mock.patch.object(theme, "apply"), mock.patch("PySide6.QtCore.QTimer.singleShot"), \
                mock.patch.object(W, "MainWindow") as constructor:
            application.return_value.exec.return_value = 0
            self.assertEqual(app_module.main(["--no-admin", "--home", str(self.home.root)]), 0)
            self.prompt.assert_called_once_with(None)
            return constructor, application.return_value

    def test_close_startup(self):
        self.prompt.return_value = None
        constructor, app = self.startup()
        constructor.assert_not_called()
        app.exec.assert_not_called()

    def test_open_after_startup(self):
        constructor, app = self.startup()
        constructor.return_value.show.assert_called_once_with()
        app.exec.assert_called_once_with()

    def test_start_without_second_dialog(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        window.start()
        self.prompt.assert_not_called()
        with mock.patch("anna.cloud.from_source", return_value=False), mock.patch("anna.cloud.fetch", return_value=b"fresh") as fetch:
            self.assertEqual(window.queue.core.get(), b"fresh")
            self.assertEqual(window.queue.core.get(), b"fresh")
            fetch.assert_called_once_with()

    def test_a_whole_run(self):
        self.role("塞特")
        window = self.open(tasks=["mail", "wavegate"], checked=["mail", "wavegate"])
        window.gates_page._limit.setValue(3)
        window.start()
        queue = window.queue
        self.assertEqual(([job.key for job in queue.jobs], queue.calls, queue.folder), (["mail", "wavegate"], ["start"], self.home.logs))
        self.assertEqual(settings.load_filter(self.home)["max_refresh"], 3)         # 刚改的设置先存好再开始
        window.start()
        self.assertIs(window.queue, queue)
        self.assertIs(window._stack.currentWidget(), window.run_page)
        queue.started_job.emit(queue.jobs[1])
        self.assertEqual((window.run_page._title.text(), window.run_page._pause.isHidden()), ("波动门", False))
        window.run_page.show_paused(True)
        queue.resumed_job.emit(queue.jobs[1])
        self.assertEqual(window.run_page._pause.text(), "暂停")
        queue.event.emit(queue.jobs[1], events.Event("progress", {"completed": 0, "characters": 2, "role": "塞特", "runs": 0}))
        queue.event.emit(queue.jobs[1], events.Event("别的", {}))
        self.assertIn("塞特，打完 0 / 2", window.run_page._detail.text())
        for step, more in (("start", {}), ("claim", {"item": {"color": "blue", "reward": "宠物核心", "qty": 1}}), ("clear", {})):
            queue.event.emit(queue.jobs[1], events.Event("reward", {"step": step, "role": "塞特", "slot": 1, "run": 1, **more}))
        queue.log.emit("一行日志")
        self.assertIn("一行日志", window.run_page.log.toPlainText())
        queue.finished_job.emit(queue.jobs[1], True, 5.0)
        queue.done.emit(True, 65.0)
        self.assertEqual((window.queue, window.run_page._title.text(), window.run_page._detail.text(), window.run_page.tabs.value()),
                         (None, "全部做完了", "用时 1 分 05 秒。", "rewards"))
        self.assertEqual(window.run_page.rows["wavegate"].state.text(), "做完了，5 秒")
        self.assertEqual(window.run_page.strip.runs[1]["color"], "blue")
        window.run_page.show_tab("log")
        window.show_page("gates")
        window.start()                                                              # 再跑一次，这次没领到奖励
        self.assertIs(window._stack.currentWidget(), window.run_page)
        window.queue.event.emit(queue.jobs[1], events.Event("reward", {"step": "start", "role": "塞特", "slot": 1, "run": 1}))
        window.queue.done.emit(True, 1.0)
        self.assertEqual(window.run_page.tabs.value(), "log")

    def test_retrying(self):
        """重试的时候界面不乱：写清楚等多久，奖励不加两遍，定时的还当作在忙。"""
        self.role("塞特")
        window = self.open(checked=["wavegate"])
        window.start()
        queue, page = window.queue, window.run_page
        job, = queue.jobs
        self.assertEqual(job.retries, 3)
        queue.started_job.emit(job)

        def reward(step, run, **more):
            queue.event.emit(job, events.Event("reward", {"step": step, "role": "塞特", "slot": 1, "run": run, **more}))

        def one_run(run):
            reward("start", run)
            reward("claim", run, item={"color": "blue", "reward": "宠物核心", "qty": 5})
            reward("clear", run)
        one_run(1)
        with mock.patch("anna.ui.page_run.time.monotonic", return_value=page._started + 1):
            queue.event.emit(job, events.Event("retry", {"failures": 2, "limit": 3, "seconds": 15, "reason": "卡在 {这里}", "skip": ""}))
            self.assertEqual(page._detail.text(), "第 2 次失败：卡在 {这里}。15 秒后自动重试（2/3）")
        self.assertEqual((page.rows["wavegate"].state.text(), page._pause.isHidden(), page._stop.isHidden()), ("等着重试 2/3", False, False))
        queue.event.emit(job, events.Event("restarted", {"resume": True}))
        self.assertIn("已运行", page._detail.text())
        self.assertEqual(page.rows["wavegate"].state.text(), "进行中")
        one_run(1)                                                                  # 续跑的进程把断点里的从头报一遍
        one_run(2)
        self.assertEqual(page.rewards._total.text(), "1 个角色，通关 2 趟，领奖 2 次")
        queue.event.emit(job, events.Event("retry", {"failures": 3, "limit": 3, "seconds": 30, "reason": "卡住", "skip": "塞特"}))
        self.assertIn("跳过塞特，接着往下做（3/3）", page._detail.text())
        queue.event.emit(job, events.Event("restarted", {"resume": True}))
        with mock.patch("anna.ui.page_run.time.monotonic", return_value=page._started + 1):     # 断网：等，不算重试
            queue.event.emit(job, events.Event("offline", {"seconds": 3600, "reason": "x"}))
            self.assertEqual((page._detail.text(), page.rows["wavegate"].state.text()), ("连不上服务器，网络恢复后自动接着做（最多再等 1 小时 00 分）", "等网络恢复"))
        queue.event.emit(job, events.Event("online", {"seconds": 60}))
        self.assertEqual((page.rows["wavegate"].state.text(), page.retried), ("进行中", 2))
        page.retried = 1
        queue.event.emit(job, events.Event("retry", {"failures": 3, "limit": 3, "seconds": 30, "reason": "卡住", "skip": "塞特"}))
        page.show_paused(True)                                                      # 等着的时候点暂停
        self.assertIn("已暂停", page._detail.text())
        page.show_paused(False)
        queue.log.emit("=== 完成，但跳过了 1 个角色，原因见上 ===")
        queue.finished_job.emit(job, True, 5.0)
        queue.done.emit(True, 65.0)
        self.assertEqual(page._detail.text(), "用时 1 分 05 秒。自动重试过 1 次。有角色做不下去跳过了，是谁、为什么写在日志最后几行。")
        window.start()
        window.queue.done.emit(True, 1.0)
        self.assertEqual(page._detail.text(), "用时 1 秒。")

    def test_endings(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        window.start()
        window.queue.done.emit(False, 1.0)
        self.assertEqual((window.run_page._title.text(), window.run_page.tabs.value()), ("有任务没做完", "log"))
        self.assertIn("看日志里最后几行的原因。", window.run_page._detail.text())
        self.assertIn(str(window._recorder.folder), window.run_page.log.toPlainText())        # 直接写出该发哪个文件夹
        window.start()
        window._recorder.log("[中止] 没能回到城镇，最后停在结算页")
        window._recorder.finish(False, False)
        window.queue.done.emit(False, 1.0)
        self.assertEqual(window.run_page._detail.text(), "用时 1 秒。原因：没能回到城镇，最后停在结算页")
        window.start()
        window.stop()
        self.assertEqual(window.run_page._title.text(), "正在停下…")
        window.queue.done.emit(False, 1.0)
        self.assertEqual(window.run_page._title.text(), "已停止")

    def test_diagnosing(self):
        """开着诊断记录时任务进程收到存在哪；做成了也写出文件夹，开着它就是要拿去查问题的。"""
        window = self.open(tasks=["mail"], checked=["mail"])
        window.start()
        self.assertNotIn("--diagnose", window.queue.jobs[0].argv)
        window.queue.done.emit(True, 1.0)
        self.assertNotIn("[反馈]", window.run_page.log.toPlainText())
        window.settings["diagnose"] = True
        window.start()
        argv = window.queue.jobs[0].argv
        self.assertEqual(argv[argv.index("--diagnose") + 1], str(window._recorder.folder / "诊断"))
        window.queue.done.emit(True, 1.0)
        self.assertIn(f"可能有一两 GB：{window._recorder.folder}", window.run_page.log.toPlainText())

    def test_hotkeys(self):
        self.role("塞特")
        window = self.open(checked=["wavegate"], hotkeys=Hotkeys(taken=["Ctrl+F8"]))
        self.assertEqual(list(self.hotkeys.bindings), ["F9", "Ctrl+F8"])
        self.assertFalse(window.settings_page._hotkey_state.isHidden())
        self.hotkeys.bindings["F9"]()                       # 没在跑的时候按，什么都不发生
        window.start()
        queue = window.queue
        queue.started_job.emit(queue.jobs[0])
        self.hotkeys.bindings["Ctrl+F8"]()
        self.assertEqual((queue.calls, window.run_page._pause.text()), (["start", "pause"], "继续"))
        self.hotkeys.bindings["Ctrl+F8"]()
        self.assertEqual((queue.calls[-1], window.run_page._pause.text()), ("resume", "暂停"))
        self.hotkeys.bindings["F9"]()
        self.assertEqual(queue.calls[-1], "kill")
        self.assertIn("按了中止热键 F9", window.run_page.log.toPlainText())
        window.settings["hotkey"] = "F10"
        window.settings_page.hotkey_changed.emit("F10")
        self.assertEqual((list(self.hotkeys.bindings), settings.load(self.home)["hotkey"]), (["F10", "Ctrl+F8"], "F10"))

    def test_pausing_what_cannot_be_paused(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        window.start()
        window.toggle_pause()
        self.assertEqual(window.run_page._pause.text(), "暂停")

    def test_obstacles(self):
        window = self.open(checked=["wavegate"])
        self.answer(None, kind="warning")
        window.start()
        self.assertEqual((window.queue, self.asked[0][0], window._stack.currentWidget()), (None, "还不能开始", window.skills_page))

    def test_daily_tasks_do_not_ask_about_skills(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        window.skills_page.leave = lambda: self.fail("和技能没关系，不该问")
        window.start()
        self.assertIsNotNone(window.queue)

    def test_game_is_looked_for_again_when_starting(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        self.windows.there = False
        self.answer(None, kind="warning")
        window.start()
        self.assertIsNone(window.queue)

    def test_odd_size_can_go_on(self):
        window = self.open(windows=Windows((1600, 900)), tasks=["mail"], checked=["mail"])
        self.answer(Button.No, Button.Yes, kind="warning")
        window.start()
        self.assertIsNone(window.queue)
        window.start()
        self.assertIsNotNone(window.queue)

    def test_unsaved_skills_before_start(self):
        self.role("塞特")
        window = self.open(checked=["wavegate"])
        self.answer(Button.Cancel, Button.Discard)
        window.skills_page.model.set_steps("甲", [])
        window.start()
        self.assertIsNone(window.queue)
        window.start()
        self.assertIsNotNone(window.queue)
        self.assertEqual(len(window.skills_page.model.steps("甲")), 2)

    def unfinished(self, pick):
        """上次没做完，弹出来以后点写着 `pick` 的按钮。"""
        self.role("塞特")
        files.write(self.home.progress("wavegate"), {"completed": 1, "plan": {"characters": 4}, "done": 5, "current": [0, 1, "塞特"], "refreshed": 0, "reason": ""})
        window = self.open(checked=["wavegate"])

        def choose(box):
            box.chosen = next(button for button in box.buttons() if button.text() == pick)
        with mock.patch.object(QMessageBox, "exec", choose), mock.patch.object(QMessageBox, "clickedButton", lambda box: box.chosen):
            window.start()
        return window

    def test_go_on(self):
        self.assertTrue(self.unfinished("接着上次的").queue.jobs[0].resume)
        self.assertTrue(self.home.progress("wavegate").is_file())

    def test_start_over(self):
        self.assertFalse(self.unfinished("重新开始").queue.jobs[0].resume)
        self.assertFalse(self.home.progress("wavegate").is_file())

    def test_think_again(self):
        self.assertIsNone(self.unfinished("取消").queue)
        self.assertTrue(self.home.progress("wavegate").is_file())

    # ------------------------------------------------------------ 定时
    def planned(self, *plans, **saved):
        """开着这些定时的窗口。`plans` 的每一个是 (几点, 任务, 其他)。"""
        self.role("塞特")
        return self.open(plans=[{"time": time, "tasks": tasks, **more} for time, tasks, more in plans], **saved)

    def tick(self, hour, minute=0, second=0, day=0):
        self.now = datetime(2026, 12, 22, hour, minute, second) + timedelta(days=day)
        self.window.check_plans()

    def said(self):
        return self.window.run_page.log.toPlainText()

    def test_starts_by_itself(self):
        window = self.planned(("20:00", ["wavegate", "mail"], {}), tasks=["wavegate"], checked=[])
        self.assertEqual(window.run_page._plan.text(), "下一次定时：今天 20:00，邮件领取、波动门")
        self.power.stay_awake.assert_called_once_with(True)
        self.tick(19, 58, 59)
        self.assertTrue(window._toast.isHidden())
        self.tick(19, 59)
        self.assertIn("20:00 开始邮件领取、波动门", window._toast.text())
        self.assertIsNone(window.queue)
        self.tick(20, 0, 2)
        self.assertEqual([job.key for job in window.queue.jobs], ["wavegate", "mail"])       # 次序照运行页的清单
        self.assertEqual((window.queue.calls, window.settings["checked"]), (["start"], []))
        self.assertIn("20:00 到点了，开始", self.said())
        self.assertEqual(window.run_page._plan.text(), "下一次定时：明天 20:00，邮件领取、波动门")
        window.queue.done.emit(True, 5.0)
        self.tick(20, 0, 8)
        self.assertIsNone(window.queue)

    def test_never_asks_anything(self):
        """没人在旁边：没做完的从头开始，没保存的技能不管，不弹任何对话框。"""
        files.write(self.home.progress("wavegate"), {"completed": 1})
        window = self.planned(("20:00", ["wavegate"], {}))
        window.settings["options"]["wavegate"]["training"] = True
        window.skills_page.model.set_steps("甲", [])
        self.tick(20)
        job, = window.queue.jobs
        self.assertEqual((job.key, job.resume, job.pausable, "--train" in job.argv), ("wavegate", False, True, False))
        self.assertFalse(self.home.progress("wavegate").is_file())
        self.assertTrue(window.settings["options"]["wavegate"]["training"] and window.skills_page.model.dirty)
        self.assertIn("从头开始", self.said())
        self.assertIn("没保存的改动", self.said())

    def test_waits_for_the_game(self):
        window = self.planned(("20:00", ["mail"], {}))
        self.windows.there = False
        self.tick(20)
        self.tick(20, 1)
        self.assertEqual((window.queue, self.said().count("20:00 到点了，还不能开始：没有找到游戏窗口")), (None, 1))
        self.assertIn("20:00 的定时在等：没有找到游戏窗口", window.run_page._plan.text())
        self.windows.there = True
        self.tick(20, 9)
        self.assertEqual([job.key for job in window.queue.jobs], ["mail"])

    def test_misses(self):
        window = self.planned(("20:00", ["mail"], {"days": []}))
        self.power.locked.return_value = True
        self.tick(20)
        self.tick(20, 10, 1)
        self.assertIn("20:00 的定时（邮件领取）错过了：电脑锁屏了", self.said())
        self.assertEqual((window.queue, window.run_page._plan.text(), settings.load(self.home)["plans"][0]["on"]), (None, "", False))
        self.assertFalse(window.plans_page.cards[0].switch.isChecked())
        self.assertEqual(self.power.stay_awake.call_args_list, [mock.call(True), mock.call(False)])

    def test_odd_size_is_not_risked(self):
        window = self.planned(("20:00", ["mail"], {}))
        self.windows.client = (1600, 900)
        self.tick(20)
        self.assertIsNone(window.queue)
        self.assertIn("窗口模式只支持 1280×720", self.said())

    def test_one_after_another(self):
        window = self.planned(("20:00", ["mail"], {}), ("20:00", ["sign_in"], {}), ("20:30", ["reward"], {}))
        self.tick(20)
        self.tick(20, 0, 5)
        self.assertEqual([job.key for job in window.queue.jobs], ["mail"])
        self.assertEqual(window.run_page._plan.text(), "20:00 的定时在等：现在的任务做完就开始")
        for minute in (9, 18, 27, 36, 44):                                          # 做了很久，后面的一直等着
            self.tick(20, minute)
        window.queue.done.emit(True, 5.0)
        self.tick(20, 45)
        self.assertEqual([job.key for job in window.queue.jobs], ["sign_in"])
        self.tick(20, 46)
        window.queue.stopped = True                                                 # 用户按了停止：排着队的也不做了
        window.queue.done.emit(False, 5.0)
        self.tick(20, 47)
        self.assertIsNone(window.queue)
        self.assertIn("20:30 的定时也不做了", self.said())

    def test_interrupts_what_is_running(self):
        """开着「到点打断」：正在跑的打完手上这一把就收工，接着做定时的；关着就等它全部做完（用户 2026-12-29）。"""
        for on in (True, False):
            window = self.planned(("20:00", ["mail"], {"interrupt": on}), checked=["wavegate"])
            self.tick(19, 30)
            window.start()
            running = window.queue
            self.assertEqual(running.called_off, self.home.called_off)
            self.tick(19, 59)
            self.assertNotIn("收工", running.calls)
            for second in (0, 5, 10):
                self.tick(20, 0, second)
            self.assertEqual(running.calls.count("收工"), int(on))
            self.assertIn("打完手上这一把就开始" if on else "现在的任务做完就开始", window.run_page._plan.text())
            self.assertIs(window.queue, running)
            self.assertEqual(self.said().count("打完手上这一把就回城"), int(on))
            for minute in (8, 16, 24):                                              # 这一把打了很久，也不算错过
                self.tick(20, minute)
            running.done.emit(False, 5.0)
            self.assertEqual("反馈" in self.said().rsplit("到点了", 1)[-1], not on)
            self.tick(20, 26)
            self.assertEqual([job.key for job in window.queue.jobs], ["mail"])
            window.queue.done.emit(True, 1.0)
            self.tearDown()
            self.setUp()

    def test_does_not_interrupt_a_pause(self):
        """用户自己按了暂停：不去动它，继续了才收工。"""
        window = self.planned(("20:00", ["mail"], {"interrupt": True}), checked=["wavegate"])
        window.start()
        window.toggle_pause()
        self.tick(20)
        self.assertNotIn("收工", window.queue.calls)
        window.toggle_pause()
        self.tick(20, 1)
        self.assertIn("收工", window.queue.calls)

    def test_started_while_asking(self):
        """手动开始时弹着「上次没做完」，定时的先开始了：不能同时跑两个。"""
        window = self.planned(("20:00", ["mail"], {}), checked=["wavegate"])

        def ask(_job):
            self.tick(20)
            return True
        with mock.patch.object(window, "_ask_unfinished", ask):
            window.start()
        self.assertEqual([job.key for job in window.queue.jobs], ["mail"])

    def test_plans_page(self):
        window = self.open(tasks=["mail", "wavegate"], checked=["wavegate"])
        page = window.plans_page
        self.assertEqual(window.run_page._plan.isHidden(), True)
        self.assertTrue(any("所有副本都按「运行」页" in one.text() for one in page.findChildren(QLabel)))        # 固定写着，不管选没选
        page.add()
        card, = page.cards
        self.assertEqual(settings.load(self.home)["plans"], [{"time": "20:00", "days": [0, 1, 2, 3, 4, 5, 6], "tasks": ["wavegate"], "on": True, "interrupt": False}])
        self.assertEqual(card._when.text(), "每天，下一次是今天 20:00")
        card.time.setTime(card.time.time().fromString("18:30", "HH:mm"))
        card.tasks["mail"].click()
        card._all_days(False)
        self.assertEqual(settings.load(self.home)["plans"], [{"time": "18:30", "days": [], "tasks": ["mail", "wavegate"], "on": True, "interrupt": False}])
        self.assertEqual(window.run_page._plan.text(), "下一次定时：明天 18:30，邮件领取、波动门")
        card.days[2].click()
        self.assertEqual(card._when.text(), "每周三，下一次是明天 18:30")
        card.interrupt.click()
        self.assertTrue(settings.load(self.home)["plans"][0]["interrupt"])
        card.switch.click()
        self.assertEqual((card._when.text(), window.run_page._plan.isHidden()), ("每周三，现在关着", True))
        for name in ("mail", "wavegate"):
            card.tasks[name].click()
        self.assertIn("还没选做什么", card._when.text())
        page.add()
        page.remove(window.settings["plans"][0])
        self.assertEqual([one["time"] for one in settings.load(self.home)["plans"]], ["20:00"])
        self.assertNotIn("check", card.tasks)

    def test_plans_offer_what_is_on_the_list(self):
        """定时里只列「运行」页清单里有的，和已经选着的；清单变了跟着变（用户 2026-12-31）。"""
        window = self.planned(("20:00", ["mail"], {}), tasks=["trio", "wavegate"], shown=list(settings.NEWER))
        window.show_page("plans")
        self.assertEqual(list(window.plans_page.cards[0].tasks), ["trio", "wavegate", "mail"])
        window.run_page.add("ball")
        window.run_page.remove("trio")
        window.show_page("run")
        window.show_page("plans")
        self.assertEqual(list(window.plans_page.cards[0].tasks), ["wavegate", "ball", "mail"])

    def test_plans_after_reloading(self):
        window = self.planned(("20:00", ["mail"], {}))
        window.reload_all()
        window.plans_page.cards[0]._all_days(False)
        self.assertEqual(settings.load(self.home)["plans"][0]["days"], [])
        self.tick(20)
        self.assertIsNotNone(window.queue)

    def test_closing(self):
        window = self.open(tasks=["mail"], checked=["mail"])
        window.show()
        window.start()
        queue = window.queue
        self.answer(Button.No, Button.Yes)
        self.assertFalse(window.close())
        self.assertEqual(queue.calls, ["start"])
        window.setGeometry(100, 90, 1000, 700)
        window.gates_page._limit.setValue(5)
        self.assertTrue(window.close())
        self.assertEqual((queue.calls, self.hotkeys.stopped, settings.load(self.home)["window"], settings.load_filter(self.home)["max_refresh"]),
                         (["start", "stop"], True, [100, 90, 1000, 700], 5))

    def test_closing_with_unsaved_skills(self):
        self.role("塞特")
        window = self.open()
        window.skills_page.model.touch()
        self.answer(Button.Cancel, Button.Save)
        self.assertFalse(window.close())
        self.assertTrue(window.close())
        self.assertFalse(window.skills_page.model.dirty)

    def test_maximized_size_is_not_remembered(self):
        window = self.open(window=[50, 40, 1010, 660])
        window.showMaximized()
        window.close()
        self.assertEqual(settings.load(self.home)["window"], [50, 40, 1010, 660])
        self.assertFalse(window._look.isActive())

    def test_window_place(self):
        self.assertEqual(self.open(window=[50, 40, 1010, 660]).geometry().getRect(), (50, 40, 1010, 660))
        self.assertEqual(self.open(window=[9000, 40, 1010, 660]).size().toTuple(), (1180, 740))     # 那块屏幕拔掉了

    def test_preview_only_while_watching(self):
        window = self.open()
        window.show()
        window.run_page.show_tab("picture")
        self.preview.assert_called_once_with(7)
        thread = self.preview.return_value
        window.show_page("gates")
        thread.stop.assert_called_once()
        window.show_page("run")
        self.assertEqual(self.preview.call_count, 2)
        self.windows.there = False
        window.look_for_game()
        self.assertIn("没有找到游戏", window.run_page.picture.text())
        window.close()

    def work_now(self, window):
        """后台的事当场做完。"""
        def now(job, done, failed):
            try:
                result = job(lambda _at: None)
            except Exception as error:  # noqa: BLE001
                failed(str(error))
            else:
                done(result)
            return mock.Mock()
        window.work = now

    def test_snapshot(self):
        window = self.open()
        self.work_now(window)
        with mock.patch.object(W, "look_once", return_value=np.zeros((720, 1280, 3), np.uint8)):
            window.snapshot()
            window.settings_page.picture_wanted.emit()
        self.assertEqual(len(list(self.home.shots.glob("手动_*.png"))), 1)
        self.assertIsNotNone(window.settings_page.keys.cells["top"][0].picture)
        with mock.patch.object(W, "look_once", return_value=None):
            window.snapshot()
        self.assertEqual(window._toast.text(), "截不到游戏画面")

    def test_background_work(self):
        window = self.open()
        got = []
        window.work(lambda report: 3, got.append, got.append)
        worker, = window._works
        worker.wait()
        pump()
        self.assertEqual((got, window._works), ([3], set()))

    def test_theme(self):
        window = self.open()
        self.addCleanup(theme.apply, APP, False)
        window.settings_page.theme_chosen.emit(True)
        self.assertEqual((theme.current(), settings.load(self.home)["dark"]), (theme.DARK, True))
        window._system_theme()
        self.assertIs(theme.current(), theme.DARK)

    def test_check_update(self):
        window = self.open()
        self.work_now(window)
        page = window.settings_page
        with mock.patch.object(update, "check", side_effect=[None, update.Failed("连不上"), update.Failed("连不上"),
                                                             update.Release("v9.0.0", "修了很多", "", "http://x")]):
            window.check_update(asked=True)
            self.assertEqual((page._update_state.text(), page._update_check.isEnabled()), ("已经是最新版本", True))
            window.check_update(asked=False)
            self.assertEqual(page._update_state.text(), "已经是最新版本")       # 自己查的，失败了不打扰
            window.check_update(asked=True)
            self.assertEqual(page._update_state.text(), "连不上")
            window.check_update(asked=False)
        self.assertEqual((page._update_state.text(), page._update_install.isHidden()), ("有新版本 v9.0.0。修了很多", False))
        window.install_update()
        self.assertIn("用 git 更新", page._update_state.text())
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(update, "download", side_effect=update.Failed("没下全")), \
                mock.patch.object(update, "install") as install:
            window.install_update()
            self.assertEqual((page._update_state.text(), page._update_install.isEnabled()), ("没下全", True))
            with mock.patch.object(update, "download"):
                window.queue = object()
                window.install_update()
                install.assert_not_called()
                window.queue = None
                window.install_update()
            install.assert_called_once()

    def test_after_shown(self):
        window = self.open()
        with mock.patch.object(update, "last_result", return_value="磁盘满了"), mock.patch.object(window, "check_update") as check:
            with mock.patch.object(W, "VERSION", "开发版"):
                window.after_shown()
            check.assert_not_called()                       # 开发版不查
            with mock.patch.object(W, "VERSION", "v3.0.0"):
                window.after_shown()
                window.settings["check_updates"] = False
                window.after_shown()
            check.assert_called_once_with(asked=False)
        self.assertIn("磁盘满了", window.settings_page._update_state.text())

    def test_offer_old_config_once(self):
        old = self.folder / "poc"
        files.write(old / "skills/J.json", config())
        self.answer(Button.Yes)
        with mock.patch.object(W, "program_folder", return_value=self.folder), mock.patch("anna.ui.page_settings.QMessageBox.exec"):
            window = self.open()
            window.after_shown()
            self.assertTrue(self.home.role("J").is_file())
            self.open().after_shown()
        self.assertEqual([title for title, _text in self.asked], ["这里装过旧版"])

    def shown_keys_box(self, window):
        """打开以后弹出来的那个框的标题，没弹是空的。关掉它。"""
        with mock.patch.object(window, "check_update"):
            window.after_shown()
        box = getattr(window, "_keys_box", None)
        if box is None:
            return ""
        title = box.windowTitle()
        box.done(0)
        return title

    def test_asks_for_keys_once(self):
        """第一次打开、更新以后多了要填的键，都弹一次（用户 2026-12-31）。"""
        window = self.open()
        self.assertEqual(self.shown_keys_box(window), "先填一下键位")
        self.assertTrue(window._stack.currentWidget() is window.settings_page and window.settings_page.keys.cells["top"][0].isChecked())
        self.assertEqual(self.shown_keys_box(self.open()), "")                  # 同样的内容不弹第二次

    def test_asks_again_after_the_update(self):
        old = {"top": list(TOP_KEYS), "bottom": list(BOTTOM_KEYS), "attack": "F1", "jump": "F2"}
        files.write(self.home.skillbar, old)
        window = self.open()
        self.assertIn("新加了副本技键", window._banner_text.text())
        self.assertEqual(self.shown_keys_box(window), "补填键位")
        self.assertTrue(window.settings_page.keys.cells["extra"][2].isChecked())
        self.assertEqual(self.shown_keys_box(self.open()), "")
        self.home.settings.unlink()
        files.write(self.home.skillbar, {**old, "dungeon": ""})                 # 存过、空着的不再问
        window = self.open()
        self.assertEqual((self.shown_keys_box(window), window._banner_text.text()), ("", ""))

    def test_broken_settings_are_mentioned(self):
        self.home.root.mkdir(parents=True)
        self.home.settings.write_text("{", encoding="utf-8")
        self.assertIn("设置.json 读不出来", self.open().run_page.log.toPlainText())


class Start(UiTest):
    def test_only_one(self):
        with mock.patch.object(app_module, "MUTEX", "AnnaAssistant.Test.Mutex"):
            self.assertTrue(app_module.only_one())
            first, app_module._mutex = app_module._mutex, None
            self.assertFalse(app_module.only_one())
            app_module.let_go()
            app_module._mutex = first
            app_module.let_go()
            self.assertTrue(app_module.only_one())
            app_module.let_go()

    def test_as_admin(self):
        with mock.patch("ctypes.windll") as windll:
            windll.shell32.ShellExecuteW.return_value = 42
            self.assertTrue(app_module.as_admin(["--home", "D:/有 空格"]))
            _hwnd, verb, program, arguments, folder, _show = windll.shell32.ShellExecuteW.call_args.args
            self.assertEqual((verb, arguments, folder), ("runas", '-X utf8 -m anna --home "D:/有 空格"', str(files.program_folder())))
            self.assertIn("python", program)
            windll.shell32.ShellExecuteW.return_value = 5
            self.assertFalse(app_module.as_admin([]))


if __name__ == "__main__":
    unittest.main()
