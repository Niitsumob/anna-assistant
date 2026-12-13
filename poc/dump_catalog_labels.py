"""OCR 参考总图，把每个「名字 x数量」标签的**原始位置**导出来。

输出 `poc/reward_catalog_labels.json`：
    [{"color":"blue","name":"原始芯片箱","qty":10,"x0":..,"y0":..,"x1":..,"y1":..}, ...]

（`reward_catalog_boxes.json` 存的是算过的裁剪框，不是标签位置，别混用。）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
SRC = WORKSPACE / "poc" / "out" / "reward_catalog_ref.png"
OUT = WORKSPACE / "poc" / "reward_catalog_labels.json"

SECTIONS = [("蓝门", "blue"), ("绿门", "green"), ("黄门", "yellow"),
            ("橙门", "red"), ("紫门", "purple"), ("彩门", "rainbow")]
LABEL_RE = re.compile(r"^(?P<name>.+?)\s*[xX×]\s*(?P<qty>\d+)\s*$")


def main() -> int:
    img = cv2.imdecode(np.fromfile(str(SRC), np.uint8), cv2.IMREAD_COLOR)
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    results, _ = ocr(img)

    sections = []
    labels = []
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
            labels.append({"name": m.group("name").strip(), "qty": int(m.group("qty")),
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

    col_of = {c: column_of(sx) for _sy, sx, c in sections}

    def color_at(y: int, x: int) -> str:
        col = column_of(x)
        best, bestd = "?", 10 ** 9
        for sy, sx, c in sections:
            if col_of.get(c) != col or sy > y + 20:
                continue
            d = y - sy
            if d < bestd:
                best, bestd = c, d
        return best

    for lb in labels:
        lb["color"] = color_at(lb["y0"], lb["x0"])
        if lb["color"] == "?":
            best, bestd = "blue", 10 ** 9
            for sy, _sx, c in sections:
                if sy <= lb["y0"] + 20 and lb["y0"] - sy < bestd:
                    best, bestd = c, lb["y0"] - sy
            lb["color"] = best

    OUT.write_text(json.dumps(labels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"导出 {len(labels)} 个标签 -> {OUT}")
    for lb in labels[:5]:
        print(f"  {lb['color']:<8} {lb['name']} x{lb['qty']} @({lb['x0']},{lb['y0']})-({lb['x1']},{lb['y1']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
