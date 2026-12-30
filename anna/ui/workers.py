"""界面的后台线程：跑任务队列、实时画面、检查更新和下载。结果都用信号送回界面线程。"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from anna import cloud, runner
from anna.feedback import Recorder
from anna.platform import capture
from anna.runner import Job, TaskQueue

PREVIEW_FPS = 12


def to_image(frame: np.ndarray) -> QImage:
    pixels = np.ascontiguousarray(frame[..., :3])
    height, width = pixels.shape[:2]
    return QImage(pixels.data, width, height, pixels.strides[0], QImage.Format.Format_BGR888).copy()


def viewer(hwnd: int) -> capture.GameController:
    """只截图、不碰键鼠的连接。直接取窗口自己的内容，助手盖在游戏上也不会截到助手。"""
    return capture.GameController(hwnd, capture=capture.CAPTURE_WINDOW, mouse=capture.INPUT_NONE, keyboard=capture.INPUT_NONE)


def look_once(hwnd: int) -> np.ndarray | None:
    """截一帧。截不到返回 None。"""
    try:
        with viewer(hwnd) as controller:
            frame = controller.frame()
        return frame if capture.usable(frame) else None
    except Exception:  # noqa: BLE001  截图库的错误种类不固定
        return None


class QueueThread(QThread):
    log = Signal(str)
    event = Signal(object, object)          # Job, Event
    started_job = Signal(object)
    resumed_job = Signal(object)
    finished_job = Signal(object, bool, float)
    done = Signal(bool, float)

    def __init__(self, jobs: list[Job], log_folder: Path, version: str, *, cwd: Path, keys=None, recorder: Recorder | None = None,
                 core: cloud.Shared | None = None, called_off: Path | None = None):
        super().__init__()
        if keys is None:
            from anna.platform.keys import Keyboard, Win32Keys
            backend = Win32Keys()
            keyboard = Keyboard(backend)
            keys = (keyboard.up, backend.release_mouse)
        callbacks = {"on_log": self.log.emit, "on_event": self.event.emit, "on_job_started": self.started_job.emit,
                     "on_job_resumed": self.resumed_job.emit, "on_job_finished": self.finished_job.emit, "on_finished": self.done.emit}
        if recorder is not None:
            callbacks = recorder.callbacks(lambda: self.queue.stopped, **callbacks)
        core = core or cloud.Shared()
        self.queue = TaskQueue(jobs, release_key=keys[0], release_mouse=keys[1], spawn=lambda command: runner.spawn(command, cwd, core.get(), core.notes),
                               online=cloud.online, keep=core.keep,
                               log_folder=log_folder, called_off=called_off, version=version, **callbacks)

    def run(self) -> None:
        self.queue.run()


class PreviewThread(QThread):
    frame = Signal(QImage)
    failed = Signal(str)

    def __init__(self, hwnd: int, connect=viewer):
        super().__init__()
        self._hwnd = hwnd
        self._connect = connect
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            with self._connect(self._hwnd) as controller:
                while not self._stop:
                    started = time.perf_counter()
                    frame = controller.frame()
                    if not capture.usable(frame):
                        self.failed.emit("截不到画面，游戏窗口可能已经关了")
                        return
                    if frame.mean() < 1:
                        self.failed.emit("画面全黑，用管理员身份打开助手再试")
                        return
                    self.frame.emit(to_image(frame))
                    time.sleep(max(0.0, 1 / PREVIEW_FPS - (time.perf_counter() - started)))
        except Exception as error:  # noqa: BLE001
            self.failed.emit(f"连不上游戏画面：{type(error).__name__}")


class Work(QThread):
    """在后台做一件事。`report` 能在做的过程中送回进度。"""

    done = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self) -> None:
        try:
            result = self._work(self.progress.emit)
        except Exception as error:  # noqa: BLE001  后台线程里的错误要送回界面，不能让程序崩掉
            self.failed.emit(str(error) or type(error).__name__)
            return
        self.done.emit(result)
