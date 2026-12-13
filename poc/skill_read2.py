"""悬停读技能描述。

技能窗口里描述是**悬停 tooltip**，点一下反而没有。
所以这里只把指针移到每一行上，等 tooltip 弹出来再截。

跑法：
    python poc\\skill_read2.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3" / "skills2"

LIST_X = 150
LIST_Y = [155, 227, 300, 368, 437, 508, 578]

# tooltip 覆盖的区域（技能窗口内，列表右侧那块）
TIP_BOX = (140, 170, 230, 400)


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        fg._ctrl.post_click_key(0x4B).wait()
        time.sleep(1.8)
        print("技能窗口已打开", flush=True)

        for i, y in enumerate(LIST_Y):
            fg._ctrl.post_touch_move(LIST_X, y).wait()
            time.sleep(1.4)
            frame = fg.shot()
            L.save_png(frame, OUT / f"tip_{i:02d}_full.png")
            x, ty, w, h = TIP_BOX
            L.save_png(frame[ty:ty + h, x:x + w], OUT / f"tip_{i:02d}.png")
            print(f"  行 {i} y={y} 已存", flush=True)

        fg._ctrl.post_click_key(0x1B).wait()
        time.sleep(1.0)

    print(f"\n写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
