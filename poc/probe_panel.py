"""实机读一次副本状态面板：谁、还剩几次、哪个是当前角色。只读不切换。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import char_detect as CD  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import panel_status as PS  # noqa: E402


def main() -> int:
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = PS.open_panel(c)
        if frame is None:
            return 1
        L.save_png(frame, L.OUT_DIR / "panel_live.png")
        rows = PS.scan(frame)
        print(f"读了 {len(rows)} 行：")
        for r in rows:
            flag = " ← 当前" if r["current"] else ""
            tries = "有次数" if r["attempts"] else "没次数"
            print(f"  第{r['row'] + 1:2}行  {str(r['name']):8} "
                  f"(score={r['score']:.2f})  {tries}{flag}")
        PS.close_panel(c)
        time.sleep(0.6)
        st, _ = __import__("ui_state").detect(c.post_screencap().wait().get())
        print("关面板后状态:", st)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
