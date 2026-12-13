"""多角色轮换 runner 占位。

M5 才实现完整逻辑。这里先把「成功率判定」的坑写死，避免以后写错：

  子任务被停止时，run_task 返回的状态也是成功。所以判定条件是：
  「返回值非空、状态为成功、并且 context.tasker.stopping 为假」。
  先查 stopping，再写状态文件——否则被中止的项会被记成已完成。
"""

from __future__ import annotations

import json

from maa.context import Context
from maa.custom_action import CustomAction


def _log(msg: str) -> None:
    print(f"[RotationRunner] {msg}", flush=True)


def _task_succeeded(context: Context, detail) -> bool:
    if detail is None:
        return False
    if context.tasker.stopping:
        return False
    return bool(detail.status.succeeded)


class RotationRunner(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = json.loads(argv.custom_action_param) if argv.custom_action_param else {}
        entries = param.get("entries", [])
        if not entries:
            _log("没有配置轮换内容")
            return False

        ok_count = 0
        for entry in entries:
            if context.tasker.stopping:
                _log("任务被停止，中断轮换")
                return False
            _log(f"开始 {entry}")
            detail = context.run_task(entry)
            if _task_succeeded(context, detail):
                ok_count += 1
                _log(f"完成 {entry}")
            else:
                _log(f"失败或中止 {entry}，继续下一项")
                context.run_task("Goto_Town")

        _log(f"轮换结束：{ok_count}/{len(entries)} 成功")
        return ok_count == len(entries)
