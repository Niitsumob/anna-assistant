"""调试：截当前画面、存图、打印 scene.where 判定。不改动游戏。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import scene  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = c.post_screencap().wait().get()
        if frame is None:
            print("截不到画面", flush=True)
            return 2
        print("where =", scene.where(frame), flush=True)
        st, sc = ui_state.detect(frame)
        print("ui_state:", st, {k: round(float(v), 2) for k, v in (sc or {}).items()
                                if isinstance(v, (int, float))}, flush=True)
        print("quickmenu:", scene.quickmenu_open(frame), flush=True)
        L.save_png(frame, OUT / "where_now.png")
        print("saved", OUT / "where_now.png", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
