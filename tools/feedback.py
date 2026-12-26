"""把实测端交来的数据整理成一张要修的清单。开发端用。

    python -X utf8 tools/feedback.py                 读 实测/记录/ 里的记录和反馈包
    python -X utf8 tools/feedback.py --home 用户数据   也看本机没交的反馈包
    python -X utf8 tools/feedback.py --pack 名字      一个包的细节：时间线、停顿、按键
    python -X utf8 tools/feedback.py --json          机器可读

做三件事：没通过的检查点和它附带的数据放在一起；停在同一个原因上的运行归成一类，按次数排；每一类都找出日志里
那句话是哪个文件哪一行写的，从那里开始查。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from anna.feedback import EVENTS, INPUTS, LOG, RUN  # noqa: E402
from anna.platform.keys import VK  # noqa: E402
from anna.records import load_records, summarize  # noqa: E402

#: 日志停这么久没有新的一行算一次停顿（秒）
QUIET = 15.0
#: 同一句话重复这么多次才值得说
OFTEN = 5
#: 按住一个键超过这么久值得看一眼（秒）。前进方向键本来就会按很久，不算
HELD = 5.0
MOVES = {VK[name] for name in ("LEFT", "RIGHT", "UP", "DOWN")}
NAMES = {code: name for name, code in reversed(VK.items())}
SUSPICIOUS = re.compile(r"\[警告\]|超时|失败|异常|没有找到|没找到|认不出|未确认|对不上|放弃|出错|Error|Traceback")


# ---------------------------------------------------------------- 日志里的话是哪一行代码写的

def _pattern(node) -> tuple[int, str] | None:
    """一段文字或者 f 字符串 → (固定部分有几个字, 正则)。"""
    parts = node.values if isinstance(node, ast.JoinedStr) else [node]
    fixed, pattern = 0, ""
    for part in parts:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            fixed += len(re.sub(r"\s", "", part.value))
            pattern += r"\s*".join(re.escape(word) for word in re.split(r"\s+", part.value))
        else:
            pattern += ".*?"
    return (fixed, pattern) if fixed >= 4 else None


@lru_cache(maxsize=1)
def _sentences() -> list[tuple[int, re.Pattern, str]]:
    found = []
    for path in sorted((PROJECT / "anna").rglob("*.py")):
        if "ui" in path.relative_to(PROJECT).parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in ast.walk(node) if part is not node}
        notes = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        for node in ast.walk(tree):
            if id(node) in inside or id(node) in notes or not (isinstance(node, ast.JoinedStr) or isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            entry = _pattern(node)
            if entry and re.search(r"[\u4e00-\u9fff]", entry[1]):
                found.append((entry[0], re.compile(entry[1]), f"{path.relative_to(PROJECT).as_posix()}:{node.lineno}"))
    return sorted(found, key=lambda item: -item[0])


def source(line: str) -> str:
    """这句日志是哪个文件哪一行写的。找固定的字最多的那一处，找不到是空的。"""
    return next((place for _fixed, pattern, place in _sentences() if pattern.search(line)), "")


def shape(line: str) -> str:
    """去掉数字，好把「只有数字不同」的话算成同一句。"""
    return re.sub(r"\d+(?:\.\d+)?", "#", line.strip())


# ---------------------------------------------------------------- 一个包

def _lines(path: Path) -> list[dict]:
    result = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        try:
            result.append(json.loads(line))
        except ValueError:
            continue                    # 中途断掉时最后一行可能只写了一半
    return result


def _log(path: Path) -> list[tuple[float, str]]:
    result = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        stamp, _gap, words = line.strip().partition("  ")
        try:
            result.append((float(stamp), words))
        except ValueError:
            continue
    return result


def _inputs(entries: list[dict]) -> dict:
    """按键的样子：每个键按了几下、有没有一直没松开的、有没有按得特别久的。"""
    presses, down, held = Counter(), {}, []
    for entry in entries:
        if entry["kind"] == "mouse":
            presses["鼠标"] += entry.get("state") == "down"
            continue
        code = entry.get("vk")
        if entry.get("state") == "down":
            presses[NAMES.get(code, str(code))] += 1
            down.setdefault(code, entry["t"])
        elif code in down:
            seconds = entry["t"] - down.pop(code)
            if seconds >= HELD and code not in MOVES:
                held.append({"键": NAMES.get(code, str(code)), "从": round(entry["t"] - seconds, 3), "秒": round(seconds, 1)})
    return {"次数": dict(presses.most_common()), "没松开": [NAMES.get(code, str(code)) for code in down], "按得久": held}


def study(folder: Path) -> dict:
    """看一个反馈包。"""
    info = json.loads((folder / RUN).read_text(encoding="utf-8"))
    log = _log(folder / LOG)
    quiet = [{"从": before[0], "秒": round(after[0] - before[0], 1), "之前": before[1], "之后": after[1]}
             for before, after in zip(log, log[1:]) if after[0] - before[0] >= QUIET]
    shapes = Counter(shape(words) for _at, words in log)
    odd = Counter(shape(words) for _at, words in log if SUSPICIOUS.search(words))
    first = {shape(words): words for _at, words in reversed(log)}
    runs: dict[int, dict] = {}
    for event in _lines(folder / EVENTS):
        if event.get("kind") == "reward":
            if event["step"] == "void":         # 没挑到门、没进去，不算一趟
                if not runs.get(event["run"], {}).get("奖励"):
                    runs.pop(event["run"], None)
                continue
            run = runs.setdefault(event["run"], {"趟": event["run"], "角色": event["role"], "从": event["t"], "通关": False, "奖励": []})
            run["到"] = event["t"]
            run["通关"] = run["通关"] or event["step"] == "clear"
            if event["step"] == "claim":
                run["奖励"].append(event["item"].get("reward") or "没认出")
    reason = info.get("原因", "")
    return {
        "包": folder.name, "版本": f"{info['版本']}@{info['提交']}", "执行者": info["执行者"], "用例": info["用例"], "环境": info["环境"], "选项": info["选项"],
        "任务": info["任务"], "结果": info["结果"], "原因": reason, "代码": source(reason), "用时": info["用时"], "截图": info["截图"],
        "最后几句": [f"{at:.1f}  {words}" for at, words in log[-12:]], "停顿": sorted(quiet, key=lambda item: -item["秒"])[:8],
        "可疑": [{"次数": number, "话": first[text], "代码": source(first[text])} for text, number in odd.most_common(10)],
        "重复": [{"次数": number, "话": first[text]} for text, number in shapes.most_common(8) if number >= OFTEN],
        "每趟": [{**run, "秒": round(run["到"] - run["从"], 1)} for run in runs.values()], "按键": _inputs(_lines(folder / INPUTS)),
    }


# ---------------------------------------------------------------- 汇总

def gather(root: Path, home: Path | None) -> dict:
    folders = {path.parent.name: path.parent for place in ([home / "反馈"] if home else []) + [root / "记录" / "数据"] for path in place.glob(f"*/{RUN}")}
    studies = {}
    broken = []
    for name, folder in sorted(folders.items()):
        try:
            studies[name] = study(folder)
        except (OSError, ValueError, KeyError, TypeError) as error:
            broken.append(f"{name}：{type(error).__name__} {error}")
    records = load_records(root)
    summary = summarize(records)
    of_record = {record.file: record.packs for record in records}
    groups = defaultdict(list)
    for item in studies.values():
        if item["结果"] != "成功":
            groups[shape(item["原因"]) or item["结果"]].append(item)
    causes = [{"原因": group[0]["原因"] or group[0]["结果"], "次数": len(group), "代码": group[0]["代码"], "任务": sorted({job["名字"] for item in group for job in item["任务"]}),
               "版本": sorted({item["版本"] for item in group}), "包": [item["包"] for item in group]} for group in groups.values()]
    odd = Counter()
    where = {}
    for item in studies.values():
        for entry in item["可疑"]:
            odd[shape(entry["话"])] += entry["次数"]
            where.setdefault(shape(entry["话"]), entry)
    return {
        "记录数": summary["记录数"], "反馈包": len(studies), "格式错误": summary["格式错误"], "坏的包": broken,
        "没通过": [{**item, "数据": of_record.get(item["记录"], [])} for item in summary["待处理"]],
        "停下的原因": sorted(causes, key=lambda item: -item["次数"]),
        "可疑的日志": [{"次数": number, "话": where[text]["话"], "代码": where[text]["代码"]} for text, number in odd.most_common(15)],
        "没松开的键": [{"包": item["包"], "键": item["按键"]["没松开"]} for item in studies.values() if item["按键"]["没松开"]],
        "包": studies,
    }


def show(report: dict) -> str:
    lines = [f"{report['记录数']} 份记录，{report['反馈包']} 个反馈包"]

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.extend(["", f"## {title}", *rows])
    section("格式不对的", [f"- {item['记录']}：{'；'.join(item['错误'])}" for item in report["格式错误"]] + [f"- {text}" for text in report["坏的包"]])
    section("没通过的检查点", [f"- {item['检查点']} {item['结果']}（{item['版本']}，{item['记录']}）{item['实际情况']}"
                       + (f"\n    数据：{'、'.join(item['数据'])}" if item["数据"] else "") for item in report["没通过"] if item["结果"] != "未测"])
    untested = Counter(item["记录"] for item in report["没通过"] if item["结果"] == "未测")
    section("还没测的", [f"- {name}：{number} 条" for name, number in untested.items()])
    section("为什么停下", [f"- {item['次数']} 次：{item['原因']}\n    代码 {item['代码'] or '（没找到）'}，任务 {'、'.join(item['任务'])}，包 {'、'.join(item['包'][:5])}"
                      for item in report["停下的原因"]])
    section("停下时还按着的键（由界面补松了，看是不是正常打断）", [f"- {item['包']}：{'、'.join(item['键'])}" for item in report["没松开的键"]])
    section("可疑的日志", [f"- {item['次数']} 次：{item['话'].strip()}\n    代码 {item['代码'] or '（没找到）'}" for item in report["可疑的日志"]])
    return "\n".join(lines)


def show_pack(item: dict) -> str:
    lines = [f"# {item['包']}", f"{item['版本']}，{item['执行者']}，用例 {item['用例'] or '没写'}，{item['结果']}，{item['用时']} 秒",
             f"环境：{json.dumps(item['环境'], ensure_ascii=False)}", f"选项：{json.dumps(item['选项'], ensure_ascii=False)}"]
    if item["原因"]:
        lines.append(f"原因：{item['原因']}\n代码：{item['代码'] or '（没找到）'}")
    for title, rows in (("每趟", [f"第 {run['趟']} 趟 {run['角色']} {run['秒']} 秒 {'通关' if run['通关'] else '没通关'} {'、'.join(run['奖励'])}" for run in item["每趟"]]),
                        ("停顿", [f"{gap['从']:.1f} 秒起停了 {gap['秒']} 秒\n    之前：{gap['之前'].strip()}\n    之后：{gap['之后'].strip()}" for gap in item["停顿"]]),
                        ("可疑", [f"{entry['次数']} 次：{entry['话'].strip()}  {entry['代码']}" for entry in item["可疑"]]),
                        ("重复", [f"{entry['次数']} 次：{entry['话'].strip()}" for entry in item["重复"]]),
                        ("按键", [f"{name} {number}" for name, number in item["按键"]["次数"].items()] + [f"没松开：{name}" for name in item["按键"]["没松开"]]
                         + [f"{entry['键']} 从 {entry['从']:.1f} 秒起按了 {entry['秒']} 秒" for entry in item["按键"]["按得久"]]),
                        ("最后几句", item["最后几句"]), ("截图（在实测端本机）", item["截图"])):
        if rows:
            lines += ["", f"## {title}", *(f"- {row}" for row in rows)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="整理实测端交来的数据")
    parser.add_argument("--root", type=Path, default=PROJECT / "实测")
    parser.add_argument("--home", type=Path, help="用户文件夹：也看本机没交的反馈包")
    parser.add_argument("--pack", help="只看这一个包的细节")
    parser.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)
    report = gather(arguments.root, arguments.home)
    if arguments.pack:
        if arguments.pack not in report["包"]:
            print(f"没有这个包：{arguments.pack}。有：{'、'.join(report['包']) or '无'}")
            return 1
        item = report["包"][arguments.pack]
        print(json.dumps(item, ensure_ascii=False, indent=2) if arguments.json else show_pack(item))
        return 0
    print(json.dumps(report, ensure_ascii=False, indent=2) if arguments.json else show(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
