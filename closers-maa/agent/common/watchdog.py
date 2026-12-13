"""看门狗：给每个任务一个总时长上限。

流水线表达不了「单任务最长时长」，这一层必须由 Agent 兜底：
  - 入口动作登记开始时间
  - 纯流水线任务由计时线程在超时后调 post_stop
  - CombatRunner / RotationRunner 在自己的循环里检查

这里是纯逻辑部分，不依赖框架，可单测。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class WatchdogState:
    name: str
    started_at: float
    timeout_s: float

    def elapsed(self, now: Optional[float] = None) -> float:
        return (time.time() if now is None else now) - self.started_at

    def expired(self, now: Optional[float] = None) -> bool:
        return self.elapsed(now) > self.timeout_s


class Watchdog:
    """一个任务一个计时器。同一个任务重复登记会重置。"""

    def __init__(self, on_timeout: Callable[[str], None]):
        self._on_timeout = on_timeout
        self._states: dict[str, WatchdogState] = {}
        self._timers: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def start(self, name: str, timeout_s: float) -> None:
        self.cancel(name)
        with self._lock:
            self._states[name] = WatchdogState(name, time.time(), timeout_s)

        def _fire():
            with self._lock:
                state = self._states.get(name)
                if state is None or not state.expired():
                    return
            self._on_timeout(name)

        timer = threading.Timer(timeout_s, _fire)
        timer.daemon = True
        timer.start()
        with self._lock:
            self._timers[name] = timer

    def cancel(self, name: str) -> None:
        with self._lock:
            timer = self._timers.pop(name, None)
            self._states.pop(name, None)
        if timer:
            timer.cancel()

    def cancel_all(self) -> None:
        with self._lock:
            names = list(self._timers)
        for n in names:
            self.cancel(n)

    def is_running(self, name: str) -> bool:
        with self._lock:
            return name in self._states

    def elapsed(self, name: str) -> Optional[float]:
        with self._lock:
            state = self._states.get(name)
            return state.elapsed() if state else None

    def expired(self, name: str) -> bool:
        with self._lock:
            state = self._states.get(name)
            return bool(state and state.expired())
