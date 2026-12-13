"""清洗采集到的「颜色 → 奖励」表：去掉 OCR 粘进来的杂字、合并同一道具的多种写法。

采集时提示框里常混着别的数字（比如「装备等级280」），OCR 会把 280 粘到名字尾巴上，
于是「彩旺次元精髓」和「彩旺次元精髓280」变成了两条。这个脚本负责合并。

    python poc/clean_reward_tiers.py            # 就地清洗并打印结果
    python poc/clean_reward_tiers.py --dry-run  # 只看
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "wavegate_rewards_by_color.json"

#: 名字末尾可能粘上的数字（来自「装备等级280」这类相邻文字）
TRAIL_DIGITS = re.compile(r"(\d{2,4})$")
#: 括号里的等级信息，例如「灿烂重铸零件（Lv.95100）」
BRACKET = re.compile(r"[（(][^）)]*[）)]\s*$")


def canon(name: str) -> str:
    """把一个名字归一化成规范写法。"""
    t = name.strip()
    t = BRACKET.sub("", t).strip()
    t = TRAIL_DIGITS.sub("", t).strip()
    return t or name.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--file", default=str(TARGET))
    args = ap.parse_args()

    path = Path(args.file)
    if not path.exists():
        print("没有采集结果:", path)
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))

    out = {}
    merged = 0
    for color, rewards in data.items():
        if color.startswith("_"):
            continue
        acc: dict[str, int] = {}
        for name, count in rewards.items():
            c = canon(name)
            if c != name:
                merged += 1
            acc[c] = acc.get(c, 0) + int(count)
        out[color] = dict(sorted(acc.items(), key=lambda kv: -kv[1]))

    print(f"清洗完成：合并 {merged} 条重复写法")
    for color, rewards in out.items():
        total = sum(rewards.values())
        print(f"\n{color}（{len(rewards)} 种，{total} 次）：")
        for name, cnt in rewards.items():
            print(f"  {cnt:>3}× {name}")

    if args.dry_run:
        return 0
    data = {"_meta": data.get("_meta", {}), **out}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    print(f"\n已写回 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
