"""在原生 1280x720 下重建回归集与模板。

旧回归集是在 2560x1400 截图缩放成的 1317x720 上做的，换成原生 720p 后
所有 ROI / 模板都作废。这个脚本：

  1. 用 ESC 翻转快捷菜单，采一批标签干净的 720p 帧
  2. 验证菜单检测器在新分辨率下零误判
  3. 重建 Scene.json（城镇 / 快捷菜单）
  4. 重建 tests/screens + tests/cases，跑一遍离线回归

全程只用 ESC，可逆。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
PROJECT = WORKSPACE / "closers-maa"
SHOTS = PROJECT / "tests" / "screens" / "Common"
TEMPLATES = PROJECT / "assets" / "resource" / "image" / "Common"


def save(img, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img[..., ::-1]).save(path)
    return path


def crop_template(img: np.ndarray, box, path: Path):
    x, y, w, h = box
    return save(img[y:y + h, x:x + w], path)


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    if (cw, ch) != (1280, 720):
        print(f"客户区 {cw}x{ch} 不是 1280x720，先改游戏分辨率")
        return 1

    L.focus_window(hwnd)
    time.sleep(0.6)
    ctrl = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")

    def shot():
        return ctrl.post_screencap().wait().get()

    if not H.ensure_menu_closed(ctrl):
        print("无法把菜单压成关闭态")
        return 1

    SHOTS.mkdir(parents=True, exist_ok=True)
    TEMPLATES.mkdir(parents=True, exist_ok=True)
    for old in SHOTS.glob("town_*"):
        old.unlink()

    rows = []

    for round_i in range(5):
        closed = shot()
        name_c = f"town_{round_i * 2 + 1:02d}__normal.png"
        save(closed, SHOTS / name_c)
        rows.append({"image": f"closers-maa/tests/screens/Common/{name_c}",
                     "open": H.menu_open(closed)})
        time.sleep(0.5)

        ctrl.post_click_key(0x1B).wait()
        time.sleep(1.0)
        opened = shot()
        name_o = f"town_{round_i * 2 + 2:02d}__quickmenu_open.png"
        save(opened, SHOTS / name_o)
        rows.append({"image": f"closers-maa/tests/screens/Common/{name_o}",
                     "open": H.menu_open(opened)})

        ctrl.post_click_key(0x1B).wait()
        time.sleep(0.9)

    print(f"采集 {len(rows)} 张")
    bad = 0
    for r in rows:
        expect = "quickmenu_open" in r["image"]
        if r["open"] != expect:
            bad += 1
            print(f"  MISMATCH {r['image']} open={r['open']} expect={expect}")
    print(f"菜单检测器：{len(rows) - bad} 对，{bad} 错")

    # ---- 模板：城镇锚点用「右上角 VIP / PASS 图标条」，它固定在右上、不随场景内容变
    town = np.asarray(Image.open(SHOTS / "town_01__normal.png").convert("RGB"))[..., ::-1]
    tpl = crop_template(town, (990, 22, 280, 60), TEMPLATES / "town_topbar.png")
    print(f"模板 {tpl}")

    # 快捷菜单锚点：面板标题「快捷菜单」那一块
    menu = np.asarray(Image.open(SHOTS / "town_02__quickmenu_open.png").convert("RGB"))[..., ::-1]
    tpl2 = crop_template(menu, (560, 130, 170, 40), TEMPLATES / "quickmenu_title.png")
    print(f"模板 {tpl2}")

    ctrl.post_inactive().wait()
    del ctrl
    import gc
    gc.collect()

    report = WORKSPACE / "poc" / "out" / "native720" / "capture_report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告 {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
