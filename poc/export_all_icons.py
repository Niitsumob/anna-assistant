"""把客户端里**所有「图标尺寸」的 PNG** 导出来，建一份完整图标库。

为什么（2026-12-12）：
    波动门奖励里那个「普通D重铸零件：装备」的图标，按名字搜不到、按颜色搜不到、
    按形状也搜不到 —— 说明它的资源名我们根本猜不到。那就别再猜了：
    把 9 万个 PNG 里尺寸像图标的（24~256 px）全导出来，之后按图搜图。

用法：
    python poc/export_all_icons.py                # 全量导出（可中断，重跑会跳过已导出的）
    python poc/export_all_icons.py --max 500      # 只导 500 个（试跑）
    python poc/export_all_icons.py --out D:/icons # 换目录

输出：`poc\assets\extracted\all_icons\<原名>.PNG`，外加一份 `manifest.jsonl`
（每行：文件名 / 宽 / 高 / 字节数 / 包内路径 / 索引号）。

尺寸从 PNG 头里读（IHDR 在固定的 16..24 字节），不用整张解码，快很多。
"""

from __future__ import annotations

import argparse
import json
import sys
import zlib
from pathlib import Path

CMF_INDEX = Path(r"C:\DSH\cmfwork\index_v2.jsonl")
OUT_DEFAULT = Path(__file__).resolve().parent / "assets" / "extracted" / "all_icons"
MIN_PX, MAX_PX = 24, 256


def png_size(data: bytes):
    """从 PNG 的 IHDR 读宽高。不是合法 PNG 返回 None。"""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--max", type=int, default=0, help="最多导出多少个（0 = 不限）")
    ap.add_argument("--min-px", type=int, default=MIN_PX)
    ap.add_argument("--max-px", type=int, default=MAX_PX)
    args = ap.parse_args()

    sys.path.insert(0, r"C:\DSH\cmfwork")
    from extract import extract, load_rows

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "manifest.jsonl"

    rows = load_rows(str(CMF_INDEX))
    # 同一个名字可能出现在多个包里（旧版本/新版本），取未压缩尺寸最大的那个
    best: dict[str, tuple] = {}
    for r in rows:
        nm, path, idx, u, c, o, fl = r
        if not nm.upper().endswith(".PNG"):
            continue
        key = nm.upper()
        if key not in best or u > best[key][3]:
            best[key] = r
    print(f"索引里 PNG 共 {len(best)} 个（去重后）", flush=True)

    made = skipped = bad = 0
    with open(manifest, "a", encoding="utf-8") as mf:
        for i, (key, r) in enumerate(best.items(), 1):
            nm, path, idx, u, c, o, fl = r
            dst = out / key
            if dst.exists():
                skipped += 1
                continue
            try:
                data = extract(path, o, u, c, fl)
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            if not data:
                bad += 1
                continue
            wh = png_size(data)
            if wh is None:
                bad += 1
                continue
            w, h = wh
            if not (args.min_px <= w <= args.max_px and args.min_px <= h <= args.max_px):
                continue
            try:
                dst.write_bytes(data)
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            mf.write(json.dumps({"name": key, "w": w, "h": h, "bytes": len(data),
                                 "cmf": path, "idx": idx, "u": u},
                                ensure_ascii=False) + "\n")
            made += 1
            if made % 500 == 0:
                mf.flush()
                print(f"  已导出 {made}（跳过 {skipped}，失败 {bad}，进度 {i}/{len(best)}）",
                      flush=True)
            if args.max and made >= args.max:
                break

    print(f"\n完成：导出 {made}，跳过 {skipped}，失败 {bad}")
    print(f"目录：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
