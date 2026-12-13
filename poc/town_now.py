"""调试：从当前画面回城镇。只调 farm_rotate.back_to_town。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import farm_rotate as FR  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import scene  # noqa: E402

OUT = L.OUT_DIR


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = c.post_screencap().wait().get()
        print("起始场景:", scene.where(frame), flush=True)
        ok = FR.back_to_town(c, verbose=True)
        print("back_to_town ->", ok, flush=True)
        frame = c.post_screencap().wait().get()
        print("结束场景:", scene.where(frame), flush=True)
        L.save_png(frame, OUT / "back_to_town_after.png")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
