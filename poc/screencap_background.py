"""M0 遮挡/最小化场景的截图对比。

流程：先用控制器截一张基准图，再盖一个全屏纯色窗口（或最小化游戏），
用每种截图方式再截一张，比较两者的差异。基线与遮挡后一致 = 该方式能穿透遮挡。

    python poc/screencap_background.py --mode occluded
    python poc/screencap_background.py --mode minimized

全程只截图，不做任何输入。脚本结束时会把遮挡窗口关掉、把游戏恢复原状。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402
from maa.toolkit import Toolkit  # noqa: E402

SCREENCAP = define.MaaWin32ScreencapMethodEnum

METHODS = [
    ("FramePool", SCREENCAP.FramePool),
    ("DXGI_DesktopDup_Window", SCREENCAP.DXGI_DesktopDup_Window),
    ("GDI", SCREENCAP.GDI),
    ("PrintWindow", SCREENCAP.PrintWindow),
    ("ScreenDC", SCREENCAP.ScreenDC),
]


def find_game(cls="Direct3DWindowClass", title="CLOSERS"):
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() and title.lower() in (w.window_name or "").lower():
            return w
    return None


class Cover:
    """一个覆盖整屏的纯色无边框窗口，用来模拟「游戏被别的窗口挡住」。"""

    def __init__(self, color=0x101010):
        self.hwnd = 0
        self.color = color
        self._thread = None
        self._stop = False

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        for _ in range(50):
            if self.hwnd:
                break
            time.sleep(0.05)
        return self.hwnd

    def _run(self):
        user32, gdi32 = L.user32, L.gdi32
        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                        ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                        ("lpszMenuName", ctypes.c_void_p), ("lpszClassName", ctypes.c_wchar_p)]

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint,
                                     ctypes.c_size_t, ctypes.c_ssize_t)
        user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                          ctypes.c_size_t, ctypes.c_ssize_t]
        user32.DefWindowProcW.restype = LRESULT

        def _proc(hwnd, msg, wparam, lparam):
            if msg == 0x0014:  # WM_ERASEBKGND
                return 1
            if msg == 0x000F:  # WM_PAINT
                hdc = user32.GetDC(hwnd)
                rc = L.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(rc))
                brush = gdi32.CreateSolidBrush(self.color)
                user32.FillRect(hdc, ctypes.byref(rc), brush)
                gdi32.DeleteObject(brush)
                user32.ReleaseDC(hwnd, hdc)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = WNDPROC(_proc)
        wc = WNDCLASS()
        wc.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.hbrBackground = gdi32.CreateSolidBrush(self.color)
        wc.lpszClassName = "M0CoverWindow"
        user32.RegisterClassW(ctypes.byref(wc))

        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.hwnd = user32.CreateWindowExW(
            0x8,  # WS_EX_TOPMOST
            "M0CoverWindow", "M0Cover", 0x80000000,  # WS_POPUP
            0, 0, sw, sh, None, None, hinst, None)
        user32.ShowWindow(self.hwnd, 5)
        user32.UpdateWindow(self.hwnd)
        user32.SetForegroundWindow(self.hwnd)
        while not self._stop:
            time.sleep(0.05)
        user32.DestroyWindow(self.hwnd)

    def stop(self):
        self._stop = True
        time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["occluded", "minimized"])
    ap.add_argument("--frames", type=int, default=3)
    args = ap.parse_args()

    win = find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd

    # 基准：前台
    L.focus_window(hwnd)
    time.sleep(0.6)
    base_img = {}
    for label, m in METHODS:
        try:
            c = L.make_controller(hwnd, m, define.MaaWin32InputMethodEnum.Null,
                                  define.MaaWin32InputMethodEnum.Null)
            c.post_connection().wait()
            base_img[label] = c.post_screencap().wait().get().copy()
            c.post_inactive().wait()
        except Exception as exc:  # noqa: BLE001
            base_img[label] = None
            print(f"[base] {label} 失败: {exc}")

    cover = None
    if args.mode == "occluded":
        cover = Cover()
        cover.start()
        print(f"遮挡窗口 hwnd={cover.hwnd} 已置顶")
        time.sleep(0.8)
    else:
        L.user32.ShowWindow(hwnd, 6)
        time.sleep(0.8)
        print(f"游戏已最小化 iconic={L.is_iconic(hwnd)}")

    rows = []
    try:
        for label, m in METHODS:
            row = {"mode": args.mode, "method": label}
            try:
                c = L.make_controller(hwnd, m, define.MaaWin32InputMethodEnum.Null,
                                      define.MaaWin32InputMethodEnum.Null)
                c.post_connection().wait()
                times, img = L.screencap_frames(c, args.frames)
                st = L.image_stats(img)
                row["median_ms"] = L.median_ms(times)
                row["stats"] = st
                row["blank"] = L.is_blank(st)
                if img is not None and base_img.get(label) is not None:
                    row["diff_vs_foreground"] = round(L.diff_ratio(base_img[label], img), 4)
                    row["same_as_foreground"] = row["diff_vs_foreground"] < 0.02
                if img is not None and img.size:
                    row["saved"] = L.save_png(img, L.OUT_DIR / "screencap" / f"{args.mode}2__{label}.png")
                c.post_inactive().wait()
            except Exception as exc:  # noqa: BLE001
                row["error"] = f"{exc}"
            rows.append(row)
            print(f"{label:26} diff={row.get('diff_vs_foreground')} "
                  f"blank={row.get('blank')} ms={row.get('median_ms')} err={row.get('error','')}")
    finally:
        if cover:
            cover.stop()
        # 还原
        if L.is_iconic(hwnd):
            L.user32.ShowWindow(hwnd, 9)
        L.focus_window(hwnd)
        print("已还原窗口")

    out = L.OUT_DIR / f"background_{args.mode}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
