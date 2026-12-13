"""滚动读完技能窗口的「主动」列表。

上次的教训：点到了「被动」页签，而不是滚动列表。
这次：
  1. 先确认在「主动」页签
  2. 把指针放到列表中间，用滚轮往下翻
  3. 每翻一页截一张，同时悬停读 tooltip

跑法：
    python poc\\skill_scroll.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3" / "skills3"

TAB_ACTIVE = (62, 51)       # 「主动」页签
LIST_CENTER = (150, 400)    # 列表中间，用于滚轮


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        fg._ctrl.post_click_key(0x4B).wait()
        time.sleep(1.8)

        # 确保回到「主动」页
        fg.click(TAB_ACTIVE); time.sleep(1.0)
        base = fg.shot()
        L.save_png(base, OUT / "active_00.png")
        print("主动页已确认", flush=True)

        # 滚轮往下翻，每页截一张
        for i in range(1, 7):
            fg._ctrl.post_touch_move(*LIST_CENTER).wait()
            time.sleep(0.2)
            fg._ctrl.post_scroll(0, -240).wait()
            time.sleep(0.9)
            frame = fg.shot()
            L.save_png(frame, OUT / f"active_{i:02d}.png")
            # 顺手读第一行的 tooltip
            fg._ctrl.post_touch_move(150, 160).wait()
            time.sleep(1.2)
            tip = fg.shot()
            L.save_png(tip, OUT / f"active_{i:02d}_tip.png")
            print(f"  第 {i} 页已存", flush=True)

        fg._ctrl.post_click_key(0x1B).wait()
        time.sleep(1.0)

    print(f"\n写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
