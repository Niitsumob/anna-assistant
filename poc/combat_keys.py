"""战斗键位实测：逐个按键，看游戏是否有反应。

判定信号有三个正交来源：
  1. 技能栏区域的像素变化（技能图标进入冷却 = 图标变暗 + 扫描遮罩）
  2. 角色所在区域的像素变化（出招动画）
  3. 全屏变化（位移、特效）

在训练场里跑最安全：不会死、不会掉装备、随时可以重来。

跑法：
    python poc\\combat_keys.py
"""

from __future__ import annotations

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

# 候选键：(显示名, 虚拟键码)
KEYS = [
    ("A", 0x41), ("S", 0x53), ("D", 0x44), ("F", 0x46), ("G", 0x47),
    ("H", 0x48), ("V", 0x56), ("B", 0x42), ("N", 0x4E), ("C", 0x43),
    ("Q", 0x51), ("E", 0x45), ("R", 0x52), ("T", 0x54), ("W", 0x57),
    ("Z", 0x5A), ("X", 0x58),
    ("1", 0x31), ("2", 0x32), ("3", 0x33), ("4", 0x34), ("5", 0x35), ("6", 0x36),
    ("SPACE", 0x20),
]

# 兴趣区域（1280x720 基准）
SKILLBAR = (500, 645, 520, 75)     # 主动技能栏（SPACE 之后那一片）
CHARACTER = (500, 380, 300, 250)   # 角色大致所在
UP = (0, 0, 1280, 720)

# 只有超过这个比例才算「有反应」
THRESHOLD_SKILL = 0.05
THRESHOLD_CHAR = 0.02
THRESHOLD_FULL = 0.04


@dataclass
class KeyProbe:
    name: str
    vk: int
    skill_changed: bool = False
    char_changed: bool = False
    full_changed: bool = False
    max_skill: float = 0.0
    max_char: float = 0.0
    max_full: float = 0.0
    frames: list[str] = field(default_factory=list)

    @property
    def reactive(self) -> bool:
        return self.skill_changed or self.char_changed

    def __str__(self) -> str:
        flag = "ON " if self.reactive else "   "
        return (f"{flag}{self.name:6} skill={self.max_skill:.3f} "
                f"char={self.max_char:.3f} full={self.max_full:.3f}")


def roi_diff(a, b, box) -> float:
    x, y, w, h = box
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 18)
    return float(d.mean())


def probe_key(fg, name: str, vk: int, samples: int = 4) -> KeyProbe:
    """按一次键，连拍若干帧，看哪个区域动了。"""
    p = KeyProbe(name, vk)
    base = fg.shot()
    fg._ctrl.post_click_key(vk).wait()
    for i in range(samples):
        time.sleep(0.18)
        f = fg.shot()
        p.max_skill = max(p.max_skill, roi_diff(base, f, SKILLBAR))
        p.max_char = max(p.max_char, roi_diff(base, f, CHARACTER))
        p.max_full = max(p.max_full, roi_diff(base, f, UP))
    p.skill_changed = p.max_skill >= THRESHOLD_SKILL
    p.char_changed = p.max_char >= THRESHOLD_CHAR
    p.full_changed = p.max_full >= THRESHOLD_FULL
    return p


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    results: list[KeyProbe] = []
    with bg.ForegroundController(win.hwnd) as fg:
        print("=== 基线：不按键，看画面本身噪声 ===", flush=True)
        base_noise = []
        for _ in range(3):
            a = fg.shot()
            time.sleep(0.35)
            b = fg.shot()
            base_noise.append(roi_diff(a, b, CHARACTER))
        print(f"  角色区噪声：{[round(x, 3) for x in base_noise]}", flush=True)
        print(f"  技能栏噪声：{[round(roi_diff(a, b, SKILLBAR), 3)]}", flush=True)
        L.save_png(fg.shot(), OUT / "baseline.png")

        print("\n=== 逐键测试 ===", flush=True)
        for name, vk in KEYS:
            p = probe_key(fg, name, vk)
            results.append(p)
            print(f"  {p}", flush=True)
            time.sleep(0.5)

    reactive = [p for p in results if p.reactive]
    print(f"\n=== 有反应的键：{[p.name for p in reactive]} ===")

    payload = {
        "samples": [
            {"name": p.name, "vk": p.vk, "reactive": p.reactive,
             "skill": round(p.max_skill, 4), "char": round(p.max_char, 4),
             "full": round(p.max_full, 4)}
            for p in results
        ],
        "reactive": [p.name for p in reactive],
    }
    path = OUT / "combat_keys.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
