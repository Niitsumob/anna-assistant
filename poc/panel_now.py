"""调试：在城镇打开副本状态面板，存图 + 打印几何。跑完会关掉面板。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import panel_geom as PG  # noqa: E402
import panel_status as PS  # noqa: E402

OUT = L.OUT_DIR


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = PS.open_panel(c, verbose=True)
        if frame is None:
            print("打不开面板", flush=True)
            return 2
        L.save_png(frame, OUT / "panel_now.png")
        geom = PG.locate(frame)
        print("geom:", geom, flush=True)
        if geom is not None:
            print("exit point:", geom.point(PS.EXIT_BTN), flush=True)
        time.sleep(0.5)
        PS.close_panel(c, verbose=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
