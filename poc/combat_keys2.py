"""战斗键位实测 v2：只看技能栏图标的「冷却变暗」。

v1 的问题：用了角色区和全屏 diff，但训练场背景本身在动（0.08~0.11 噪声），
导致所有键都被判成「有反应」。

v2 换判据：
  **技能栏区域的基线噪声只有 0.001**（几乎完全静止）。
  技能释放后，对应图标会出现「变暗 + 扫描遮罩」，这是一个非常干净的信号。

  所以只要技能栏的 diff 超过 0.02，就说明确实有技能被触发。

跑法：
    python poc\\combat_keys2.py
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3"

KEYS = [
    ("A", 0x41), ("S", 0x53), ("D", 0x44), ("F", 0x46), ("G", 0x47),
    ("H", 0x48), ("V", 0x56), ("B", 0x42), ("N", 0x4E), ("C", 0x43),
    ("Q", 0x51), ("E", 0x45), ("R", 0x52), ("T", 0x54), ("W", 0x57),
    ("Z", 0x5A), ("X", 0x58),
    ("1", 0x31), ("2", 0x32), ("3", 0x33), ("4", 0x34), ("5", 0x35), ("6", 0x36),
    ("SPACE", 0x20),
    ("UP", 0x26), ("DOWN", 0x28), ("LEFT", 0x25), ("RIGHT", 0x27),
]

# 技能栏一共 12 格，从 SPACE 到最后一个。整块一起看。
SKILLBAR = (505, 648, 510, 68)
SKILLBAR_MIN = 0.020

# 单格宽度（12 格铺满 505..1015）
SLOT_COUNT = 12
SLOT_X0 = 505
SLOT_W = 42
SLOT_GAP = 0.0                 # 先按等分算，实测再调
SLOT_Y = 648
SLOT_H = 68


@dataclass
class Probe:
    name: str
    vk: int
    bar_diff: float = 0.0
    per_slot: list = None
    hot_slot: int = -1

    def __post_init__(self):
        if self.per_slot is None:
            self.per_slot = []

    @property
    def fired(self) -> bool:
        return self.bar_diff >= SKILLBAR_MIN

    def __str__(self) -> str:
        flag = "FIRED" if self.fired else "     "
        return f"{flag} {self.name:6} bar={self.bar_diff:6.3f} slot={self.hot_slot}"


def diff(a, b, box) -> float:
    x, y, w, h = box
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def slot_boxes():
    """12 格的近似包围盒。间距按实测校准。"""
    return [(SLOT_X0 + i * SLOT_W, SLOT_Y, SLOT_W - 2, SLOT_H)
            for i in range(SLOT_COUNT)]


def probe(fg, name: str, vk: int, samples: int = 5) -> Probe:
    p = Probe(name, vk)
    base = fg.shot()
    fg._ctrl.post_click_key(vk).wait()
    boxes = slot_boxes()
    best_slots = [0.0] * SLOT_COUNT
    for _ in range(samples):
        time.sleep(0.16)
        f = fg.shot()
        p.bar_diff = max(p.bar_diff, diff(base, f, SKILLBAR))
        for i, bb in enumerate(boxes):
            best_slots[i] = max(best_slots[i], diff(base, f, bb))
    p.per_slot = [round(x, 3) for x in best_slots]
    if best_slots:
        p.hot_slot = int(max(range(len(best_slots)), key=lambda i: best_slots[i]))
        if best_slots[p.hot_slot] < 0.05:
            p.hot_slot = -1
    return p


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    results: list[Probe] = []
    with bg.ForegroundController(win.hwnd) as fg:
        print("=== 校准：技能栏各格基线 ===", flush=True)
        a = fg.shot()
        L.save_png(a, OUT / "skillbar_ref.png")
        time.sleep(1.2)
        b = fg.shot()
        print(f"  技能栏基线噪声：{diff(a, b, SKILLBAR):.4f}", flush=True)

        print("\n=== 逐键测试（只认技能栏变化）===", flush=True)
        for name, vk in KEYS:
            p = probe(fg, name, vk)
            results.append(p)
            print(f"  {p}", flush=True)
            time.sleep(0.9)

    fired = [p for p in results if p.fired]
    print(f"\n=== 确实触发技能的键 ===")
    for p in fired:
        print(f"  {p.name:6} bar={p.bar_diff:.3f} 最亮格={p.hot_slot} "
              f"分布={p.per_slot}", flush=True)
    if not fired:
        print("  （无）")

    payload = {
        "fired": [{"name": p.name, "vk": p.vk, "bar": round(p.bar_diff, 4),
                   "hot_slot": p.hot_slot, "per_slot": p.per_slot} for p in fired],
        "all": [{"name": p.name, "vk": p.vk, "bar": round(p.bar_diff, 4),
                 "hot_slot": p.hot_slot} for p in results],
    }
    path = OUT / "combat_keys2.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
