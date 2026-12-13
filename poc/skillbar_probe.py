"""技能栏图标识别探针（阶段一离线验证）。

背景：交接-2026-12-13 第 9 节「读技能栏自动识别技能 + CD」。
本脚本回答唯一的问题：**客户端解包的 HQ_ICON_SKILL_* 能否与实机技能栏格子对上**。

2026-12-13 晚实测结论（塞特 930×148 技能栏截图，BEAST 29 张模板）：
- 技能栏两排的格子几何固定：x0=451/452，pitch≈45.25，顶排 y=32/33，底排 y=79/80，格 40×40；
- 图标本身是**同一个素材**：把格子缩到 70×70、模板缩到 64×64 对比，Q/W/E/R/T/G 全部肉眼可认；
- 但**原尺寸 40×40 直接与 64×64 做相关匹配分数只有 0.1~0.45**（已确认是缩采样损失 +
  彩色边框 + 底部「Lv. N」文字遮挡），**不能靠分数阈值直接下结论**；
- 格子里的等级数字、EX 角标、键位字母（Q/W/SPACE…）是绘制在图标**之上**的 UI，
  匹配前必须先量出它们的固定位置并屏蔽（或改用特征匹配）。
- 5/6/7 与 NUMLOCK/NUM/ 一排是 **特殊技能**（超能爆发、锁定技能），不在
  `SI_BEAST_*` 技能图标里；5 对上了 `BEAST_CLASS_6_ULTIMATE`，6 疑似 `CLASS_5_DEFAULT`，
  NUMLOCK 疑似 `CLASS_4_QUAKE_EX_UP`，`NUM/` 疑似 `CLASS_6_SKILL_2`。

待办（下个会话）：
1. 存一张 1280×720 全分辨率原图（不要裁切、不要缩放——本张 930×148 是被裁过的条带，
   换算回 1280 宽度缺了左侧，恢复全图后才能写死坐标表）；
2. 对每个格子做「梯度方向直方图 / 归一化相关系数 + 多尺度」匹配，
   用配对实验确认缩采样损失到底多少；
3. 再量 CD 遮罩：同一角色技能都在 CD / 都可用的两帧对比亮度；
4. 通过后按交接 9.2 接进 `fight()`。
"""
from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "poc" / "assets" / "extracted" / "all_icons"
SHOT = ROOT / "poc" / "out" / "skillbar_orig.png"

#: 实测格子几何（930×148 裁切条带上的坐标）
SLOT_X0 = 451
SLOT_PITCH = 45.25
SLOT_SIZE = 40
TOP_Y = 32
BOT_Y = 79

#: 键位 → (格子序号, 行)
SLOTS = {
    "Q": (0, "T"), "W": (1, "T"), "E": (2, "T"), "R": (3, "T"),
    "T": (4, "T"), "G": (5, "T"),
    "1": (7, "T"), "2": (8, "T"), "3": (9, "T"), "4": (10, "T"),
    "SPACE": (0, "B"), "A": (1, "B"), "S": (2, "B"), "D": (3, "B"),
    "F": (4, "B"), "C": (5, "B"), "V": (6, "B"),
    "5": (7, "B"), "6": (8, "B"), "7": (9, "B"),
    "NUMLOCK": (10, "B"), "NUM/": (11, "B"),
}


def imread(path):
    d = np.fromfile(str(path), np.uint8)
    return None if d.size == 0 else cv2.imdecode(d, cv2.IMREAD_UNCHANGED)


def to_bgr(img):
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[..., 3:4].astype(np.float32) / 255.0
        return (img[..., :3] * alpha + 20 * (1 - alpha)).astype(np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img


def feat(img, size=70, cf=0.0):
    h, w = img.shape[:2]
    dy, dx = int(h * cf), int(w * cf)
    if h - 2 * dy > 8 and w - 2 * dx > 8:
        img = img[dy:h - dy, dx:w - dx]
    img = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return (g - g.mean()) / (g.std() + 1e-6)


def load_templates(pattern):
    out = []
    for f in sorted(glob.glob(str(ICON_DIR / pattern))):
        img = to_bgr(imread(f))
        if img is not None:
            name = os.path.basename(f)[:-4].replace("HQ_ICON_SKILL_SI_", "")
            out.append((name, img))
    return out


def main():
    screen = cv2.imread(str(SHOT))
    tmpls = load_templates("HQ_ICON_SKILL_SI_BEAST_*.PNG")
    print(f"templates={len(tmpls)}  screen={screen.shape}")
    # 两边统一放大到 64 再比（减少缩采样损失后可比）
    for key, (idx, row) in SLOTS.items():
        y = TOP_Y if row == "T" else BOT_Y
        x = SLOT_X0 + int(round(SLOT_PITCH * idx))
        c = screen[y:y + SLOT_SIZE, x:x + SLOT_SIZE]
        if c.size == 0:
            continue
        best = []
        for cf in (0.03, 0.06, 0.09):
            q = feat(c, cf=cf)
            for name, timg in tmpls:
                s = float((q * feat(timg)).mean())
                best.append((s, name, cf))
        best.sort(reverse=True)
        top = " ; ".join(f"{n} {s:.3f}" for s, n, _ in best[:3])
        print(f"{key:<8} -> {top}")


if __name__ == "__main__":
    sys.exit(main())
