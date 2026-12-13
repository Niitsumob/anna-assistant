"""每日界面任务的自定义动作（供 pipeline 调用）。

对应 `assets/resource/pipeline/Daily/Daily.json` 里的：
    Daily_Mail_Run    -> MailTask
    Daily_SignIn_Run  -> SignInTask
    Daily_Reward_Run  -> RewardTask

每个动作都自己负责「回城 → 打开面板 → 操作 → 关闭」，
失败时打印原因并返回 False，交给 pipeline 的 on_error 处理。

为什么要包一层而不是在 pipeline 里写节点：
  这些任务大量依赖「模板匹配 + 位置不定的面板」，用 Custom Action 直接调
  poc 里已经验证过的代码，比用 pipeline 节点重新拼更可靠。
  等流程彻底稳定了，再逐步下沉成纯 pipeline 节点。

注册方式跟其它 Custom Action 一致：**传实例**，不是类。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# agent/custom/action/daily/ui_tasks.py -> agent/
AGENT = Path(__file__).resolve().parents[3]
if str(AGENT) not in sys.path:
    sys.path.insert(0, str(AGENT))

from maa.context import Context  # noqa: E402

from common import ui_state  # noqa: E402
from tasks import task_mail, task_reward, task_signin  # noqa: E402

TOWN_MASS_MAX = 0.18


def _ctrl(ctx: Context):
    tasker = getattr(ctx, "tasker", None)
    if tasker is None:
        raise RuntimeError("ctx 上没有 tasker")
    return tasker.controller


def _param(argv, key, default):
    if isinstance(argv, dict):
        return argv.get(key, default)
    return default


def _ensure_town(ctrl, max_esc: int = 6) -> bool:
    for _ in range(max_esc):
        frame = ctrl.post_screencap().wait().get()
        state, sc = ui_state.detect(frame)
        if state == "town" and sc.get("_mass", 1) <= TOWN_MASS_MAX:
            return True
        ctrl.post_click_key(0x1B).wait()
        time.sleep(1.3)
    frame = ctrl.post_screencap().wait().get()
    state, sc = ui_state.detect(frame)
    return state == "town" and sc.get("_mass", 1) <= TOWN_MASS_MAX


class MailTask:
    def run(self, ctx: Context, argv) -> bool:
        do_receive = bool(_param(argv, "do_receive", True))
        ctrl = _ctrl(ctx)
        if not _ensure_town(ctrl):
            print("[MailTask] 无法回到城镇")
            return False
        res = task_mail.run(ctrl, do_receive=do_receive)
        print(f"[MailTask] {res}")
        return res.ok


class SignInTask:
    def run(self, ctx: Context, argv) -> bool:
        do_claim = bool(_param(argv, "do_claim", False))
        ctrl = _ctrl(ctx)
        if not _ensure_town(ctrl):
            print("[SignInTask] 无法回到城镇")
            return False
        res = task_signin.run(ctrl, do_claim=do_claim)
        print(f"[SignInTask] {res}")
        return res.ok


class RewardTask:
    def run(self, ctx: Context, argv) -> bool:
        do_claim = bool(_param(argv, "do_claim", True))
        ctrl = _ctrl(ctx)
        if not _ensure_town(ctrl):
            print("[RewardTask] 无法回到城镇")
            return False
        res = task_reward.run(ctrl, do_claim=do_claim)
        print(f"[RewardTask] {res}")
        return res.ok
