"""在真实副本里跑战斗，收集「副本内 / 通关 / 死亡」三张关键画面。

为什么要专门跑一趟采集：
  副本里的画面和城镇完全不同，没有真实截图就没法做场景识别。
  这个脚本边打边存帧，跑完把关键帧挑出来做模板。

判据（先粗后细，采完再收敛）：
  - 画面几乎不变 + 中央出现大块深色面板 -> 可能是结算
  - 画面变成灰白/红色 -> 可能是死亡
  - 角色消失、出现 UI 按钮 -> 可能是结算

跑法：
    python poc\\dungeon_run.py --seconds 120
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import combat  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR / "m3"
SHOTS = OUT / "run"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--axis", default="UP")
    ap.add_argument("--tag", default="run1")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    SHOTS.mkdir(parents=True, exist_ok=True)

    log = {"frames": [], "report": None}
    with bg.ForegroundController(win.hwnd) as fg:
        start = fg.shot()
        st, sc = ui_state.detect(start)
        print(f"起始状态：{st} mass={sc['_mass']:.3f}", flush=True)
        L.save_png(start, SHOTS / f"{args.tag}_000.png")

        loop = combat.CombatLoop(move_axis=args.axis, move_burst=2,
                                 move_hold=0.5, dodge_every=4)
        t0 = time.time()
        prev = start
        idx = 0
        while time.time() - t0 < args.seconds:
            # 一次跑 3 秒，然后采样一帧
            loop.run(fg._ctrl, max_seconds=3.0, verbose=False)
            idx += 1
            cur = fg.shot()
            d = L.diff_ratio(prev, cur)
            st, sc = ui_state.detect(cur)
            info = {
                "t": round(time.time() - t0, 1),
                "state": st,
                "mass": round(sc.get("_mass", 0), 3),
                "diff": round(d, 3),
                "mean": round(float(cur.mean()), 1),
            }
            log["frames"].append(info)
            L.save_png(cur, SHOTS / f"{args.tag}_{idx:03d}.png")
            print(f"  +{info['t']:6.1f}s {st:8} mass={info['mass']:.2f} "
                  f"diff={info['diff']:.3f} mean={info['mean']:.0f}", flush=True)
            prev = cur

    path = OUT / f"{args.tag}.json"
    path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {path}，共 {len(log['frames'])} 帧")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
