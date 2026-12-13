"""训练场撞墙测试：校准「卡墙检测」的阈值和反应时间。

要回答三件事：
  1. 角色**在走**的时候，帧间差异是多少？（应该明显大于阈值）
  2. 角色**撞墙站着**的时候，帧间差异是多少？（应该低于阈值）
  3. 从「撞墙」到「检测出来」需要几轮？

训练场是封闭圆形场地，走到边上就会撞墙，非常适合校准。

判据说明：
  用 `scene_diff`（像素差 > 55 的比例）。技能特效会污染，所以
  测试过程中**不放技能**，只按方向键走路 —— 这样测出来的
  纯粹是「角色移动 vs 静止」的差异。

跑法：
    python poc\wall_test.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import m0_lib as L  # noqa: E402
from stuck_detect import scene_diff, world_diff  # noqa: E402

OUT = L.OUT_DIR / "wall"
DIRS = ["RIGHT", "LEFT", "UP", "DOWN"]


def walk_and_sample(ctrl, direction: str, seconds: float,
                    step: float = 0.5):
    """按住方向键走 seconds 秒，每 step 秒采一帧并算帧间差异。"""
    diffs = []
    KB.down(direction)
    try:
        prev = ctrl.post_screencap().wait().get()
        t0 = time.time()
        while time.time() - t0 < seconds:
            time.sleep(step)
            cur = ctrl.post_screencap().wait().get()
            diffs.append(round(world_diff(prev, cur), 3))
            prev = cur
    finally:
        KB.up(direction)
        time.sleep(0.4)
    return diffs


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)
    OUT.mkdir(parents=True, exist_ok=True)

    results = {}
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        print("=== 基线：完全不动 3 秒 ===", flush=True)
        base = walk_and_sample(c, "RIGHT", 0.0) or []
        prev = c.post_screencap().wait().get()
        time.sleep(2.0)
        cur = c.post_screencap().wait().get()
        still = round(world_diff(prev, cur), 3)
        print(f"  静止 2 秒的帧间差异 = {still}", flush=True)
        results["still"] = still

        for d in DIRS:
            print(f"\n=== 朝 {d} 一直走 8 秒（走到撞墙）===", flush=True)
            diffs = walk_and_sample(c, d, 8.0, 0.5)
            moving = [x for x in diffs if x >= 0.03]
            stuck = [x for x in diffs if x < 0.03]
            print(f"  采样 {len(diffs)} 次：{diffs}", flush=True)
            print(f"  在动(>=0.03) {len(moving)} 次，撞墙/静止(<0.03) "
                  f"{len(stuck)} 次", flush=True)
            results[d] = {
                "diffs": diffs,
                "moving": len(moving),
                "stuck": len(stuck),
                "max": max(diffs) if diffs else 0,
                "min": min(diffs) if diffs else 0,
            }
            L.save_png(c.post_screencap().wait().get(), OUT / f"wall_{d}.png")

    print("\n=== 建议阈值 ===")
    all_moving = []
    all_stuck = []
    for d in DIRS:
        r = results.get(d) or {}
        for x in r.get("diffs", []):
            (all_moving if x >= 0.03 else all_stuck).append(x)
    if all_moving:
        print(f"  移动时：最小 {min(all_moving):.3f}  中位 "
              f"{sorted(all_moving)[len(all_moving)//2]:.3f}")
    if all_stuck:
        print(f"  静止时：最大 {max(all_stuck):.3f}")
    print(f"  静止基线：{results['still']:.3f}")
    print("  当前默认阈值 loop.stuck.eps = 0.030（界面上可改）")

    (OUT / "wall.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  写入 {OUT / 'wall.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
