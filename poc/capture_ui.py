"""在原生 720p 下采一套「界面任务」用的截图与模板（带状态校验版）。

每一步都先确认当前状态再动作，避免 ESC 开关特性把流程搞乱
（ESC 是开关快捷菜单，不是"一直关"）。

采集内容：
  town          城镇（无任何窗口）
  quickmenu     快捷菜单
  bag           背包
  entry_system  整合入场系统

跑法：
    python poc\capture_ui.py
"""

from __future__ import annotations

import gc
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
SHOTS = WORKSPACE / "closers-maa" / "tests" / "screens" / "UI"
TEMPLATES = WORKSPACE / "closers-maa" / "assets" / "resource" / "image" / "Common"

HOLD_MS = 60
BAG_ICON = (513, 205)
DUNGEON_ICON = (1200, 655)


def save(img, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img[..., ::-1]).save(path)
    return path


def press(ctrl, xy, hold_ms=HOLD_MS):
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(hold_ms / 1000)
    ctrl.post_touch_up().wait()


class Ui:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.ctrl = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")

    def shot(self):
        return self.ctrl.post_screencap().wait().get()

    def esc(self, wait=0.8):
        self.ctrl.post_click_key(0x1B).wait()
        time.sleep(wait)

    def menu_open(self):
        return H.menu_open(self.shot())

    def force_closed(self):
        """把快捷菜单确定压成关闭。"""
        for _ in range(5):
            if not self.menu_open():
                return True
            self.esc(0.85)
        return not self.menu_open()

    def force_open(self):
        for _ in range(5):
            if self.menu_open():
                return True
            self.esc(0.85)
        return self.menu_open()

    def close_window(self):
        """关掉一个功能窗口（背包、入场系统等）：ESC 一次。"""
        self.esc(1.1)

    def close(self):
        try:
            self.ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
        del self.ctrl
        gc.collect()


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    L.focus_window(win.hwnd)
    time.sleep(0.5)

    ui = Ui(win.hwnd)
    SHOTS.mkdir(parents=True, exist_ok=True)
    TEMPLATES.mkdir(parents=True, exist_ok=True)

    # 1. 清到「无窗口」状态：先关可能开着的窗口，再把菜单压成关闭
    ui.close_window()
    ok = ui.force_closed()
    print(f"[1] 清空界面 menu_closed={ok}")
    if not ok:
        print("    清理失败，中止")
        ui.close()
        return 1

    town = ui.shot()
    save(town, SHOTS / "town.png")
    print(f"[2] town 已存，menu={H.menu_open(town)}")

    # 2. 快捷菜单
    if not ui.force_open():
        print("[3] 打开快捷菜单失败")
        ui.close()
        return 1
    menu = ui.shot()
    save(menu, SHOTS / "quickmenu.png")
    print(f"[3] quickmenu 已存，menu={H.menu_open(menu)}")
    save(menu[130:170, 560:730], TEMPLATES / "quickmenu_title.png")

    # 3. 背包
    press(ui.ctrl, BAG_ICON)
    time.sleep(1.6)
    bag = ui.shot()
    d_bag = L.diff_ratio(town, bag)
    save(bag, SHOTS / "bag.png")
    print(f"[4] bag 已存，与 town 差异={d_bag:.3f}，menu={H.menu_open(bag)}")

    # 关背包：ESC 一次。关掉后可能菜单会开，再压一次关闭。
    ui.close_window()
    ui.force_closed()
    time.sleep(0.4)

    # 4. 整合入场系统
    press(ui.ctrl, DUNGEON_ICON)
    time.sleep(2.2)
    entry = ui.shot()
    d_entry = L.diff_ratio(town, entry)
    save(entry, SHOTS / "entry_system.png")
    print(f"[5] entry_system 已存，与 town 差异={d_entry:.3f}，menu={H.menu_open(entry)}")

    # 5. 复原
    ui.close_window()
    ui.force_closed()
    back = ui.shot()
    save(back, SHOTS / "town_after.png")
    print(f"[6] 复原，与 town 差异={L.diff_ratio(town, back):.3f}，menu={H.menu_open(back)}")

    ui.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
