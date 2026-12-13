"""在训练场验证「跑 + 打」：双击跑起来、位移组补 CD、输出组轮转。

不靠相位相关（训练场摄像机是转的，测不准），改用三个能说明问题的判据：
  1. **跑步是否生效**：跑 3 秒后画面是否明显变化（用较大阈值的 diff）
  2. **技能是否出招**：技能栏区域的变化（基线噪声 0.005，很干净）
  3. **CD 是否生效**：记录每组实际被执行的次数，看是不是按 cooldown 节流

跑法：
    python poc\farm_selftest.py --seconds 25
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
from dungeon_nav import detect_advance_multi, sample  # noqa: E402
from skill_groups import GroupRunner, load_config, validate  # noqa: E402

OUT = L.OUT_DIR / "m3" / "selftest"
SKILLBAR = (505, 640, 510, 78)
ARENA = (250, 200, 780, 380)


def bar_diff(a, b) -> float:
    x, y, w, h = SKILLBAR
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def scene_diff(a, b) -> float:
    """用较大的像素阈值，只看「明显变了」的像素。"""
    x, y, w, h = ARENA
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 60)
    return float(d.mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=25)
    args = ap.parse_args()

    probs = validate()
    if probs:
        print("配置有问题：", probs)
        return 1

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    cfg = load_config()
    runner = GroupRunner(None, cfg, verbose=False)
    counts: dict[str, int] = {}

    def call(name, direction=None, force=False):
        n = runner.run(name, direction=direction, force=force)
        if n:
            counts[name] = counts.get(name, 0) + 1
        return n

    with bg.ForegroundController(win.hwnd) as fg:
        runner.ctrl = fg._ctrl

        # 开局 BUFF（组名 open_buff，老配置的 form 也认）
        ob = runner.open_buff_name()
        if ob:
            call(ob, force=True)
            time.sleep(0.8)

        base = fg.shot()
        # 判方向
        frames = sample(fg._ctrl, n=3, gap=0.12)
        adv = detect_advance_multi(frames)
        direction = {"left": "LEFT", "right": "RIGHT"}.get(adv.side, "RIGHT")
        print(f"「前进」方向：{adv}  -> 用 {direction}", flush=True)

        # 跑起来
        runner.start_run(direction)
        time.sleep(3.0)
        after_run = fg.shot()
        print(f"跑 3 秒后画面变化：{scene_diff(base, after_run):.3f}", flush=True)

        # 跑 + 打
        t0 = time.time()
        rnd = 0
        bar_total = 0.0
        while time.time() - t0 < args.seconds:
            rnd += 1
            before = fg.shot()
            mg = runner.best_move_group()
            if mg:
                call(mg, direction=direction)
            call("damage", direction=direction)
            if rnd % 2 == 0:
                call("aoe", direction=direction)
            if rnd % 4 == 0:
                call("escape")
            after = fg.shot()
            d = bar_diff(before, after)
            bar_total = max(bar_total, d)
            if rnd % 3 == 0:
                print(f"  轮 {rnd}  {time.time()-t0:.0f}s  技能栏变化={d:.3f} "
                      f"执行次数={counts}", flush=True)

        runner.stop_run()
        end = fg.shot()
        L.save_png(end, OUT / "end.png")
        print(f"\n总轮次 {rnd}，画面变化(起点→终点)={scene_diff(base, end):.3f}",
              flush=True)
        print(f"技能栏最大变化 {bar_total:.3f}", flush=True)

    payload = {"rounds": rnd, "counts": counts,
               "bar_max": round(bar_total, 3),
               "scene_end": round(scene_diff(base, end), 3),
               "direction": direction}
    (OUT / "selftest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n每组执行次数：{counts}")
    print(f"写入 {OUT / 'selftest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
