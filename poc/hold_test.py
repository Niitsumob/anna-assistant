"""验证「按住方向键 + 放技能」时方向键不会被松开。

判据：跑起来之后，每隔 0.5 秒采一帧，算相邻帧的场景差异。
     一直跑 -> 帧间差异持续不小；停下来 -> 差异掉到接近 0。

同时对比三种情况：
  A. 双击跑起来，然后什么都不做（基线：跑步状态是否保持）
  B. 双击跑起来，然后连按技能（这是刷图的实际情形）
  C. 双击后手动松开（基线：松手后是否静止）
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
from skill_groups import GroupRunner, load_config  # noqa: E402

OUT = L.OUT_DIR / "m3" / "holdtest"
ARENA = (250, 200, 780, 380)


def scene_diff(a, b) -> float:
    x, y, w, h = ARENA
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 60)
    return float(d.mean())


def sample_run(ctrl, seconds: float, label: str):
    prev = ctrl.post_screencap().wait().get()
    diffs = []
    t0 = time.time()
    while time.time() - t0 < seconds:
        time.sleep(0.5)
        cur = ctrl.post_screencap().wait().get()
        diffs.append(round(scene_diff(prev, cur), 3))
        prev = cur
    avg = round(sum(diffs) / len(diffs), 3) if diffs else 0.0
    print(f"  {label:28} 平均帧间差异={avg:.3f}  序列={diffs}", flush=True)
    return avg, diffs


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    runner = GroupRunner(None, cfg)
    res = {}

    with bg.ForegroundController(win.hwnd) as fg:
        runner.ctrl = fg._ctrl
        c = fg._ctrl

        # --- A：跑起来不动
        print("=== A: 双击跑起来，什么都不做 ===", flush=True)
        runner.start_run("LEFT")
        res["A_run_only"] = sample_run(c, 4.0, "跑步中（不按技能）")[0]
        runner.stop_run()
        time.sleep(0.8)

        # --- C：松手后（应该静止）
        print("\n=== C: 松开方向键 ===", flush=True)
        res["C_stopped"] = sample_run(c, 3.0, "静止")[0]

        # --- B：跑起来 + 放技能
        print("\n=== B: 双击跑起来，然后连按技能 ===", flush=True)
        runner.start_run("LEFT")
        prev = c.post_screencap().wait().get()
        diffs = []
        t0 = time.time()
        rnd = 0
        while time.time() - t0 < 6.0:
            rnd += 1
            runner.run("damage", direction="LEFT")
            cur = c.post_screencap().wait().get()
            diffs.append(round(scene_diff(prev, cur), 3))
            prev = cur
        res["B_run_skill"] = round(sum(diffs) / len(diffs), 3) if diffs else 0.0
        print(f"  跑+技能 平均帧间差异={res['B_run_skill']:.3f} "
              f"序列={diffs}", flush=True)
        runner.stop_run()

        # 收尾截图
        L.save_png(c.post_screencap().wait().get(), OUT / "end.png")

    print("\n=== 结论 ===")
    a = res["A_run_only"]
    b = res["B_run_skill"]
    cval = res["C_stopped"]
    print(f"  A 只跑   {a}")
    print(f"  B 跑+技能 {b}")
    print(f"  C 静止   {cval}")
    if b > max(cval * 2, 0.02):
        print("  => 放技能后仍在移动，方向键没有被松开")
    else:
        print("  => 放技能后停住了，说明技能把移动状态打断了")

    (OUT / "holdtest.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
