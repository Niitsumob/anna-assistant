"""坐标换算：所有界面坐标都按 **1280x720** 写，点击时再缩放到实际客户区。

为什么需要：游戏可以跑在 1280x720 窗口，也可以全屏 2560x1400，
而图标位置是「按比例」固定的。写死像素坐标的话，换分辨率点哪哪不对
（2026-12-11 实测：全屏后点 (1185,620) 会落到屏幕中间）。
"""

from __future__ import annotations

import os
import time

BASE_W, BASE_H = 1280, 720

#: 按下到松开的时长（毫秒）。游戏会吃掉 0ms 的按下，至少几十毫秒。
CLICK_HOLD_MS = 80
#: 先把指针挪到目标点、稳住，再做按下/松开。少了这一步就会「拖拽」。
MOVE_SETTLE = 0.14


def client_size(ctrl) -> tuple[int, int]:
    """拿控制器当前的客户区尺寸；拿不到就按 1280x720。"""
    try:
        res = ctrl.resolution
        if isinstance(res, (list, tuple)) and len(res) == 2:
            w, h = int(res[0]), int(res[1])
            if w > 0 and h > 0:
                return w, h
    except Exception:  # noqa: BLE001
        pass
    return BASE_W, BASE_H


def to_client(ctrl, xy) -> tuple[int, int]:
    """把 1280x720 基准坐标换算成实际客户区坐标。"""
    w, h = client_size(ctrl)
    if (w, h) == (BASE_W, BASE_H):
        return int(xy[0]), int(xy[1])
    x = int(round(xy[0] * w / BASE_W))
    y = int(round(xy[1] * h / BASE_H))
    return max(0, min(w - 1, x)), max(0, min(h - 1, y))


def click(ctrl, xy, settle: float = 1.0, hold_ms: int = CLICK_HOLD_MS,
          move_settle: float = MOVE_SETTLE) -> None:
    """标准点击：**先把指针移到位，再在原地做按下/松开手势**。

    ## 为什么是这个写法（2026-12-11 两轮实测，用户帮忙定位的）

    游戏里那些界面窗口是**可拖拽**的。只要一次按下的位置和松开的位置不同，
    它就会把窗口拖走那么多像素。而 maafw 的 `post_swipe(x, y, x, y, ms)`
    其实是「**在当前指针位置按下** → 移到 (x,y) → 松开」，指针还在上一次点击的地方，
    所以每点一次都是一次「从上一个点到这个点」的拖拽：

        ▶(706,665) 之后点 退出(1235,698)  →  面板被拖 (+529, +33)
        实测面板标题从 (24,10) 跑到 (551,41)，位移 (+527,+31)

    所以必须先 `post_touch_move` 把指针挪到 (x,y) 并稳住，再做原地手势 ——
    这样「按下的点」和「松开的点」是同一个，位移恒为 0。实测连点 10 次 tx/ty 不变。

    ## 不要用的写法

    - `post_click`：0ms 按下游戏会吃掉（老结论），而且它照样拖。
    - `move → down → up`：也会拖（实测 +1.8px/次），而且几十次之后面板跑出屏幕。
    - **不移动指针直接 swipe**：拖拽距离 = 与上一个点击点的距离，最危险
      （同一坐标连点时测不出来，换位置就翻车 —— 这个坑踩过）。

    测漂移时**必须点不同位置**，点同一个点是没有意义的（距离 0，永远测不出拖拽）。
    """
    x, y = to_client(ctrl, xy)
    track = os.environ.get("ANNA_TRACK_KEYS") == "1"
    try:
        ctrl.post_touch_move(x, y).wait()
        time.sleep(move_settle)
        if track:
            print("@anna-mouse-down", flush=True)
        ctrl.post_swipe(x, y, x, y, int(hold_ms)).wait()
    except Exception:  # noqa: BLE001  老控制器没有 post_swipe 时退回 down/up
        # 至少保证「按下」和「松开」不跨位置
        ctrl.post_touch_move(x, y).wait()
        time.sleep(move_settle)
        if track:
            print("@anna-mouse-down", flush=True)
        ctrl.post_touch_down(x, y).wait()
        time.sleep(hold_ms / 1000.0)
        ctrl.post_touch_up().wait()
    if track:
        print("@anna-mouse-up", flush=True)
    time.sleep(settle)
