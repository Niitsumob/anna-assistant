"""按「面板截图 + 行号表」批量生成角色头像模板（多行同角色取中位数，抗动画抖动）。

与 build_char_templates.py 的区别：
  - 支持一个角色对应多页多行，把这些行对齐后取像素中位数做模板
  - 几何按实测值（头像 x=28, 首行 y=177, 行距 38.5），不是写死的 39

用法：
    python poc/build_from_pages.py poc/out/panel_map.json

映射文件格式：
    {"角色名": [[页号, 行号], ...], ...}    # 页号 1..4，行号 1..12
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from image_io import read_image
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "poc"))
import char_detect as CD  # noqa: E402

OUT = ROOT / "poc" / "out"
PX, PY0, PITCH, PW, PH = 28, 177.0, 38.5, 36, 33


def frame_of(page: int):
    return CD.normalize(read_image(str(OUT / f"page{page}.png")))


def patch(frame, row: int, pad: int = 0):
    """row 是 1-based。"""
    y = int(round(PY0 + PITCH * (row - 1)))
    return frame[y - pad:y + PH + pad, PX - pad:PX + PW + pad]


def align_to(ref, cand, max_shift: int = 3):
    """把 cand 平移对齐到 ref，返回 (dx, dy, score)。"""
    g_ref = cv2.cvtColor(np.ascontiguousarray(ref), cv2.COLOR_BGR2GRAY)
    g_c = cv2.cvtColor(np.ascontiguousarray(cand), cv2.COLOR_BGR2GRAY)
    best = (-1.0, 0, 0)
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            h, w = g_ref.shape
            y0, y1 = max(0, dy), min(h, h + dy)
            x0, x1 = max(0, dx), min(w, w + dx)
            a = g_ref[y0:y1, x0:x1]
            b = g_c[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
            if a.shape != b.shape or a.size == 0:
                continue
            s = float(cv2.matchTemplate(b, a, cv2.TM_CCOEFF_NORMED).max())
            if s > best[0]:
                best = (s, dx, dy)
    return best


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    mapping = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))

    frames = {p: frame_of(p) for p in (1, 2, 3, 4)}
    made = []
    for name, locs in mapping.items():
        ps = [patch(frames[p], r) for p, r in locs]
        ps = [p for p in ps if p.shape[:2] == (PH, PW)]
        if not ps:
            print(f"  {name}: 裁不到")
            continue
        ref = ps[0]
        stack = [ref]
        for cand in ps[1:]:
            s, dx, dy = align_to(ref, cand)
            if s < 0.5:
                print(f"  {name}: 有一行对不齐（{s:.2f}），只用其它行")
                continue
            M = np.float32([[1, 0, -dx], [0, 1, -dy]])
            stack.append(cv2.warpAffine(cand, M, (PW, PH)))
        tpl = np.median(np.stack(stack), axis=0).astype(np.uint8)
        path = CD.save_template(name, tpl)
        made.append(name)
        print(f"  {name:<6} {len(stack)}/{len(ps)} 行 -> {path.name if path else '失败'}")
    print(f"\n生成 {len(made)} 个模板，现有 {len(CD.list_templates())} 个：{CD.list_templates()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
