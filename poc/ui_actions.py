"""界面任务的可复用操作层。

在 bg.py（控制器）和 ui_state.py（状态机）之上，提供「任务级」的动作：

    navigate_to_mail()      打开邮件
    collect_all_mail()      领取所有可领取邮件
    navigate_to_bag()       打开背包
    close_all()             关掉所有窗口回到城镇

这些函数只做两件事：点已被截图确认过位置的图标、按 ESC 关窗口。
不消费、不交易、不强化、不分解。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import harness as H
import m0_lib as L
import ui_state

# ---- 城镇右下角图标簇（1280x720 原生坐标，来自实测截图）
TOWN_ICON_DUNGEON = (1200, 655)      # 剧本快速入口 / 整合入场系统
TOWN_ICON_MENU = (1113, 630)         # 目录（打开快捷菜单）

# ---- 快捷菜单里的图标（用亮蓝像素簇实测中心，比目测准）
# 底排 y=534
MENU_ICON_SETTINGS = (377, 534)          # 设置
MENU_ICON_ENTRY_SYSTEM = (479, 535)      # 整合入场系统
MENU_ICON_WAITING = (579, 534)           # 等候室
MENU_ICON_CHAR_SWITCH = (684, 536)       # 角色变更
MENU_ICON_CHANGE_CHANNEL = (784, 534)    # 切换频道
MENU_ICON_QUIT = (887, 534)              # 结束游戏

# 前三排：列中心 394 / 513 / 632 / 751 / 870，行中心 200 / 292 / 383
_COL_X = [394, 513, 632, 751, 870]
MENU_ICON_CHARACTER = (_COL_X[0], 200)
MENU_ICON_BAG = (_COL_X[1], 201)
MENU_ICON_SKILL = (_COL_X[2], 201)
MENU_ICON_PNA = (_COL_X[3], 200)
MENU_ICON_CHIP = (_COL_X[4], 200)
MENU_ICON_QUEST = (_COL_X[0], 294)
MENU_ICON_CHAT = (_COL_X[1], 294)
MENU_ICON_GUILD = (_COL_X[2], 292)
MENU_ICON_PARTY = (_COL_X[3], 294)
MENU_ICON_RANK = (_COL_X[4], 291)
MENU_ICON_ACHIEVE = (_COL_X[0], 382)
MENU_ICON_PET = (_COL_X[1], 386)
MENU_ICON_COSTUME = (_COL_X[2], 386)
MENU_ICON_WARDROBE = (_COL_X[3], 385)
MENU_ICON_WARDROBE_BOOK = (_COL_X[4], 386)

# 快捷菜单的关闭按钮
MENU_CLOSE_X = (1024, 141)

# 面板内的关闭按钮（背包、入场系统）—— 用 ESC 更可靠，这两个仅备用
BAG_CLOSE = (1245, 118)
ENTRY_CLOSE = (1225, 44)


@dataclass
class NavResult:
    ok: bool
    state: str
    steps: int
    detail: str = ""

    def __str__(self) -> str:
        return f"ok={self.ok} state={self.state} steps={self.steps} {self.detail}"


def _press(fg, xy, settle_s=1.2):
    fg.click(xy)
    time.sleep(settle_s)
    return fg.shot()


def open_bag(fg) -> NavResult:
    """城镇 → 背包。走快捷菜单点图标，不依赖键盘。"""
    if not ui_state.to_menu_open(fg).reached:
        return NavResult(False, "unknown", 0, "无法打开快捷菜单")
    frame = _press(fg, MENU_ICON_BAG, 1.6)
    state, _ = ui_state.detect(frame)
    return NavResult(state == "bag", state, 2)


def open_entry_system(fg) -> NavResult:
    """从快捷菜单进整合入场系统。"""
    if not ui_state.to_menu_open(fg).reached:
        return NavResult(False, "unknown", 0, "无法打开快捷菜单")
    frame = _press(fg, MENU_ICON_ENTRY_SYSTEM, 2.0)
    state, _ = ui_state.detect(frame)
    if state == "entry":
        return NavResult(True, state, 2)
    # 有时候需要从城镇直接点右下角图标
    if not ui_state.to_town(fg).reached:
        return NavResult(False, state, 4, "菜单点不开，且回不了城")
    frame = _press(fg, TOWN_ICON_DUNGEON, 2.2)
    state, _ = ui_state.detect(frame)
    return NavResult(state == "entry", state, 6)


def close_all(fg) -> ui_state.RecoveryReport:
    """关掉所有窗口，回到城镇。"""
    return ui_state.to_town(fg)


def close_menu(fg) -> bool:
    """只关快捷菜单（如果开着）。点 X，比 ESC 更确定。"""
    frame = fg.shot()
    state, _ = ui_state.detect(frame)
    if state != "quickmenu":
        return True
    fg.click(MENU_CLOSE_X)
    time.sleep(1.0)
    state2, _ = ui_state.detect(fg.shot())
    return state2 != "quickmenu"
