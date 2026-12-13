"""从参考总图里把 47 个奖励图标切出来，做成识别模板库。

## 为什么要这么做（用户 2026-12-12）

> 「你使用的是视频里的那些截图做基准来识图的吗 不要用成我们自己的了
>   我们自己的缺太多东西了 不全」

对。之前识图用的是我们自己在游戏里采的 26 张，缺了 20 多个（紫/彩几乎全缺）。
现在改成**以参考总图为准**：图上有 6 个颜色档、47 个奖励，一个不缺。

之前验证过：把参考图的图标跟游戏内截图比，**去边框 + 灰度归一 + 平移搜索**能到 0.943，
所以参考图完全能当模板用。

## 做法

1. OCR 参考图，拿到每个「名字 x数量」标签的位置
2. 标签**正上方**切一块正方形 = 图标
3. 统一预处理（去边框 → 64×64 → 灰度均值方差归一）存成模板

    python poc/build_catalog_templates.py --dry-run
    python poc/build_catalog_templates.py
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
OUT_DIR = WORKSPACE / "poc" / "assets" / "catalog_icons"
OUT_BOXES = WORKSPACE / "poc" / "reward_catalog_boxes.json"

SECTIONS = [("蓝门", "blue"), ("绿门", "green"), ("黄门", "yellow"),
            ("橙门", "red"), ("紫门", "purple"), ("彩门", "rainbow")]
LABEL_RE = re.compile(r"^(?P<name>.+?)\s*[xX×]\s*(?P<qty>\d+)\s*$")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    img = cv2.imdecode(np.fromfile(str(SRC), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        print("读不到参考图", SRC)
        return 1
    H, W = img.shape[:2]

    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    results, _ = ocr(img)

    sections: list[tuple[int, int, str]] = []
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

    def column_of(x: int) -> int:
        xs = sorted({sx for _sy, sx, _c in sections})
        best, bestd = 0, 10 ** 9
        for i, sx in enumerate(xs):
            d = abs(x - sx)
            if d < bestd:
                best, bestd = i, d
        return best

    col_of_section = {c: column_of(sx) for _sy, sx, c in sections}

    def color_at(y: int, x: int) -> str:
        col = column_of(x)
        best, bestd = "?", 10 ** 9
        for sy, sx, color in sections:
            if col_of_section.get(color) != col or sy > y + 20:
                continue
            d = y - sy
            if d < bestd:
                best, bestd = color, d
        return best

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for lb in labels:
        color = color_at(lb["y0"], lb["x0"])
        if color == "?":
            # 列判断失败时退回「最近的区块标题」，别把 ? 写进文件名
            best, bestd = "?", 10 ** 9
            for sy, _sx, c in sections:
                if sy <= lb["y0"] + 20 and lb["y0"] - sy < bestd:
                    best, bestd = c, lb["y0"] - sy
            color = best
        if color == "?":
            continue
        cx = (lb["x0"] + lb["x1"]) // 2
        # 图标在标签正上方。格子高约 70px（含图标 + 下面那行名字），
        # 取 92 会把上一行的文字也圈进来（踩过），所以按 70 取。
        side = 70
        x0 = max(0, cx - side // 2)
        y0 = max(0, lb["y0"] - side - 2)
        crop = img[y0:y0 + side, x0:x0 + side]
        if crop.shape[0] < 40 or crop.shape[1] < 40:
            continue
        rows.append({"color": color, "name": lb["name"], "qty": lb["qty"],
                     "box": [x0, y0, side, side]})
        if not args.dry_run:
            safe = "".join(ch for ch in lb["name"] if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
            fname = f"{color}_{safe}.png"
            ok, buf = cv2.imencode(".png", crop)
            if ok:
                buf.tofile(str(OUT_DIR / fname))

    print(f"切出 {len(rows)} 个图标 -> {OUT_DIR}")
    for r in rows[:8]:
        print(f"  {r['color']:<8} {r['name']}")

    if not args.dry_run:
        OUT_BOXES.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print("位置清单:", OUT_BOXES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
