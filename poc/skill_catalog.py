"""技能测绘：统计每个技能键的「效果画像」。

要回答的问题（用户提的）：
  1. 哪个技能**带位移**？位移多大？朝哪个方向？
  2. 位移方向是不是跟着方向键走？
  3. 每个技能动画多久？冷却多久？
  4. 哪个技能栏格子对应哪个键？

测量原理：
  在**训练场**（没有怪、没有 前进 标识）里做。
  按下技能后等动画结束、画面稳定，再比 A/B 两帧的世界区域差异。
  差异越大 = 角色被推得越远。

  世界区域取 (150,120,980,400) —— 避开顶部 HUD、底部技能栏、左右两侧聊天框。

跑法：
    python poc\\skill_catalog.py
    python poc\\skill_catalog.py --with-dir     # 同时测「方向键 + 技能」
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3"
SHOTS = OUT / "skillcat"

# 要测的键
SKILL_KEYS = [
    ("A", 0x41), ("S", 0x53), ("D", 0x44), ("F", 0x46), ("G", 0x47),
    ("H", 0x48), ("V", 0x56), ("E", 0x45),
    ("5", 0x35), ("6", 0x36),
    ("3", 0x33), ("C", 0x43),
    ("SPACE", 0x20),
]
DIRS = [("UP", 0x26), ("DOWN", 0x28), ("LEFT", 0x25), ("RIGHT", 0x27)]

# 世界区域（避开所有 HUD）
WORLD = (150, 120, 980, 400)

# 技能栏 12 格（用于判断哪个格子进冷却）
SLOT_X0, SLOT_Y, SLOT_W, SLOT_H, SLOT_N = 505, 648, 42, 68, 12

# 稳定判定：连续两次采样 diff 都低于这个值
STABLE_EPS = 0.010
SETTLE_TIMEOUT = 3.0
SAMPLE_GAP = 0.12


def diff(a, b, box=WORLD) -> float:
    x, y, w, h = box
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def slot_diffs(a, b):
    out = []
    for i in range(SLOT_N):
        box = (SLOT_X0 + i * SLOT_W, SLOT_Y, SLOT_W - 2, SLOT_H)
        out.append(round(diff(a, b, box), 3))
    return out


def wait_stable(ctrl, timeout: float = SETTLE_TIMEOUT, gap: float = SAMPLE_GAP):
    """等到画面稳定，返回最后一帧。"""
    prev = ctrl.post_screencap().wait().get()
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(gap)
        cur = ctrl.post_screencap().wait().get()
        if diff(prev, cur) < STABLE_EPS:
            return cur, time.time() - t0
        prev = cur
    return prev, timeout


@dataclass
class SkillProfile:
    key: str
    vk: int
    dir_key: str = ""
    displacement: float = 0.0      # A/B 世界区域差异
    peak_motion: float = 0.0       # 动画期间最大单帧差异
    duration: float = 0.0          # 从按下到画面稳定
    slots: list = field(default_factory=list)
    hot_slot: int = -1
    note: str = ""

    @property
    def moves_character(self) -> bool:
        return self.displacement >= 0.10

    def __str__(self) -> str:
        tag = "位移" if self.moves_character else "站桩"
        d = f"+{self.dir_key}" if self.dir_key else "    "
        return (f"{self.key:6}{d} {tag} disp={self.displacement:.3f} "
                f"peak={self.peak_motion:.3f} dur={self.duration:.2f}s "
                f"slot={self.hot_slot}")


def test_one(fg, key: str, vk: int, dir_key: str = "") -> SkillProfile:
    p = SkillProfile(key, vk, dir_key)
    base, _ = wait_stable(fg._ctrl)

    if dir_key:
        dvk = dict(DIRS)[dir_key]
        fg._ctrl.post_key_down(dvk).wait()
        time.sleep(0.08)

    fg._ctrl.post_click_key(vk).wait()

    # 采样动画全程
    t0 = time.time()
    prev = base
    peak = 0.0
    slots_best = [0.0] * SLOT_N
    while time.time() - t0 < SETTLE_TIMEOUT:
        time.sleep(SAMPLE_GAP)
        cur = fg._ctrl.post_screencap().wait().get()
        d = diff(prev, cur)
        peak = max(peak, d)
        for i, v in enumerate(slot_diffs(base, cur)):
            if v > slots_best[i]:
                slots_best[i] = v
        prev = cur
        if d < STABLE_EPS:
            break

    if dir_key:
        fg._ctrl.post_key_up(dict(DIRS)[dir_key]).wait()

    # 再等彻底静止
    end, _ = wait_stable(fg._ctrl, timeout=1.5)

    p.peak_motion = round(peak, 3)
    p.duration = round(time.time() - t0, 2)
    p.slots = [round(v, 3) for v in slots_best]
    p.displacement = round(diff(base, end), 3)
    if slots_best:
        hi = max(range(SLOT_N), key=lambda i: slots_best[i])
        p.hot_slot = hi if slots_best[hi] >= 0.05 else -1

    tag = f"{key}{('+' + dir_key) if dir_key else ''}"
    L.save_png(base, SHOTS / f"{tag}_a.png")
    L.save_png(end, SHOTS / f"{tag}_b.png")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-dir", action="store_true",
                    help="额外测「方向键 + 技能」的组合")
    ap.add_argument("--tag", default="cat1")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    SHOTS.mkdir(parents=True, exist_ok=True)

    results: list[SkillProfile] = []
    with bg.ForegroundController(win.hwnd) as fg:
        print("=== 基线噪声 ===", flush=True)
        a, _ = wait_stable(fg._ctrl)
        time.sleep(1.0)
        b = fg.shot()
        print(f"  世界区域噪声：{diff(a, b):.4f}", flush=True)

        print("\n=== 单技能（不按方向）===", flush=True)
        for key, vk in SKILL_KEYS:
            p = test_one(fg, key, vk)
            results.append(p)
            print(f"  {p}", flush=True)
            time.sleep(0.35)

        if args.with_dir:
            print("\n=== 技能 + 方向键 ===", flush=True)
            for key, vk in SKILL_KEYS:
                for dn, _dvk in DIRS:
                    p = test_one(fg, key, vk, dn)
                    results.append(p)
                    print(f"  {p}", flush=True)
                    time.sleep(0.3)

    payload = [
        {"key": p.key, "vk": p.vk, "dir": p.dir_key,
         "displacement": p.displacement, "peak": p.peak_motion,
         "duration": p.duration, "hot_slot": p.hot_slot, "slots": p.slots,
         "moves": p.moves_character}
        for p in results
    ]
    path = OUT / f"skill_catalog_{args.tag}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")

    print("\n=== 汇总：带位移的技能 ===")
    movers = [p for p in results if p.moves_character]
    for p in sorted(movers, key=lambda x: -x.displacement):
        print(f"  {p}", flush=True)
    if not movers:
        print("  （没有明显带位移的）")
    print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
