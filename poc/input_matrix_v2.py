"""M0 输入矩阵 v2（原生 1280x720，带按下时长）。

第一版用 `post_click`（按下和抬起之间没有间隔）测鼠标，结论不可靠。
实测发现：**封印者需要至少 30ms 的按下时长才认一次点击**
（0ms -> 没反应，30/60/100/150ms -> 都生效）。

所以这一版所有鼠标动作都改成 `touch_down` -> sleep(hold) -> `touch_up`。

观测载荷选「点快捷菜单里的背包图标，看背包面板是否弹出」：
- 面板状态由 Scene_QuickMenu 判定（深蓝占比）
- 背包弹出时 diff 约 0.65，且菜单会关闭
- 这个动作无害、可逆（ESC 关背包）、不消耗任何资源

用法：
    python poc\input_matrix_v2.py --kind mouse --mode foreground
    python poc\input_matrix_v2.py --kind keyboard --mode both
"""

from __future__ import annotations

import argparse
import gc
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

SCREENCAP = "FramePool"
HOLD_MS = 60                    # 实测最小 30ms，取 60ms 留余量
BAG_ICON = (513, 205)           # 快捷菜单里的「背包」图标，原生 720p
MENU_X = (1024, 141)            # 快捷菜单关闭按钮

KEY_METHODS = ["Seize", "SendMessage", "PostMessage", "LegacyEvent",
               "SendMessageWithCursorPos", "PostMessageWithCursorPos"]
MOUSE_METHODS = ["Seize", "SendMessage", "PostMessage",
                 "SendMessageWithCursorPos", "PostMessageWithCursorPos",
                 "SendMessageWithWindowPos", "PostMessageWithWindowPos",
                 "AnchoredTouch"]

# 背包弹出后整帧差异约 0.6+，菜单关闭本身只有 0.1 左右，用 0.3 分开
BAG_OPEN_DIFF = 0.30


def log(*a):
    print(*a, flush=True)


def open_ctrl(hwnd, mouse, key):
    return H.make_ctrl(hwnd, mouse, key, SCREENCAP)


def drop(c):
    try:
        c.post_inactive().wait()
    except Exception:  # noqa: BLE001
        pass
    del c
    gc.collect()


def fg_name(hwnd, occ):
    fg = L.foreground_window()
    if fg == hwnd:
        return "game"
    if fg == occ.hwnd:
        return "cover"
    return "other"


def press(ctrl, xy, hold_ms=HOLD_MS):
    """按下-保持-抬起。这是本机唯一能稳定触发点击的写法。"""
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    if hold_ms:
        time.sleep(hold_ms / 1000)
    ctrl.post_touch_up().wait()


def close_everything(hwnd):
    """把背包等窗口和快捷菜单都关掉，最终停在「菜单关闭」状态。

    注意：ESC 是**开关**快捷菜单，不是「一直关」。按 5 次会把它打开。
    所以这里先按几次清掉别的窗口，再用状态检查把菜单确定压成关闭。
    """
    c = open_ctrl(hwnd, "Seize", "Seize")
    # 先按 2 次清掉可能开着的背包/商店之类的窗口
    for _ in range(2):
        c.post_click_key(0x1B).wait()
        time.sleep(0.55)
    # 再按状态把菜单确定关掉
    H.ensure_menu_closed(c)
    img = c.post_screencap().wait().get()
    drop(c)
    return img


def open_menu(hwnd):
    """在前台用可信方式打开快捷菜单，返回是否成功。"""
    L.focus_window(hwnd)
    time.sleep(0.3)
    c = open_ctrl(hwnd, "Seize", "Seize")
    for _ in range(4):
        img = c.post_screencap().wait().get()
        if H.menu_open(img):
            drop(c)
            return True
        c.post_click_key(0x1B).wait()
        time.sleep(0.85)
    drop(c)
    return False


def case_mouse(hwnd, method, mode, occ):
    row = {"kind": "mouse", "method": method, "mode": mode}
    try:
        close_everything(hwnd)
        if not open_menu(hwnd):
            row["error"] = "无法打开快捷菜单"
            return row
        if mode == "occluded":
            occ.show()
            time.sleep(0.6)
        else:
            L.focus_window(hwnd)
            time.sleep(0.3)
        row["fg_before"] = fg_name(hwnd, occ)

        c = open_ctrl(hwnd, method, "Seize")
        a = c.post_screencap().wait().get()
        if not H.menu_open(a):
            row["error"] = "前置检查：菜单不是打开态"
            drop(c)
            return row

        press(c, BAG_ICON)
        row["fg_after_send"] = fg_name(hwnd, occ)
        time.sleep(1.3)
        b = c.post_screencap().wait().get()
        d = L.diff_ratio(a, b)
        row["diff"] = round(d, 4)
        row["delivered"] = bool(d > BAG_OPEN_DIFF)
        drop(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "occluded":
            occ.hide()
            time.sleep(0.25)
        try:
            close_everything(hwnd)
        except Exception:  # noqa: BLE001
            pass
    return row


def case_keyboard(hwnd, method, mode, occ):
    row = {"kind": "keyboard", "method": method, "mode": mode}
    try:
        close_everything(hwnd)
        if mode == "occluded":
            occ.show()
            time.sleep(0.6)
        else:
            L.focus_window(hwnd)
            time.sleep(0.3)
        row["fg_before"] = fg_name(hwnd, occ)

        c = open_ctrl(hwnd, "Seize", method)
        a = c.post_screencap().wait().get()
        if H.menu_open(a):
            row["error"] = "前置检查：菜单已打开"
            drop(c)
            return row
        c.post_click_key(0x1B).wait()
        row["fg_after_send"] = fg_name(hwnd, occ)
        time.sleep(0.9)
        b = c.post_screencap().wait().get()
        row["delivered"] = bool(H.menu_open(b))
        drop(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "occluded":
            occ.hide()
            time.sleep(0.25)
        try:
            close_everything(hwnd)
        except Exception:  # noqa: BLE001
            pass
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="both", choices=["keyboard", "mouse", "both"])
    ap.add_argument("--mode", default="both", choices=["foreground", "occluded", "both"])
    ap.add_argument("--tag", default="input_v2")
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        log("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    if (cw, ch) != (1280, 720):
        log(f"客户区 {cw}x{ch} 不是 1280x720")
        return 1

    occ = H.Occluder()
    rows = []
    modes = ["foreground", "occluded"] if args.mode == "both" else [args.mode]
    kinds = ["keyboard", "mouse"] if args.kind == "both" else [args.kind]

    try:
        for mode in modes:
            for kind in kinds:
                methods = KEY_METHODS if kind == "keyboard" else MOUSE_METHODS
                for m in methods:
                    for rep in range(args.repeat):
                        log(f"\n>>> {mode} / {kind} / {m} #{rep + 1}")
                        fn = case_keyboard if kind == "keyboard" else case_mouse
                        row = fn(hwnd, m, mode, occ)
                        row["rep"] = rep
                        rows.append(row)
                        log("    " + str(row))
                        H.save_rows(rows, args.tag)
    finally:
        occ.hide()
        L.focus_window(hwnd)

    for mode in modes:
        for kind in kinds:
            sub = [r for r in rows if r["mode"] == mode and r["kind"] == kind]
            if not sub:
                continue
            log(f"\n\n### {mode} / {kind}\n")
            log(H.table(sub, ["method", "fg_before", "fg_after_send", "delivered",
                              "diff", "error"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
