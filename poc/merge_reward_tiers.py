"""把采集结果按新规则重新归一化、合并重复项。

采集过程中 OCR 会把提示框上方那行「当前超能装备等级280」串进来，导致
「原始芯片」和「当前原始芯片」被记成两条；末尾的「280」也会粘上来。
这个脚本用 `collect_rewards.clean_name` 重新过一遍，把重复项合并、数量取票数最多的。

    python poc/merge_reward_tiers.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_rewards import clean_name  # noqa: E402

TARGET = Path(__file__).resolve().parent / "wavegate_rewards_by_color.json"


def main() -> int:
    data = json.loads(TARGET.read_text(encoding="utf-8"))
    meta = data.get("_meta", {})
    out: dict[str, list[dict]] = {}
    changed = 0

    for color, items in data.items():
        if color.startswith("_") or not isinstance(items, list):
            continue
        acc: dict[str, dict] = {}
        for it in items:
            raw = it.get("name", "")
            name = clean_name(raw) or raw
            if name != raw:
                changed += 1
            slot = acc.setdefault(name, {"name": name, "count": 0,
                                         "qty_votes": Counter(), "icon": ""})
            slot["count"] += int(it.get("count", 0))
            if it.get("qty"):
                slot["qty_votes"][int(it["qty"])] += int(it.get("count", 1))
            if not slot["icon"] and it.get("icon"):
                slot["icon"] = it["icon"]
        merged = []
        for name, slot in acc.items():
            votes = slot["qty_votes"]
            qty = votes.most_common(1)[0][0] if votes else None
            merged.append({"name": name, "count": slot["count"],
                           "qty": qty, "icon": slot["icon"]})

        # OCR 有时会把名字吞掉最后一个字（「彩虹次元精」vs「彩虹次元精髓」），
        # 或者认错一个字母（「PNA成长激活剂」vs「PHA成长激活剂」）。
        # 规则：短的是长的前缀（长度差 ≤2），或者长度相同只差一个字符
        #       → 并到出现次数多的那条里。
        merged.sort(key=lambda d: -d["count"])
        final: list[dict] = []
        for it in merged:
            host = None
            for f in final:
                a, b = f["name"], it["name"]
                if len(a) > len(b):
                    a, b = b, a
                same_prefix = b.startswith(a) and len(b) - len(a) <= 2
                one_diff = (len(a) == len(b)
                            and sum(1 for x, y in zip(a, b) if x != y) == 1)
                if same_prefix or one_diff:
                    host = f
                    break
            if host is None:
                final.append(dict(it))
            else:
                host["count"] += it["count"]
                if host["qty"] is None:
                    host["qty"] = it["qty"]
                if not host["icon"]:
                    host["icon"] = it["icon"]
        merged = sorted(final, key=lambda d: -d["count"])
        out[color] = merged

    print(f"重命名/合并 {changed} 条")
    for color in ("blue", "green", "yellow", "red", "purple", "rainbow"):
        items = out.get(color)
        print(f"\n{color}：", "（没采到）" if not items else f"{len(items)} 种")
        for it in (items or []):
            q = f"×{it['qty']}" if it["qty"] else "×?"
            print(f"  {it['count']:>3}次  {it['name']}{q}")

    TARGET.write_text(json.dumps({"_meta": meta, **out}, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print(f"\n已写回 {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
