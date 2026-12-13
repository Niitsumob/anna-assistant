"""把网上找的那张「全部颜色 × 全部奖励」总表，转成我们的奖励目录。

## 为什么用这个

那张图上每个奖励下面都写着**中文名 + 数量**（`原始芯片箱x10`、`试验型觉醒材料胶囊x30`…），
而且按颜色分好了区块（蓝门/绿门/黄门/橙门/紫门/彩门）。OCR 一遍就能得到完整目录，
比在游戏里一个个刷快得多。

## 做法

1. OCR 整张图，拿到每一行文字和位置
2. 文字里带 `x数字` 的算一个奖励标签
3. 标签**正上方**那一块就是图标，裁下来
4. 输出 `poc/reward_catalog.json`：{颜色: [{name, qty, icon}]}

颜色靠区块标题定位：图上写着「蓝门」「绿门」「黄门」「橙门」「紫门」「彩门」。

    python poc/parse_reward_catalog.py --dry-run
    python poc/parse_reward_catalog.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
SRC = WORKSPACE / "poc" / "out" / "reward_catalog_ref.png"
OUT_JSON = WORKSPACE / "poc" / "reward_catalog.json"
OUT_ICONS = WORKSPACE / "poc" / "assets" / "catalog_icons"

#: 区块标题 → 颜色
SECTIONS = [("蓝门", "blue"), ("绿门", "green"), ("黄门", "yellow"),
            ("橙门", "red"), ("紫门", "purple"), ("彩门", "rainbow")]

#: 标签形如「原始芯片箱x10」
LABEL_RE = re.compile(r"^(?P<name>.+?)\s*[xX×]\s*(?P<qty>\d+)\s*$")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    img = cv2.imdecode(np.fromfile(str(SRC), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        print("读不到", SRC)
        return 1
    print("图片", img.shape)

    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    results, _ = ocr(img)
    print("OCR 行数:", len(results or []))

    # 1) 先找区块标题的位置（记录 x，因为图是两列布局：左边 蓝绿黄，中间 橙紫彩）
    sections: list[tuple[int, int, str]] = []      # (y, x, color)
    labels: list[dict] = []
    for box, text, score in (results or []):
        if not text or score is None or score < 0.5:
            continue
        t = text.strip().replace(" ", "")
        for key, color in SECTIONS:
            if key in t and len(t) <= 6:
                sections.append((int(min(p[1] for p in box)),
                                 int(min(p[0] for p in box)), color))
        m = LABEL_RE.match(t)
        if m:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            labels.append({"name": m.group("name").strip(),
                           "qty": int(m.group("qty")),
                           "x0": int(min(xs)), "y0": int(min(ys)),
                           "x1": int(max(xs)), "y1": int(max(ys))})
    sections.sort()
    print("区块:", sections)
    print("奖励标签:", len(labels))

    # 图上分三列：左列 蓝/绿/黄，中列 橙/彩，右列 紫。
    # 光按「最近的标题」会把橙门右边的格子判给紫门，所以先定列、再在列内找标题。
    def column_of(x: int) -> int:
        xs = sorted({sx for _sy, sx, _c in sections})
        best, bestd = 0, 10 ** 9
        for i, sx in enumerate(xs):
            d = abs(x - sx)
            if d < bestd:
                best, bestd = i, d
        return best

    col_of_section = {color: column_of(sx) for _sy, sx, color in sections}

    def color_at(y: int, x: int) -> str:
        col = column_of(x)
        best, bestd = "?", 10 ** 9
        for sy, sx, color in sections:
            if col_of_section.get(color) != col:
                continue
            if sy > y + 20:
                continue
            d = y - sy
            if d < bestd:
                best, bestd = color, d
        return best

    rows = []
    for lb in labels:
        color = color_at(lb["y0"], lb["x0"])
        rows.append({**lb, "color": color})
    for r in rows[:10]:
        print(f"  {r['color']:<8} {r['name']} x{r['qty']} @({r['x0']},{r['y0']})")

    if args.dry_run:
        return 0
    OUT_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print("已写入", OUT_JSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
