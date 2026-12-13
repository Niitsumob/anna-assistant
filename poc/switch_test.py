"""调试：实机完整走一遍「开面板 → 读 → 切到第 2 行 → 等切完」。

用法（提权）：
    powershell -File poc\\run_elevated.ps1 -Script "C:\\DSH\\AIWORK\\poc\\switch_test.py"

会先回城镇；切完角色后**不会切回来**（要切回来就跑第二次把目标行改回 0）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import farm_rotate as FR  # noqa: E402
import harness as H  # noqa: E402
import panel_reader as PR  # noqa: E402
import scene  # noqa: E402


def main() -> int:
    win = H.find_game()
    if win is None:
        print("找不到游戏窗口", flush=True)
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        print("起始场景:", scene.where(c.post_screencap().wait().get()), flush=True)
        if not FR.back_to_town(c):
            return 2

        cur_row, cur_name, rows, geom = FR.identify_current(c, keep_open=True)
        print(f"当前角色: {cur_name} (row {cur_row})", flush=True)
        if geom is None:
            print("读面板失败", flush=True)
            return 3

        target = next((r for r in rows if not r["current"] and r["name"]
                       and r["attempts"] and not r.get("blocked")), None)
        if target is None:
            print("没有可切换的角色", flush=True)
            return 4
        print(f"切到: {target['name']} (row {target['row']})", flush=True)

        ok = PR.switch_to(c, geom, target["row"], verbose=True)
        print("switch_to ->", ok, flush=True)
        frame = c.post_screencap().wait().get()
        print("结束场景:", scene.where(frame), flush=True)

        # 再读一次面板，确认当前角色真的变了
        _, name2, _, _ = FR.identify_current(c, keep_open=False, verbose=False)
        print(f"切换后的当前角色: {name2}", flush=True)
        print("RESULT:", "PASS" if (ok and name2 == target["name"]) else "FAIL",
              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
