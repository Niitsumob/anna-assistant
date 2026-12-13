"""看一眼当前游戏画面是哪个界面。

直接复用 `poc/ui_state.py` 的判定（城镇 / 面板 / 世界 …），
只是把它挂到 tools/ui 下面，避免界面层到处 sys.path。

只读，不发任何输入。
"""

from __future__ import annotations

import sys
from pathlib import Path

from .paths import app_root

WORKSPACE = app_root()
_POC = WORKSPACE / "poc"
if str(_POC) not in sys.path:
    sys.path.insert(0, str(_POC))

try:
    import ui_state  # noqa: E402
except Exception:  # noqa: BLE001
    ui_state = None


def detect(frame) -> str:
    if frame is None or ui_state is None:
        return "unknown"
    try:
        state, _scores = ui_state.detect(frame)
        return state
    except Exception:  # noqa: BLE001
        return "unknown"


STATE_LABEL = {
    "town": "城镇",
    "world": "副本 / 野外",
    "bag": "背包",
    "entry": "入场系统",
    "mail": "邮件",
    "quickmenu": "快捷菜单",
    "panel": "某个面板",
    "unknown": "认不出来",
}
