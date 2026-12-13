"""以「参考总表」为准，重建奖励目录。

用户 2026-12-12：**以那张总表为准，它比我们采的全**。

所以最终的目录结构是：
- 每个颜色档的**条目和顺序**取自 `poc/reward_catalog.json`（人工整理的那份）
- 每条能跟我们采到的图标对上（名字相同或互为前缀）→ 带上图标和数量
- 对不上的 → 图标留空（界面上显示成「未采集」），等以后在游戏里刷到自动补

输出写回 `poc/wavegate_rewards_by_color.json`（界面和筛选都读它）。

    python poc/sync_with_catalog.py --dry-run
    python poc/sync_with_catalog.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
TIERS = WORKSPACE / "poc" / "wavegate_rewards_by_color.json"
CATALOG = WORKSPACE / "poc" / "reward_catalog.json"
COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")


def find_match(cat_name: str, collected: list[dict]) -> dict | None:
    """在采集结果里找同一个道具。

    优先精确，其次前缀，最后按相似度（OCR 常把「试做型」读成「试验型」这种）。
    """
    for it in collected:
        if it["name"] == cat_name:
            return it
    for it in collected:
        n = it["name"]
        if (cat_name.startswith(n) or n.startswith(cat_name)) and abs(len(n) - len(cat_name)) <= 3:
            return it
    import difflib
    best, best_ratio = None, 0.0
    for it in collected:
        r = difflib.SequenceMatcher(None, cat_name, it["name"]).ratio()
        if r > best_ratio:
            best, best_ratio = it, r
    # 0.75 以上才认（「试做型觉醒材料胶囊」vs「试验型觉醒材料胶囊」= 0.9）
    return best if best_ratio >= 0.75 else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    tiers = json.loads(TIERS.read_text(encoding="utf-8"))
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    meta = tiers.get("_meta", {})

    out: dict = {"_meta": meta}
    for color in COLORS:
        entries = catalog.get(color) or []
        collected = tiers.get(color) or []
        rows = []
        for e in entries:
            name = str(e.get("name") or "").strip()
            if not name:
                continue
            hit = find_match(name, collected)
            rows.append({
                "name": name,
                "count": int(hit.get("count", 0)) if hit else 0,
                "qty": e.get("qty") if e.get("qty") is not None else (hit or {}).get("qty"),
                "icon": (hit or {}).get("icon", ""),
            })
        out[color] = rows

    total = 0
    for color in COLORS:
        rows = out[color]
        have_icon = sum(1 for r in rows if r["icon"])
        total += len(rows)
        print(f"  {color:<8} {len(rows):>2} 种（{have_icon} 个有游戏内截图）")
    print(f"合计 {total} 条")

    if args.dry_run:
        return 0
    TIERS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已写入", TIERS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
