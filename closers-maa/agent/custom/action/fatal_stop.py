"""致命错误处理：停止整条任务队列，而不是只停当前任务。

为什么要单独一个 Action：
  `StopTask` 动作只停当前这条任务链，而且任务结果算成功，通用 UI 会接着跑
  队列里的下一个任务。致命情况（掉线、异地登录、维护）必须停掉整个队列，
  所以这里调 `context.tasker.post_stop()`。

注意：不要在动作里等 post_stop 完成——等它完成会让当前动作也卡住，
框架会先停掉我们自己。
"""

from __future__ import annotations

import json
import time

from maa.context import Context
from maa.custom_action import CustomAction


def _log(msg: str) -> None:
    print(f"[FatalStop] {msg}", flush=True)


class FatalStop(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = (json.loads(argv.custom_action_param) if argv.custom_action_param else None) or {}
        reason = param.get("reason", "未指明")

        _log(f"触发（{reason}），停止整个任务队列")
        try:
            # 保存现场，便于事后判断
            context.tasker.controller.post_screencap().wait()
        except Exception as exc:  # noqa: BLE001
            _log(f"保存现场失败：{exc}")

        try:
            context.tasker.post_stop()
        except Exception as exc:  # noqa: BLE001
            _log(f"post_stop 失败：{exc}")

        # 给框架一点时间把停止信号传下去，但不要等到它完成
        time.sleep(0.2)
        return False
