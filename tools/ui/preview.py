"""实时截图：后台线程用 FramePool 抓游戏画面，转成 QImage 发给界面。

用 FramePool（GraphicsCapture）而不是 GDI：GDI 抓到的是屏幕上的像素，
我们的窗口盖在游戏上时就会把 UI 自己截进去；FramePool 抓的是窗口自己的内容。

输入方式用 Null —— 这个线程只截图，绝不碰鼠标键盘。
"""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage


def to_qimage(frame: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(frame[..., :3])
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, arr.strides[0], QImage.Format_BGR888).copy()


def _make_controller(hwnd: int):
    from maa import define
    from maa.controller import Win32Controller

    ctrl = Win32Controller(
        hwnd,
        define.MaaWin32ScreencapMethodEnum.FramePool,
        define.MaaWin32InputMethodEnum.Null,
        define.MaaWin32InputMethodEnum.Null,
    )
    ctrl.post_connection().wait()
    return ctrl


def capture_once(hwnd: int) -> np.ndarray | None:
    """同步抓一帧（保存截图用）。"""
    ctrl = None
    try:
        ctrl = _make_controller(hwnd)
        return ctrl.post_screencap().wait().get()
    except Exception:  # noqa: BLE001
        return None
    finally:
        if ctrl is not None:
            try:
                ctrl.post_inactive().wait()
            except Exception:  # noqa: BLE001
                pass


class PreviewWorker(QThread):
    frame_ready = Signal(QImage)
    failed = Signal(str)

    def __init__(self, hwnd: int, fps: int = 12, parent=None):
        super().__init__(parent)
        self._hwnd = hwnd
        self._fps = max(1, min(30, fps))
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D401
        ctrl = None
        try:
            ctrl = _make_controller(self._hwnd)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"连接游戏窗口失败：{exc}")
            return

        period = 1.0 / self._fps
        next_at = time.perf_counter()
        try:
            while not self._stop:
                try:
                    img = ctrl.post_screencap().wait().get()
                except Exception as exc:  # noqa: BLE001
                    self.failed.emit(f"截图失败：{exc}")
                    break
                if img is None or getattr(img, "size", 0) == 0:
                    self.failed.emit("截图是空的（游戏窗口可能已关闭）")
                    break
                if float(np.asarray(img).mean()) < 1.0:
                    self.failed.emit("截图全黑：需要以管理员身份运行才能抓到游戏画面")
                    break
                self.frame_ready.emit(to_qimage(img))
                next_at += period
                delay = next_at - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                else:
                    next_at = time.perf_counter()
        finally:
            if ctrl is not None:
                try:
                    ctrl.post_inactive().wait()
                except Exception:  # noqa: BLE001
                    pass
