"""combat_runner 占位。

真正的战斗循环在 M3 才写。现在只做两件事：
  1. 明确拒绝在后台控制器下运行（读环境变量 PI_CONTROLLER）。
  2. 提供一个最小可用的循环骨架，方便 M3 往里填。
"""

from __future__ import annotations

import json
import os
import time

from maa.context import Context
from maa.custom_action import CustomAction


def _log(msg: str) -> None:
    print(f"[CombatRunner] {msg}", flush=True)


class CombatRunner(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        controller_name = os.environ.get("PI_CONTROLLER", "")
        if "Background" in controller_name:
            _log(f"后台控制器（{controller_name}）不支持战斗任务，拒绝执行")
            return False

        param = json.loads(argv.custom_action_param) if argv.custom_action_param else {}
        max_seconds = int(param.get("max_seconds", 300))
        settle_node = param.get("settle_node", "")
        _log(f"占位实现：最多 {max_seconds}s，结算节点 {settle_node or '未配置'}")

        ctrl = context.tasker.controller
        t0 = time.time()
        while time.time() - t0 < max_seconds:
            if context.tasker.stopping:
                _log("任务被停止")
                return False
            if settle_node:
                img = ctrl.post_screencap().wait().get()
                if context.run_recognition(settle_node, img):
                    _log("命中结算")
                    return True
            time.sleep(0.2)
        _log("超时，视为失败")
        return False
