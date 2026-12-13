"""按标题抓任意窗口的客户区，存 PNG。用来「打开参考」别人的 UI 或抓自己的界面。

    python poc/shot_window.py --title MaaEnd --out poc/out/ref_maaend.png
    python poc/shot_window.py --title CLOSERS --out poc/out/game.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m0_lib as L  # noqa: E402

from maa.toolkit import Toolkit  # noqa: E402


def find_by_title(needle: str):
    cands = []
    for w in Toolkit.find_desktop_windows():
        title = w.window_name or ""
        if needle.lower() in title.lower() and L.get_client_size(w.hwnd)[0] > 200:
            cands.append(w)
    if not cands:
        return None
    # 最大客户区优先（避免抓到同名的小提示窗）
    return max(cands, key=lambda w: L.get_client_size(w.hwnd)[0] * L.get_client_size(w.hwnd)[1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if args.list:
        for w in Toolkit.find_desktop_windows():
            cw, ch, _, _ = L.get_client_size(w.hwnd)
            if cw > 200 and ch > 100:
                print(f"{w.hwnd:>10}  {cw}x{ch:<5}  {(w.class_name or '')[:28]:28} {w.window_name!r}")
        return 0

    win = find_by_title(args.title)
    if not win:
        print(f"FAIL  没找到标题包含 {args.title!r} 的窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    print(f"hwnd={hwnd} class={win.class_name!r} title={win.window_name!r} {cw}x{ch}")
    img = L.gdi_grab(hwnd, cw, ch, 0, 0)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    L.save_png(img, out)
    print(f"PNG={out}  {L.image_stats(img)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
