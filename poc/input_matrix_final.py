"""M0 输入矩阵（原生 1280x720）。

观测载荷：

  键盘 —— ESC 翻转「快捷菜单」，判定用 ROI 深蓝占比（开 ~0.87 / 关 ~0.05）
  鼠标 —— 菜单打开时点右上角 X 关闭，判定 = 菜单状态从开变成关
          X 的实测坐标是 (1024, 141)（原生 720p）

两种场景：
  foreground  游戏在前台，真实发送输入
  occluded    一个全屏纯色窗口盖住游戏并占据前台，再向游戏窗口发消息

已知坑（第一夜踩过，别重犯）：
- 同一时刻只保留一个 Win32 控制器，DXGI Desktop Duplication 有句柄上限
- 截图统一用 FramePool：前后台都能用，不受数量限制
- 后台段每轮都 show/hide 全屏遮挡窗口，次数多了容易出事，
  所以 occluded 只对"被测方法"这一个动作生效，前后准备都在前台做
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
KEY_METHODS = [
    "Seize", "SendMessage", "PostMessage", "LegacyEvent",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
]
MOUSE_METHODS = [
    "Seize", "SendMessage", "PostMessage",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
    "SendMessageWithWindowPos", "PostMessageWithWindowPos", "AnchoredTouch",
]
MENU_X = (1024, 141)          # 快捷菜单关闭按钮，原生 720p 实测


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
    return f"other"


def reset_closed(hwnd):
    L.focus_window(hwnd)
    time.sleep(0.35)
    c = open_ctrl(hwnd, "Seize", "Seize")
    ok = H.ensure_menu_closed(c)
    drop(c)
    return ok


def case_keyboard(hwnd, method, mode, occ):
    row = {"kind": "keyboard", "method": method, "mode": mode}
    try:
        if not reset_closed(hwnd):
            row["error"] = "无法把菜单压成关闭态"
            return row
        if mode == "occluded":
            occ.show()
            time.sleep(0.6)
        else:
            L.focus_window(hwnd)
            time.sleep(0.35)
        row["fg_before"] = fg_name(hwnd, occ)

        c = open_ctrl(hwnd, "Seize", method)
        a = c.post_screencap().wait().get()
        if H.menu_open(a):
            row["error"] = "前置检查仍是打开态"
            drop(c)
            return row
        c.post_click_key(0x1B).wait()
        row["fg_after_send"] = fg_name(hwnd, occ)
        time.sleep(0.9)
        b = c.post_screencap().wait().get()
        row["delivered"] = bool(H.menu_open(b))
        row["fg_after_shot"] = fg_name(hwnd, occ)
        drop(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "occluded":
            occ.hide()
            time.sleep(0.25)
        try:
            reset_closed(hwnd)
        except Exception:  # noqa: BLE001
            pass
    return row


def case_mouse(hwnd, method, mode, occ):
    """菜单打开 -> 被测方式点 X -> 看是否关闭。"""
    row = {"kind": "mouse", "method": method, "mode": mode}
    try:
        # 前台把菜单打开（用可信的 Seize 键盘）
        if not reset_closed(hwnd):
            row["error"] = "无法把菜单压成关闭态"
            return row
        ctr = open_ctrl(hwnd, "Seize", "Seize")
        ctr.post_click_key(0x1B).wait()
        drop(ctr)
        time.sleep(0.9)

        if mode == "occluded":
            occ.show()
            time.sleep(0.6)
        else:
            L.focus_window(hwnd)
            time.sleep(0.35)
        row["fg_before"] = fg_name(hwnd, occ)

        c = open_ctrl(hwnd, method, "Seize")
        a = c.post_screencap().wait().get()
        if not H.menu_open(a):
            row["error"] = "前置检查不是打开态"
            drop(c)
            return row

        c.post_click(MENU_X[0], MENU_X[1]).wait()
        row["fg_after_send"] = fg_name(hwnd, occ)
        time.sleep(1.0)
        b = c.post_screencap().wait().get()
        row["delivered"] = bool(not H.menu_open(b))
        row["fg_after_shot"] = fg_name(hwnd, occ)
        drop(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "occluded":
            occ.hide()
            time.sleep(0.25)
        try:
            reset_closed(hwnd)
        except Exception:  # noqa: BLE001
            pass
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="both", choices=["keyboard", "mouse", "both"])
    ap.add_argument("--mode", default="both", choices=["foreground", "occluded", "both"])
    ap.add_argument("--tag", default="input_720")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        log("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    if (cw, ch) != (1280, 720):
        log(f"客户区 {cw}x{ch}，不是 1280x720，先改分辨率")
        return 1

    occ = H.Occluder()
    rows = []
    modes = ["foreground", "occluded"] if args.mode == "both" else [args.mode]
    kinds = ["keyboard", "mouse"] if args.only == "both" else [args.only]

    try:
        for mode in modes:
            for kind in kinds:
                methods = KEY_METHODS if kind == "keyboard" else MOUSE_METHODS
                for m in methods:
                    log(f"\n>>> {mode} / {kind} / {m}")
                    fn = case_keyboard if kind == "keyboard" else case_mouse
                    row = fn(hwnd, m, mode, occ)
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
            log(H.table(sub, ["method", "fg_before", "fg_after_send", "delivered", "error"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
