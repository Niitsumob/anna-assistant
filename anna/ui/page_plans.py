"""「定时」页：每天几点自己开始做哪些任务。改了马上存。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTime, Signal
from PySide6.QtWidgets import QHBoxLayout, QTimeEdit, QVBoxLayout, QWidget

from anna import schedule
from anna.config import settings
from anna.ui import launch
from anna.ui.widgets import Button, Card, Column, Field, Flow, Switch, _NoWheel, label, set_tone


#: 固定写在页面上面的一句：定时没有自己的选项，都照「运行」页的卡片。舞会单独提一下：没改过的会一直喝疲劳药（用户 2026-12-31）
OPTIONS_TIP = "所有副本都按「运行」页卡片上的设置打，请先在那边设好。舞会没改过的话，是「单角色连刷，打到疲劳药用完」。"


class TimeBox(_NoWheel, QTimeEdit):
    def __init__(self, text: str):
        super().__init__(QTime.fromString(text, "HH:mm"))
        self._settle()
        self.setDisplayFormat("HH:mm")
        self.setButtonSymbols(QTimeEdit.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)         # 打字时等打完才算，不然中间的数也会存下来
        self.setFixedWidth(76)
        self.setAccessibleName("几点开始")


def offered(plan: dict, listed: list[str]) -> list[str]:
    """这个定时里能选哪些任务：「运行」页清单里有的，加上已经选着的。以前把所有任务都列出来，用不上的也占着地方（用户 2026-12-31）。"""
    return [name for name in dict.fromkeys([*listed, *plan["tasks"]]) if name in settings.PLANNABLE]


class PlanCard(Card):
    """一个定时。直接改传进来的那个字典。"""

    changed = Signal()
    removed = Signal()

    def __init__(self, plan: dict, listed: list[str]):
        super().__init__()
        self.plan = plan
        top = QHBoxLayout()
        top.setSpacing(12)
        self.switch = Switch(plan["on"], tip="开着才会到点开始")
        self.switch.toggled.connect(lambda on: self._set("on", on))
        top.addWidget(self.switch)
        self.time = TimeBox(plan["time"])
        self.time.timeChanged.connect(lambda at: self._set("time", at.toString("HH:mm")))
        top.addWidget(self.time)
        self._when = label("", wrap=True)
        top.addWidget(self._when, 1)
        top.addWidget(Button(clicked=self.removed.emit, kind="quiet", picture="trash", tip="删掉这个定时"))
        self.body.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(5)
        self.days: list[Button] = []
        for day, name in enumerate(schedule.DAYS):
            chip = Button(name, checkable=True, tip=f"星期{name}")
            chip.setStyleSheet("padding: 4px 9px;")
            chip.setChecked(day in plan["days"])
            chip.clicked.connect(self._days_touched)
            self.days.append(chip)
            row.addWidget(chip)
        row.addSpacing(6)
        row.addWidget(Button("每天", lambda: self._all_days(True), kind="quiet"))
        row.addWidget(Button("只做一次", lambda: self._all_days(False), kind="quiet", tip="到点做一次，然后自己关掉"))
        row.addStretch(1)
        self.body.addLayout(row)
        chips = QWidget()
        flow = Flow(5)
        chips.setLayout(flow)
        self.tasks: dict[str, Button] = {}
        for name in offered(plan, listed):
            chip = Button(launch.LABELS[name][0], checkable=True, tip=launch.LABELS[name][1])
            chip.setStyleSheet("padding: 4px 10px;")
            chip.setChecked(name in plan["tasks"])
            chip.clicked.connect(self._tasks_touched)
            self.tasks[name] = chip
            flow.addWidget(chip)
        self.body.addWidget(chips)
        self.interrupt = Switch(plan["interrupt"], tip="关着的话，等正在跑的任务全部做完才开始")
        self.interrupt.toggled.connect(lambda on: self._set("interrupt", on))
        self.body.addWidget(Field("到点打断正在跑的任务", self.interrupt, "打完手上这一把再回城，不会中途退出副本。被打断的任务留着断点，不会自动接着做。"))

    def _set(self, key: str, value) -> None:
        self.plan[key] = value
        self.changed.emit()

    def _days_touched(self) -> None:
        self._set("days", [day for day, chip in enumerate(self.days) if chip.isChecked()])

    def _all_days(self, on: bool) -> None:
        for chip in self.days:
            chip.setChecked(on)
        self._days_touched()

    def _tasks_touched(self) -> None:
        self._set("tasks", [name for name, chip in self.tasks.items() if chip.isChecked()])

    def refresh(self, now: datetime) -> None:
        """写出下一次是什么时候。只做一次的做完会自己关掉，开关也跟着变。"""
        if self.switch.isChecked() != self.plan["on"]:
            self.switch.blockSignals(True)
            self.switch.setChecked(self.plan["on"])
            self.switch.blockSignals(False)
            self.switch.position = 1.0 if self.plan["on"] else 0.0
        at = schedule.next_time(self.plan, now)
        if not self.plan["tasks"]:
            text, tone = "还没选做什么，在下面点一下任务", "warn"
        elif at is None:
            text, tone = f"{schedule.days_text(self.plan)}，现在关着", "muted"
        else:
            text, tone = f"{schedule.days_text(self.plan)}，下一次是{schedule.when_text(at, now)}", "2"
        self._when.setText(text)
        set_tone(self._when, tone)


class PlansPage(QWidget):
    changed = Signal()

    def __init__(self, chosen: dict, clock=datetime.now):
        super().__init__()
        self._settings, self._clock = chosen, clock
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 16, 8, 16)
        page.setSpacing(12)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 10, 0)
        head.addWidget(label("定时", 18, bold=True))
        head.addStretch(1)
        head.addWidget(Button("添加定时", self.add, kind="primary", picture="plus"))
        page.addLayout(head)
        page.addWidget(label("到点自己开始。能选的是「运行」页清单里的任务。助手和游戏都要开着，人物在城镇，电脑不能锁屏。开着定时的时候，电脑不会自动睡眠。",
                             tone="2", wrap=True))
        page.addWidget(label(OPTIONS_TIP, tone="warn", wrap=True))
        self._list = Column(10, (0, 0, 10, 0))
        page.addWidget(self._list, 1)
        self.cards: list[PlanCard] = []
        self._shown: list[str] = []         # 上次重画时「运行」页的清单
        self.rebuild()

    def rebuild(self) -> None:
        body = self._list.body
        while body.count():
            widget = body.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.cards, self._shown = [], list(self._settings["tasks"])
        for plan in self._settings["plans"]:
            card = PlanCard(plan, self._settings["tasks"])
            card.changed.connect(self._touched)
            card.removed.connect(lambda plan=plan: self.remove(plan))
            self.cards.append(card)
            body.addWidget(card)
        if not self.cards:
            body.addWidget(label("还没有定时。点右上角「添加定时」，选好时间和要做的任务。", tone="muted", wrap=True))
        body.addStretch(1)
        self.refresh()

    def catch_up(self) -> None:
        """翻到这一页时：「运行」页的清单变过就重画，能选的任务跟着变。"""
        if self._shown != self._settings["tasks"]:
            self.rebuild()

    def add(self) -> None:
        """新的一个：每天、「运行」页上勾着的任务。"""
        tasks = [name for name in settings.PLANNABLE if name in self._settings["checked"] and name in self._settings["tasks"]]
        self._settings["plans"].append({"time": schedule.USUAL_TIME, "days": list(range(7)), "tasks": tasks, "on": True, "interrupt": False})
        self.rebuild()
        self.changed.emit()
        self.cards[-1].time.setFocus()

    def remove(self, plan: dict) -> None:
        self._settings["plans"][:] = [other for other in self._settings["plans"] if other is not plan]
        self.rebuild()
        self.changed.emit()

    def _touched(self) -> None:
        self.refresh()
        self.changed.emit()

    def refresh(self) -> None:
        now = self._clock()
        for card in self.cards:
            card.refresh(now)
