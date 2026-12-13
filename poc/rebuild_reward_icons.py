"""按「规范名字」重建奖励图标库。

采集时文件名直接用了 OCR 出来的原始名字，于是同一张图会存成好几份
（「原始芯片.png」和「当前原始芯片.png」其实是同一张）。这个脚本：

1. 读 `poc/wavegate_rewards_by_color.json`（已经清洗合并过的规范名字）
2. 用 `collect_rewards.clean_name` 把现有文件名也清洗一遍
3. 名字能对上的 → 改名成 `{颜色}_{规范名}.png`；对不上的 → 删掉
4. 同一个规范名有多张图的，只留文件最大的那张

    python poc/rebuild_reward_icons.py --dry-run
    python poc/rebuild_reward_icons.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_rewards import clean_name  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
ICON_DIR = WORKSPACE / "poc" / "assets" / "reward_icons"
TIERS = WORKSPACE / "poc" / "wavegate_rewards_by_color.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    tiers = json.loads(TIERS.read_text(encoding="utf-8"))
    canonical: set[tuple[str, str]] = set()
    for color, items in tiers.items():
        if color.startswith("_") or not isinstance(items, list):
            continue
        for it in items:
            if it.get("name"):
                canonical.add((color, it["name"]))

    if not canonical:
        print("没有规范名字，先跑 collect_rewards.py")
        return 1

    files = sorted(ICON_DIR.glob("*.png"))
    keep: dict[tuple[str, str], Path] = {}
    orphan: list[Path] = []
    for p in files:
        stem = p.stem
        color, _, raw = stem.partition("_")
        if not raw:
            orphan.append(p)
            continue
        name = clean_name(raw) or raw
        key = (color, name)
        if key not in canonical:
            orphan.append(p)
            continue
        # 同名多张：留文件大的（通常更完整）
        if key not in keep or p.stat().st_size > keep[key].stat().st_size:
            if key in keep:
                orphan.append(keep[key])
            keep[key] = p
        else:
            orphan.append(p)

    print(f"规范化后保留 {len(keep)} 张，清理 {len(orphan)} 张")
    for (color, name), p in sorted(keep.items()):
        want = ICON_DIR / f"{color}_{name}.png"
        if p != want:
            print(f"  改名 {p.name} -> {want.name}")
            if not args.dry_run:
                p.rename(want)
    for p in orphan:
        print(f"  删除 {p.name}")
        if not args.dry_run:
            p.unlink()

    if not args.dry_run:
        left = len(list(ICON_DIR.glob("*.png")))
        print(f"\n清理完成，库里现在 {left} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
