"""角色头像模板回归验证：把面板截图逐行跑一遍，看是不是都认成预期的角色。

用法：
    python poc/verify_templates.py            # 用 poc/panel_map.json
    python poc/verify_templates.py <映射文件>

判定「认对」用的是**运行时同一条路径**（char_detect.identify_row，pad=4），
并且复用 panel_status.scan() 的规则：高亮行阈值放宽到 0.68。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from image_io import read_image
import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "poc"))
import char_detect as CD  # noqa: E402

OUT = ROOT / "poc" / "out"
HIGHLIGHT_THRESHOLD = 0.68


def expect_map(mapping: dict) -> dict:
    """{名字: [[页, 行], ...]} -> {(页, 行): 名字}"""
    return {(p, r): name for name, locs in mapping.items() for p, r in locs}


def main() -> int:
    map_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "poc" / "panel_map.json"
    mapping = json.loads(map_path.read_text(encoding="utf-8"))
    expect = expect_map(mapping)

    per_page = {}
    for p, r in expect:
        per_page.setdefault(p, []).append(r)

    total = ok = 0
    worst = (9.0, None)
    lines = []
    for page in sorted(per_page):
        shot = OUT / f"page{page}.png"
        if not shot.exists():
            lines.append(f"page{page}: 缺截图 {shot}")
            continue
        frame = CD.normalize(read_image(str(shot)))
        cur = CD.current_row(frame)
        for r in sorted(per_page[page]):
            row = r - 1
            thr = HIGHLIGHT_THRESHOLD if row == cur else None
            got, score = CD.identify_patch(CD.row_portrait(frame, row, pad=8),
                                           None, threshold=thr)
            want = expect[(page, r)]
            total += 1
            hit = got == want
            ok += hit
            if score < worst[0]:
                worst = (score, f"P{page}R{r}")
            lines.append(f"  {'OK ' if hit else '!! '}P{page}R{r:<2} "
                         f"期望 {want:<4} 得到 {str(got):<4} {score:.3f}"
                         f"{'  <- 高亮行' if row == cur else ''}")

    print(f"{map_path.name}: {ok}/{total} 认对，最低分 {worst[0]:.3f}（{worst[1]}）")

    # 映射表里故意没收的干净行之外，把整页也扫一遍，防止漏行/误判
    print("\n整页扫描（含未进映射表的行）：")
    unmapped, unknown = [], []
    for page in sorted(per_page):
        shot = OUT / f"page{page}.png"
        if not shot.exists():
            continue
        frame = CD.normalize(read_image(str(shot)))
        cur = CD.current_row(frame)
        n = 4 if page == 4 else 12
        cells = []
        for row in range(n):
            thr = HIGHLIGHT_THRESHOLD if row == cur else None
            got, score = CD.identify_patch(CD.row_portrait(frame, row, pad=8),
                                           None, threshold=thr)
            tag = expect.get((page, row + 1))
            cells.append(f"R{row + 1}:{got or '??'}")
            if tag is None:
                unmapped.append((page, row + 1, got, score))
            elif got is None:
                unknown.append((page, row + 1, tag))
        print(f"  page{page}  " + " ".join(cells))

    if unmapped:
        print("\n  未进映射表、但也认出来了的行（只用于验证，不参与建模板）：")
        for page, row, got, score in unmapped:
            print(f"    P{page}R{row:<2} -> {got} {score:.3f}")
    if unknown:
        print("\n  !! 映射表里有、但认不出来的行：")
        for page, row, tag in unknown:
            print(f"    P{page}R{row} 期望 {tag}")

    if ok != total or unknown:
        print("\n" + "\n".join(lines))
        return 1
    return 0
    if ok != total:
        print("\n".join(lines))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
