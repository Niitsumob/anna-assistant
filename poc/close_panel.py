"""关掉副本状态面板（用标准缩放点击）。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import panel_status as PS  # noqa: E402
import ui_state  # noqa: E402


def main() -> int:
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        PS.close_panel(c, verbose=True)
        time.sleep(0.8)
        st, _ = ui_state.detect(c.post_screencap().wait().get())
        print("现在状态:", st)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
