"""任务执行器：把勾选的任务排成队列，逐个起子进程，把 stdout 接到日志区。

刻意用子进程而不是 import 调用：
  - 脚本崩了不会把 UI 一起带走
  - 现有脚本都是 argparse 命令行，直接复用，不改一行
  - 提权只提一次（UI 自己提权），子进程自然继承
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .paths import (describe_python_problem, python_for_scripts,
                    scripts_root, user_root)


class TaskLog(RotatingFileHandler):
    """只保存本地任务输出，最多一个当前文件和两个备份。"""

    def __init__(self, out: Path):
        out.mkdir(parents=True, exist_ok=True)
        super().__init__(out / "运行日志.log", maxBytes=2 * 1024 * 1024,
                         backupCount=2, encoding="utf-8")
        self.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", "%Y-%m-%d %H:%M:%S"))

    def handleError(self, record):
        # 交由 QueueRunner 停止写文件并提示一次，避免反复输出异常栈。
        raise OSError("写入任务日志失败")

    def write_line(self, text: str) -> None:
        plain = re.sub(r"\x1b\[[0-9;]*m", "", text)
        for line in plain.splitlines():
            if line.strip():
                self.emit(logging.LogRecord("task", logging.INFO, "", 0, line, (), None))


def progress_path():
    return user_root() / "poc" / "out" / "wavegate-progress.json"


class Job:
    """一个待执行的任务。"""

    def __init__(self, key: str, label: str, script: str, args: list[str]):
        self.key = key
        self.label = label
        self.script = script
        self.args = args
        self.resume = False

    def script_path(self) -> Path:
        return scripts_root() / Path(self.script).name

    def command(self) -> list[str]:
        py = python_for_scripts()
        if not py:
            # 打包版没有可用的 Python：由调用方把这条错误显示给用户
            raise RuntimeError(describe_python_problem())
        return [*py, str(self.script_path()), *self.args]

    def display(self) -> str:
        return " ".join([Path(self.script).name, *self.args])


class QueueRunner(QThread):
    log = Signal(str)
    reward = Signal(dict)
    progress = Signal(str)
    reset_rewards = Signal()
    task_started = Signal(str)
    task_finished = Signal(str, bool, float)
    queue_finished = Signal(bool, float)

    def __init__(self, jobs: list[Job], parent=None, *, version: str = ""):
        super().__init__(parent)
        self._jobs = jobs
        self._version = version
        self._file_log: TaskLog | None = None
        self._stop = False
        self._resume = threading.Event()
        self._resume.set()
        self._interrupted = False
        self._can_pause = False
        self._proc: subprocess.Popen | None = None

    # ---- 外部控制
    def pause(self):
        if not self._can_pause or self._stop or not self._resume.is_set():
            return False
        self._resume.clear()
        self._interrupted = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        return True

    def resume(self):
        self._resume.set()

    def stop(self, hard: bool = False) -> None:
        """请求停止。`hard=True`（全局热键）直接杀进程，不等子进程自己收尾。"""
        self._stop = True
        self._resume.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                if hard:
                    proc.kill()
                else:
                    proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    @property
    def stopped(self) -> bool:
        return self._stop

    # ---- 线程体
    def _report(self, text: str, *, show: bool = True) -> None:
        if show:
            self.log.emit(text)
        if self._file_log is not None:
            try:
                self._file_log.write_line(text)
            except OSError:
                self._close_log()
                self.log.emit("[警告] 日志写入失败，后续仅显示在窗口中")

    def _close_log(self) -> None:
        if self._file_log is not None:
            try:
                self._file_log.close()
            except OSError:
                pass
            self._file_log = None

    def run(self) -> None:
        try:
            self._file_log = TaskLog(user_root() / "poc" / "out")
        except OSError:
            self.log.emit("[警告] 无法创建日志文件，本次仅显示在窗口中")
        try:
            self._report(f"[任务] 安娜小助手 {self._version}，共 {len(self._jobs)} 个任务",
                         show=False)
            self._run_queue()
        finally:
            self._close_log()

    def _run_queue(self) -> None:
        t_all = time.time()
        all_ok = True
        # 解释器问题在开跑前一次性查清并说清楚，别让每个任务各刷一遍失败
        try:
            Job("", "", "farm_rotate.py", []).command()
        except RuntimeError as exc:
            for line in str(exc).splitlines():
                self._report(line)
            self._report("[任务] 解释器检查失败，未启动任务", show=False)
            self.queue_finished.emit(False, time.time() - t_all)
            return
        except Exception:  # noqa: BLE001
            pass  # 非解释器问题交给 _run_one 的常规路径报告
        for job in self._jobs:
            if self._stop:
                all_ok = False
                break
            self._report(f"\n===== {job.label} =====")
            self._report(f"$ {job.display()}")
            self._can_pause = job.key == "farm" and "--training-role" not in job.args and "--dry-run" not in job.args
            self.task_started.emit(job.key)
            t0 = time.time()
            paused = 0.
            while True:
                ok = self._run_one(job)
                if self._stop or not self._interrupted or ok:
                    break
                start = time.time()
                self._report("[暂停] 已停止操作并释放按键，继续时将重新核对角色")
                self._resume.wait()
                paused += time.time() - start
                if self._stop:
                    break
                self._interrupted = False
                job.resume = progress_path().is_file()
                self.reset_rewards.emit()
            self._can_pause = False
            self._interrupted = False
            self._resume.set()
            cost = time.time() - t0 - paused
            if self._stop:
                ok = False
            self._report(f"[任务] {job.label} {'成功' if ok else '未完成'}，耗时 {cost:.1f}s",
                         show=False)
            self.task_finished.emit(job.key, ok, cost)
            all_ok = all_ok and ok
            if self._stop:
                break
        if self._stop:
            self._report("\n[已停止]")
        self._report(f"[结束] {'全部成功' if all_ok else '有任务未完成'}，耗时 {time.time()-t_all:.1f}s",
                     show=False)
        self.queue_finished.emit(all_ok, time.time() - t_all)

    def _run_one(self, job: Job) -> bool:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        if job.key == "farm":
            env["ANNA_REWARD_EVENTS"] = "1"
            env["ANNA_TRACK_KEYS"] = "1"
            if "--training-role" not in job.args and "--dry-run" not in job.args:
                env["ANNA_PROGRESS"] = str(progress_path())
                env["ANNA_RESUME"] = "1" if job.resume else "0"
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            cmd = job.command()
        except Exception as exc:  # noqa: BLE001
            self._report(f"[启动失败] {exc}")
            return False
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(user_root()),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=creationflags,
            )
        except Exception as exc:  # noqa: BLE001
            self._report(f"[启动失败] {exc}")
            return False

        self._proc = proc
        if self._stop or self._interrupted:
            proc.terminate()
        held = set()
        mouse_down = False
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if job.key == "farm" and line.startswith("@anna-"):
                    if line.startswith("@anna-progress "):
                        self.progress.emit(line.partition(" ")[2])
                        continue
                    if line in ("@anna-mouse-down", "@anna-mouse-up"):
                        mouse_down = line.endswith("down")
                        continue
                    key_event = re.fullmatch(r"@anna-(down|up) ([0-9]{1,3})", line)
                    if key_event:
                        vk = int(key_event[2])
                        if 0 < vk < 256:
                            (held.add if key_event[1] == "down" else held.discard)(vk)
                        continue
                if job.key == "farm" and line.startswith("@anna-reward "):
                    try:
                        event = json.loads(line.partition(" ")[2])
                        if isinstance(event, dict) and event.get("kind") in ("start", "claim", "clear"):
                            self.reward.emit(event)
                            continue
                    except ValueError:
                        pass
                self._report(line)
        except Exception as exc:  # noqa: BLE001
            self._report(f"[读取输出失败] {exc}")
        finally:
            proc.stdout.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            self._proc = None
            if mouse_down and os.name == "nt":
                import ctypes
                ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)
            if held:
                import keys
                for vk in held:
                    keys.up(vk)

        code = proc.returncode
        if code != 0 and not self._stop and not self._interrupted:
            self._report(f"[退出码 {code}]")
            if code == 9009:
                self._report(
                    "[诊断] 9009 = Windows 找不到可执行的命令："
                    "解释器路径无效（常见于微软商店的 python 占位符，"
                    "或 Python 被卸载/移动）。运行日志上方的「检查更新」旁可查看"
                    "建议；安装 python.org 的 Python 3.12 后重启软件即可。")
        return code == 0
