"""把参考总表（`poc/reward_catalog.json`）并进采集结果里，补全没见过的奖励。

## 为什么需要

网上那张总表把 6 个颜色档的**全部奖励名字**都列出来了，OCR 能读出来。
但它的图标跟游戏里的不是同一套渲染（实测匹配只有 0.29~0.59），**不能当识别模板**。

所以：
- **名字**：并进来，界面上能勾选（虽然还没见过）
- **图标**：只有真正在游戏里采到的才有；没见过的先空着，等以后采到自动补上

顺带修几个 OCR 认错的名字（用户 2026-12-12 更正）：
    马列克水品 → 马列克水晶
    宠物核心级 → 宠物核心

    python poc/merge_catalog.py --dry-run
    python poc/merge_catalog.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
TIERS = WORKSPACE / "poc" / "wavegate_rewards_by_color.json"
CATALOG = WORKSPACE / "poc" / "reward_catalog.json"

#: OCR / 采集认错的名字 → 正确写法（用户确认过的）
RENAME = {
    "马列克水品": "马列克水晶",
    "宠物核心级": "宠物核心",
    "强化精类型变更工具": "强化槽类型变更工具",
    "PHA成长激活剂": "PNA成长激活剂",
    "彩虹次元精": "彩虹次元精髓",
}

COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    tiers = json.loads(TIERS.read_text(encoding="utf-8"))
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))

    # 1) 修名字
    for color in COLORS:
        for it in tiers.get(color, []):
            it["name"] = RENAME.get(it["name"], it["name"])

    # 2) 合并相同名字（修完名字可能出现重名）
    for color in COLORS:
        items = tiers.get(color) or []
        merged: dict[str, dict] = {}
        for it in items:
            key = it["name"]
            if key in merged:
                merged[key]["count"] += it.get("count", 0)
                if not merged[key].get("icon"):
                    merged[key]["icon"] = it.get("icon", "")
                if merged[key].get("qty") is None:
                    merged[key]["qty"] = it.get("qty")
            else:
                merged[key] = dict(it)
        tiers[color] = sorted(merged.values(), key=lambda d: -d.get("count", 0))

    # 3) 用参考表的规范名字对齐采集结果
    #    采集时 OCR 常把名字吃掉一个字（「原始芯片箱」→「原始芯片」），
    #    参考表是玩家整理的、名字更完整，所以以它为准做「前缀匹配」。
    renamed = 0
    for color in COLORS:
        cats = [str(r.get("name", "")).strip() for r in (catalog.get(color) or [])]
        for it in tiers.get(color, []):
            name = it["name"]
            if name in cats:
                continue
            cand = [c for c in cats if c.startswith(name) or name.startswith(c)]
            if len(cand) == 1:
                it["name"] = cand[0]
                renamed += 1
    print(f"按参考表纠正 {renamed} 个名字")

    # 4) 补进参考表里有、但我们没采到的
    added = 0
    for color in COLORS:
        items = tiers.setdefault(color, [])
        have = {it["name"] for it in items}
        for row in (catalog.get(color) or []):
            name = RENAME.get(str(row.get("name", "")).strip(), str(row.get("name", "")).strip())
            if not name or name in have:
                continue
            items.append({"name": name, "count": 0, "qty": row.get("qty"), "icon": ""})
            have.add(name)
            added += 1

    print(f"新增 {added} 条（来自参考总表）")
    for color in COLORS:
        items = tiers.get(color) or []
        seen = sum(1 for it in items if it.get("icon"))
        print(f"  {color:<8} {len(items)} 种（其中 {seen} 种已经有游戏内截图）")

    if args.dry_run:
        return 0
    TIERS.write_text(json.dumps(tiers, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    print("已写入", TIERS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
