"""验证「双击方向键进入跑步」并测出跑速。

上一版有 bug：`action(ctrl)` 是阻塞的（按住 2.5 秒才返回），
采样循环在它之后才跑，所以「0 采样」。
改成 setup / teardown 两段：setup 按下键，主循环边采样，最后 teardown 松键。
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

OUT = L.OUT_DIR / "m3" / "run"
VK = {"LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28}
PATCH = (180, 180, 920, 260)


def shift(a, b):
    import cv2
    x, y, w, h = PATCH
    ga = cv2.cvtColor(a[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY).astype("float32")
    gb = cv2.cvtColor(b[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY).astype("float32")
    if ga.shape != gb.shape or ga.size == 0:
        return 0.0
    win = cv2.createHanningWindow((ga.shape[1], ga.shape[0]), cv2.CV_32F)
    try:
        (dx, _dy), resp = cv2.phaseCorrelate(ga, gb, win)
    except Exception:  # noqa: BLE001
        return 0.0
    return float(dx) if resp >= 0.08 else 0.0


def measure(ctrl, setup, teardown, seconds=2.5, label=""):
    prev = ctrl.post_screencap().wait().get()
    setup()
    t0 = time.time()
    total, n = 0.0, 0
    while time.time() - t0 < seconds:
        time.sleep(0.15)
        cur = ctrl.post_screencap().wait().get()
        total += shift(prev, cur)
        prev = cur
        n += 1
    teardown()
    time.sleep(0.3)
    print(f"  {label:26} dx={total:+8.1f}px  ({n} 采样)", flush=True)
    return total


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    def nothing():
        pass

    def down(k):
        return lambda: VK and win and _down(k)

    def _down(k):
        _down.ctrl.post_key_down(VK[k]).wait()

    res = {}
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        _down.ctrl = c

        def t_down(k):
            c.post_key_down(VK[k]).wait()

        def t_up(k):
            c.post_key_up(VK[k]).wait()

        def tap2(k):
            c.post_click_key(VK[k]).wait()
            time.sleep(0.07)
            c.post_click_key(VK[k]).wait()

        print("=== 静止 2.5s（噪声基线）===", flush=True)
        res["still"] = measure(c, nothing, nothing, 2.5, "静止")

        print("\n=== 走路：按住方向键 ===", flush=True)
        res["walk_r"] = measure(c, lambda: t_down("RIGHT"),
                                lambda: t_up("RIGHT"), 2.5, "按住 RIGHT")
        with bg.ForegroundController(win.hwnd) as fg2:
            pass
        res["walk_l"] = measure(c, lambda: t_down("LEFT"),
                                lambda: t_up("LEFT"), 2.5, "按住 LEFT")

        print("\n=== 跑步：双击 + 按住 ===", flush=True)
        res["run_r"] = measure(
            c, lambda: (tap2("RIGHT"), t_down("RIGHT")),
            lambda: t_up("RIGHT"), 2.5, "双击 RIGHT + 按住")
        res["run_l"] = measure(
            c, lambda: (tap2("LEFT"), t_down("LEFT")),
            lambda: t_up("LEFT"), 2.5, "双击 LEFT + 按住")

        print("\n=== 只双击，不按住 ===", flush=True)
        res["tap2_r"] = measure(c, lambda: tap2("RIGHT"), nothing, 2.5,
                                "只双击 RIGHT")
        c.post_key_up(VK["RIGHT"]).wait()
        c.post_key_up(VK["LEFT"]).wait()

    print("\n=== 结论 ===")
    for k, v in res.items():
        print(f"  {k:8} {v:+8.1f}")
    walk = max(abs(res["walk_r"]), abs(res["walk_l"]))
    run = max(abs(res["run_r"]), abs(res["run_l"]))
    tap = abs(res["tap2_r"])
    still = abs(res["still"])
    if run > walk * 1.3 and run > still * 3:
        print("  => 跑步明显快于走路，双击有效")
    elif tap > still * 3:
        print("  => 双击会触发一段滑行，但持续按住才能一直跑")
    else:
        print("  => 双击跑步没测出明显差异，需要换判据（例如看角色动作帧）")

    (OUT / "run_test.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
