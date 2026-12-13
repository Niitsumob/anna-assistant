"""调试：在当前画面（选图界面）执行一次「领奖」，打印前后节点状态。

用法：
    powershell -File poc\\run_elevated.ps1 -Script "C:\\DSH\\AIWORK\\poc\\claim_now.py"

只领奖、不刷新、不点开始战斗。跑完会存前后两张截图到 poc/out/claim_now_*.png。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import dungeon_gate as gate  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR


def show(title, ctrl):
    frame = ctrl.post_screencap().wait().get()
    print(f"-- {title} --", flush=True)
    if not gate.is_gate(frame):
        print("  不是选图界面", flush=True)
        return None
    nodes = GS.find_nodes(frame)
    for nd in nodes:
        print(f"  ({nd['x']:3d},{nd['y']:3d}) {nd['color']:6s} "
              f"chest={nd.get('chest')} selected={nd['selected']}", flush=True)
    return frame


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    print(f"窗口 {win.hwnd} {win.window_name}", flush=True)

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        before = show("领奖前", c)
        if before is None:
            return 2
        L.save_png(before, OUT / "claim_now_before.png")

        n = gate.claim_pending(c, verbose=True)
        print(f"claim_pending -> {n}", flush=True)

        time.sleep(0.8)
        after = show("领奖后", c)
        if after is not None:
            L.save_png(after, OUT / "claim_now_after.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
