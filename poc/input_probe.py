"""M0 输入探测：只在系统空闲时才动手，一旦检测到真人输入立刻松手。

这一版只做一件事：确认「按一下某个键能否在游戏里看出反应」，用来挑选输入矩阵的
观测载荷。不做循环、不连点、不碰鼠标。

流程：
  1. 等到系统连续 N 秒没有键鼠输入（默认 120s）。等到超时上限还没等到就退出，不碰键鼠。
  2. 记住原来的前台窗口，把游戏切到前台。
  3. 截图 A → 按一次候选键 → 等 0.6s → 截图 B。
  4. 输出 A/B 的差异比例并把两张图存盘，供人工确认是哪个界面开了。
  5. 再按一次同一个键，截图 C，看是否回到 A（用于确认可逆）。
  6. 把原来的前台窗口还回去。

任何时候检测到真人输入（GetLastInputInfo 变化），立即中止并把窗口还回去。
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402
from maa.toolkit import Toolkit  # noqa: E402


class Idle:
    """系统空闲监视。"""

    def __init__(self):
        self._last = self.hwnd_ok = None

    @staticmethod
    def idle_ms() -> int:
        class LASTINPUTINFO(L.ctypes.Structure):
            _fields_ = [("cbSize", L.ctypes.c_uint), ("dwTime", L.ctypes.c_uint)]

        li = LASTINPUTINFO()
        li.cbSize = L.ctypes.sizeof(LASTINPUTINFO)
        L.user32.GetLastInputInfo(L.ctypes.byref(li))
        return int(L.ctypes.windll.kernel32.GetTickCount64() - li.dwTime)


def wait_idle(need_s: int, max_wait_s: int) -> bool:
    t0 = time.time()
    while time.time() - t0 < max_wait_s:
        idle = Idle.idle_ms() / 1000
        if idle >= need_s:
            print(f"[idle] 已空闲 {idle:.0f}s，开始")
            return True
        remain = need_s - idle
        time.sleep(min(5, max(1, remain)))
    print(f"[idle] 等了 {max_wait_s}s 仍未空闲，放弃本次运行（没有碰键鼠）")
    return False


class Abort:
    """运行中盯住真人输入，一旦出现就置位。"""

    def __init__(self):
        self.hit = False
        self._stop = False
        self._t = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._t.start()

    def _loop(self):
        base = Idle.idle_ms()
        while not self._stop:
            time.sleep(0.05)
            if Idle.idle_ms() < 120:  # 120ms 内有过真人输入
                self.hit = True
                return

    def stop(self):
        self._stop = True


def find_game(cls="Direct3DWindowClass", title="CLOSERS"):
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() and title.lower() in (w.window_name or "").lower():
            return w
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait-idle", type=int, default=120)
    ap.add_argument("--max-wait", type=int, default=3600)
    ap.add_argument("--key", type=lambda s: int(s, 0), default=0x4B, help="虚拟键码，默认 0x4B (K)")
    ap.add_argument("--tag", default="probe")
    ap.add_argument("--no-wait", action="store_true")
    args = ap.parse_args()

    if not args.no_wait and not wait_idle(args.wait_idle, args.max_wait):
        return 3

    win = find_game()
    if not win:
        print("没找到游戏窗口")
        return 1

    prev_fg = L.foreground_window()
    prev_title = L.get_window_text(prev_fg)
    print(f"原前台: {prev_title!r}")

    ctrl = L.make_controller(win.hwnd,
                             define.MaaWin32ScreencapMethodEnum.DXGI_DesktopDup_Window,
                             define.MaaWin32InputMethodEnum.Seize,
                             define.MaaWin32InputMethodEnum.Seize)
    ctrl.post_connection().wait()
    guard = Abort()
    guard.start()
    out = L.OUT_DIR / "input"
    out.mkdir(parents=True, exist_ok=True)
    result = {"key": hex(args.key), "tag": args.tag}
    try:
        if not L.focus_window(win.hwnd):
            print("切前台失败，放弃")
            return 2
        time.sleep(0.6)
        a = ctrl.post_screencap().wait().get()
        L.save_png(a, out / f"{args.tag}__A_before.png")

        ctrl.post_click_key(args.key).wait()
        time.sleep(0.8)
        b = ctrl.post_screencap().wait().get()
        L.save_png(b, out / f"{args.tag}__B_after.png")
        result["diff_ab"] = round(L.diff_ratio(a, b), 4)

        if guard.hit:
            print("[abort] 检测到真人输入，停止按键")
            return 4

        ctrl.post_click_key(args.key).wait()
        time.sleep(0.8)
        c = ctrl.post_screencap().wait().get()
        L.save_png(c, out / f"{args.tag}__C_repeat.png")
        result["diff_ac"] = round(L.diff_ratio(a, c), 4)
        result["diff_bc"] = round(L.diff_ratio(b, c), 4)
        result["aborted"] = guard.hit
    finally:
        guard.stop()
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        if prev_fg:
            L.focus_window(prev_fg)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
