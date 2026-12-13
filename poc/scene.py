"""场景判定：现在到底在哪。

## 为什么单独搞一个（2026-12-13 踩的坑）

`ui_state.detect` 给的是「**像什么**」，不是「**现在在哪**」：

- **波动门选图界面**是盖在城镇上的浮层，城镇 HUD（右下那排按钮）**依然可见**，
  所以 `town` 分数一样是 0.98；
- 纯城镇下它又会把 `panel` / `quickmenu` 匹配成 1.0（HUD 图标撞模板）。

于是 `back_to_town` 判成「已在城镇」直接返回，人其实站在选图界面，
后面点「副本状态面板」当然点不开 —— 表现就是「在城镇却一直按 ESC」「面板打不开」。

所以这里用**各自的精确检测**来判：

| 场景 | 判据 |
|---|---|
| 选图界面 | `gate_scan.is_gate()`（刷新按钮/节点）或 `dungeon_gate.no_attempts_left()` |
| 整合入场系统 | `entry_ui.is_entry()`（窗口标题模板） |
| 副本状态面板 | `panel_geom.locate()`（面板标题模板） |
| 快捷菜单 | 标题模板 `poc/assets/quickmenu_title.png` |
| **干净的城镇** | 城镇 HUD 可见 **且上面四个都不是** |
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
QUICKMENU_TPL = WORKSPACE / "poc" / "assets" / "quickmenu_title.png"
#: 副本结算浮层（通关后自动弹出：「再次战斗 F2」/「移动到区域城市 F3」）
RESULT_TITLE_TPL = WORKSPACE / "poc" / "assets" / "result_menu_title.png"


def _imread(path):
    try:
        data = np.fromfile(str(path), np.uint8)
        return None if data.size == 0 else cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def _norm(frame):
    if frame is None:
        return None
    if frame.shape[:2] != (720, 1280):
        try:
            return cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        except Exception:  # noqa: BLE001
            return None
    return frame


def quickmenu_open(frame) -> bool:
    """「快捷菜单」是不是真的开着（标题模板）。"""
    tpl = _imread(QUICKMENU_TPL)
    f = _norm(frame)
    if f is None or tpl is None:
        return False
    h, w = f.shape[:2]
    band = f[int(h * 0.10):int(h * 0.20), int(w * 0.35):int(w * 0.65)]
    tg = cv2.cvtColor(np.ascontiguousarray(tpl), cv2.COLOR_BGR2GRAY)
    bg = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2GRAY)
    if bg.shape[0] < tg.shape[0] or bg.shape[1] < tg.shape[1]:
        return False
    return float(cv2.matchTemplate(bg, tg, cv2.TM_CCOEFF_NORMED).max()) >= 0.85


def result_menu_open(frame) -> bool:
    """副本结算浮层（通关后自动弹出的「再次战斗 / 移动到区域城市」）是不是开着。

    这**不是**快捷菜单：标题是英文「QUICK MENU」、在右侧竖排，
    和 ESC 呼出的快捷菜单完全不同；而且它盖在副本画面上，按 ESC 不会自动关。
    """
    tpl = _imread(RESULT_TITLE_TPL)
    f = _norm(frame)
    if f is None or tpl is None:
        return False
    h, w = f.shape[:2]
    band = f[int(h * 0.53):int(h * 0.62), int(w * 0.83):int(w * 0.98)]
    tg = cv2.cvtColor(np.ascontiguousarray(tpl), cv2.COLOR_BGR2GRAY)
    bg = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2GRAY)
    if bg.shape[0] < tg.shape[0] or bg.shape[1] < tg.shape[1]:
        return False
    return float(cv2.matchTemplate(bg, tg, cv2.TM_CCOEFF_NORMED).max()) >= 0.85


def where(frame) -> str:
    """返回场景名：gate / entry / panel / quickmenu / result / town / other。"""
    f = _norm(frame)
    if f is None:
        return "other"
    try:
        import entry_ui
        import gate_scan
        import panel_geom
        if panel_geom.locate(f) is not None:
            return "panel"
        # 菜单要排在 gate 前面：菜单开着时 `gate_scan.is_gate` 可能误判成选图界面
        if quickmenu_open(f):
            return "quickmenu"
        if result_menu_open(f):
            return "result"
        if gate_scan.is_gate(f):
            return "gate"
        if entry_ui.is_entry(f):
            return "entry"
    except Exception:  # noqa: BLE001
        pass
    try:
        import ui_state
        _st, sc = ui_state.detect(f)
        if float((sc or {}).get("town", 0) or 0) >= 0.5:
            return "town"
    except Exception:  # noqa: BLE001
        pass
    return "other"


def is_free_town(frame) -> bool:
    """是不是**干净的城镇**（没有任何浮层）。"""
    return where(frame) == "town"
