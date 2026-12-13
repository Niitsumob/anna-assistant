"""调试：打开面板 → 点非当前角色行 → 存「是否要以所选角色进入？」确认框截图 → ESC 取消。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import char_detect as CD  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import panel_geom as PG  # noqa: E402
import panel_status as PS  # noqa: E402
import ui_coords  # noqa: E402

OUT = L.OUT_DIR


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = PS.open_panel(c, verbose=True)
        if frame is None:
            return 2
        geom = PG.locate(frame)
        print("geom:", geom, flush=True)
        L.save_png(frame, OUT / "dialog_probe_panel.png")

        # 点第 1 行（0 基）——当前角色是第 0 行，第 1 行应该是别人
        xy = geom.point(CD.row_center(1))
        print("点第 2 行:", xy, flush=True)
        ui_coords.click(c, xy, settle=1.8)
        frame2 = c.post_screencap().wait().get()
        L.save_png(frame2, OUT / "dialog_probe_confirm.png")
        print("确认框截图已存", flush=True)

        # ESC 取消弹窗（不切角色）
        import keys as KB
        KB.tap("ESC")
        time.sleep(1.2)
        frame3 = c.post_screencap().wait().get()
        L.save_png(frame3, OUT / "dialog_probe_after_esc.png")

        PS.close_panel(c, verbose=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
