"""任务执行器：把勾选的任务排成队列，逐个起子进程，把 stdout 接到日志区。

刻意用子进程而不是 import 调用：
  - 脚本崩了不会把 UI 一起带走
  - 现有脚本都是 argparse 命令行，直接复用，不改一行
  - 提权只提一次（UI 自己提权），子进程自然继承
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .paths import (describe_python_problem, python_for_scripts,
                    scripts_root, user_root)


class Job:
    """一个待执行的任务。"""

    def __init__(self, key: str, label: str, script: str, args: list[str]):
        self.key = key
        self.label = label
        self.script = script
        self.args = args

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
    task_started = Signal(str)
    task_finished = Signal(str, bool, float)
    queue_finished = Signal(bool, float)

    def __init__(self, jobs: list[Job], parent=None):
        super().__init__(parent)
        self._jobs = jobs
        self._stop = False
        self._proc: subprocess.Popen | None = None

    # ---- 外部控制
    def stop(self, hard: bool = False) -> None:
        """请求停止。`hard=True`（全局热键）直接杀进程，不等子进程自己收尾。"""
        self._stop = True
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
    def run(self) -> None:  # noqa: D401
        t_all = time.time()
        all_ok = True
        # 解释器问题在开跑前一次性查清并说清楚，别让每个任务各刷一遍失败
        try:
            Job("", "", "farm_rotate.py", []).command()
        except RuntimeError as exc:
            for line in str(exc).splitlines():
                self.log.emit(line)
            self.queue_finished.emit(False, time.time() - t_all)
            return
        except Exception:  # noqa: BLE001
            pass  # 非解释器问题交给 _run_one 的常规路径报告
        for job in self._jobs:
            if self._stop:
                all_ok = False
                break
            self.log.emit(f"\n===== {job.label} =====")
            self.log.emit(f"$ {job.display()}")
            self.task_started.emit(job.key)
            t0 = time.time()
            ok = self._run_one(job)
            cost = time.time() - t0
            if self._stop:
                ok = False
            self.task_finished.emit(job.key, ok, cost)
            all_ok = all_ok and ok
            if self._stop:
                break
        if self._stop:
            self.log.emit("\n[已停止]")
        self.queue_finished.emit(all_ok, time.time() - t_all)

    def _run_one(self, job: Job) -> bool:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            cmd = job.command()
        except Exception as exc:  # noqa: BLE001
            self.log.emit(f"[启动失败] {exc}")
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
            self.log.emit(f"[启动失败] {exc}")
            return False

        self._proc = proc
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                self.log.emit(line)
                if self._stop:
                    break
        except Exception as exc:  # noqa: BLE001
            self.log.emit(f"[读取输出失败] {exc}")
        finally:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            self._proc = None

        code = proc.returncode
        if code != 0 and not self._stop:
            self.log.emit(f"[退出码 {code}]")
            if code == 9009:
                self.log.emit(
                    "[诊断] 9009 = Windows 找不到可执行的命令："
                    "解释器路径无效（常见于微软商店的 python 占位符，"
                    "或 Python 被卸载/移动）。运行日志上方的「检查更新」旁可查看"
                    "建议；安装 python.org 的 Python 3.12 后重启软件即可。")
        return code == 0
