"""把 M0 期间抓到的截图整理成回归集（1280x720 基准）。

先按「快捷菜单是否打开」把每张图分类，再按分类命名落盘。
分类器：1280x720 基准下，面板主体 ROI 的平均颜色。菜单打开时是深蓝
（RGB 约 18/50/80），关闭时是灰色的世界画面（RGB 约 100/105/105）。

    python poc/build_regression_set.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from crop import center_pad_16_9  # noqa: E402

SRC = {
    "esc_probe_esc1":   "poc/out/act/esc_probe/02_esc1.png",
    "esc_probe_esc2":   "poc/out/act/esc_probe/04_esc2.png",
    "esc_probe_esc3":   "poc/out/act/esc_probe/06_esc3.png",
    "esc_toggle_state0":"poc/out/act/esc_toggle/00_state0.png",
    "esc_toggle_state2":"poc/out/act/esc_toggle/04_state2_after_esc_esc.png",
    "t3_a0":            "poc/out/act/t3/00_a0.png",
    "t3_a1":            "poc/out/act/t3/02_a1.png",
    "reset1_after_esc": "poc/out/act/reset1/02_after_esc.png",
    "arrow_idle":       "poc/out/act/arrow_left/00_s0_idle.png",
    "arrow_hold":       "poc/out/act/arrow_left/03_s1_holding_left.png",
    "close_x_before":   "poc/out/act/close_x/00_before.png",
    "close_x_after":    "poc/out/act/close_x/03_after_click_close.png",
    "hotkey_G":         "poc/out/act/hotkey_scan/21_08_after_G_esc.png",
    "hotkey_1":         "poc/out/act/hotkey_scan/03_02_after_1_esc.png",
    "expired_menufull": "poc/out/dbg/menu_open_full.png",
    "expired_m_before": "poc/out/dbg/m_before.png",
    "expired_bag_m":    "poc/out/dbg/bag_m.png",
    "expired_bag_b":    "poc/out/dbg/bag_b.png",
}

OUT = Path("closers-maa/tests/screens/Common")
PANEL_ROI = (372, 923, 195, 535)   # x0, x1, y0, y1 in 1280x720 base


def load_base(path: str) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img)[..., ::-1]      # BGR
    return center_pad_16_9(arr)


def panel_bgr(img: np.ndarray) -> tuple[float, float, float]:
    x0, x1, y0, y1 = PANEL_ROI
    a = img[y0:y1, x0:x1, :3].astype(np.float32)
    b, g, r = a[..., 0].mean(), a[..., 1].mean(), a[..., 2].mean()
    return float(r), float(g), float(b)


def is_menu_open(img: np.ndarray) -> tuple[bool, tuple[float, float, float]]:
    """菜单打开 = 面板区域是深蓝：蓝远高于红，且整体偏暗。"""
    r, g, b = panel_bgr(img)
    return (b > r * 2.5 and b > 40 and g < b * 0.85), (r, g, b)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("town__*.png"):
        old.unlink()

    counts = {"open": 0, "closed": 0}
    rows = []
    for name, path in SRC.items():
        p = Path(path)
        if not p.exists():
            print(f"MISSING {path}")
            continue
        img = load_base(path)
        opened, rgb = is_menu_open(img)
        tag = "quickmenu_open" if opened else "normal"
        counts["open" if opened else "closed"] += 1
        dst = OUT / f"town_{counts['open' if opened else 'closed']:02d}__{tag}.png"
        Image.fromarray(img[..., ::-1]).save(dst)
        rows.append((name, tag, rgb, dst.name))
        print(f"{name:20} {tag:15} rgb=({rgb[0]:.1f},{rgb[1]:.1f},{rgb[2]:.1f}) -> {dst.name}")

    print(f"\nopen={counts['open']} closed={counts['closed']}")


if __name__ == "__main__":
    main()
