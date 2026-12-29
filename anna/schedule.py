"""定时开始：到了用户设的时间自己开始做任务。这里只算时间，不含界面，也不启动任务。

一个定时是一个字典，存在设置里：`time` 是「时:分」，`days` 是星期几（0 是星期一，空的是只做一次），`tasks` 是做哪些，
`on` 是开没开，`interrupt` 是到点时还在跑别的任务的话，要不要打断它。助手要一直开着才会到点开始。

到点时没法开始（在跑别的任务、游戏没开、电脑锁屏）就等着，能开始了马上开始。`LATE` 以后还不行就算错过，不再补：
过了很久才突然抢走鼠标键盘，比没做更糟。在跑别的任务的那段时间不算在内。

打断也不是马上停：打完手上这一把，回了城才换（用户 2026-12-29）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

LATE = timedelta(minutes=10)
#: 提前多久提醒一声
SOON = timedelta(minutes=1)
#: 系统时间往回拨了这么多，才按新的时间重新算；小的校时不管，免得同一个点做两次
SET_BACK = timedelta(hours=1)
DAYS = "一二三四五六日"
USUAL_TIME = "20:00"


def clock_time(text) -> str | None:
    """`8:5` → `08:05`。写得不对返回 None。"""
    found = re.fullmatch(r"(\d{1,2}):(\d{1,2})", text) if isinstance(text, str) else None
    if not found or int(found[1]) > 23 or int(found[2]) > 59:
        return None
    return f"{int(found[1]):02d}:{int(found[2]):02d}"


def normalize(raw, known) -> list[dict]:
    """存着的定时整理成合法的。时间写错的整个不要。`known` 把任务名单整理成认识的。"""
    plans = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or (at := clock_time(item.get("time"))) is None:
            continue
        days = item.get("days")
        plans.append({"time": at, "days": [day for day in range(7) if day in days] if isinstance(days, list) else list(range(7)),
                      "tasks": known(item.get("tasks")), "on": item.get("on") is not False, "interrupt": item.get("interrupt") is True})
    return plans


def _at(plan: dict, day: datetime) -> datetime:
    hour, minute = plan["time"].split(":")
    return day.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)


def _fits(plan: dict, moment: datetime) -> bool:
    return not plan["days"] or moment.weekday() in plan["days"]


def next_time(plan: dict, now: datetime) -> datetime | None:
    """`now` 以后最近的一次。关着的、没选任务的没有下一次。"""
    if not plan["on"] or not plan["tasks"]:
        return None
    return next(at for days in range(8) if (at := _at(plan, now + timedelta(days=days))) > now and _fits(plan, at))


def last_time(plan: dict, now: datetime) -> datetime | None:
    """到 `now` 为止最近的一次。"""
    if not plan["on"] or not plan["tasks"]:
        return None
    return next(at for days in range(8) if (at := _at(plan, now - timedelta(days=days))) <= now and _fits(plan, at))


def days_text(plan: dict) -> str:
    days = plan["days"]
    if not days:
        return "只做一次"
    if len(days) == 7:
        return "每天"
    return {(0, 1, 2, 3, 4): "工作日", (5, 6): "周末"}.get(tuple(days)) or "每周" + "、".join(DAYS[day] for day in days)


def when_text(at: datetime, now: datetime) -> str:
    """「今天 20:00」「明天 20:00」「周三 20:00」。"""
    away = (at.date() - now.date()).days
    day = ("今天", "明天")[away] if away < 2 else f"{'下周' if away == 7 else '周'}{DAYS[at.weekday()]}"
    return f"{day} {at:%H:%M}"


def upcoming(plans: list[dict], now: datetime) -> tuple[datetime, dict] | None:
    """最近要做的那一个。"""
    found = [(at, plan) for plan in plans if (at := next_time(plan, now)) is not None]
    return min(found, key=lambda item: item[0]) if found else None


@dataclass
class Due:
    """到点了还没开始的一个。`problem` 是上一次为什么没能开始。"""

    plan: dict
    at: datetime
    deadline: datetime
    problem: str = ""


class Timekeeper:
    """盯着时间。每隔几秒调一次 `tick`；开始了或者不做了就调 `finish`。

    从创建的那一刻算起：助手打开之前的点不补，不然重开一次助手就会再做一遍。
    """

    def __init__(self, now: datetime):
        self._seen = now
        self.waiting: list[Due] = []

    def tick(self, plans: list[dict], now: datetime, busy: bool) -> tuple[Due | None, list[Due]]:
        """返回 (现在该开始的, 刚刚错过的)。`busy` 是还有任务在跑。"""
        if now < self._seen - SET_BACK:
            self._seen = now
        # 用户删掉或关掉的不等了
        self.waiting = [due for due in self.waiting if due.plan["on"] and any(due.plan is plan for plan in plans)]
        for plan in plans:
            at = last_time(plan, now)
            if at is not None and at > self._seen and not any(due.plan is plan for due in self.waiting):
                self.waiting.append(Due(plan, at, at + LATE))
        self._seen = max(self._seen, now)
        self.waiting.sort(key=lambda due: due.at)
        missed = [due for due in self.waiting if now > due.deadline]
        for due in missed:
            self.finish(due)
        if busy:
            for due in self.waiting:
                due.deadline = max(due.deadline, now + LATE)
            return None, missed
        return (self.waiting[0] if self.waiting else None), missed

    @property
    def cutting_in(self) -> Due | None:
        """等着的里面，要打断正在跑的任务的那一个。"""
        return next((due for due in self.waiting if due.plan.get("interrupt")), None)

    def finish(self, due: Due) -> None:
        """这一次了结了。只做一次的顺便关掉。"""
        self.waiting = [other for other in self.waiting if other is not due]
        if not due.plan["days"]:
            due.plan["on"] = False

    def give_up(self) -> list[Due]:
        """正等着的都不做了。用户自己按了停止时用：刚停下又自己开始别的，谁都会吓一跳。"""
        dropped = list(self.waiting)
        for due in dropped:
            self.finish(due)
        return dropped
