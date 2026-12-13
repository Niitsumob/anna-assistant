"""跑 + 技能 10 秒，看角色到底有没有推进。

上一版的判据（帧间差异）不可靠：技能特效和待机动画都会影响。
这一版直接比 **起点帧和终点帧**，并把过程帧存下来人工确认。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
from skill_groups import GroupRunner, load_config  # noqa: E402

OUT = L.OUT_DIR / "m3" / "push"
ARENA = (250, 200, 780, 380)


def scene_diff(a, b) -> float:
    x, y, w, h = ARENA
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 60)
    return float(d.mean())


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    runner = GroupRunner(None, cfg)

    with bg.ForegroundController(win.hwnd) as fg:
        runner.ctrl = fg._ctrl
        c = fg._ctrl

        start = c.post_screencap().wait().get()
        L.save_png(start, OUT / "t00_start.png")

        runner.start_run("LEFT")
        t0 = time.time()
        i = 0
        while time.time() - t0 < 10.0:
            i += 1
            runner.run("damage", direction="LEFT")
            runner.run("move1", direction="LEFT")
            frame = c.post_screencap().wait().get()
            L.save_png(frame, OUT / f"t{i:02d}_{time.time()-t0:.1f}s.png")
        runner.stop_run()

        end = c.post_screencap().wait().get()
        print(f"起点 vs 终点（跑+技能 10s）：{scene_diff(start, end):.3f}",
              flush=True)
        print(f"共 {i} 轮，帧已存到 {OUT}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
