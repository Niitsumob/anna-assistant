import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check_records as Tool  # noqa: E402

from anna import records as CR  # noqa: E402

CASE = """# C02 单角色一趟

| 编号 | 类型 | 操作 | 预期 |
|---|---|---|---|
| C02-1 | 判定 | 点开始 | 进入副本 |
| C02-2 | 判定 | 等战斗结束 | 自动出本 |
| C02-3 | 观察 | 记下耗时 | 无 |
"""

GOOD = """# 实测记录

- 用例: C02
- 版本: remake@abc1234
- 日期: 2026-12-22
- 执行者: agent7
- 环境: 本机显示器
- 结果: 通过

## 检查点

| 编号 | 结果 | 实际情况 |
|---|---|---|
| C02-1 | 通过 | 3 秒进本 |
| C02-2 | 通过 | |
| C02-3 | 通过 | 一趟 95 秒 |
"""


class Records(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "用例").mkdir()
        (self.root / "记录").mkdir()
        (self.root / "用例" / "C02-单角色一趟.md").write_text(CASE, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def record(self, text, name="2026-12-22-C02-agent7.md"):
        (self.root / "记录" / name).write_text(text, encoding="utf-8")

    def only(self):
        records = CR.load_records(self.root)
        self.assertEqual(len(records), 1)
        return records[0]

    def test_cases_are_read_from_tables(self):
        self.assertEqual(CR.load_cases(self.root),
                         {"C02": {"C02-1": "判定", "C02-2": "判定", "C02-3": "观察"}})

    def test_complete_record_has_no_errors(self):
        self.record(GOOD)
        record = self.only()
        self.assertEqual(record.errors, [])
        self.assertEqual(record.fields["版本"], "remake@abc1234")
        self.assertEqual([c.id for c in record.checks], ["C02-1", "C02-2", "C02-3"])
        self.assertEqual(record.checks[2].note, "一趟 95 秒")

    def test_full_width_colon_is_accepted(self):
        self.record(GOOD.replace("- 用例: C02", "- 用例：C02"))
        self.assertEqual(self.only().errors, [])

    def test_missing_header_field_is_reported(self):
        self.record(GOOD.replace("- 执行者: agent7\n", ""))
        self.assertIn("缺少「执行者」", self.only().errors)

    def test_bad_date_is_reported(self):
        self.record(GOOD.replace("2026-12-22", "12月22日"))
        self.assertTrue(any("日期" in e for e in self.only().errors))

    def test_unknown_case_is_reported(self):
        self.record(GOOD.replace("- 用例: C02", "- 用例: Z99"))
        self.assertTrue(any("Z99" in e and "不存在" in e for e in self.only().errors))

    def test_unknown_result_word_is_reported(self):
        self.record(GOOD.replace("| C02-2 | 通过 | |", "| C02-2 | OK | |"))
        self.assertTrue(any("C02-2" in e and "OK" in e for e in self.only().errors))

    def test_checkpoint_not_in_case_is_reported(self):
        self.record(GOOD + "| C02-9 | 通过 | |\n")
        self.assertIn("C02-9 不是用例 C02 的检查点", self.only().errors)

    def test_missing_checkpoint_is_reported(self):
        self.record(GOOD.replace("| C02-3 | 通过 | 一趟 95 秒 |\n", ""))
        self.assertIn("缺少 C02-3（没做就写「未测」）", self.only().errors)

    def test_duplicate_checkpoint_is_reported(self):
        self.record(GOOD + "| C02-1 | 通过 | |\n")
        self.assertIn("C02-1 写了两次", self.only().errors)

    def test_failure_needs_a_description(self):
        self.record(GOOD.replace("| C02-2 | 通过 | |", "| C02-2 | 失败 | |").replace("- 结果: 通过", "- 结果: 失败"))
        self.assertIn("C02-2 失败了但没有写实际情况", self.only().errors)

    def test_overall_result_must_match_checkpoints(self):
        self.record(GOOD.replace("| C02-2 | 通过 | |", "| C02-2 | 失败 | 没有出本 |"))
        self.assertTrue(any("应为「失败」" in e for e in self.only().errors))

    def test_untested_checkpoint_makes_it_partial(self):
        self.record(GOOD.replace("| C02-3 | 通过 | 一趟 95 秒 |", "| C02-3 | 未测 | |")
                    .replace("- 结果: 通过", "- 结果: 部分"))
        self.assertEqual(self.only().errors, [])

    def test_tables_inside_code_blocks_are_ignored(self):
        self.record(GOOD + "\n## 日志摘录\n\n```\n| C02-1 | 失败 | 这是日志里的一行 |\n- 结果: 失败\n```\n")
        record = self.only()
        self.assertEqual(record.errors, [])
        self.assertEqual(len(record.checks), 3)

    def test_summary_lists_everything_that_is_not_a_pass(self):
        self.record(GOOD.replace("| C02-2 | 通过 | |", "| C02-2 | 失败 | 没有出本 |")
                    .replace("| C02-3 | 通过 | 一趟 95 秒 |", "| C02-3 | 阻塞 | |")
                    .replace("- 结果: 通过", "- 结果: 失败"))
        summary = CR.summarize(CR.load_records(self.root))
        self.assertEqual(summary["格式错误"], [])
        self.assertEqual([(i["检查点"], i["结果"]) for i in summary["待处理"]],
                         [("C02-2", "失败"), ("C02-3", "阻塞")])
        self.assertEqual(summary["待处理"][0]["实际情况"], "没有出本")

    def test_exit_code_reflects_format_errors_only(self):
        self.record(GOOD.replace("| C02-2 | 通过 | |", "| C02-2 | 失败 | 没有出本 |")
                    .replace("- 结果: 通过", "- 结果: 失败"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(Tool.main(["--root", str(self.root)]), 0)
        self.record("# 空的\n", name="2026-12-22-C02-agent8.md")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(Tool.main(["--root", str(self.root)]), 1)

    def test_json_output_is_parseable(self):
        self.record(GOOD)
        out = io.StringIO()
        with redirect_stdout(out):
            Tool.main(["--root", str(self.root), "--json"])
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["记录数"], 1)
        self.assertEqual(payload["记录"][0]["fields"]["用例"], "C02")

    def test_readme_in_records_folder_is_skipped(self):
        (self.root / "记录" / "README.md").write_text("说明\n", encoding="utf-8")
        self.assertEqual(CR.load_records(self.root), [])


class ShippedCases(unittest.TestCase):
    """仓库里自带的用例必须能被解析，检查点编号不能重复。"""

    def test_every_case_file_has_checkpoints_with_matching_prefix(self):
        files = sorted((Tool.ROOT / "用例").glob("*.md"))
        self.assertTrue(files)
        seen = {}
        for path in files:
            ids = [cells[0] for cells in CR._table_rows(path.read_text(encoding="utf-8"))
                   if CR._CHECK_ID.match(cells[0])]
            self.assertTrue(ids, path.name)
            prefix = path.name.split("-")[0]
            self.assertEqual({i.split("-")[0] for i in ids}, {prefix}, path.name)
            self.assertEqual(len(ids), len(set(ids)), path.name)
            self.assertEqual([int(i.split("-")[1]) for i in ids], list(range(1, len(ids) + 1)), path.name)
            self.assertNotIn(prefix, seen, f"{path.name} 和 {seen.get(prefix)} 编号重复")
            seen[prefix] = path.name
            for cells in CR._table_rows(path.read_text(encoding="utf-8")):
                if CR._CHECK_ID.match(cells[0]):
                    self.assertIn(cells[1], ("判定", "观察"), f"{path.name} {cells[0]}")
                    self.assertEqual(len(cells), 4, f"{path.name} {cells[0]}")


if __name__ == "__main__":
    unittest.main()
