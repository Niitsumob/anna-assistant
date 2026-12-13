"""M0 截图矩阵（前台 / 被遮挡 两种状态）。

只截图，不做任何输入。对封印者窗口用每种 screencap 方式连续抓 N 帧，记录：
是否成功、原始分辨率、单帧耗时中位数、是否黑图、是否只含客户区、前后台表现是否一致。

    python poc/screencap_matrix.py --state foreground
    python poc/screencap_matrix.py --state occluded
    python poc/screencap_matrix.py --state minimized     # 仅记录现象，基线里不会用最小化

注意：游戏窗口在 2560x1440 屏幕上被系统无边框拉满，客户区是 2560x1400。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402
from maa.toolkit import Toolkit  # noqa: E402

METHODS = [
    ("GDI", define.MaaWin32ScreencapMethodEnum.GDI),
    ("FramePool", define.MaaWin32ScreencapMethodEnum.FramePool),
    ("DXGI_DesktopDup_Window", define.MaaWin32ScreencapMethodEnum.DXGI_DesktopDup_Window),
    ("PrintWindow", define.MaaWin32ScreencapMethodEnum.PrintWindow),
    ("ScreenDC", define.MaaWin32ScreencapMethodEnum.ScreenDC),
    ("DXGI_DesktopDup", define.MaaWin32ScreencapMethodEnum.DXGI_DesktopDup),
]


def find_game(class_regex: str, window_regex: str):
    for w in Toolkit.find_desktop_windows():
        if class_regex.lower() in (w.class_name or "").lower() \
                and window_regex.lower() in (w.window_name or "").lower():
            return w
    return None


def run_one(hwnd, label, method, frames, state, client_w, client_h):
    row = {"state": state, "method": label}
    try:
        ctrl = L.make_controller(hwnd, method,
                                 define.MaaWin32InputMethodEnum.Null,
                                 define.MaaWin32InputMethodEnum.Null)
    except Exception as exc:  # noqa: BLE001
        row.update(created=False, error=f"create: {exc}")
        return row
    try:
        row["connected"] = bool(ctrl.post_connection().wait().succeeded)
        times, img = L.screencap_frames(ctrl, frames)
        row["median_ms"] = L.median_ms(times)
        row["fps"] = round(1000 / row["median_ms"], 1) if row.get("median_ms") else None
        row["resolution"] = list(ctrl.resolution)
        st = L.image_stats(img)
        row["stats"] = st
        row["blank"] = L.is_blank(st)
        if img is not None and img.size:
            w, h = img.shape[1], img.shape[0]
            # 截图是否只含客户区：宽高比对齐客户区(2560x1400)还是整屏(2560x1440)
            row["aspect"] = round(w / h, 4)
            row["is_client_only"] = abs(row["aspect"] - client_w / client_h) < 0.01
            row["saved"] = L.save_png(img, L.OUT_DIR / "screencap" / f"{state}__{label}.png")
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"screencap: {exc}"
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=5)
    ap.add_argument("--state", default="foreground",
                    choices=["foreground", "occluded", "minimized", "elevated_foreground"])
    ap.add_argument("--class-regex", default="Direct3DWindowClass")
    ap.add_argument("--window-regex", default="CLOSERS")
    args = ap.parse_args()

    win = find_game(args.class_regex, args.window_regex)
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, cx, cy = L.get_client_size(hwnd)
    print(f"hwnd={hwnd} class={win.class_name!r} title={win.window_name!r} "
          f"client={cw}x{ch}@{cx},{cy} iconic={L.is_iconic(hwnd)}")

    if args.state == "foreground":
        ok = L.focus_window(hwnd)
        print(f"切前台: {ok}，当前前台='{L.foreground_title()}'")
        time.sleep(0.5)
    elif args.state == "occluded":
        occ = L.occlusion_window()
        if occ:
            L.focus_window(occ)
            print(f"遮挡窗口 hwnd={occ} class={L.get_class_name(occ)!r} "
                  f"title={L.get_window_text(occ)!r} 前景={L.foreground_window() == occ}")
            time.sleep(0.8)
        else:
            print("没找到可用遮挡窗口")
    else:
        L.user32.ShowWindow(win.hwnd, 6)  # SW_MINIMIZE
        time.sleep(0.8)
        print(f"已最小化 iconic={L.is_iconic(hwnd)}")

    rows = []
    for label, method in METHODS:
        r = run_one(hwnd, label, method, args.frames, args.state, cw, ch)
        rows.append(r)
        print(f"\n=== {label} ===")
        for k in ("connected", "resolution", "median_ms", "fps", "blank",
                  "is_client_only", "error", "stats"):
            if k in r:
                print(f"  {k}: {r[k]}")

    L.OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(L.OUT_DIR / f"screencap_{args.state}.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)

    print(f"\n\n### {args.state}\n")
    print("| 方式 | 连接 | 原始分辨率 | 单帧中位数(ms) | ~FPS | 黑图 | 仅客户区 |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print("| {m} | {c} | {res} | {ms} | {fps} | {b} | {cl} |".format(
            m=r["method"], c=r.get("connected"), res=r.get("resolution"),
            ms=r.get("median_ms"), fps=r.get("fps"), b=r.get("blank"),
            cl=r.get("is_client_only")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
