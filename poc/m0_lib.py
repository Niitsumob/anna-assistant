"""M0 共用小工具：窗口查找、前台切换、控制器构建、图像判定。

只做标准用户态 Win32 调用，不涉及任何对抗性手段。
"""

from __future__ import annotations

import ctypes
import statistics
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

OUT_DIR = Path(__file__).resolve().parent / "out"


# ---------------------------------------------------------------- 窗口与显示


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def get_window_rect(hwnd: int) -> RECT:
    r = RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r


def get_client_size(hwnd: int) -> tuple[int, int, int, int]:
    """返回 (client_w, client_h, client_origin_x, client_origin_y)（屏幕物理坐标）。"""
    r = RECT()
    user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r))
    p = POINT(0, 0)
    user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(p))
    return r.right - r.left, r.bottom - r.top, p.x, p.y


def get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
    return buf.value


def get_window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buf, 512)
    return buf.value


def is_iconic(hwnd: int) -> bool:
    return bool(user32.IsIconic(wintypes.HWND(hwnd)))


def focus_window(hwnd: int) -> bool:
    """把窗口切到前台。返回是否成功（实际前台窗口是否等于目标）。"""
    if is_iconic(hwnd):
        user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE
    user32.ShowWindow(wintypes.HWND(hwnd), 5)      # SW_SHOW
    user32.BringWindowToTop(wintypes.HWND(hwnd))
    user32.SetForegroundWindow(wintypes.HWND(hwnd))
    time.sleep(0.35)
    return foreground_window() == hwnd


def foreground_window() -> int:
    return int(user32.GetForegroundWindow())


def foreground_title() -> str:
    return get_window_text(foreground_window())


def occlusion_window() -> int:
    """挑一个可以盖住游戏的窗口（优先记事本/资源管理器，退而求其次用控制台）。"""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = get_class_name(hwnd)
        if cls in ("Direct3DWindowClass", "Progman", "WorkerW"):
            return True
        r = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if (r.right - r.left) < 600 or (r.bottom - r.top) < 400:
            return True
        found.append((cls, get_window_text(hwnd), hwnd))
        return True

    user32.EnumWindows(_cb, 0)
    prefer = [f for f in found if f[0] in ("Notepad", "CabinetWClass", "ConsoleWindowClass")]
    pick = (prefer or found or [(None, None, 0)])[0]
    return pick[2]


# ---------------------------------------------------------------- 截图（GDI 参考实现）

SRCCOPY = 0x00CC0020


def gdi_grab(hwnd: int | None, w: int, h: int, x: int = 0, y: int = 0) -> np.ndarray:
    """用 GDI BitBlt 抓屏幕或窗口客户区，返回 BGR ndarray。仅用于交叉比对。"""
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        src = user32.GetDC(wintypes.HWND(hwnd)) if hwnd else screen
        gdi32.BitBlt(mem, 0, 0, w, h, src, x, y, SRCCOPY)
        if hwnd:
            user32.ReleaseDC(wintypes.HWND(hwnd), src)
        buf = ctypes.create_string_buffer(w * h * 4)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                        ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                        ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                        ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                        ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                        ("biClrImportant", ctypes.c_uint32)]

        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth = w
        bi.biHeight = -h
        bi.biPlanes = 1
        bi.biBitCount = 32
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
        arr = np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, w, 4)[..., :3]
        return arr.copy()
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


# ---------------------------------------------------------------- 图像判定


def image_stats(img: np.ndarray | None) -> dict:
    if img is None or img.size == 0:
        return {"empty": True}
    gray = img[..., :3].astype(np.float32).mean(axis=2)
    return {
        "empty": False,
        "shape": tuple(int(v) for v in img.shape),
        "mean": round(float(gray.mean()), 2),
        "std": round(float(gray.std()), 2),
        "nonblack": round(float((gray > 16).mean()), 4),
        "max": float(gray.max()),
    }


def is_blank(st: dict) -> bool:
    if st.get("empty"):
        return True
    return st["max"] < 8 or st["std"] < 2.0 or st["nonblack"] < 0.005


def diff_ratio(a: np.ndarray, b: np.ndarray, tol: int = 12) -> float:
    """两张同尺寸图不同的像素比例。"""
    if a is None or b is None or a.shape != b.shape:
        return 1.0
    d = np.abs(a[..., :3].astype(np.int16) - b[..., :3].astype(np.int16)).max(axis=2)
    return float((d > tol).mean())


def save_png(img: np.ndarray, path: Path) -> str:
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img[..., ::-1]).save(path)
    return str(path)


# ---------------------------------------------------------------- 控制器


def make_controller(hwnd: int, screencap, mouse, keyboard):
    from maa.controller import Win32Controller
    return Win32Controller(hwnd, screencap, mouse, keyboard)


def screencap_frames(ctrl, n: int = 5) -> tuple[list[float], np.ndarray | None]:
    times, first = [], None
    for i in range(n):
        t = time.perf_counter()
        img = ctrl.post_screencap().wait().get()
        times.append((time.perf_counter() - t) * 1000)
        if i == 0:
            first = img
        time.sleep(0.02)
    return times, first


def median_ms(times: list[float]) -> float | None:
    return round(statistics.median(times), 1) if times else None
