"""用 FramePool 抓一帧游戏画面（**穿遮挡**，不影响鼠标键盘）。

和 GDI/桌面拷贝不同：FramePool 抓的是窗口自己的内容，
你的浏览器、聊天窗口盖在游戏上也不会污染结果。

    python poc/capture_frame.py poc/out/shot.png
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402

from maa import define  # noqa: E402
from maa.controller import Win32Controller  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else (L.OUT_DIR / "frame.png")
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    ctrl = Win32Controller(
        win.hwnd,
        define.MaaWin32ScreencapMethodEnum.FramePool,
        define.MaaWin32InputMethodEnum.Null,
        define.MaaWin32InputMethodEnum.Null,
    )
    ctrl.post_connection().wait()
    try:
        time.sleep(0.25)
        img = ctrl.post_screencap().wait().get()
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass
    out.parent.mkdir(parents=True, exist_ok=True)
    L.save_png(img, out)
    print(f"{img.shape[1]}x{img.shape[0]} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
