"""M0 输入矩阵。

对每一种「鼠标方式 × 键盘方式」组合，在同一组探针动作上记录是否生效。

探针动作（默认全部关闭，需要显式 --probe 打开，避免误触游戏）：
  key   : 按一次候选键，看截图前后是否有变化（界面快捷键）
  hold  : 长按方向键 1.5 秒，看角色是否移动（扩展键 / 扫描码问题）
  click : 点一个无害按钮（需要 --click-xy 指定客户区坐标）

判定方式都是「截图前后差异」，所以每个探针跑完都会把图存到 poc/out/input/。

前置：游戏必须在前台，并且运行本脚本的进程要和游戏同一提权级别。
      （本机游戏是管理员权限运行的，所以本脚本也要用 poc/run_elevated.ps1 跑。）

    python poc/input_matrix.py --probe key --key 0x4B --methods Seize SendMessage PostMessage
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

SCREENCAP = define.MaaWin32ScreencapMethodEnum.DXGI_DesktopDup_Window

MOUSE_METHODS = [
    "Seize", "SendMessage", "PostMessage",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
    "SendMessageWithWindowPos", "PostMessageWithWindowPos", "AnchoredTouch",
]
KEY_METHODS = [
    "Seize", "SendMessage", "PostMessage", "LegacyEvent", "PostThreadMessage",
    "SendMessageWithCursorPos", "PostMessageWithCursorPos",
]


def method_value(enum_cls, name: str) -> int:
    return getattr(enum_cls, name)


def find_game(cls="Direct3DWindowClass", title="CLOSERS"):
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() and title.lower() in (w.window_name or "").lower():
            return w
    return None


def snap(ctrl):
    return ctrl.post_screencap().wait().get()


def run_case(hwnd, mouse_name, key_name, args) -> dict:
    row = {"mouse": mouse_name, "keyboard": key_name, "probe": args.probe}
    try:
        ctrl = L.make_controller(
            hwnd, SCREENCAP,
            getattr(define.MaaWin32InputMethodEnum, mouse_name),
            getattr(define.MaaWin32InputMethodEnum, key_name))
        ctrl.post_connection().wait()
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"create/connect: {exc}"
        return row

    tag = f"{args.probe}_{mouse_name}_{key_name}"
    out = L.OUT_DIR / "input"
    try:
        L.focus_window(hwnd)
        time.sleep(0.4)
        a = snap(ctrl)
        t0 = time.perf_counter()

        if args.probe == "key":
            ctrl.post_click_key(args.key).wait()
        elif args.probe == "hold":
            ctrl.post_key_down(args.key).wait()
            time.sleep(args.hold_ms / 1000)
            ctrl.post_key_up(args.key).wait()
        elif args.probe == "click":
            ctrl.post_click(args.click_xy[0], args.click_xy[1]).wait()
        else:
            raise SystemExit(f"未知探针 {args.probe}")

        row["action_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        time.sleep(args.settle_ms / 1000)
        b = snap(ctrl)
        row["diff"] = round(L.diff_ratio(a, b), 4)
        row["effective"] = row["diff"] > args.threshold
        L.save_png(a, out / f"{tag}__A.png")
        L.save_png(b, out / f"{tag}__B.png")

        # 反向动作，尽量把状态还原（仅 key 探针做，避免 hold 里角色一直走）
        if args.probe == "key":
            ctrl.post_click_key(args.key).wait()
            time.sleep(args.settle_ms / 1000)
            c = snap(ctrl)
            row["diff_restore"] = round(L.diff_ratio(a, c), 4)
            row["reversible"] = row["diff_restore"] < args.threshold
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"probe: {exc}"
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", required=True, choices=["key", "hold", "click"])
    ap.add_argument("--key", type=lambda s: int(s, 0), default=0x4B)
    ap.add_argument("--hold-ms", type=int, default=1500)
    ap.add_argument("--click-xy", type=int, nargs=2, default=[100, 100])
    ap.add_argument("--settle-ms", type=int, default=900)
    ap.add_argument("--threshold", type=float, default=0.02)
    ap.add_argument("--methods", nargs="*", default=None,
                    help="只测这些名字，例如 Seize SendMessage")
    ap.add_argument("--only-mouse", action="store_true")
    ap.add_argument("--only-keyboard", action="store_true")
    ap.add_argument("--sleep-between", type=float, default=1.2)
    args = ap.parse_args()

    win = find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    if L.foreground_window() != win.hwnd:
        print("游戏不在前台，先切到前台")
        L.focus_window(win.hwnd)
        time.sleep(0.6)

    mouse_list = [m for m in MOUSE_METHODS if not args.only_keyboard
                  and (not args.methods or m in args.methods)]
    key_list = [m for m in KEY_METHODS if not args.only_mouse
                and (not args.methods or m in args.methods)]

    rows = []
    if args.probe == "key" or args.probe == "hold":
        pairs = [(m, k) for m in mouse_list for k in key_list]
    else:
        pairs = [(m, "Seize") for m in mouse_list]

    for mouse_name, key_name in pairs:
        if L.foreground_window() != win.hwnd:
            L.focus_window(win.hwnd)
            time.sleep(0.3)
        r = run_case(win.hwnd, mouse_name, key_name, args)
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False))
        time.sleep(args.sleep_between)

    out = L.OUT_DIR / f"input_{args.probe}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)

    print(f"\n### {args.probe} @ key={hex(args.key)}\n")
    print("| 鼠标 | 键盘 | 差异 | 生效 | 备注 |")
    print("|---|---|---|---|---|")
    for r in rows:
        note = r.get("error") or ("" if r.get("reversible", True) else "不可逆")
        print(f"| {r['mouse']} | {r['keyboard']} | {r.get('diff')} | "
              f"{r.get('effective')} | {note} |")
    print(f"\n结果已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
