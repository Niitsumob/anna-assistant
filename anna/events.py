"""任务进程和界面进程之间的事件。

任务在单独的进程里跑，输出接到界面。普通的输出行是给人看的日志；以 `@anna ` 开头、
后面跟一个 JSON 对象的行是事件，界面收下但不显示。

为什么按键和鼠标也要报：暂停和强制中止是直接结束任务进程，进程来不及松开按着的键。
界面进程照着事件记下哪些键还按着，进程一结束就替它松开，否则角色会一直朝一个方向跑。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable

PREFIX = "@anna "
#: 界面启动任务进程时把它设成 1。单独在命令行跑任务时不设，就不输出事件行。
ENV = "ANNA_EVENTS"


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict = field(default_factory=dict)


def encode(kind: str, **data) -> str:
    """事件 → 一行文字。"""
    return PREFIX + json.dumps({"kind": kind, **data}, ensure_ascii=False, separators=(",", ":"))


def decode(line: str) -> Event | None:
    """一行文字 → 事件。不是事件、或者内容不对的行返回 None，当普通日志处理。"""
    if not line.startswith(PREFIX):
        return None
    try:
        payload = json.loads(line[len(PREFIX):])
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    kind = payload.pop("kind", None)
    if not isinstance(kind, str) or not kind:
        return None
    return Event(kind, payload)


class Emitter:
    """任务进程这一头：把事件写到标准输出。"""

    def __init__(self, enabled: bool | None = None, write: Callable[[str], None] | None = None) -> None:
        self.enabled = os.environ.get(ENV) == "1" if enabled is None else enabled
        self._write = write if write is not None else (lambda line: print(line, flush=True))

    def __call__(self, kind: str, **data) -> None:
        if self.enabled:
            self._write(encode(kind, **data))

    def key(self, state: str, vk: int) -> None:
        """给 `Keyboard(on_change=...)` 用。"""
        self("key", state=state, vk=vk)

    def mouse(self, state: str) -> None:
        """给 `GameController(on_mouse=...)` 用。"""
        self("mouse", state=state)


class HeldInputs:
    """界面进程这一头：照着事件记下任务进程还按着什么。"""

    def __init__(self) -> None:
        self.keys: set[int] = set()
        self.mouse = False

    def feed(self, event: Event) -> bool:
        """处理一个事件。是按键或鼠标事件就收下并返回 True，其他事件返回 False。"""
        state = event.data.get("state")
        if event.kind == "key":
            vk = event.data.get("vk")
            if type(vk) is int and 0 < vk < 256 and state in ("down", "up"):
                (self.keys.add if state == "down" else self.keys.discard)(vk)
            return True
        if event.kind == "mouse":
            if state in ("down", "up"):
                self.mouse = state == "down"
            return True
        return False

    def release(self, key_up: Callable[[int], object], mouse_up: Callable[[], object]) -> None:
        """松开记着的所有键和鼠标，然后清空记录。"""
        if self.mouse:
            mouse_up()
        for vk in sorted(self.keys):
            key_up(vk)
        self.keys.clear()
        self.mouse = False
