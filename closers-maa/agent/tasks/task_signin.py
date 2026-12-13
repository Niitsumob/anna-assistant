"""签到奖励（Daily_SignIn）：角色栏上方第 5 个按钮「EV」→ 活动面板 → 每日签到奖励。

实测流程（2026-12-08）：

    城镇 → 点 (480,608) 「EV」按钮
        → 弹出 NOTICE 活动面板（左侧活动列表，右侧详情）
        → 在左侧列表点「每日签到奖励」
        → 右侧显示「封印者N月签到」日历，25 天奖励格
        → 关掉面板

**关于领取**：日历页面没有看到「领取」按钮，底部只有说明文字
「活动期间内可根据累计签到天数获得奖励。活动结束后无法获得奖励。」
这更像是「按累计登录天数自动发奖」的机制，不需要手动点。
如果是这样，Daily_SignIn 的实际价值是「每天打开一次确认活动在」，
真正领奖由游戏自动完成。

这一点需要用户确认。代码里 do_claim 默认为 False，只做「打开 → 定位到签到页 → 关闭」。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from tasks import task_common as T

NOTICE_TITLE_ROI = (280, 5, 180, 70)
CLOSE_X_ROI = (1000, 0, 120, 60)
LEFT_LIST_ROI = (215, 90, 340, 500)


@dataclass
class SignInResult:
    notice_opened: bool = False
    signin_page: bool = False
    closed: bool = False
    steps: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.notice_opened and self.signin_page and self.closed

    def __str__(self) -> str:
        return (f"notice={self.notice_opened} signin={self.signin_page} "
                f"closed={self.closed} steps={self.steps} {self.note}")


def is_notice_open(frame: np.ndarray) -> bool:
    return T.find(frame, "notice_title.png", roi=NOTICE_TITLE_ROI) is not None


def is_signin_page(frame: np.ndarray) -> bool:
    return T.find(frame, "signin_title.png") is not None


def open_notice(ctrl, settle: float = 2.4) -> bool:
    frame = T.shot(ctrl)
    if is_notice_open(frame):
        return True
    T.click(ctrl, T.CHAR_BTN_5, settle=settle)
    return is_notice_open(T.shot(ctrl))


def goto_signin(ctrl, settle: float = 2.2, max_try: int = 2) -> bool:
    for _ in range(max_try):
        frame = T.shot(ctrl)
        if is_signin_page(frame):
            return True
        if not T.click_tpl(ctrl, frame, "notice_signin_item.png",
                           roi=LEFT_LIST_ROI, settle=settle):
            return False
    return is_signin_page(T.shot(ctrl))


def close_notice(ctrl) -> bool:
    for _ in range(4):
        frame = T.shot(ctrl)
        if not is_notice_open(frame):
            return True
        # 先试右上角 X（比 ESC 稳，ESC 在这里可能只是切页）
        if T.click_tpl(ctrl, frame, "notice_close_x.png", roi=CLOSE_X_ROI, settle=1.4):
            if not is_notice_open(T.shot(ctrl)):
                return True
        T.esc(ctrl, settle=1.4)
    return not is_notice_open(T.shot(ctrl))


def run(ctrl, do_claim: bool = False) -> SignInResult:
    res = SignInResult()
    if not open_notice(ctrl):
        res.note = "打不开活动面板"
        res.steps.append("notice=fail")
        T.save(T.shot(ctrl), "signin_notice_fail.png")
        return res
    res.notice_opened = True
    res.steps.append("notice=ok")

    res.signin_page = goto_signin(ctrl)
    res.steps.append(f"signin={'ok' if res.signin_page else 'fail'}")
    T.save(T.shot(ctrl), "signin_page.png")

    res.closed = close_notice(ctrl)
    res.steps.append(f"close={'ok' if res.closed else 'fail'}")
    return res
