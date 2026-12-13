"""读技能描述：找出带位移的技能。

上次失败的原因：用了 click，结果点到了页签/按钮。
这次只用 **post_touch_move**（纯移动，不按键），让 tooltip 自己弹出来。

流程：
  1. 按 K 打开技能窗口
  2. 点一次「主动」页签（这是唯一一次点击）
  3. 之后只用 move 悬停每一行，等 tooltip 出现，截图
  4. 不点任何地方，最后按 ESC 关闭

跑法：
    python poc\\skill_desc.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3" / "desc"

TAB_ACTIVE = (62, 51)
LIST_X = 150
LIST_Y = [155, 227, 300, 368, 437, 508, 578, 640]

# tooltip 大致覆盖区域（技能窗口 + 右侧面板）
TIP_BOX = (145, 175, 480, 320)


def click(ctrl, xy, settle=1.0):
    ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.25)
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.05)
    ctrl.post_touch_up().wait()
    time.sleep(settle)


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        fg._ctrl.post_click_key(0x4B).wait()
        time.sleep(2.0)
        click(fg._ctrl, TAB_ACTIVE, 1.4)
        L.save_png(fg.shot(), OUT / "tab_active.png")
        print("主动页已确认", flush=True)

        for i, y in enumerate(LIST_Y):
            # 先把指针挪开，避免残留 tooltip
            fg._ctrl.post_touch_move(700, 600).wait()
            time.sleep(0.4)
            # 悬停到目标行
            fg._ctrl.post_touch_move(LIST_X, y).wait()
            time.sleep(1.6)
            frame = fg.shot()
            L.save_png(frame, OUT / f"row_{i:02d}.png")
            x, ty, w, h = TIP_BOX
            L.save_png(frame[ty:ty + h, x:x + w], OUT / f"row_{i:02d}_tip.png")
            print(f"  行 {i} y={y} 已存", flush=True)

        # 只按 ESC 关闭，不做任何点击
        fg._ctrl.post_click_key(0x1B).wait()
        time.sleep(1.2)
        L.save_png(fg.shot(), OUT / "after_close.png")

    print(f"\n写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
