"""界面导航（Agent 版）。

从 `poc/ui_actions.py` 移植，提供任务层的「打开某某界面 / 回城」动作。

所有坐标以 1280×720 为基准，随实际帧尺寸等比换算。

**重要约束（实测）**：
- 快捷菜单可以被拖动、翻页，所以菜单里的图标坐标**不可靠**。
  这里只保留面板未移动时的默认坐标，并在取不到时明确失败。
- HUD 上固定不动的图标（右下角那一簇）才是可靠目标。
- 点击需要 >= 30 ms 的按下时长，统一用 60 ms。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from common import ui_state

BASE_W, BASE_H = 1280, 720
HOLD_MS = 60

# ---- 城镇右下角图标簇（HUD 固定位置）
TOWN_ICON_MENU = (1113, 630)          # 「菜单」目录
TOWN_ICON_DUNGEON = (1200, 655)       # 「剧本快速入口」
TOWN_ICON_UNION = (1155, 648)         # Union 基地
TOWN_ICON_STATUS = (1190, 617)        # 状态面板
TOWN_ICON_PHOTO = (1227, 622)         # 拍照
TOWN_ICON_SHOP = (1112, 680)          # 商城（不使用）

# ---- 快捷菜单里的图标（面板未移动时才有效）
MENU_COL_X = [394, 513, 632, 751, 870]
MENU_ICON_BAG = (MENU_COL_X[1], 201)
MENU_ICON_QUEST = (MENU_COL_X[0], 294)
MENU_ICON_ENTRY_SYSTEM = (479, 535)
MENU_ICON_SETTINGS = (377, 534)
MENU_CLOSE_X = (1024, 141)


@dataclass
class NavResult:
    ok: bool
    state: str
    detail: str = ""

    def __str__(self) -> str:
        return f"ok={self.ok} state={self.state} {self.detail}"


def _scale(xy, frame_shape):
    h, w = frame_shape[:2]
    return (int(xy[0] * w / BASE_W), int(xy[1] * h / BASE_H))


def press(ctrl, frame_shape, xy, hold_ms=HOLD_MS, settle_s=0.0):
    """按下-保持-抬起。这是本机唯一稳定的点击写法。"""
    x, y = _scale(xy, frame_shape)
    ctrl.post_touch_down(x, y).wait()
    if hold_ms:
        time.sleep(hold_ms / 1000)
    ctrl.post_touch_up().wait()
    if settle_s:
        time.sleep(settle_s)


def shot(ctrl):
    return ctrl.post_screencap().wait().get()


def to_clean_town(ctrl, max_steps: int = 14, esc_wait: float = 1.0):
    """把界面压回「城镇且没有任何窗口」。

    每步先看状态再决定按不按 ESC —— ESC 是开关，连按会来回翻。
    """
    path: list[str] = []
    for _ in range(max_steps):
        frame = shot(ctrl)
        state, sc = ui_state.detect(frame)
        mass = sc.get("_mass", 0.0)
        path.append(state)
        if state == "town" and mass <= ui_state.TOWN_MASS_MAX:
            return ui_state.RecoveryReport(True, path, state)
        ctrl.post_click_key(0x1B).wait()
        time.sleep(esc_wait)
    frame = shot(ctrl)
    state, _ = ui_state.detect(frame)
    return ui_state.RecoveryReport(state == "town", path, state)


def to_menu_open(ctrl, max_steps: int = 8, esc_wait: float = 0.95):
    path: list[str] = []
    for _ in range(max_steps):
        frame = shot(ctrl)
        state, _ = ui_state.detect(frame)
        path.append(state)
        if state == "quickmenu":
            return ui_state.RecoveryReport(True, path, state)
        ctrl.post_click_key(0x1B).wait()
        time.sleep(esc_wait)
    frame = shot(ctrl)
    state, _ = ui_state.detect(frame)
    return ui_state.RecoveryReport(state == "quickmenu", path, state)


def open_bag(ctrl) -> NavResult:
    """打开背包。走快捷菜单，之后确认状态确实是 bag。"""
    rep = to_clean_town(ctrl)
    if not rep.reached:
        return NavResult(False, rep.final_state, f"回不到干净城镇：{rep}")
    rep = to_menu_open(ctrl)
    if not rep.reached:
        return NavResult(False, rep.final_state, f"打不开快捷菜单：{rep}")

    frame = shot(ctrl)
    press(ctrl, frame.shape, MENU_ICON_BAG, settle_s=1.6)
    after = shot(ctrl)
    state, sc = ui_state.detect(after)
    ok = state == "bag"
    detail = "" if ok else f"点背包后状态是 {state}（mass={sc.get('_mass', 0):.2f}）"
    if not ok:
        to_clean_town(ctrl)
    return NavResult(ok, state, detail)


def open_entry_system(ctrl) -> NavResult:
    """打开整合入场系统。用 HUD 右下角的固定图标，比走菜单可靠。"""
    rep = to_clean_town(ctrl)
    if not rep.reached:
        return NavResult(False, rep.final_state, f"回不到干净城镇：{rep}")

    frame = shot(ctrl)
    press(ctrl, frame.shape, TOWN_ICON_DUNGEON, settle_s=2.2)
    after = shot(ctrl)
    state, sc = ui_state.detect(after)
    ok = state == "entry"
    detail = "" if ok else f"点剧本入口后状态是 {state}（mass={sc.get('_mass', 0):.2f}）"
    if not ok:
        to_clean_town(ctrl)
    return NavResult(ok, state, detail)


def close_all(ctrl):
    """关掉所有窗口回到干净城镇。"""
    return to_clean_town(ctrl)
