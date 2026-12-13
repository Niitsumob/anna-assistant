"""M0 diagnostics: what state is the game in right now, and does ESC toggle it?

Prints menu_open / navy ratio / foreground before and after each ESC, so the
resetter can be trusted. Run elevated.
"""

from __future__ import annotations

import gc
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402


def main():
    win = H.find_game()
    if not win:
        print("game window not found")
        return 1
    hwnd = win.hwnd
    L.focus_window(hwnd)
    time.sleep(0.5)
    print(f"fg={L.foreground_title()!r} is_game={L.foreground_window() == hwnd}")

    c = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")
    try:
        for i in range(6):
            img = c.post_screencap().wait().get()
            print(f"[{i}] before: open={H.menu_open(img)} ratio={H.roi_navy_ratio(img):.4f} "
                  f"fg={'game' if L.foreground_window() == hwnd else L.foreground_window()}")
            L.save_png(img, L.OUT_DIR / "diag" / f"step{i:02d}_before.png")
            c.post_click_key(0x1B).wait()
            time.sleep(1.0)
            img2 = c.post_screencap().wait().get()
            print(f"[{i}]  after: open={H.menu_open(img2)} ratio={H.roi_navy_ratio(img2):.4f}")
            L.save_png(img2, L.OUT_DIR / "diag" / f"step{i:02d}_after.png")
            time.sleep(0.4)
    finally:
        try:
            c.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        del c
        gc.collect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
