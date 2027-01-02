"""主窗口：左边一列换页，右边五页。任务的开始、暂停、停止，定时，游戏连接，热键，更新，都在这里接起来。"""

from __future__ import annotations

import ctypes
import sys
import time
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QMainWindow, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from anna import cloud, schedule, update
from anna.config import legacy, settings
from anna.config.files import Home, program_folder
from anna.dungeon import DUNGEONS
from anna.feedback import Recorder, environment
from anna.images import write_image
from anna.platform import power
from anna.platform import window as game_window
from anna.platform.hotkey import HotkeyListener
from anna.ui import icons, launch, theme
from anna.ui.page_gates import GatesPage
from anna.ui.page_plans import PlansPage
from anna.ui.page_run import RunPage, duration
from anna.ui.page_settings import PAUSE_HOTKEY, SettingsPage
from anna.ui.page_skills import SkillsPage
from anna.ui.widgets import Button, Toast, label
from anna.ui.workers import PreviewThread, QueueThread, Work, look_once
from anna.version import VERSION
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skillbar import read_bar
from anna.vision.templates import DATA

NAME = "安娜小助手"
PAGES = (("run", "run", "运行"), ("skills", "skills", "技能"), ("gates", "gates", "选门"), ("plans", "plans", "定时"), ("settings", "settings", "设置"))
#: 隔多久看一次游戏窗口还在不在、尺寸对不对（毫秒）
LOOK_EVERY = 3000
#: 隔多久看一次有没有到点的定时（毫秒）
PLANS_EVERY = 5000


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


class NavButton(QPushButton):
    def __init__(self, picture: str, text: str):
        super().__init__(text)
        self.setObjectName("navButton")
        self._picture = picture
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedSize(84, 40)
        self.setIconSize(QSize(20, 20))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_changed()

    def theme_changed(self) -> None:
        palette = theme.current()
        icon = QIcon(icons.pixmap(self._picture, 20, palette.text2))
        icon.addPixmap(icons.pixmap(self._picture, 20, palette.accent), QIcon.Mode.Normal, QIcon.State.On)
        self.setIcon(icon)


DUNGEON_KEY = "<b>副本技</b>：巴力副本里，血条右上方那个蓝色的技能，按下会回血。填了以后，打巴力时血不到一半会自动按。"
KEYS_NEW = f"""<p>键位里新加了一项，请填上它在游戏里的按键，再点「保存键位」：</p><p>{DUNGEON_KEY}</p><p>不打巴力可以空着，直接点「保存键位」。</p>"""
KEYS_FIRST = f"""<p>助手靠键位知道每个技能按哪个键，请照着游戏里的技能栏填一遍，填完点「保存键位」。</p>
<p>格子下面还有三个技能栏以外的键：普通攻击、跳跃，以及</p><p>{DUNGEON_KEY}</p>"""


class MainWindow(QMainWindow):
    #: 热键在自己的线程里触发，用信号转到界面线程
    abort_pressed = Signal()
    pause_pressed = Signal()

    def __init__(self, home: Home, *, windows=None, hotkeys=None, admin: bool | None = None, relaunch=None, spawn_queue=QueueThread,
                 clock=datetime.now):
        super().__init__()
        self.home = home
        self._first_time = not home.root.exists()
        self._notes: list[str] = []
        self.settings = settings.load(home, self._notes.append)
        self._windows = windows if windows is not None else game_window.Win32Windows()
        self._hotkeys = hotkeys if hotkeys is not None else HotkeyListener(log=lambda text: None)
        self._admin = is_admin() if admin is None else admin
        self._relaunch = relaunch
        self._spawn_queue = spawn_queue
        self.queue: QueueThread | None = None
        self._preview: PreviewThread | None = None
        self._works: set[Work] = set()
        self._game = None
        self._release: update.Release | None = None
        self._saw_reward = False
        self._clock = clock
        self._timekeeper = schedule.Timekeeper(clock())
        self._told_soon: datetime | None = None
        self._awake = False

        self.setWindowTitle(NAME)
        self.setWindowIcon(QIcon(str(DATA / "ui" / "logo.ico")))
        self.setMinimumSize(980, 620)
        ground = QWidget()
        ground.setObjectName("ground")
        self.setCentralWidget(ground)
        across = QHBoxLayout(ground)
        across.setContentsMargins(0, 0, 0, 0)
        across.setSpacing(0)
        across.addWidget(self._build_nav())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        across.addLayout(right, 1)
        self._banner = self._build_banner()
        right.addWidget(self._banner)
        self._stack = QStackedWidget()
        right.addWidget(self._stack, 1)

        self.run_page = RunPage(self.settings)
        self.skills_page = SkillsPage(home, self._first_role(), self.settings["options"])
        self.gates_page = GatesPage(home, self._notes.append)
        self.plans_page = PlansPage(self.settings, clock)
        self.settings_page = SettingsPage(home, self.settings, self._notes.append)
        self._pages = {"run": self.run_page, "skills": self.skills_page, "gates": self.gates_page, "plans": self.plans_page, "settings": self.settings_page}
        for page in self._pages.values():
            self._stack.addWidget(page)
        self._toast = Toast(self)
        self._connect()
        self._place()
        self.show_page("run")
        self.look_for_game()
        self._look = QTimer(self)
        self._look.setInterval(LOOK_EVERY)
        self._look.timeout.connect(self.look_for_game)
        self._look.start()
        self._plans = QTimer(self)
        self._plans.setInterval(PLANS_EVERY)
        self._plans.timeout.connect(self.check_plans)
        self._plans.start()
        self.show_plans()
        self.listen()
        for note in self._notes:
            self.run_page.log.write(f"[提示] {note}")

    def _first_role(self) -> str:
        """技能页一打开先看谁：单角色调试选着的，不然是第一个配置过的。"""
        chosen = self.settings["options"]["single"]["role"]
        return chosen or next((name for name in CLASS_BY_NAME if self.home.role(name).is_file()), next(iter(CLASS_BY_NAME)))

    # ------------------------------------------------------------ 搭界面
    def _build_nav(self) -> QFrame:
        nav = QFrame()
        nav.setObjectName("nav")
        nav.setFixedWidth(104)
        column = QVBoxLayout(nav)
        column.setContentsMargins(10, 14, 10, 12)
        column.setSpacing(4)
        logo = label()
        picture = QPixmap(str(DATA / "ui" / "logo_256.png")).scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        picture.setDevicePixelRatio(2)
        logo.setPixmap(picture)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(logo)
        column.addSpacing(10)
        self._nav: dict[str, NavButton] = {}
        for index, (key, picture_name, text) in enumerate(PAGES, 1):
            button = NavButton(picture_name, text)
            button.setShortcut(f"Ctrl+{index}")
            button.setToolTip(f"{text}（Ctrl+{index}）")
            button.clicked.connect(lambda _on=False, key=key: self.show_page(key))
            self._nav[key] = button
            column.addWidget(button)
        column.addStretch(1)
        version = label(VERSION, 11, tone="muted")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(version)
        return nav

    def _build_banner(self) -> QWidget:
        """最上面一条要用户处理的事：没有管理员权限，或者还没填键位。"""
        banner = QWidget()
        row = QHBoxLayout(banner)
        row.setContentsMargins(18, 12, 18, 0)
        self._banner_text = label("", wrap=True)
        self._banner_text.setObjectName("banner")
        row.addWidget(self._banner_text, 1)
        self._banner_button = Button("", self._banner_clicked)
        row.addWidget(self._banner_button)
        return banner

    def refresh_banner(self) -> None:
        if not self._admin:
            text, button = "没有管理员权限，按键和点击发不进游戏。", "以管理员身份重新打开"
        elif not self.settings_page.calibrated:
            text, button = "还没有填技能栏的键位。助手靠它知道每个技能按哪个键，第一次用先填一下。", "去填键位"
        elif self.settings_page.extra_missing:
            names = "、".join(f"{settings.EXTRA_KEYS[name]}键" for name in self.settings_page.new_keys)
            text, button = f"键位里新加了{names}，请补填一下。用不上的可以空着，点一次「保存键位」就不再提醒。", "去补上"
        else:
            text = button = ""
        self._banner_text.setText(text)
        self._banner_button.setText(button)
        self._banner.setVisible(bool(text) and not (self._admin and self._stack.currentWidget() is self.settings_page))

    def _banner_clicked(self) -> None:
        if self._admin:
            self.show_page("settings")
            if self.settings_page.extra_missing:
                self.settings_page.ask_extra()
        elif self._relaunch is not None and self._relaunch():
            self.close()

    def _connect(self) -> None:
        run, chosen = self.run_page, self.settings_page
        run.start.connect(self.start)
        run.pause.connect(self.toggle_pause)
        run.stop.connect(self.stop)
        run.find_game.connect(self.look_for_game)
        run.restore_game.connect(self.restore_game)
        run.preview.connect(lambda _on: self._refresh_preview())
        run.snapshot.connect(self.snapshot)
        run.open_logs.connect(lambda: chosen.open_folder(self.home.logs))
        run.changed.connect(self.save_settings)
        run.plan_wanted.connect(lambda dungeon: (self.show_page("skills"), self.skills_page.show_plan(dungeon)))
        chosen.changed.connect(self.save_settings)
        self.plans_page.changed.connect(lambda: (self.save_settings(), self.show_plans()))
        chosen.keys_saved.connect(self.refresh_banner)
        chosen.picture_wanted.connect(self.show_skillbar)
        chosen.theme_chosen.connect(self.choose_theme)
        chosen.hotkey_changed.connect(lambda _text: (self.save_settings(), self.listen()))
        chosen.legacy_brought.connect(self.reload_all)
        chosen.update_wanted.connect(lambda: self.check_update(asked=True))
        chosen.install_wanted.connect(self.install_update)
        for page in (self.skills_page, self.gates_page, chosen):
            page.say.connect(self.say)
        self.skills_page.plan.borrowed.connect(self.save_settings)
        self.abort_pressed.connect(self._aborted)
        self.pause_pressed.connect(self.toggle_pause)
        QApplication.styleHints().colorSchemeChanged.connect(lambda _scheme: self._system_theme())

    def show_page(self, name: str) -> None:
        self._nav[name].setChecked(True)
        if name == "plans":
            self.plans_page.catch_up()
        self._stack.setCurrentWidget(self._pages[name])
        self.refresh_banner()
        self._refresh_preview()

    def say(self, text: str, bad: bool = False) -> None:
        self._toast.say(text, bad=bad)

    def save_settings(self) -> None:
        try:
            settings.save(self.home, self.settings)
        except OSError as error:
            self.say(f"设置没保存上：{error}", True)

    def choose_theme(self, dark: bool | None) -> None:
        self.settings["dark"] = dark
        self.save_settings()
        theme.apply(QApplication.instance(), dark)

    def _system_theme(self) -> None:
        if self.settings["dark"] is None:
            theme.apply(QApplication.instance(), None)

    def reload_all(self) -> None:
        """从旧版搬来配置以后，各页重新读一遍文件。"""
        fresh = settings.load(self.home)
        self.settings.clear()
        self.settings.update(fresh)
        self.run_page.rebuild()
        self.plans_page.rebuild()
        self.show_plans()
        self.skills_page.plan.options = self.settings["options"]
        self.skills_page.model.load()
        self.skills_page.roles.refresh()
        self.gates_page.show_filter(settings.load_filter(self.home))
        self.settings_page.reload_keys()
        self.settings_page._hotkey_waiting(False)
        self.listen()
        self.refresh_banner()

    # ------------------------------------------------------------ 热键
    def listen(self) -> None:
        self.settings_page.show_hotkey_state(self._hotkeys.start({self.settings["hotkey"]: self._abort, PAUSE_HOTKEY: self.pause_pressed.emit}))

    def _abort(self) -> None:
        """在热键线程里直接停，不等界面：界面卡住时也要停得下来。"""
        queue = self.queue
        if queue is not None:
            queue.queue.stop(hard=True)
        self.abort_pressed.emit()

    def _aborted(self) -> None:
        if self.queue is not None:
            self.run_page.show_stopping()
            self.run_page.log.write(f"[提示] 按了中止热键 {self.settings['hotkey']}")

    # ------------------------------------------------------------ 游戏窗口
    def look_for_game(self) -> None:
        try:
            found = game_window.find_game(self._windows)
        except OSError:
            found = None
        changed = (found and found.hwnd) != (self._game and self._game.hwnd)
        self._game = found
        if found is None:
            self.run_page.show_game("没有找到游戏。先启动游戏并登录到城镇", "bad")
        else:
            verdict = game_window.judge(found.client, found.minimized, found.fullscreen, found.brightness)
            size = f"{'全屏' if found.fullscreen else '窗口'} {found.client[0]}×{found.client[1]}"
            if verdict.ok:
                self.run_page.show_game(f"已找到游戏，{size}", "accent")
            else:
                self.run_page.show_game(verdict.message, "warn" if verdict.kind == "minimized" or verdict.can_override else "bad",
                                        minimized=verdict.kind == "minimized")
        if changed:
            self._stop_preview()
            self._refresh_preview()

    def restore_game(self) -> None:
        from anna.platform.keys import Win32Keys

        if self._game is not None:
            game_window.restore(self._game.hwnd, lambda: Win32Keys().focus(self._game.hwnd), self._windows, seconds=1.0)
            self.look_for_game()

    # ------------------------------------------------------------ 画面
    def _refresh_preview(self) -> None:
        """只有看着「游戏画面」的时候才截图。"""
        watching = self.isVisible() and not self.isMinimized() and self._stack.currentWidget() is self.run_page and self.run_page.tabs.value() == "picture"
        if not watching:
            self._stop_preview()
        elif self._game is None:
            self.run_page.picture.show_picture(None, "没有找到游戏")
        elif self._preview is None:
            self.run_page.picture.show_picture(None, "正在连接游戏画面…")
            self._preview = PreviewThread(self._game.hwnd)
            self._preview.frame.connect(lambda image: self.run_page.picture.show_picture(QPixmap.fromImage(image)))
            self._preview.failed.connect(lambda text: self.run_page.picture.show_picture(None, text))
            self._preview.start()

    def _stop_preview(self) -> None:
        if self._preview is not None:
            self._preview.stop()
            self._preview.wait(2000)
            self._preview = None

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_preview()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "_toast"):
            self._refresh_preview()

    def work(self, job, done, failed) -> Work:
        """在后台做一件事，做完回到界面线程。"""
        worker = Work(job)
        self._works.add(worker)
        worker.done.connect(done)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self._works.discard(worker))
        worker.start()
        return worker

    def _take_frame(self, done, look=lambda frame: frame) -> None:
        """截一帧，在后台用 `look` 看过以后交给 `done`。"""
        if self._game is None:
            self.say("没有找到游戏", True)
            return
        hwnd = self._game.hwnd

        def take(_report):
            frame = look_once(hwnd)
            if frame is None:
                raise OSError("截不到游戏画面")
            return look(frame)
        self.work(take, done, lambda text: self.say(text, True))

    def snapshot(self) -> None:
        def save(frame) -> None:
            path = self.home.shots / f"手动_{time.strftime('%Y%m%d_%H%M%S')}.png"
            saved = write_image(path, frame)
            self.say(f"已保存 {path.name}" if saved else "截图没保存上", not saved)
        self._take_frame(save)

    def show_skillbar(self) -> None:
        role = self.skills_page.model.role
        self._take_frame(self.settings_page.show_bar, lambda frame: read_bar(frame, role))

    # ------------------------------------------------------------ 任务
    def start(self) -> None:
        if self.queue is not None:
            return
        self.gates_page.flush()
        self.look_for_game()
        queue = launch.jobs(self.home, self.settings, self.skills_page.model.role)
        if any(job.key == "single" or job.key in DUNGEONS or job.members for job in queue) and not self.skills_page.leave():
            return
        if self.skills_page.model.dirty:            # 选了「不保存」：任务读的是文件，页面也换回文件里的
            self.skills_page.model.load()
        problem = launch.obstacle(self.home, self.settings, queue, self._game, self._admin)
        if problem is not None and problem.can_go_on:
            if QMessageBox.warning(self, "游戏画面不对", f"{problem.text}\n\n仍然要开始吗？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                   QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        elif problem is not None:
            if problem.page:
                self.show_page(problem.page)
            QMessageBox.warning(self, "还不能开始", problem.text)
            return
        if not all(self._ask_unfinished(job) for job in queue):
            return
        if self.queue is not None:                  # 上面问话的时候，定时的到点开始了
            self.say("定时的任务已经开始了", True)
            return
        self._launch(queue, self.settings)

    def _launch(self, queue: list, chosen: dict) -> None:
        """定时的没有人看着，不弹窗。"""
        self.save_settings()
        self._saw_reward = False
        self.run_page.show_running()
        self.show_page("run")
        options, skills = launch.used_settings(self.home, chosen, queue)
        recorder = Recorder(self.home, queue, env=environment(self._game, self._admin), options=options, skills=skills,
                            diagnosing=chosen["diagnose"])
        self._recorder = recorder
        thread = self._spawn_queue(queue, self.home.logs, VERSION, cwd=program_folder(), recorder=recorder, core=cloud.Shared(), called_off=self.home.called_off)
        thread.log.connect(self._log)
        thread.event.connect(self._event)
        thread.started_job.connect(lambda job: self.run_page.show_job(job.key, job.label, pausable=job.pausable, members=job.members))
        thread.resumed_job.connect(lambda _job: self.run_page.show_paused(False))
        thread.finished_job.connect(lambda job, ok, seconds: self.run_page.show_job_done(job.key, ok, seconds))
        thread.done.connect(self._finished)
        self.queue = thread
        thread.start()

    def _ask_unfinished(self, job) -> bool:
        """这个副本上次的轮换没做完：接着做还是重新开始。返回要不要开始。"""
        left = launch.unfinished(self.home, job.key) if job.resume_argv else None
        if left is None:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, f"{job.label}上次没做完", left.text, QMessageBox.StandardButton.NoButton, self)
        go_on = box.addButton("接着上次的", QMessageBox.ButtonRole.AcceptRole) if left.readable else None
        again = box.addButton("重新开始", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if go_on is not None and box.clickedButton() is go_on:
            job.resume = True
            return True
        if box.clickedButton() is again:
            launch.drop_progress(self.home, job.key)
            return True
        return False

    def _log(self, text: str) -> None:
        self.run_page.log.write(text)
        if "=== 完成，但跳过了" in text:            # 轮换最后写的：做完了，但不是每个角色都打成了
            self.run_page.skipped = True

    def _event(self, job, event) -> None:
        if event.kind == "progress":
            self.run_page.show_progress(event.data)
        elif event.kind == "reward":
            self._saw_reward = self._saw_reward or event.data["step"] == "claim"
            self.run_page.receive(event.data)
        elif event.kind == "retry":
            self.run_page.show_retry(job.key, event.data)
        elif event.kind == "restarted":
            self.run_page.show_restarted(job.key)
        elif event.kind == "offline":
            self.run_page.show_offline(job.key, event.data["seconds"])
        elif event.kind == "online":
            self.run_page.show_online(job.key)

    def toggle_pause(self) -> None:
        if self.queue is None:
            return
        if self.queue.queue.paused:
            self.queue.queue.resume()
            self.run_page.show_paused(False)
        elif self.queue.queue.pause():
            self.run_page.show_paused(True)

    def stop(self) -> None:
        if self.queue is not None:
            self.run_page.show_stopping()
            self.queue.queue.stop()

    def _finished(self, ok: bool, seconds: float) -> None:
        queue, self.queue = self.queue, None
        stopped = queue.queue.stopped
        queue.wait(3000)
        for due in self._timekeeper.give_up() if stopped else ():
            self.run_page.log.write(f"[提示] {due.at:%H:%M} 的定时也不做了")
            self.save_settings()
        self.show_plans()
        wrapped = queue.queue.wrapped and not stopped and not ok
        title = "已停止" if stopped else "全部做完了" if ok else "已收工，接着做定时的任务" if wrapped else "有任务没做完"
        retried = f"自动重试过 {self.run_page.retried} 次。" if self.run_page.retried else ""
        if ok and self.run_page.skipped:
            retried += "有角色做不下去跳过了，是谁、为什么写在日志最后几行。"
        reason = ""
        if not ok and not stopped and not wrapped:
            reason = self._recorder.info["原因"]
            reason = f"原因：{reason}" if reason else "看日志里最后几行的原因。"
        if self._recorder.diagnosis is not None:    # 没出错也写：开着它就是要拿这些去查问题的
            self.run_page.log.write(f"[反馈] 这次的日志和诊断记录都在这个文件夹，整个发给开发的人就行。里面有很多游戏画面，可能有一两 GB：{self._recorder.folder}")
        elif not ok and not stopped and not wrapped:
            self.run_page.log.write(f"[反馈] 这次的日志和截图都在这个文件夹，整个压缩了发给开发的人就行：{self._recorder.folder}")
        self.run_page.show_idle(title, f"用时 {duration(seconds)}。{retried}{reason}")
        if self._saw_reward:
            self.run_page.show_tab("rewards")
        self._refresh_preview()
        QApplication.alert(self)

    # ------------------------------------------------------------ 定时
    def show_plans(self) -> None:
        """写出下一次是什么时候；开着定时就不让电脑睡着。"""
        now = self._clock()
        self.plans_page.refresh()
        coming = schedule.upcoming(self.settings["plans"], now)
        if self._timekeeper.waiting:
            due = self._timekeeper.waiting[0]
            self.run_page.show_plan(f"{due.at:%H:%M} 的定时在等：{due.problem or ('打完手上这一把就开始' if self.queue is not None and self.queue.queue.wrapped else '现在的任务做完就开始')}")
        else:
            self.run_page.show_plan(f"下一次定时：{schedule.when_text(coming[0], now)}，{self._plan_names(coming[1])}" if coming else "")
        if (coming is not None) != self._awake:
            self._awake = coming is not None
            power.stay_awake(self._awake)

    @staticmethod
    def _plan_names(plan: dict) -> str:
        return "、".join(launch.LABELS[name][0] for name in plan["tasks"])

    def check_plans(self) -> None:
        now, write = self._clock(), self.run_page.log.write
        coming = schedule.upcoming(self.settings["plans"], now)
        if coming and coming[0] - now <= schedule.SOON and coming[0] != self._told_soon:
            self._told_soon = coming[0]
            power.wake_screen()
            QApplication.alert(self)
            self.say(f"{coming[0]:%H:%M} 开始{self._plan_names(coming[1])}，先别动鼠标键盘")
        due, missed = self._timekeeper.tick(self.settings["plans"], now, self.queue is not None)
        for gone in missed:
            write(f"[提示] {gone.at:%H:%M} 的定时（{self._plan_names(gone.plan)}）错过了：{gone.problem or '电脑那时候睡着了'}")
        cutting = self._timekeeper.cutting_in if self.queue is not None else None
        if cutting is not None and self.queue.queue.wrap_up():
            write(f"[提示] {cutting.at:%H:%M} 到点了，正在跑的任务打完手上这一把就回城，接着做{self._plan_names(cutting.plan)}")
        started = False
        if due is not None:
            problem = self._start_planned(due)
            started = not problem
            if started:
                self._timekeeper.finish(due)
            elif problem != due.problem:
                due.problem = problem
                write(f"[提示] {due.at:%H:%M} 到点了，还不能开始：{problem}\n[提示] {schedule.LATE.seconds // 60} 分钟内能开始了会自己开始")
        if started or missed:
            self.save_settings()                    # 只做一次的已经关掉了
        self.show_plans()

    def _start_planned(self, due: schedule.Due) -> str:
        """开始一个到点的定时，什么都不问。返回不能开始的原因，开始了是空的。"""
        if power.locked():
            return "电脑锁屏了"
        self.gates_page.flush()
        self.look_for_game()
        chosen = launch.planned(self.settings, due.plan)
        queue = launch.jobs(self.home, chosen, "")
        problem = launch.obstacle(self.home, chosen, queue, self._game, self._admin)
        if problem is not None:                     # 尺寸不对、开着 HDR 时手动可以坚持开始，没人看着就不冒这个险
            return problem.text
        write = self.run_page.log.write
        write(f"[提示] {due.at:%H:%M} 到点了，开始{self._plan_names(due.plan)}")
        for job in queue:
            if job.resume_argv and job.has_progress():
                launch.drop_progress(self.home, job.key)
                write(f"[提示] {job.label}上次没做完，定时的从头开始。没有次数的角色会自己跳过")
        if self.skills_page.model.dirty:
            write("[提示] 「技能」页有没保存的改动，这次用的是保存过的")
        power.wake_screen()
        self._launch(queue, chosen)
        return ""

    # ------------------------------------------------------------ 更新
    def after_shown(self) -> None:
        """窗口出来以后再做的事：上次更新的结果、检查新版本。"""
        if self.home.settings.is_file():
            self.save_settings()        # 新版本才有的设置先记下来：喝药的开关是照旧预设推的，等技能页保存过就推不出来了
        result = update.last_result(program_folder())
        if result is not None:
            self.settings_page.show_update(f"已更新到 {VERSION}" if not result else f"上次更新没成功，已换回原来的版本：{result}", "bad" if result else "muted")
            self.say(f"已更新到 {VERSION}" if not result else "上次更新没成功，已换回原来的版本", bool(result))
        old = legacy.find(program_folder()) if self._first_time else None
        if old is not None and QMessageBox.question(self, "这里装过旧版", "找到了旧版的配置，把技能、键位、选门这些搬过来吗？旧版的文件不会动。") \
                == QMessageBox.StandardButton.Yes:
            self.settings_page.bring(old)
        if self.settings["check_updates"] and update.numbers(VERSION):
            self.check_update(asked=False)
        self.ask_keys()

    def ask_keys(self) -> None:
        """第一次打开，或者更新以后多了要填的键：翻到键位那一页，弹出来说一声。同样的内容只弹一次，没填的上面那一条还在。"""
        page = self.settings_page
        if not self._admin or self.settings["keys_asked"] >= settings.KEYS_VERSION or self.queue is not None:
            return
        if page.calibrated and not page.extra_missing:
            return
        self.settings["keys_asked"] = settings.KEYS_VERSION
        self.save_settings()
        self.show_page("settings")
        box = self._keys_box = QMessageBox(QMessageBox.Icon.Information, "补填键位" if page.calibrated else "先填一下键位", KEYS_NEW if page.calibrated else KEYS_FIRST,
                                           QMessageBox.StandardButton.Ok, self)
        box.setTextFormat(Qt.TextFormat.RichText)
        box.button(QMessageBox.StandardButton.Ok).setText("去填")
        box.finished.connect(lambda _result: page.ask_keys())
        box.open()

    def check_update(self, *, asked: bool) -> None:
        page = self.settings_page
        if asked:
            page.show_update("正在检查…", busy=True)

        def found(release) -> None:
            self._release = release
            if release is None:
                page.show_update("已经是最新版本")
                return
            page.show_update(f"有新版本 {release.version}。" + release.notes.split("\n")[0][:80], "accent", can_install=True)
            if not asked:
                self.say(f"有新版本 {release.version}，在「设置」里更新")
        self.work(lambda _report: update.check(VERSION, update.runtime_of(program_folder())), found,
                  lambda text: page.show_update(text, "warn") if asked else None)

    def install_update(self) -> None:
        page, release = self.settings_page, self._release
        if release is None:
            return
        if self.queue is not None:
            self.say("任务还在跑，停下以后再更新", True)
            return
        if not getattr(sys, "frozen", False):
            page.show_update("现在是从源码运行的，用 git 更新", "warn")
            return

        def ready(_folder) -> None:
            if self.queue is None and self.close():
                update.install(program_folder())
            else:
                page.show_update("新版本下载好了，任务停下、没有要保存的东西以后再点一次", "warn", can_install=True)
        page.show_update("正在下载…", busy=True, can_install=True)
        worker = self.work(lambda report: update.download(release, program_folder(), lambda done, total: report((done, total))), ready,
                           lambda text: page.show_update(text, "bad", can_install=True))
        worker.progress.connect(lambda at: page.show_update(f"正在下载 {at[0] / 1048576:.0f} / {at[1] / 1048576:.0f} MB" if at[1] else
                                                            f"正在下载 {at[0] / 1048576:.0f} MB", busy=True, can_install=True))

    # ------------------------------------------------------------ 窗口
    def _place(self) -> None:
        """放回上次的位置。那个位置现在不在任何屏幕上就用默认的。"""
        saved = self.settings["window"]
        if saved and any(screen.availableGeometry().contains(saved[0] + 60, saved[1] + 20) for screen in QApplication.screens()):
            self.setGeometry(*saved)
        else:
            self.resize(1180, 740)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.queue is not None:
            if QMessageBox.question(self, "任务还在跑", "关掉助手会停下任务。打到一半的轮换会留着进度，下次能接着打。关掉吗？") != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if not self.skills_page.leave():
            event.ignore()
            return
        queue = self.queue
        if queue is not None:
            queue.queue.stop()
            queue.wait(12000)
        self.gates_page.flush()
        if not self.isMaximized() and not self.isMinimized():
            box = self.geometry()
            self.settings["window"] = [box.x(), box.y(), box.width(), box.height()]
        self.save_settings()
        self._look.stop()
        self._plans.stop()
        self._stop_preview()
        self._hotkeys.stop()
        for worker in list(self._works):
            worker.wait(4000)
        event.accept()
