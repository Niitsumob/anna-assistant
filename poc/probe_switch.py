"""摸角色切换界面用。

    python poc/probe_switch.py gate     # 只到选图界面并截图
    python poc/probe_switch.py click X Y out.png   # 到选图界面后点一下再截图
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import dungeon_farm as F  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "gate"
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT = L.OUT_DIR
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        if not F.enter_wavegate(c, verbose=True):
            print("没能到选图界面")
            return 1
        img = c.post_screencap().wait().get()
        L.save_png(img, OUT / "gate_now.png")
        print("选图界面截图 -> poc/out/gate_now.png")

        if mode == "click":
            x, y = int(sys.argv[2]), int(sys.argv[3])
            out = Path(sys.argv[4])
            c.post_click(x, y).wait()
            time.sleep(1.6)
            L.save_png(c.post_screencap().wait().get(), out)
            print(f"点了 ({x},{y}) -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
