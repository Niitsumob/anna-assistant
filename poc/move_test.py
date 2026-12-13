"""位移测试：用位移技能从训练场一头跑到另一头。

核心问题：怎么**量化**「跑了多远」？
  训练场是封闭场地，背景相对固定。角色移动时摄像机会跟着平移，
  所以用**相位相关（phase correlation）**估计相邻帧的水平/垂直平移量，
  累加起来就是总位移。

  这比看「画面变了多少」精确得多——diff 只能说明「变了」，
  相位相关能给出「往哪个方向移了多少像素」。

流程：
    1. 记录起点
    2. 循环 [按住方向键 + 依次按位移技能]，跑 N 秒
    3. 用相位相关累计位移
    4. 再按反方向跑回来，看能不能回到起点

跑法：
    python poc\\move_test.py --seconds 12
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

OUT = L.OUT_DIR / "m3" / "move"

VK = {
    "A": 0x41, "S": 0x53, "D": 0x44, "F": 0x46,
    "C": 0x43, "V": 0x56, "6": 0x36,
    "Q": 0x51, "W": 0x57, "E": 0x45, "R": 0x52, "T": 0x54,
    "LEFT": 0x25, "RIGHT": 0x27, "UP": 0x26, "DOWN": 0x28,
    "SPACE": 0x20,
}

# 实测位移量最大的几个（skill_catalog cat2）：
#   F 0.786 / E 0.528 / S 0.512 / SPACE 0.321 / 6 0.249 / V 0.182
# 这里挑「位移 + 有伤害」的组合
MOVE_SKILLS = ["F", "E", "S", "6", "V"]

# 相位相关的取样区域：取画面中段的横向条带，避开 HUD 和技能栏
PATCH = (180, 180, 920, 260)     # x, y, w, h


def gray(img):
    import cv2
    return cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2GRAY)


def estimate_shift(a, b, patch=PATCH):
    """返回 (dx, dy)：b 相对 a 的平移（像素）。正 dx = 背景左移 = 角色右移。"""
    import cv2
    import numpy as np

    x, y, w, h = patch
    pa = gray(a)[y:y + h, x:x + w].astype(np.float32)
    pb = gray(b)[y:y + h, x:x + w].astype(np.float32)
    if pa.shape != pb.shape or pa.size == 0:
        return (0.0, 0.0)

    win = cv2.createHanningWindow((pa.shape[1], pa.shape[0]), cv2.CV_32F)
    try:
        (dx, dy), resp = cv2.phaseCorrelate(pa, pb, win)
    except Exception:  # noqa: BLE001
        return (0.0, 0.0)
    if resp < 0.05:              # 相关性太低，认为没动
        return (0.0, 0.0)
    return (float(dx), float(dy))


def run_burst(ctrl, dir_key: str, skills, seconds: float,
              skill_gap: float = 0.22, verbose=True):
    """按住方向键，循环按位移技能，跑指定秒数。返回累计位移。"""
    dx_total = dy_total = 0.0
    prev = ctrl.post_screencap().wait().get()
    t0 = time.time()
    cyc = 0
    ctrl.post_key_down(VK[dir_key]).wait()
    try:
        while time.time() - t0 < seconds:
            cyc += 1
            for k in skills:
                ctrl.post_click_key(VK[k]).wait()
                time.sleep(skill_gap)
                cur = ctrl.post_screencap().wait().get()
                dx, dy = estimate_shift(prev, cur)
                dx_total += dx
                dy_total += dy
                prev = cur
            if verbose and cyc % 3 == 0:
                print(f"    cyc {cyc}  dx={dx_total:+.0f} dy={dy_total:+.0f}  "
                      f"{time.time()-t0:.0f}s", flush=True)
    finally:
        ctrl.post_key_up(VK[dir_key]).wait()
    return dx_total, dy_total, cyc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--dir", default="RIGHT")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        start = fg.shot()
        L.save_png(start, OUT / "start.png")
        print("=== 校准：静止 1.5 秒的漂移 ===", flush=True)
        time.sleep(1.5)
        still = fg.shot()
        dx, dy = estimate_shift(start, still)
        print(f"  静止漂移 dx={dx:+.1f} dy={dy:+.1f}（应该接近 0）", flush=True)

        print(f"\n=== 向 {args.dir} 冲 {args.seconds}s ===", flush=True)
        d1, _, c1 = run_burst(fg._ctrl, args.dir, MOVE_SKILLS, args.seconds)
        mid = fg.shot()
        L.save_png(mid, OUT / "mid.png")
        print(f"  累计 dx={d1:+.0f} px  ({c1} 轮)", flush=True)

        back = "LEFT" if args.dir == "RIGHT" else "RIGHT"
        print(f"\n=== 反方向 {back} 冲回 {args.seconds}s ===", flush=True)
        d2, _, c2 = run_burst(fg._ctrl, back, MOVE_SKILLS, args.seconds)
        end = fg.shot()
        L.save_png(end, OUT / "end.png")
        print(f"  累计 dx={d2:+.0f} px  ({c2} 轮)", flush=True)

        net = estimate_shift(start, end)
        print(f"\n=== 结论 ===")
        print(f"  去程 {d1:+.0f} px，回程 {d2:+.0f} px")
        print(f"  起点 vs 终点的整体偏移：dx={net[0]:+.1f} dy={net[1]:+.1f}")

        payload = {"dir": args.dir, "out_dx": d1, "back_dx": d2,
                   "net": net, "skills": MOVE_SKILLS}
        (OUT / "move_test.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
