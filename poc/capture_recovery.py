"""波动门前台截图恢复。只在等待场景确认的阶段重连，不重放点击和按键。"""
from __future__ import annotations

import gc
import time
from pathlib import Path

import numpy as np

import harness as H
import keys as KB
from image_io import write_image

OUT = Path(__file__).resolve().parent / "out" / "capture"


def loading_screen(frame):
    """加载图上下两条横贯画面的黄色警戒线。"""
    h, w = frame.shape[:2]
    for y in (66, 576):
        line = frame[y*h//720, ::max(1, w//160), :3]
        if np.mean((line[:, 0] < 85) & (line[:, 1] > 125) & (line[:, 2] > 150)) < .65:
            return False
    return True


class CaptureSession:
    """对外保留同一引用，重连后所有调用方都走新的 Maa 控制器。"""

    def __init__(self, hwnd, mouse, key, screencap):
        self.hwnd = hwnd
        self.settings = (mouse, key, screencap)
        self.raw = None
        self._connect()

    def __getattr__(self, name):
        if self.raw is None:
            raise RuntimeError("截图控制器尚未连接")
        return getattr(self.raw, name)

    def _connect(self):
        try:
            self.raw = H.make_ctrl(self.hwnd, *self.settings)
            return True
        except Exception as exc:
            print(f"[截图] 连接失败 {type(exc).__name__}", flush=True)
            return False

    def close(self):
        raw, self.raw = self.raw, None
        if raw is not None:
            try:
                raw.post_inactive().wait()
            except Exception:
                pass
            del raw
            gc.collect()

    def reconnect(self):
        try:
            win = H.find_game()
            if not win:
                print("[截图] 暂未找到游戏窗口", flush=True)
                return False
            if win.hwnd != self.hwnd and KB.window_exists(self.hwnd):
                print("[截图] 检测到不同窗口，保留原游戏窗口", flush=True)
                hwnd = self.hwnd
            else:
                hwnd = win.hwnd
            self.close()
            self.hwnd = hwnd
            KB.set_target(hwnd)
            return self._connect()
        except Exception as exc:
            print(f"[截图] 重建失败 {type(exc).__name__}", flush=True)
            return False


class CaptureWatch:
    """每个等待阶段单独计时，已识别的静止界面不计入异常时间。"""

    def __init__(self, ctrl, stage):
        self.ctrl = ctrl
        self.stage = stage
        self.enabled = isinstance(ctrl, CaptureSession)
        self.since = None
        self.attempts = 0
        self.sample = None
        self.frame = None
        self.diagnostic = None
        self.loading = False
        self.fade_until = 0

    def transition(self):
        # 实机切号时先黑屏约 6 秒，再出现进度条。只宽限已发出操作后的过渡帧。
        if self.enabled:
            self.fade_until = time.monotonic() + 5

    def read(self):
        self.frame = None
        self.loading = False
        if self.enabled:
            self.started = time.monotonic()
            if not KB.is_foreground(self.ctrl.hwnd):
                KB.ensure_focus(force=True)
                if not KB.is_foreground(self.ctrl.hwnd):
                    self.reason = "游戏未在前台"
                    return None
        try:
            frame = self.ctrl.post_screencap().wait().get()
        except Exception as exc:
            self.reason = f"截图异常 {type(exc).__name__}"
            return None
        if not self.enabled:
            return frame
        if not KB.is_foreground(self.ctrl.hwnd):
            self.reason = "截图时焦点已变化"
            return None
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] < 3 or not frame.size:
            self.reason = "无有效截图"
            return None
        self.frame = frame
        sample = frame[::12, ::12, :3]
        if sample.mean() < 1 or sample.std() < 1:
            self.loading = self.started < self.fade_until
            self.reason = "黑屏或纯色"
            return None
        self.reason = "场景未识别"
        loader = loading_screen(frame)
        if self.sample is not None and np.array_equal(self.sample, sample):
            self.reason = "未识别且采样画面静止"
        elif loader:
            self.loading = True
        self.sample = sample.copy()
        return None if loader else frame

    def known(self):
        if self.attempts:
            print(f"[截图/{self.stage}] 画面已恢复，重建尝试 {self.attempts} 次", flush=True)
        self.since = None
        self.attempts = 0
        if not self.loading:
            self.sample = None
        self.diagnostic = None

    def unknown(self):
        if not self.enabled:
            return
        if self.loading:
            self.known()
            return
        if self.since is None:
            self.since = self.started
        elapsed = time.monotonic() - self.since
        if self.attempts >= 2 or elapsed < (5, 15)[self.attempts]:
            return
        self.attempts += 1
        if self.attempts == 2:
            self._save()
        print(f"[截图/{self.stage}] {self.reason}，持续 {elapsed:.1f}s，"
              f"第 {self.attempts} 次重新获取窗口并重建截图控制器", flush=True)
        if not self.ctrl.reconnect():
            print("[截图] 等待游戏窗口或下次重试", flush=True)

    def _save(self):
        # 只保留各阶段最近一份，非前台时不抓桌面。
        if self.frame is None:
            print(f"[截图/{self.stage}] {self.reason}，没有可保存的游戏帧", flush=True)
            return
        path = OUT / f"{self.stage}.png"
        if write_image(path, self.frame):
            self.diagnostic = path
            print(f"[截图] 异常画面已保存到 {path}", flush=True)

    def timeout(self):
        if self.enabled and self.since is not None:
            if self.diagnostic is None:
                self._save()
            if self.diagnostic:
                print(f"[截图] 仍未恢复，请检查并反馈诊断截图 {self.diagnostic}", flush=True)
            else:
                print(f"[截图] {self.reason}，请确认游戏在前台并反馈运行日志", flush=True)
