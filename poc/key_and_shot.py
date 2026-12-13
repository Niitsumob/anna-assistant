"""按一个键然后截图（摸界面用）。

    python poc/key_and_shot.py ESC poc/out/x.png [等待秒数] [次数]
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import m0_lib as L  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    key = sys.argv[1]
    out = Path(sys.argv[2])
    wait = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5
    times = int(sys.argv[4]) if len(sys.argv) > 4 else 1

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        for i in range(times):
            KB.tap(key)
            time.sleep(wait)
        img = c.post_screencap().wait().get()
        out.parent.mkdir(parents=True, exist_ok=True)
        L.save_png(img, out)
        print(f"按 {key} x{times} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
