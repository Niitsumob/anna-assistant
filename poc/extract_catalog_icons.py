"""从参考总图里切出每个奖励的图标（按内容找，不靠坐标推算）。

之前的教训：按「标签上方 N 像素」硬推坐标，裁出来不是标题就是数量数字 ——
因为格子里图标在**左边**、名字在下面、右边还有个库存大数字，位置因行而异。
所以改成：在标签上方一带里，找**颜色最丰富的那块**当图标。

    python poc/extract_catalog_icons.py --dry-run
    python poc/extract_catalog_icons.py
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
SRC = WORKSPACE / "poc" / "out" / "reward_catalog_ref.png"
OUT_DIR = WORKSPACE / "poc" / "assets" / "catalog_icons"
BOXES = WORKSPACE / "poc" / "reward_catalog_boxes.json"
#: 标签的原始位置（`dump_catalog_labels.py` 导出的，带 x0/y0/x1/y1）
LABELS = WORKSPACE / "poc" / "reward_catalog_labels.json"

SECTIONS = [("蓝门", "blue"), ("绿门", "green"), ("黄门", "yellow"),
            ("橙门", "red"), ("紫门", "purple"), ("彩门", "rainbow")]
LABEL_RE = re.compile(r"^(?P<name>.+?)\s*[xX×]\s*(?P<qty>\d+)\s*$")


def find_icon_region(band: np.ndarray) -> tuple[int, int, int, int] | None:
    """在一片区域里找图标的框：取「高饱和 + 有结构」的最大连通块。"""
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    sat = hsv[..., 1]
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    # 有颜色 或 有明显明暗层次 才算图标内容（纯黑底和纯色标题条都会被排掉）
    mask = ((sat > 70) | (gray > 150)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(mask, 8)
    best = None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < 26 or h < 26 or w > 130 or h > 130:
            continue
        if area < 500:
            continue
        ratio = w / float(h)
        if not (0.55 <= ratio <= 1.8):
            continue
        score = area
        if best is None or score > best[0]:
            best = (score, int(x), int(y), int(w), int(h))
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    img = cv2.imdecode(np.fromfile(str(SRC), np.uint8), cv2.IMREAD_COLOR)
    rows = json.loads(LABELS.read_text(encoding="utf-8"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    made = 0
    for r in rows:
        # 标签在 (x0, y0)；图标在它**左上方**那一带
        lx, ly = int(r["x0"]), int(r["y0"])
        bx0, by0 = max(0, lx - 55), max(0, ly - 95)
        band = img[by0:max(by0 + 10, ly - 1), bx0:min(img.shape[1], lx + 70)]
        if band.size == 0:
            continue
        box = find_icon_region(band)
        if box is None:
            print(f"  没找到图标: {r['name']}")
            continue
        bx, by, bw, bh = box
        icon = band[by:by + bh, bx:bx + bw]
        if icon.size == 0:
            continue
        made += 1
        if not args.dry_run:
            safe = "".join(ch for ch in r["name"] if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
            ok, buf = cv2.imencode(".png", icon)
            if ok:
                buf.tofile(str(OUT_DIR / f"{r['color']}_{safe}.png"))
    print(f"切出 {made} / {len(rows)} 个图标 -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
