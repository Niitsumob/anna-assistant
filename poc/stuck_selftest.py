"""在训练场验证「卡墙检测 + 换方向」的完整逻辑。

模拟刷图时的真实节奏：
  位移技能组推进 → 拍一帧 → 和 3 轮前比 → 卡住就换方向 → 输出一轮

训练场是封闭圆形场地，走一段必然撞墙，正好验证：
  1. 能不能正确判定「卡住了」
  2. 换方向后能不能重新动起来
  3. 有没有误判（没卡却换方向）

跑法：
    python poc\stuck_selftest.py --rounds 12
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import dungeon_farm as F  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import m0_lib as L  # noqa: E402
from skill_groups import GroupRunner, load_config  # noqa: E402

OUT = L.OUT_DIR / "stucktest"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=12)
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)
    OUT.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    runner = GroupRunner(None, cfg)
    loop_cfg = runner.loop_cfg
    stuck_limit = int(loop_cfg.get("stuck_limit", 1))

    dir_idx = 0
    cur_dir = F.DIR_CYCLE[dir_idx]
    stuck = 0
    hist: list = []
    log = []

    print(f"阈值 STUCK_EPS={F.STUCK_EPS}  窗口={F.STUCK_WINDOW}  "
          f"stuck_limit={stuck_limit}", flush=True)

    with bg.ForegroundController(win.hwnd) as fg:
        runner.ctrl = fg._ctrl
        c = fg._ctrl
        t0 = time.time()

        for rnd in range(1, args.rounds + 1):
            # 1) 位移推进
            mg = runner.best_move_group()
            if mg:
                runner.run(mg, direction=cur_dir)
            else:
                runner.start_walk(cur_dir)
                time.sleep(0.4)
                runner.stop_run()

            # 2) 卡墙检测
            time.sleep(0.10)
            quiet = c.post_screencap().wait().get()
            hist.append(quiet)
            if len(hist) > F.STUCK_WINDOW:
                hist.pop(0)

            d = None
            moved = None
            if len(hist) > 1:
                d = F.scene_diff(hist[0], quiet)
                moved = d >= F.STUCK_EPS
                if not moved:
                    stuck += 1
                else:
                    stuck = 0
                if stuck >= stuck_limit:
                    dir_idx = (dir_idx + 1) % len(F.DIR_CYCLE)
                    cur_dir = F.DIR_CYCLE[dir_idx]
                    stuck = 0
                    hist.clear()
                    print(f"  轮 {rnd:2}  卡住(diff={d:.3f}) -> 换方向 {cur_dir}",
                          flush=True)
                else:
                    print(f"  轮 {rnd:2}  在动(diff={d:.3f}) 方向={cur_dir}",
                          flush=True)

            log.append({
                "round": rnd,
                "dir": cur_dir,
                "diff": None if d is None else round(d, 3),
                "moved": moved,
            })

            # 3) 输出一轮（贴近真实节奏）
            runner.attack_cycle(direction=cur_dir)

            L.save_png(quiet, OUT / f"rnd_{rnd:02d}.png")

        runner.stop_run()

    moved_n = sum(1 for x in log if x["moved"] is True)
    stuck_n = sum(1 for x in log if x["moved"] is False)
    flips = sum(1 for i in range(1, len(log))
                if log[i]["dir"] != log[i - 1]["dir"])
    print(f"\n=== 结果（{time.time()-t0:.0f}s）===")
    print(f"  判定在动 {moved_n} 次，判定卡住 {stuck_n} 次，换方向 {flips} 次")
    dist = {}
    for x in log:
        dist.setdefault(x["dir"], 0)
        dist[x["dir"]] += 1
    print(f"  各方向轮数：{dist}")
    print(f"  截图在 {OUT}")

    (OUT / "stuck.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
