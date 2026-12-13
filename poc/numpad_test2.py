"""验证小键盘方向键：每次按住 6 秒，直接看截图判断。

城镇里 NPC 一直在走，整屏 diff 的基线噪声就有 0.06~0.08，
3 秒的窗口根本分不出来。所以：
  - 时间拉长到 6 秒
  - 每步都存图，人工看角色有没有换地方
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

OUT = L.OUT_DIR / "m3" / "numpad2"

MAIN = {"LEFT": 0x25, "RIGHT": 0x27}
NUMPAD = {"LEFT": 0x64, "RIGHT": 0x66, "UP": 0x68, "DOWN": 0x62}


def shot(c):
    return c.post_screencap().wait().get()


def diff(a, b) -> float:
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    ra, rb = a[:h, :w], b[:h, :w]
    return float((abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 40).mean())


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    res = {}
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        def hold(vk, sec, name):
            before = shot(c)
            L.save_png(before, OUT / f"{name}_before.png")
            c.post_key_down(vk).wait()
            time.sleep(sec)
            c.post_key_up(vk).wait()
            time.sleep(0.6)
            after = shot(c)
            L.save_png(after, OUT / f"{name}_after.png")
            d = diff(before, after)
            print(f"  {name:26} 前后差异={d:.3f}", flush=True)
            return d

        def hold_twice(vk, sec, name):
            before = shot(c)
            L.save_png(before, OUT / f"{name}_before.png")
            c.post_click_key(vk).wait()
            time.sleep(0.07)
            c.post_click_key(vk).wait()
            time.sleep(0.05)
            c.post_key_down(vk).wait()
            time.sleep(sec)
            c.post_key_up(vk).wait()
            time.sleep(0.6)
            after = shot(c)
            L.save_png(after, OUT / f"{name}_after.png")
            d = diff(before, after)
            print(f"  {name:26} 前后差异={d:.3f}", flush=True)
            return d

        print("=== 基线：静止 6 秒 ===", flush=True)
        before = shot(c)
        time.sleep(6.0)
        res["still_6s"] = diff(before, shot(c))
        print(f"  静止 6s                    前后差异={res['still_6s']:.3f}",
              flush=True)

        print("\n=== 主键盘 ← 按住 6s ===", flush=True)
        res["main_left_6s"] = hold(MAIN["LEFT"], 6.0, "main_left")

        print("\n=== 小键盘 4 按住 6s ===", flush=True)
        res["numpad_left_6s"] = hold(NUMPAD["LEFT"], 6.0, "numpad_left")

        print("\n=== 小键盘 4 双击+按住 6s ===", flush=True)
        res["numpad_dbl_6s"] = hold_twice(NUMPAD["LEFT"], 6.0, "numpad_dbl")

        print("\n=== 小键盘 6 (右) 双击+按住 6s ===", flush=True)
        res["numpad_r_dbl_6s"] = hold_twice(NUMPAD["RIGHT"], 6.0, "numpad_r_dbl")

    print("\n=== 结论 ===")
    for k, v in res.items():
        print(f"  {k:18} {v:.3f}")
    base = max(res["still_6s"], 0.001)
    for k in ("main_left_6s", "numpad_left_6s", "numpad_dbl_6s", "numpad_r_dbl_6s"):
        tag = "有动" if res[k] > base * 1.8 else "没动"
        print(f"  {k:18} {tag}")

    (OUT / "numpad2.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
