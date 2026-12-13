"""按住方向键直到某个条件出现或超时。

城镇里走路尽量避免，必须走的时候用这个动作：
  按住一个方向键 -> 反复截图识别目标 -> 目标出现或超时 -> 松开按键。

按键的按下与释放都走 JSON 节点（带 auto_up 的 KeyDown），
退出时在 finally 里再直接调一次 post_key_up 作为额外保险。

参数（custom_action_param）：
  key            虚拟键码，必填
  target         目标识别节点名（命中即停止），可选
  timeout_ms     最长按住时间，默认 4000
  poll_ms        两次识别的间隔，默认 150
"""

from __future__ import annotations

import json
import time

from maa.context import Context
from maa.custom_action import CustomAction


def _log(msg: str) -> None:
    print(f"[HoldUntil] {msg}", flush=True)


class HoldUntil(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = json.loads(argv.custom_action_param) if argv.custom_action_param else {}
        key = param.get("key")
        if key is None:
            _log("缺少 key 参数")
            return False

        target = param.get("target")
        timeout_ms = int(param.get("timeout_ms", 4000))
        poll_ms = int(param.get("poll_ms", 150))
        ctrl = context.tasker.controller

        press_node = param.get("press_node", "Key_MoveRight")
        release_node = param.get("release_node", "Key_ReleaseRight")

        # 用 JSON 节点按下（带 auto_up，任务被停时框架会释放）
        if not context.run_action(press_node):
            _log(f"按下失败：{press_node}")
            return False

        deadline = time.time() + timeout_ms / 1000
        hit = False
        try:
            while time.time() < deadline:
                if context.tasker.stopping:
                    _log("任务被停止")
                    return False
                if target:
                    try:
                        img = ctrl.post_screencap().wait().get()
                    except Exception as exc:  # noqa: BLE001
                        _log(f"截图失败：{exc}")
                        break
                    if context.run_recognition(target, img):
                        hit = True
                        _log(f"命中目标 {target}，停止移动")
                        break
                time.sleep(poll_ms / 1000)
        finally:
            try:
                context.run_action(release_node)
            except Exception:  # noqa: BLE001
                pass
            try:
                # 额外保险：直接抬键
                ctrl.post_key_up(int(key)).wait()
            except Exception:  # noqa: BLE001
                pass

        if target and not hit:
            _log(f"超时未命中 {target}")
            return False
        return True
