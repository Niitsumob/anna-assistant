"""把技能窗口里每个技能的详细描述截下来。

技能窗口（按 K 打开）左边是技能列表，右边「详细信息」有立绘 + 描述。
逐行点一下，把右半边存成图，之后人工读描。

跑法：
    python poc\\skill_read.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "m3" / "skills"

# 技能窗口左侧列表的行位置（1280x720）
LIST_X = 150
LIST_Y = [155, 227, 300, 368, 437, 508, 578, 648]

# 右侧详细信息面板
DETAIL_BOX = (320, 10, 340, 520)
# 描述文字区域（面板下半部分）
DESC_BOX = (320, 210, 340, 330)


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        # 打开技能窗口
        fg._ctrl.post_click_key(0x4B).wait()
        time.sleep(1.8)
        base = fg.shot()
        L.save_png(base, OUT / "skill_window.png")
        print("技能窗口已打开", flush=True)

        for i, y in enumerate(LIST_Y):
            fg.click((LIST_X, y)); time.sleep(1.0)
            frame = fg.shot()
            L.save_png(frame, OUT / f"skill_{i:02d}_full.png")
            x, ty, w, h = DETAIL_BOX
            L.save_png(frame[ty:ty + h, x:x + w], OUT / f"skill_{i:02d}_detail.png")
            x2, y2, w2, h2 = DESC_BOX
            L.save_png(frame[y2:y2 + h2, x2:x2 + w2], OUT / f"skill_{i:02d}_desc.png")
            print(f"  第 {i} 行 ({LIST_X},{y}) 已存", flush=True)

        # 切到「被动」页签看看
        fg.click((128, 51)); time.sleep(1.2)
        p = fg.shot()
        L.save_png(p, OUT / "passive_tab.png")
        print("被动页已存", flush=True)

        # 关掉
        fg._ctrl.post_click_key(0x1B).wait()
        time.sleep(1.2)

    print(f"\n全部写入 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
