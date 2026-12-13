"""按键间隔能压到多小？——这决定了战斗循环能跑多快。

背景（回答用户的问题：为什么 MAA 的截图很快、我们的东西却反应迟缓）：
  实测截图只要 5.9~15.9 ms，界面识别 6.7 ms，
  也就是说「看一眼」的成本约 13~23 ms。

  真正慢的是**故意放慢的按键间隔**：
    damage 组 9 个键 × 0.35s = 3.15 s
    aoe    组 3 个键 × 0.32s + 前置后摇 = 2.11 s
    move1  组 3 个键 × 0.28s = 0.84 s
    → 一轮约 6.6 秒，其中 6 秒都在 sleep。

  0.35 秒这个值是最早用 MaaFramework 的 post_click_key 时试出来的
  （那时游戏会吞掉快按）。现在改成 SendInput + 扫描码了，
  很可能可以快很多 —— 这个脚本就是来测这个的。

判据：技能栏有多少格进入冷却。9 个键全中说明间隔够用。

跑法：
    python poc\\gap_test.py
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

OUT = L.OUT_DIR / "gap"

DAMAGE_KEYS = ["Q", "W", "Q", "S", "S", "F", "4", "F", "6"]
GAPS = [0.35, 0.22, 0.14, 0.08, 0.04]

# 技能栏 12 格
SLOT_X0, SLOT_Y, SLOT_W, SLOT_H, SLOT_N = 505, 648, 42, 68, 12

_cache = {}


def slot_boxes():
    return [(SLOT_X0 + i * SLOT_W, SLOT_Y, SLOT_W - 2, SLOT_H)
            for i in range(SLOT_N)]


def diff(a, b, box) -> float:
    x, y, w, h = box
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def count_lit(before, after) -> list[float]:
    return [round(diff(before, after, bb), 2) for bb in slot_boxes()]


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)
    OUT.mkdir(parents=True, exist_ok=True)

    results = []
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        for gap in GAPS:
            # 等冷却清一清（技能栏变暗说明在冷却）
            time.sleep(3.0)
            before = c.post_screencap().wait().get()
            t0 = time.perf_counter()
            for k in DAMAGE_KEYS:
                KB.tap(k)
                time.sleep(gap)
            elapsed = (time.perf_counter() - t0) * 1000
            after = c.post_screencap().wait().get()
            slots = count_lit(before, after)
            lit = sum(1 for v in slots if v >= 0.05)
            info = {
                "gap": gap,
                "keys": len(DAMAGE_KEYS),
                "elapsed_ms": round(elapsed, 0),
                "lit_slots": lit,
                "slot_diffs": slots,
            }
            results.append(info)
            print(f"  gap={gap:.2f}s  耗时={elapsed:6.0f}ms  "
                  f"点亮格数={lit}/9  分布={slots}", flush=True)
            L.save_png(after, OUT / f"gap_{str(gap).replace('.', '_')}.png")
            time.sleep(1.0)

    print("\n=== 结论 ===")
    best = None
    for r in results:
        if r["lit_slots"] >= 8:
            best = r["gap"]
    print(f"  能保持 8 个以上技能正常触发的**最小间隔**：{best}")
    if best is None:
        print("  所有间隔都没能让技能全触发，需要检查技能是否在冷却")
    else:
        per_round = len(DAMAGE_KEYS) * best
        print(f"  按这个间隔，damage 组一轮约 {per_round:.2f}s"
              f"（现在是 {len(DAMAGE_KEYS) * 0.35:.2f}s）")

    (OUT / "gap.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  写入 {OUT / 'gap.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
