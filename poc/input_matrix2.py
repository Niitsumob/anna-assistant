"""M0 input matrix (formal).

Observation payload: ESC toggles the in-game quick menu. That is the only
reliable, reversible, zero-cost UI response confirmed on this machine.
Judgement only looks at the share of "navy panel" pixels inside a fixed ROI,
so NPC/player movement in the world never gets mistaken for "input worked".

Two scenarios:
  foreground  game in foreground, input really sent
  background  a full-screen opaque cover window holds the foreground, input is
              posted to the game window

Implementation notes (learned the hard way):
- Keep at most one Win32 controller alive at a time. DXGI Desktop Duplication
  has a handle limit; leaking controllers makes every later screencap fail.
  So each case ends with explicit del + gc.
- Screencap is always FramePool: works in foreground and occluded, no handle
  limit, ~25 ms/frame is plenty for UI tasks.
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

KEY_METHODS = [
    "Seize", "SendMessage", "PostMessage", "LegacyEvent", "PostThreadMessage",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
]
MOUSE_METHODS = [
    "Seize", "SendMessage", "PostMessage",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
    "SendMessageWithWindowPos", "PostMessageWithWindowPos", "AnchoredTouch",
]

SCREENCAP = "FramePool"
TRUSTED_MOUSE = "Seize"
TRUSTED_KEY = "Seize"
MENU_X = (915, 214)      # close button, 1280x720 base coords


def log(*a):
    print(*a, flush=True)


def open_ctrl(hwnd, mouse, keyboard):
    return H.make_ctrl(hwnd, mouse, keyboard, SCREENCAP)


def close_ctrl(c):
    try:
        c.post_inactive().wait()
    except Exception:  # noqa: BLE001
        pass
    del c
    gc.collect()


def force_closed(hwnd, foreground=True):
    if foreground:
        L.focus_window(hwnd)
        time.sleep(0.35)
    c = open_ctrl(hwnd, TRUSTED_MOUSE, TRUSTED_KEY)
    ok = H.ensure_menu_closed(c)
    close_ctrl(c)
    return ok


def force_open(hwnd):
    force_closed(hwnd)
    c = open_ctrl(hwnd, TRUSTED_MOUSE, TRUSTED_KEY)
    c.post_click_key(0x1B).wait()
    time.sleep(0.75)
    ok = H.menu_open(c.post_screencap().wait().get())
    close_ctrl(c)
    return ok


def run_key_case(hwnd, method, mode, occluder):
    row = {"kind": "keyboard", "method": method, "mode": mode}
    try:
        if not force_closed(hwnd):
            row["error"] = "could not force menu closed"
            return row
        if mode == "background":
            occluder.show()
            time.sleep(0.6)
            row["fg_is_occluder"] = L.foreground_window() == occluder.hwnd
        else:
            L.focus_window(hwnd)
            time.sleep(0.35)

        c = open_ctrl(hwnd, TRUSTED_MOUSE, method)
        a = c.post_screencap().wait().get()
        if H.menu_open(a):
            row["error"] = "pre-check still open"
            close_ctrl(c)
            return row
        row["ratio_before"] = round(H.roi_navy_ratio(a), 4)

        t0 = time.perf_counter()
        c.post_click_key(0x1B).wait()
        row["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        time.sleep(0.9)
        b = c.post_screencap().wait().get()
        row["effective"] = bool(H.menu_open(b))
        row["ratio_after"] = round(H.roi_navy_ratio(b), 4)
        close_ctrl(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "background":
            occluder.hide()
            time.sleep(0.2)
        try:
            force_closed(hwnd)
            row["restored"] = True
        except Exception:  # noqa: BLE001
            row["restored"] = False
    return row


def run_mouse_case(hwnd, method, mode, occluder):
    row = {"kind": "mouse", "method": method, "mode": mode}
    try:
        if not force_open(hwnd):
            row["error"] = "could not open menu"
            return row
        if mode == "background":
            occluder.show()
            time.sleep(0.6)
            row["fg_is_occluder"] = L.foreground_window() == occluder.hwnd
        else:
            L.focus_window(hwnd)
            time.sleep(0.35)

        c = open_ctrl(hwnd, method, TRUSTED_KEY)
        a = c.post_screencap().wait().get()
        if not H.menu_open(a):
            row["error"] = "pre-check not open"
            close_ctrl(c)
            return row

        t0 = time.perf_counter()
        c.post_click(MENU_X[0], MENU_X[1]).wait()
        row["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        time.sleep(1.0)
        b = c.post_screencap().wait().get()
        row["effective"] = bool(not H.menu_open(b))
        row["ratio_after"] = round(H.roi_navy_ratio(b), 4)
        close_ctrl(c)
    except Exception as exc:  # noqa: BLE001
        row["error"] = str(exc)
    finally:
        if mode == "background":
            occluder.hide()
            time.sleep(0.2)
        try:
            force_closed(hwnd)
            row["restored"] = True
        except Exception:  # noqa: BLE001
            row["restored"] = False
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="both", choices=["foreground", "background", "both"])
    ap.add_argument("--kind", default="both", choices=["keyboard", "mouse", "both"])
    ap.add_argument("--methods", nargs="*", default=None)
    ap.add_argument("--tag", default="input_matrix")
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        log("game window not found")
        return 1
    hwnd = win.hwnd
    occluder = H.Occluder()
    rows = []

    modes = ["foreground", "background"] if args.mode == "both" else [args.mode]
    kinds = ["keyboard", "mouse"] if args.kind == "both" else [args.kind]

    try:
        for mode in modes:
            for kind in kinds:
                methods = KEY_METHODS if kind == "keyboard" else MOUSE_METHODS
                if args.methods:
                    methods = [m for m in methods if m in args.methods]
                for m in methods:
                    for rep in range(args.repeat):
                        log(f"\n>>> {mode} / {kind} / {m} #{rep + 1}")
                        fn = run_key_case if kind == "keyboard" else run_mouse_case
                        row = fn(hwnd, m, mode, occluder)
                        row["rep"] = rep
                        rows.append(row)
                        log("    " + str(row))
                        H.save_rows(rows, args.tag)
    finally:
        occluder.hide()
        L.focus_window(hwnd)

    for mode in modes:
        for kind in kinds:
            sub = [r for r in rows if r["mode"] == mode and r["kind"] == kind]
            if not sub:
                continue
            log(f"\n\n### {mode} / {kind}\n")
            log(H.table(sub, ["method", "effective", "ms", "restored", "error"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
