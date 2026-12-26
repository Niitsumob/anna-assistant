"""读 `实测/记录/` 下的实测记录，对照 `实测/用例/` 检查格式，并列出所有不是「通过」的检查点。

用法：
    python tools/check_records.py            文字汇总
    python tools/check_records.py --json     机器可读
    python tools/check_records.py --root 别的目录

格式有错时退出码为 1。记录里有失败不算格式错误，退出码仍为 0。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.records import load_records, summarize  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / "实测"

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查并汇总实测记录")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    records = load_records(args.root)
    summary = summarize(records)
    if args.json:
        payload = dict(summary, 记录=[asdict(r) for r in records])
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"共 {summary['记录数']} 份记录")
        for item in summary["格式错误"]:
            print(f"\n[格式] {item['记录']}")
            for error in item["错误"]:
                print(f"  - {error}")
        if summary["待处理"]:
            print("\n不是「通过」的检查点：")
            for item in summary["待处理"]:
                print(f"  {item['检查点']:8} {item['结果']}  {item['版本']}  {item['记录']}")
                if item["实际情况"]:
                    print(f"           {item['实际情况']}")
        elif records and not summary["格式错误"]:
            print("所有检查点都是「通过」")
    return 1 if summary["格式错误"] else 0


if __name__ == "__main__":
    sys.exit(main())
