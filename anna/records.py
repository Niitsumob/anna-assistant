"""实测记录：读用例、读记录、检查格式、生成待填的记录。格式的说明在 `实测/README.md`。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

#: 不属于哪个用例的问题，「用例」写这个
NO_CASE = "无"

RESULTS = ("通过", "失败", "阻塞", "未测")
OVERALL = ("通过", "失败", "部分")
HEADER_FIELDS = ("用例", "版本", "日期", "执行者", "环境", "结果")

#: 可以不写的一项：附带的反馈包
PACKS = "数据"

_FIELD = re.compile(r"^- ([^:：]+)[:：]\s*(.*)$")
_ROW = re.compile(r"^\|(.+)\|\s*$")
_CHECK_ID = re.compile(r"^[A-Z]\d{2}-\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class Check:
    id: str
    result: str
    note: str


@dataclass
class Record:
    file: str
    fields: dict[str, str] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)       # 「问题」一节里的条目
    packs: list[str] = field(default_factory=list)          # 附带的反馈包


def _cells(line: str) -> list[str] | None:
    match = _ROW.match(line.strip())
    if not match:
        return None
    return [cell.strip() for cell in match.group(1).split("|")]


def _table_rows(text: str) -> list[list[str]]:
    """文中所有表格的数据行（跳过表头和分隔行）。"""
    rows = []
    for line in text.splitlines():
        cells = _cells(line)
        if cells is None or all(set(cell) <= set("-: ") for cell in cells):
            continue
        rows.append(cells)
    return rows


def load_cases(root: Path) -> dict[str, dict[str, str]]:
    """用例编号 → {检查点编号: 类型}。"""
    cases: dict[str, dict[str, str]] = {}
    for path in sorted((root / "用例").glob("*.md")):
        checks = {}
        for cells in _table_rows(path.read_text(encoding="utf-8")):
            if _CHECK_ID.match(cells[0]):
                checks[cells[0]] = cells[1] if len(cells) > 1 else ""
        if checks:
            case_id = next(iter(checks)).split("-")[0]
            cases[case_id] = checks
    return cases


def expected_overall(checks: list[Check]) -> str:
    results = {check.result for check in checks}
    if "失败" in results:
        return "失败"
    if results & {"阻塞", "未测"}:
        return "部分"
    return "通过"


def parse_record(path: Path, cases: dict[str, dict[str, str]]) -> Record:
    record = Record(file=path.name)
    text = path.read_text(encoding="utf-8")
    in_code = in_problems = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if line.startswith("#"):
            in_problems = line.strip("# ").startswith("问题")
        elif in_problems and line.startswith("- "):
            record.problems.append(line[2:].strip())
            continue
        match = _FIELD.match(line.strip())
        if match and match.group(1).strip() in (*HEADER_FIELDS, PACKS) and match.group(1).strip() not in record.fields:
            record.fields[match.group(1).strip()] = match.group(2).strip()
            continue
        cells = _cells(line)
        if cells and _CHECK_ID.match(cells[0]):
            cells += [""] * (3 - len(cells))
            record.checks.append(Check(cells[0], cells[1], cells[2]))

    for name in HEADER_FIELDS:
        if not record.fields.get(name):
            record.errors.append(f"缺少「{name}」")
    if record.fields.get("日期") and not _DATE.match(record.fields["日期"]):
        record.errors.append(f"日期要写成 2026-12-22 这种形式，现在是「{record.fields['日期']}」")
    if record.fields.get("结果") and record.fields["结果"] not in OVERALL:
        record.errors.append(f"整份结果只能是 {'/'.join(OVERALL)}，现在是「{record.fields['结果']}」")

    record.packs = [name for name in re.split(r"[、,，\s]+", record.fields.get(PACKS, "")) if name]
    for name in record.packs:
        if not (path.parent / "数据" / name / "运行.json").is_file():
            record.errors.append(f"反馈包 {name} 不在 实测/记录/数据/ 里")

    case_id = record.fields.get("用例", "")
    if case_id == NO_CASE:
        if not record.problems:
            record.errors.append("没有写用例，也没有在「问题」里写出看到了什么")
        return record
    known = cases.get(case_id)
    if case_id and known is None:
        record.errors.append(f"用例「{case_id}」在 实测/用例/ 里不存在")
    if not record.checks:
        record.errors.append("没有任何检查点结果")

    seen = set()
    for check in record.checks:
        if check.id in seen:
            record.errors.append(f"{check.id} 写了两次")
        seen.add(check.id)
        if check.result not in RESULTS:
            record.errors.append(f"{check.id} 的结果只能是 {'/'.join(RESULTS)}，现在是「{check.result}」")
        if known is not None and check.id not in known:
            record.errors.append(f"{check.id} 不是用例 {case_id} 的检查点")
        if check.result == "失败" and not check.note:
            record.errors.append(f"{check.id} 失败了但没有写实际情况")
    if known is not None:
        for missing in sorted(set(known) - seen, key=_order):
            record.errors.append(f"缺少 {missing}（没做就写「未测」）")

    if record.checks and record.fields.get("结果") in OVERALL and not any(
            check.result not in RESULTS for check in record.checks):
        should = expected_overall(record.checks)
        if record.fields["结果"] != should:
            record.errors.append(f"整份结果按检查点汇总应为「{should}」，现在写的是「{record.fields['结果']}」")
    return record


def _order(check_id: str) -> tuple[str, int]:
    case, number = check_id.split("-")
    return case, int(number)


def load_records(root: Path) -> list[Record]:
    cases = load_cases(root)
    return [parse_record(path, cases) for path in sorted((root / "记录").glob("*.md"))
            if path.name.upper() != "README.MD"]


def summarize(records: list[Record]) -> dict:
    open_items = []
    for record in records:
        if record.fields.get("用例") == NO_CASE:
            open_items += [{"记录": record.file, "版本": record.fields.get("版本", ""), "检查点": "问题", "结果": "失败", "实际情况": text} for text in record.problems]
        for check in record.checks:
            if check.result in ("失败", "阻塞", "未测"):
                open_items.append({"记录": record.file, "版本": record.fields.get("版本", ""),
                                   "检查点": check.id, "结果": check.result, "实际情况": check.note})
    return {
        "记录数": len(records),
        "格式错误": [{"记录": r.file, "错误": r.errors} for r in records if r.errors],
        "待处理": open_items,
    }


# ---------------------------------------------------------------- 生成

def _head(case: str, by: str, commit: str, environment: str, packs: list[str], result: str) -> str:
    lines = ["# 实测记录", "", f"- 用例: {case}", f"- 版本: remake@{commit or '（写提交前七位）'}", f"- 日期: {time.strftime('%Y-%m-%d')}", f"- 执行者: {by}",
             f"- 环境: {environment}", f"- 结果: {result}"]
    if packs:
        lines.append(f"- 数据: {'、'.join(packs)}")
    return "\n".join(lines) + "\n"


def draft(case: str, checks: dict[str, str], *, by: str, commit: str, environment: str, packs: list[str]) -> str:
    """一份待填的记录：检查点全列好，先都写「未测」，格式是合格的。"""
    rows = "\n".join(f"| {number} | 未测 | |" for number in checks)
    return (f"{_head(case, by, commit, environment, packs, '部分')}\n## 检查点\n\n| 编号 | 结果 | 实际情况 |\n|---|---|---|\n{rows}\n\n"
            "## 问题\n\n（每个失败的检查点一条：看到了什么、第几趟、什么角色、日志里的时间。没有就删掉这一节）\n")


def draft_problem(title: str, text: str, *, by: str, commit: str, environment: str, packs: list[str]) -> str:
    return f"{_head(NO_CASE, by, commit, environment, packs, '失败')}\n## 问题\n\n- {title}：{' '.join(text.split())}\n"
