"""界面任务的实现（Daily_Mail / Daily_SignIn / Daily_UnionReward）。

这一层在 bg.py（控制器）+ ui_state.py（状态机）+ ui_actions.py（动作）之上，
把「一个日常任务」拆成可复用的步骤序列。

设计原则（来自 M0 实测）：
- 只用 ESC 和鼠标点击，不碰任何会消费/交易/强化的按钮
- 每一步都先确认当前界面状态，不确定就停手
- 失败时先尝试回城，再报告失败，不盲目重试

目前状态：**入口与界面已摸清，具体领取按钮待补截图**。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import harness as H
import m0_lib as L
import ui_actions
import ui_state

SHOTS = Path(__file__).resolve().parent.parent / "closers-maa" / "tests" / "screens" / "Daily"


@dataclass
class StepResult:
    name: str
    ok: bool
    detail: str = ""

    def __str__(self) -> str:
        return f"{'OK ' if self.ok else 'FAIL'} {self.name} {self.detail}"


@dataclass
class TaskResult:
    name: str
    ok: bool
    steps: list[StepResult] = field(default_factory=list)

    def __str__(self) -> str:
        lines = [f"=== {self.name}: {'成功' if self.ok else '失败'} ==="]
        for s in self.steps:
            lines.append(f"  {s}")
        return "\n".join(lines)


# ---------------------------------------------------------------- 邮件


def open_mail(fg) -> StepResult:
    """打开邮件。

    注意：城镇左下角那个信封图标不是邮件，点了会触发 NPC 对话
    （实测：点了 (1052,588) 出现角色特写和任务列表）。
    正确的入口是**快捷菜单里的「邮件」**，或者 HUD 上的邮件按钮。
    具体坐标待补。
    """
    rep = ui_state.to_clean_town(fg)
    if not rep.reached:
        return StepResult("open_mail", False, f"回不到干净城镇：{rep}")
    return StepResult("open_mail", False, "入口坐标待补（信封图标不是邮件）")


# ---------------------------------------------------------------- 签到


def open_signin(fg) -> StepResult:
    """打开签到 / 活动奖励。入口通常在快捷菜单的「活动」或右上角图标。"""
    rep = ui_state.to_clean_town(fg)
    if not rep.reached:
        return StepResult("open_signin", False, f"回不到干净城镇：{rep}")
    return StepResult("open_signin", False, "入口坐标待补")


# ---------------------------------------------------------------- Union


def open_union(fg) -> StepResult:
    """打开 Union（公会）界面。城镇右下角有 Union 基地图标。"""
    rep = ui_state.to_clean_town(fg)
    if not rep.reached:
        return StepResult("open_union", False, f"回不到干净城镇：{rep}")
    return StepResult("open_union", False, "入口坐标待补")


# ---------------------------------------------------------------- 通用


def probe_ui_entry(fg, xy, tag: str, expect_diff: float = 0.15) -> StepResult:
    """点一个候选入口，截图存盘，返回是否「打开了什么」。

    用于逐个试坐标、事后人工看截图确认是不是想要的那个界面。
    """
    rep = ui_state.to_clean_town(fg)
    if not rep.reached:
        return StepResult(tag, False, f"回不到干净城镇：{rep}")

    a = fg.shot()
    fg.click(xy)
    time.sleep(1.6)
    b = fg.shot()
    d = L.diff_ratio(a, b)
    state, sc = ui_state.detect(b)

    SHOTS.mkdir(parents=True, exist_ok=True)
    L.save_png(b, SHOTS / f"probe_{tag}.png")

    ok = d > expect_diff
    detail = f"xy={xy} diff={d:.3f} state={state} mass={sc.get('_mass', 0):.2f}"

    # 不管打开什么，都尝试恢复
    ui_state.to_clean_town(fg, verbose=False)
    return StepResult(tag, ok, detail)
