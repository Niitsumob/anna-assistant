"""看门狗测试。"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from common.watchdog import Watchdog  # noqa: E402


def test_fires_on_timeout():
    fired = threading.Event()
    names = []
    wd = Watchdog(lambda n: (names.append(n), fired.set()))

    wd.start("task-a", 0.15)
    assert wd.is_running("task-a")
    assert fired.wait(2.0), "看门狗没有触发"
    assert names == ["task-a"]


def test_cancel_prevents_fire():
    fired = threading.Event()
    wd = Watchdog(lambda n: fired.set())
    wd.start("task-b", 0.15)
    wd.cancel("task-b")
    assert not fired.wait(0.4)
    assert not wd.is_running("task-b")


def test_restart_resets_timer():
    fired = threading.Event()
    wd = Watchdog(lambda n: fired.set())
    wd.start("task-c", 0.5)
    time.sleep(0.1)
    wd.start("task-c", 0.5)          # 重置
    assert not fired.wait(0.45)
    assert fired.wait(1.0)


def test_different_tasks_independent():
    fired = []
    lock = threading.Lock()

    def on_timeout(name):
        with lock:
            fired.append(name)

    wd = Watchdog(on_timeout)
    wd.start("short", 0.1)
    wd.start("long", 1.0)
    time.sleep(0.4)
    assert "short" in fired
    assert "long" not in fired
    wd.cancel_all()


def test_elapsed_and_expired():
    wd = Watchdog(lambda n: None)
    wd.start("x", 10)
    time.sleep(0.05)
    e = wd.elapsed("x")
    assert e is not None and e >= 0.04
    assert wd.expired("x") is False
    wd.cancel("x")
    assert wd.elapsed("x") is None
