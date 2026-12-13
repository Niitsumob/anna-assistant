"""点一个坐标然后截图（摸界面用）。

必须用「先 hover 再按下 40ms」那一套 —— `post_click` 是 0ms 按下，游戏会吃掉。

    python poc/click_and_shot.py 1185 620 poc/out/panel.png [等待秒数]
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402


def real_click(ctrl, x: int, y: int, hold: float = 0.05) -> None:
    ctrl.post_touch_move(x, y).wait()
    time.sleep(0.22)
    ctrl.post_touch_down(x, y).wait()
    time.sleep(hold)
    ctrl.post_touch_up().wait()


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    x, y = int(sys.argv[1]), int(sys.argv[2])
    out = Path(sys.argv[3])
    wait = float(sys.argv[4]) if len(sys.argv) > 4 else 1.5

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        real_click(c, x, y)
        time.sleep(wait)
        img = c.post_screencap().wait().get()
        out.parent.mkdir(parents=True, exist_ok=True)
        L.save_png(img, out)
        print(f"点 ({x},{y}) -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
