"""日常奖励（Daily_Reward）：角色栏上方第 3 个按钮 →「每日任务」→「全部领取」。

实测流程（2026-12-08）：

    城镇 → 点 (403,608) 「彩色圆盘」按钮
        → 弹出「每日任务」面板（左侧 每日任务/每周任务 两个页签，
          顶部 6 个档位奖励，中间任务列表，右下角「全部领取」）
        → 点「全部领取」
        → 弹出「奖励」窗口（显示 +30,000 金币、贡献度等）
        → 关闭

安全：只点「全部领取」和关闭。不会点「领取奖励」以外的任何东西，
也不会切页签（每周任务需要另行确认）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from tasks import task_common as T

PANEL_TITLE_ROI = (80, 50, 220, 70)
CLAIM_ALL_ROI = (950, 600, 260, 90)


@dataclass
class RewardResult:
    opened: bool = False
    claimed: bool = False
    closed: bool = False
    steps: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.opened and self.closed

    def __str__(self) -> str:
        return (f"opened={self.opened} claimed={self.claimed} "
                f"closed={self.closed} steps={self.steps} {self.note}")


def is_panel_open(frame: np.ndarray) -> bool:
    return T.find(frame, "daily_task_title.png", roi=PANEL_TITLE_ROI) is not None


def is_reward_popup(frame: np.ndarray) -> bool:
    return T.find(frame, "daily_reward_title.png") is not None


def open_panel(ctrl, settle: float = 2.2) -> bool:
    frame = T.shot(ctrl)
    if is_panel_open(frame):
        return True
    T.click(ctrl, T.CHAR_BTN_3, settle=settle)
    return is_panel_open(T.shot(ctrl))


def claim_all(ctrl) -> bool:
    frame = T.shot(ctrl)
    xy = T.find(frame, "daily_claim_all.png", roi=CLAIM_ALL_ROI)
    if xy is None:
        return False
    T.click(ctrl, xy, settle=2.2)
    return is_reward_popup(T.shot(ctrl))


def close_all(ctrl) -> bool:
    """关掉奖励弹窗和每日任务面板，回到城镇。"""
    for _ in range(5):
        frame = T.shot(ctrl)
        if is_reward_popup(frame) or is_panel_open(frame):
            T.esc(ctrl, settle=1.3)
            continue
        return True
    frame = T.shot(ctrl)
    return not (is_reward_popup(frame) or is_panel_open(frame))


def run(ctrl, do_claim: bool = True) -> RewardResult:
    res = RewardResult()
    if not open_panel(ctrl):
        res.note = "打不开每日任务面板"
        res.steps.append("open=fail")
        T.save(T.shot(ctrl), "daily_task_open_fail.png")
        return res
    res.opened = True
    res.steps.append("open=ok")
    T.save(T.shot(ctrl), "daily_task_open.png")

    if do_claim:
        res.claimed = claim_all(ctrl)
        res.steps.append(f"claim={'ok' if res.claimed else 'fail'}")
        T.save(T.shot(ctrl), "daily_task_claimed.png")

    res.closed = close_all(ctrl)
    res.steps.append(f"close={'ok' if res.closed else 'fail'}")
    return res
