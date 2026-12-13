"""通用的「按顺序做一串动作」执行器，用于 M0 探索与回归。

跑一个 JSON 步骤文件，逐步执行并记录每一步前后截图与画面差异。
每一步都会先把游戏窗口切回前台（后台输入方式另说），执行完立刻截图。

步骤格式（JSON 数组）：
    [
      {"op": "shot",  "name": "before"},
      {"op": "tap",   "key": "0x4B"},
      {"op": "hold",  "key": "0x27", "ms": 1500},
      {"op": "down",  "key": "0x27"},
      {"op": "up",    "key": "0x27"},
      {"op": "click", "xy": [100, 100]},
      {"op": "sleep", "ms": 800},
      {"op": "focus"}
    ]

通用参数：
    --mouse / --keyboard   指定输入方式名（Seize / SendMessage / PostMessage / LegacyEvent ...）
    --screencap            指定截图方式名
    --no-focus             不强制切前台（测后台输入时用）
    --diff-threshold       判定「有变化」的阈值

用法：
    python poc/act.py --script poc/steps/close_windows.json --tag cleanup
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


def find_game(cls="Direct3DWindowClass", title="CLOSERS"):
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() and title.lower() in (w.window_name or "").lower():
            return w
    return None


def parse_key(v):
    if isinstance(v, int):
        return v
    return int(str(v), 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--tag", default="act")
    ap.add_argument("--mouse", default="Seize")
    ap.add_argument("--keyboard", default="Seize")
    ap.add_argument("--screencap", default="DXGI_DesktopDup_Window")
    ap.add_argument("--no-focus", action="store_true")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--threshold", type=float, default=0.02)
    args = ap.parse_args()

    steps = json.loads(Path(args.script).read_text(encoding="utf-8-sig"))

    win = find_game()
    if not win:
        print("没找到游戏窗口")
        return 1

    out = Path(args.outdir) if args.outdir else (L.OUT_DIR / "act" / args.tag)
    out.mkdir(parents=True, exist_ok=True)

    ctrl = L.make_controller(
        win.hwnd,
        getattr(define.MaaWin32ScreencapMethodEnum, args.screencap),
        getattr(define.MaaWin32InputMethodEnum, args.mouse),
        getattr(define.MaaWin32InputMethodEnum, args.keyboard))
    ctrl.post_connection().wait()

    prev_img = None
    log = []
    try:
        for i, st in enumerate(steps):
            op = st["op"]
            rec = {"i": i, "op": op}
            if not args.no_focus:
                if L.foreground_window() != win.hwnd:
                    L.focus_window(win.hwnd)
                    time.sleep(0.25)

            t0 = time.perf_counter()
            if op == "shot":
                name = st.get("name") or f"shot{i}"
                img = ctrl.post_screencap().wait().get()
                rec["saved"] = L.save_png(img, out / f"{i:02d}_{name}.png")
                rec["stats"] = L.image_stats(img)
                log.append(rec)
                prev_img = img
                print(json.dumps(rec, ensure_ascii=False))
                continue
            if op == "focus":
                rec["ok"] = L.focus_window(win.hwnd)
            elif op == "tap":
                ctrl.post_click_key(parse_key(st["key"])).wait()
            elif op == "hold":
                k = parse_key(st["key"])
                ctrl.post_key_down(k).wait()
                time.sleep(st.get("ms", 1000) / 1000)
                ctrl.post_key_up(k).wait()
            elif op == "down":
                ctrl.post_key_down(parse_key(st["key"])).wait()
            elif op == "up":
                ctrl.post_key_up(parse_key(st["key"])).wait()
            elif op == "click":
                x, y = st["xy"]
                ctrl.post_click(int(x), int(y)).wait()
            elif op == "sleep":
                time.sleep(st.get("ms", 500) / 1000)
            else:
                rec["error"] = f"未知 op {op}"
            rec["ms"] = round((time.perf_counter() - t0) * 1000, 1)

            settle = st.get("settle_ms", 700)
            time.sleep(settle / 1000)
            img = ctrl.post_screencap().wait().get()
            name = st.get("name") or f"{op}{i}"
            rec["saved"] = L.save_png(img, out / f"{i:02d}_{name}_after.png")
            if prev_img is not None:
                rec["diff"] = round(L.diff_ratio(prev_img, img), 4)
                rec["changed"] = rec["diff"] > args.threshold
            prev_img = img
            log.append(rec)
            print(json.dumps(rec, ensure_ascii=False))
    finally:
        (out / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
    print(f"\n完成，{len(steps)} 步，输出 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
