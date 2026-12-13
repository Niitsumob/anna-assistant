"""验证「小键盘方向键」和「双击跑步」。

用户 2026-12-08 澄清：
  方向键是**小键盘**的上下左右（不是主键盘方向键）。
  主键盘的方向键我之前按了半天，角色根本不动 —— 这就是「跑不起来」的根因。

虚拟键码：
  小键盘 8 = 0x68 (UP)     主键盘 ↑ = 0x26
  小键盘 2 = 0x62 (DOWN)   主键盘 ↓ = 0x28
  小键盘 4 = 0x64 (LEFT)   主键盘 ← = 0x25
  小键盘 6 = 0x66 (RIGHT)  主键盘 → = 0x27

这个脚本对四种情况各跑 3 秒，比较帧差：
  A. 主键盘 ←  按住
  B. 小键盘 4  按住
  C. 小键盘 4  双击后按住
  D. 静止

判据用「整屏 diff」，因为走路时整个画面都在动。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3" / "numpad"

MAIN = {"UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27}
NUMPAD = {"UP": 0x68, "DOWN": 0x62, "LEFT": 0x64, "RIGHT": 0x66}


def shot(c):
    return c.post_screencap().wait().get()


def frame_diff(a, b) -> float:
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    ra, rb = a[:h, :w], b[:h, :w]
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 40)
    return float(d.mean())


def measure(c, setup, teardown, seconds=3.0, label=""):
    start = shot(c)
    setup()
    t0 = time.time()
    worst = 0.0
    while time.time() - t0 < seconds:
        time.sleep(0.4)
        worst = max(worst, frame_diff(start, shot(c)))
    teardown()
    time.sleep(0.4)
    end = shot(c)
    total = frame_diff(start, end)
    print(f"  {label:28} 终点差异={total:.3f}  过程最大={worst:.3f}", flush=True)
    return total


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    res = {}
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        def down(vk):
            c.post_key_down(vk).wait()

        def up(vk):
            c.post_key_up(vk).wait()

        def tap(vk):
            c.post_click_key(vk).wait()

        def nothing():
            pass

        def double_tap_hold(vk):
            tap(vk)
            time.sleep(0.07)
            tap(vk)
            time.sleep(0.05)
            down(vk)

        print("=== A: 主键盘 ← 按住 3s ===", flush=True)
        res["main_left"] = measure(c, lambda: down(MAIN["LEFT"]),
                                   lambda: up(MAIN["LEFT"]), 3.0,
                                   "主键盘 LEFT")
        time.sleep(0.6)

        print("=== B: 小键盘 4 按住 3s ===", flush=True)
        res["numpad_left"] = measure(c, lambda: down(NUMPAD["LEFT"]),
                                     lambda: up(NUMPAD["LEFT"]), 3.0,
                                     "小键盘 LEFT(4)")
        time.sleep(0.6)

        print("=== C: 小键盘 4 双击+按住 3s ===", flush=True)
        res["numpad_double"] = measure(
            c, lambda: double_tap_hold(NUMPAD["LEFT"]),
            lambda: up(NUMPAD["LEFT"]), 3.0, "小键盘 双击 LEFT")
        time.sleep(0.6)

        print("=== D: 静止 3s（基线）===", flush=True)
        res["still"] = measure(c, nothing, nothing, 3.0, "静止")

        L.save_png(shot(c), OUT / "end.png")

    print("\n=== 结论 ===")
    for k, v in res.items():
        print(f"  {k:14} {v:.3f}")
    s = max(res["still"], 0.001)
    if res["numpad_left"] > s * 2:
        print("  => 小键盘方向键有效")
    if res["numpad_double"] > res["numpad_left"] * 1.3:
        print("  => 双击比单按明显快（跑步生效）")
    if res["main_left"] < s * 1.5:
        print("  => 主键盘方向键确实无效（印证用户说法）")

    (OUT / "numpad.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
