"""看一眼游戏当前状态，不发送任何输入。

抓一帧（FramePool，后台可用）存到 poc/out/peek.png，并打印 ui_state 判定。
用来在动手前确认「现在在城镇 / 副本 / 训练场 / 某个弹窗」。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_state  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"


def main() -> int:
    win = H.find_game()
    if not win:
        print("FAIL  没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    print(f"hwnd={hwnd}  fg={'game' if L.foreground_window() == hwnd else L.foreground_window()}")

    ctrl = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")
    try:
        time.sleep(0.3)
        frame = ctrl.post_screencap().wait().get()
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        del ctrl

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "peek.png"
    L.save_png(frame, path)

    state, sc = ui_state.detect(frame)
    print(f"state={state}  mass={sc.get('_mass', 0):.3f}")
    for k in ("bag", "entry", "mail", "quickmenu", "town"):
        print(f"  {k:9} {sc.get(k, 0):.3f}")
    print(f"tpl={L.image_stats(frame)}")
    print(f"PNG={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
