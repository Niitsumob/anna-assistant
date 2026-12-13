"""漂移测试（正确版）：**交替点相距很远的两个按钮**，量面板有没有被拖走。

为什么不能只点同一个点：如果把「按下点≠松开点」当成拖拽，那么连点同一处时
拖拽距离恒为 0，永远测不出来 —— 之前就是这么漏掉的（结果换位置一点就飞了）。

这里交替点「◀」(569,665) 和「▶」(706,665)，相距 137px，正好模拟真实流程里
「先点上一个按钮、再点很远的下一个按钮」。

安全闸：几何分低于 0.90 立即停，不再点。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import panel_geom as PG  # noqa: E402
import panel_reader as PR  # noqa: E402
import ui_coords  # noqa: E402

PAIRS = 6          # 6 对 = 12 次点击，跨两个相距 137px 的位置
GOOD = 0.90


def cap(c):
    return c.post_screencap().wait().get()


def main() -> int:
    win = H.find_game()
    KB.set_target(win.hwnd)
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        g = PG.locate(cap(c))
        if g is not None:
            print(f"面板开着（{g}），先关掉")
            KB.tap("ESC")
            time.sleep(1.6)
            if PG.locate(cap(c)) is not None:
                print("关不掉，退出（不乱点）")
                return 1

        ok, state = PR.ensure_town(c)
        print(f"场景：{state}", flush=True)

        frame, geom = PR.open_panel(c, verbose=True)
        if geom is None:
            print("打不开面板")
            return 1
        print(f"打开后几何 {geom}", flush=True)
        if geom.score < GOOD:
            print("几何分太低，退出")
            return 1

        # 回第 1 页
        for _ in range(4):
            ui_coords.click(c, geom.point(PR.PREV_BTN), settle=0.4)
        g0 = PG.locate(PR.wait_stable(c))
        if g0 is None or g0.score < GOOD:
            print(f"基准几何不可靠（{g0}），退出")
            PR.close_panel(c, geom)
            return 1
        print(f"基准：tx={g0.tx:.1f} ty={g0.ty:.1f} score={g0.score:.2f}", flush=True)

        clicks = 0
        for i in range(PAIRS):
            for btn in (PR.PREV_BTN, PR.NEXT_BTN):
                ui_coords.click(c, g0.point(btn), settle=0.35)
                clicks += 1
            g = PG.locate(cap(c))
            if g is None or g.score < GOOD:
                print(f"  第 {i + 1} 对之后几何不可靠（{g}），停")
                break
            print(f"  第 {i + 1} 对：tx={g.tx:.0f} ty={g.ty:.0f} score={g.score:.2f}",
                  flush=True)

        g1 = PG.locate(PR.wait_stable(c))
        if g1 is None:
            print("最后找不到面板（可能被拖出可见区域），面板没有复位")
            return 1
        dx, dy = (g1.tx - g0.tx) / max(1, clicks), (g1.ty - g0.ty) / max(1, clicks)
        print(f"\n=== {clicks} 次【跨位置】点击："
              f"tx {g0.tx:.0f}->{g1.tx:.0f}  ty {g0.ty:.0f}->{g1.ty:.0f} ===")
        print(f"=== 每次平均漂移 dx={dx:+.2f}px dy={dy:+.2f}px ===")
        print("=== 判定：{} ===".format(
            "不拖了" if abs(dx) < 0.3 and abs(dy) < 0.3 else "还在拖"), flush=True)
        PR.close_panel(c, g1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
