"""M0 健康检查：游戏能不能拿来测。

依次确认：
  1. 窗口存在、客户区尺寸
  2. 画面在动（连续两帧有差异）—— 昨天的画面冻结就是死在这里
  3. FramePool 截图正常（这是测试统一用的截图方式）
  4. 当前分辨率下能识别出已知场景

跑法：
    python poc\health.py
    python poc\health.py --expect 1280 720
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", type=int, nargs=2, default=None,
                    metavar=("W", "H"), help="期望的客户区尺寸")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("FAIL  没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    cw, ch, _, _ = L.get_client_size(hwnd)
    print(f"窗口  hwnd={hwnd} class={win.class_name!r} title={win.window_name!r}")
    print(f"客户区 {cw}x{ch}  最小化={L.is_iconic(hwnd)}")

    ok = True

    # 1. 尺寸
    if args.expect:
        ew, eh = args.expect
        if (cw, ch) == (ew, eh):
            print(f"PASS  客户区是期望的 {ew}x{eh}")
        else:
            print(f"FAIL  客户区 {cw}x{ch}，期望 {ew}x{eh}")
            ok = False

    # 2. 画面在动
    a = L.gdi_grab(hwnd, cw, ch, 0, 0)
    time.sleep(2.0)
    b = L.gdi_grab(hwnd, cw, ch, 0, 0)
    diff = L.diff_ratio(a, b)
    if diff > 0.0:
        print(f"PASS  画面在动（2 秒内 {diff:.2%} 像素变化）")
    else:
        print("FAIL  画面完全静止，可能又冻结了。不要开始实测。")
        ok = False

    # 3. FramePool 截图
    try:
        ctrl = H.make_ctrl(hwnd, "Seize", "Seize", "FramePool")
        frames = []
        for _ in range(2):
            frames.append(ctrl.post_screencap().wait().get())
            time.sleep(0.4)
        st = L.image_stats(frames[0])
        print(f"PASS  FramePool 截图正常：{frames[0].shape}  {st}")
        if L.diff_ratio(frames[0], frames[1]) == 0.0:
            print("WARN  FramePool 两帧相同（若是静止场景属正常）")
        res = ctrl.resolution
        print(f"      原始分辨率 {res}")
        ctrl.post_inactive().wait()
        del ctrl
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  FramePool 截图失败：{exc}")
        ok = False

    # 4. 场景识别
    try:
        import gc
        gc.collect()
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "closers-maa" / "tools"))
        from maa.resource import Resource
        from maa.tasker import Tasker
        from maa.controller import Win32Controller

        res = Resource()
        res.post_bundle(
            str(Path(__file__).resolve().parent.parent / "closers-maa" / "assets" / "resource")
        ).wait()
        c2 = Win32Controller(hwnd, define.MaaWin32ScreencapMethodEnum.FramePool,
                             define.MaaWin32InputMethodEnum.Null,
                             define.MaaWin32InputMethodEnum.Null)
        c2.post_connection().wait()
        t = Tasker()
        t.bind(res, c2)
        hits = []
        for node in ("Scene_Town", "Scene_QuickMenu", "Scene_Loading"):
            d = t.post_task(node).wait().get()
            if d.status.succeeded:
                hits.append(node)
        # 用 post_recognition 更快，但这里走 post_task 更接近真实调用
        print(f"{'PASS' if hits else 'FAIL'}  场景识别：{hits or '无命中'}")
        if not hits:
            ok = False
        c2.post_inactive().wait()
        del c2, t, res
    except Exception as exc:  # noqa: BLE001
        print(f"WARN  场景识别没跑成：{exc}")

    print()
    print("结论：" + ("可以开始实测" if ok else "不要开始实测，先处理上面的 FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
