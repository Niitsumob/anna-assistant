"""M0 实验台：窗口、前台/遮挡、控制器、探针、判定。

设计原则：
- 每个实验都从已知状态开始，结束后把游戏还原到最后确认过的状态。
- 判定尽量基于固定 ROI 的颜色/亮度，而不是整帧差异，避免把世界的动态变化算成"输入生效"。
- 所有输入方式都用同一组探针，结果可直接横向比较。

坐标：以下 BASE_* 常量都以 1280x720 为基准；实际帧由控制器截图后换算。
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402
from maa.toolkit import Toolkit  # noqa: E402

OUT = L.OUT_DIR / "m0"


# --------------------------------------------------------------------- 窗口


def find_game(cls="Direct3DWindowClass", title="CLOSERS"):
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() \
                and title.lower() in (w.window_name or "").lower():
            return w
    return None


class Occluder:
    """可显示 / 隐藏的全屏纯色置顶窗口，用来制造「游戏被遮挡」。"""

    _cls_registered = False

    def __init__(self, color=0x0A0A0A):
        self.hwnd = 0
        self._color = color
        self._proc = None

    def show(self):
        if self.hwnd:
            L.user32.ShowWindow(self.hwnd, 5)
            L.user32.SetForegroundWindow(self.hwnd)
            return self.hwnd
        user32, gdi32 = L.user32, L.gdi32
        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
        LRESULT = ctypes.c_ssize_t

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                        ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                        ("lpszMenuName", ctypes.c_void_p), ("lpszClassName", ctypes.c_wchar_p)]

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint,
                                     ctypes.c_size_t, ctypes.c_ssize_t)
        user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                          ctypes.c_size_t, ctypes.c_ssize_t]
        user32.DefWindowProcW.restype = LRESULT

        def _proc(hwnd, msg, wp, lp):
            if msg == 0x000F:
                hdc = user32.GetDC(hwnd)
                rc = L.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(rc))
                br = gdi32.CreateSolidBrush(self._color)
                user32.FillRect(hdc, ctypes.byref(rc), br)
                gdi32.DeleteObject(br)
                user32.ReleaseDC(hwnd, hdc)
                return 0
            if msg == 0x0014:
                return 1
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(_proc)
        wc = WNDCLASS()
        wc.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = "M0OccluderWindow"
        user32.RegisterClassW(ctypes.byref(wc))
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.hwnd = user32.CreateWindowExW(0x8, "M0OccluderWindow", "M0Occluder",
                                           0x80000000, 0, 0, sw, sh, None, None, hinst, None)
        L.user32.ShowWindow(self.hwnd, 5)
        L.user32.SetForegroundWindow(self.hwnd)
        return self.hwnd

    def hide(self):
        if self.hwnd:
            L.user32.ShowWindow(self.hwnd, 0)


# --------------------------------------------------------------------- 控制器


SCREENCAP_FG = define.MaaWin32ScreencapMethodEnum.DXGI_DesktopDup_Window
SCREENCAP_BG = define.MaaWin32ScreencapMethodEnum.FramePool


def make_ctrl(hwnd, mouse="Seize", keyboard="Seize", screencap=None):
    if screencap is None:
        screencap = SCREENCAP_FG
    if isinstance(screencap, str):
        screencap = getattr(define.MaaWin32ScreencapMethodEnum, screencap)
    ctrl = L.make_controller(
        hwnd, screencap,
        getattr(define.MaaWin32InputMethodEnum, mouse),
        getattr(define.MaaWin32InputMethodEnum, keyboard))
    ctrl.post_connection().wait()
    return ctrl


# --------------------------------------------------------------------- 状态判定


# 快捷菜单面板。坐标以「原生 1280x720 客户区」为基准，按比例换算到实际帧。
# 面板外框约 x 230..1050, y 140..610（原生 720p 实测）。
# 判定 = ROI 内「深蓝面板色」像素占比。
#
# 注意通道顺序：maafw 的 screencap 返回的是 **BGR**，所以
# img[..., 0] = B, img[..., 1] = G, img[..., 2] = R。
# 第一夜这里写反过（把 B 当成 R），导致判定在 2560x1400 下"看似能用"，
# 换到原生 720p 就完全失效。别再改回去了。
PANEL_BOX = (300, 1000, 200, 560)       # x0, x1, y0, y1（1280x720 基准）
PANEL_REF = (1280, 720)
PANEL_RATIO_OPEN = 0.30

# 实测：菜单打开 ~0.87，关闭 ~0.05
NAVY = dict(b_lo=45, b_hi=130, r_max=75, margin=25)


def roi_navy_ratio(img: np.ndarray) -> float:
    h, w = img.shape[:2]
    sx, sy = w / PANEL_REF[0], h / PANEL_REF[1]
    x0, x1, y0, y1 = PANEL_BOX
    a = img[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx), :3].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]        # BGR！
    return float(((b > NAVY["b_lo"]) & (b < NAVY["b_hi"])
                  & (b > r + NAVY["margin"]) & (g < b)
                  & (r < NAVY["r_max"])).mean())


def menu_open(img: np.ndarray) -> bool:
    """快捷菜单是否打开。"""
    return roi_navy_ratio(img) > PANEL_RATIO_OPEN


def menu_open_ratio(img: np.ndarray) -> tuple[float, float, float]:
    """返回 (深蓝占比, B 均值, R 均值)，调试用。"""
    h, w = img.shape[:2]
    sx, sy = w / PANEL_REF[0], h / PANEL_REF[1]
    x0, x1, y0, y1 = PANEL_BOX
    a = img[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx), :3].astype(np.float32)
    return (round(roi_navy_ratio(img), 4), round(float(a[..., 0].mean()), 1),
            round(float(a[..., 2].mean()), 1))


# --------------------------------------------------------------------- 探针


def ensure_menu_closed(ctrl, max_try=4) -> bool:
    """用 Seize 的 ESC 把快捷菜单关掉。Seize 已验证可用。"""
    for _ in range(max_try):
        img = ctrl.post_screencap().wait().get()
        if not menu_open(img):
            return True
        ctrl.post_click_key(0x1B).wait()
        time.sleep(0.6)
    img = ctrl.post_screencap().wait().get()
    return not menu_open(img)


def probe_key_ui(ctrl, key=0x1B, settle=0.8) -> dict:
    """界面快捷键：ESC 切换快捷菜单。判定 = 菜单状态翻转。"""
    a = ctrl.post_screencap().wait().get()
    before = menu_open(a)
    ctrl.post_click_key(key).wait()
    time.sleep(settle)
    b = ctrl.post_screencap().wait().get()
    after = menu_open(b)
    changed = before != after
    return {"probe": "key_ui", "key": hex(key), "before": before, "after": after,
            "effective": changed}


def world_roi(img: np.ndarray) -> np.ndarray:
    """世界区域（避开顶部任务栏、底部 HUD、右侧背包）。"""
    h, w = img.shape[:2]
    y0, y1 = int(h * 0.30), int(h * 0.72)
    x0, x1 = int(w * 0.20), int(w * 0.72)
    return img[y0:y1, x0:x1, :3]


def probe_move(ctrl, key=0x25, hold=1.3, settle=0.4) -> dict:
    """方向键移动：按住后世界画面应显著变化，且松开后继续变化（惯性/相机跟随）。"""
    a = ctrl.post_screencap().wait().get()
    ctrl.post_key_down(key).wait()
    time.sleep(hold)
    b = ctrl.post_screencap().wait().get()
    ctrl.post_key_up(key).wait()
    time.sleep(settle)
    c = ctrl.post_screencap().wait().get()

    wa, wb, wc = world_roi(a), world_roi(b), world_roi(c)
    d1 = L.diff_ratio(wa, wb)
    d2 = L.diff_ratio(wa, wc)
    # 世界变化显著 -> 角色/相机被移动了
    effective = d1 > 0.08 or d2 > 0.08
    return {"probe": "move", "key": hex(key), "hold_s": hold,
            "diff_hold": round(d1, 4), "diff_after": round(d2, 4),
            "effective": bool(effective)}


def probe_click(ctrl, xy=(915, 214), settle=0.9) -> dict:
    """鼠标：菜单打开时点 X 关闭。判定 = 菜单关闭。

    调用前必须先用 Seize 的 ESC 确保菜单是打开的；没打开就直接返回未测。
    """
    a = ctrl.post_screencap().wait().get()
    if not menu_open(a):
        return {"probe": "click", "xy": list(xy), "skipped": "菜单未打开"}
    ctrl.post_click(int(xy[0]), int(xy[1])).wait()
    time.sleep(settle)
    b = ctrl.post_screencap().wait().get()
    closed = not menu_open(b)
    return {"probe": "click", "xy": list(xy), "closed": bool(closed),
            "effective": bool(closed)}


# --------------------------------------------------------------------- 记录


def save_rows(rows, name):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {p}")
    return p


def table(rows, cols):
    head = "| " + " | ".join(cols) + " |"
    sep = "|" + "---|" * len(cols)
    out = [head, sep]
    for r in rows:
        out.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(out)
