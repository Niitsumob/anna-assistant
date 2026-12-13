"""在原生 1280x720 下重建所有识别参数。

旧的 ROI / 阈值是在 2560x1400 截图缩放后（1317x720）上量的，换成原生 720p 之后
全部作废。这个脚本重新采一整套：

  1. 抓若干张「快捷菜单关闭」和「菜单打开」的帧
  2. 量菜单面板的精确几何
  3. 量一个能干净区分开/关的 ROI 和颜色条件
  4. 存成标注好的回归截图

全程只用 ESC 翻转菜单，可逆、不消耗任何资源。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "native720"


def save(img, name):
    OUT.mkdir(parents=True, exist_ok=True)
    return L.save_png(img, OUT / name)


def panel_bbox(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """面板 = 一大片深蓝区域。用 HSV 找连通块。"""
    import cv2
    hsv = cv2.cvtColor(img[..., :3].copy(), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (95, 90, 25), (130, 255, 165))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if n <= 1:
        return None
    areas = stats[1:, 4]
    # 取面积最大的几块合并
    order = np.argsort(areas)[::-1][:3]
    boxes = [stats[i + 1] for i in order if areas[i] > 20000]
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return int(x0), int(y0), int(x1 - x0), int(y1 - y0)


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    print(f"hwnd={hwnd} client={cw}x{ch}")

    L.focus_window(hwnd)
    time.sleep(0.6)
    ctrl = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")

    def shot():
        return ctrl.post_screencap().wait().get()

    # ---- 确保关闭状态
    for _ in range(5):
        img = shot()
        if not H.menu_open(img):
            break
        ctrl.post_click_key(0x1B).wait()
        time.sleep(0.9)

    closed = []
    for i in range(3):
        closed.append(shot().copy())
        save(closed[-1], f"closed_{i:02d}.png")
        time.sleep(0.7)
    print(f"关闭态 {len(closed)} 张，shape={closed[0].shape}")

    # ---- 打开
    ctrl.post_click_key(0x1B).wait()
    time.sleep(1.1)
    opened = []
    for i in range(3):
        opened.append(shot().copy())
        save(opened[-1], f"open_{i:02d}.png")
        time.sleep(0.6)
    print(f"打开态 {len(opened)} 张")

    # ---- 量面板
    print("\n面板几何：")
    boxes = []
    for i, img in enumerate(opened):
        bb = panel_bbox(img)
        boxes.append(bb)
        print(f"  open_{i:02d}: {bb}")

    valid = [b for b in boxes if b]
    if valid:
        x = min(b[0] for b in valid)
        y = min(b[1] for b in valid)
        x2 = max(b[0] + b[2] for b in valid)
        y2 = max(b[1] + b[3] for b in valid)
        print(f"  合并包围盒: x={x} y={y} w={x2 - x} h={y2 - y}")

    # ---- 关掉菜单，恢复原状
    ctrl.post_click_key(0x1B).wait()
    time.sleep(1.0)
    print(f"\n菜单已关闭: {not H.menu_open(shot())}")

    ctrl.post_inactive().wait()
    del ctrl
    import gc
    gc.collect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
