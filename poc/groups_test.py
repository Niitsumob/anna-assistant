"""在训练场验证「技能组」：形态 → 赶路 → 伤害 → 全屏。

不做位移量化（相位相关在训练场不准，因为摄像机跟随、场地又小），
改用**更直观的判据**：
  1. 每个组跑完后截一张图
  2. 同时记录技能栏的冷却状态（技能栏基线噪声只有 0.005，进冷却很明显）
  3. 人工看四张图，确认「确实出招了、朝向对不对」

跑法：
    python poc\groups_test.py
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
from skill_groups import GroupRunner, load_config, validate  # noqa: E402

OUT = L.OUT_DIR / "m3" / "groups"
SKILLBAR = (505, 640, 510, 78)


def bar_diff(a, b) -> float:
    x, y, w, h = SKILLBAR
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def main():
    probs = validate()
    if probs:
        print("配置有问题：")
        for p in probs:
            print("  -", p)
        return 1

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    runner = GroupRunner(None, cfg)
    print("技能组：")
    print(runner.describe())
    print()

    results = []
    with bg.ForegroundController(win.hwnd) as fg:
        runner.ctrl = fg._ctrl
        for name in ("open_buff", "move1", "move2", "damage", "aoe"):
            if not runner.has(name):
                continue
            for direction in (["RIGHT", "LEFT"] if cfg[name].get("hold_dir")
                              else [None]):
                tag = f"{name}_{direction or 'none'}"
                print(f"=== {tag} ===", flush=True)
                before = fg.shot()
                n = runner.run(name, direction=direction)
                after = fg.shot()
                d = bar_diff(before, after)
                L.save_png(before, OUT / f"{tag}_before.png")
                L.save_png(after, OUT / f"{tag}_after.png")
                info = {"group": name, "dir": direction, "keys": n,
                        "bar_diff": round(d, 3)}
                results.append(info)
                print(f"  按下 {n} 个键，技能栏变化 {d:.3f}", flush=True)
                time.sleep(1.2)
        # 收尾：等冷却
        time.sleep(1.0)

    path = OUT / "groups_test.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
