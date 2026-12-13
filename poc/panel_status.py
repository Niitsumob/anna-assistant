"""副本状态面板：打开 / 读行 / 切换角色。**全程点击，不用任何快捷键。**

面板里的信息（一次打开全拿到）：
    - 高亮行 = 正在操控的角色
    - 每行头像 = 哪个游戏角色（原皮，见 char_detect.py）
    - 「逆战波动」列 = 这个副本还剩几次（0 次显示红字）

实测坐标（1280x720）：
    打开按钮（城镇右下角紫色六边形）  (1185, 620)
    面板右下角「退出」               (1235, 698)
    切换确认「是否要以所选角色进入？」  (585, 326)
"""

from __future__ import annotations

import time

import cv2
import numpy as np

import char_detect as CD
import keys as KB
import ui_coords
import ui_state
from hud_probe import hud_present

PANEL_ICON = (1185, 620)
#: 「退出」是右下角的**红色图标**（箭头出门），中心实测 (1259,697)。
#: 以前写 (1235,698) 点在了「退出」两个字上，没点中图标 —— 面板关不掉，
#: 只能靠后面的 ESC 兜底（2026-12-13 用户观察到「每次都点退出、然后退出失败」）。
EXIT_BTN = (1259, 697)
#: 确认框按钮中心（1280×720 基准，实测：确认 594,326 / 取消 707,326）
CONFIRM_YES = (594, 326)
CONFIRM_NO = (707, 326)

PNG = "PocPanel"


def click(ctrl, xy, settle: float = 1.0) -> None:
    """坐标按实际分辨率缩放，点击走 ui_coords 的标准流程。"""
    ui_coords.click(ctrl, xy, settle=settle)


def open_panel(ctrl, timeout: float = 10.0, verbose: bool = True):
    """打开面板，返回**稳定后**的一帧；打不开返回 None。

    面板有淡入动画，`is_panel` 刚成立那一帧头像是暗的、模板匹配会掉到阈值以下，
    所以确认打开后再等 0.8 秒重拍一帧。
    """
    t0 = time.time()
    while time.time() - t0 < timeout:
        click(ctrl, PANEL_ICON, settle=1.2)
        frame = ctrl.post_screencap().wait().get()
        if CD.is_panel(frame):
            time.sleep(0.8)
            frame = ctrl.post_screencap().wait().get()
            if CD.is_panel(frame):
                if verbose:
                    print("  [panel] 副本状态面板已打开", flush=True)
                return frame
    if verbose:
        print("  [panel] 打不开副本状态面板", flush=True)
    return None


def close_panel(ctrl, verbose: bool = False) -> None:
    click(ctrl, EXIT_BTN, settle=0.9)
    frame = ctrl.post_screencap().wait().get()
    if CD.is_panel(frame):
        KB.tap("ESC")
        time.sleep(1.0)
    if verbose:
        print("  [panel] 面板已关闭", flush=True)


def scan(frame, names: list[str] | None = None) -> list[dict]:
    """把面板里每一行读出来：谁、还有没有次数、是不是当前角色。"""
    rows: list[dict] = []
    cur_row = CD.current_row(frame)
    for r in range(CD.ROWS_PER_PAGE):
        patch = CD.row_portrait(frame, r)
        if patch is None:
            continue
        # 当前角色那一行被黄色高亮染色，模板分天然低 0.1~0.2，给它放宽
        thr = 0.68 if r == cur_row else None
        # pad=8：面板几何会随窗口浮动（实测偏移过 4px），留足容差
        name, score = CD.identify_patch(CD.row_portrait(frame, r, pad=8),
                                        names, threshold=thr)
        rows.append({
            "row": r,
            "name": name,
            "score": round(score, 3),
            "attempts": CD.row_has_attempts(frame, r),
            # 勘探中 / 露西申请中 / 解雇审核中 —— 这类角色进不了副本，当没次数处理
            "blocked": CD.row_blocked(frame, r),
            "current": False,
        })
    cur = cur_row
    if cur is not None and cur < len(rows):
        rows[cur]["current"] = True
    return rows


def wait_until_switched(ctrl, timeout: float = 90.0, verbose: bool = True) -> bool:
    """切角色确认后：等**离开面板**（读条 → 城镇）。

    不能用「城镇分数」判：读条画面/新城镇的 town 分都可能先达到阈值，
    而面板本身在 ui_state 里也常被误判。这里只看 `panel_geom.locate`：
    面板标题消失 ≥ 连续 3 帧才算切走（读条时截图会有抖动）。
    """
    import panel_geom as PG

    gone = 0
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            frame = ctrl.post_screencap().wait().get()
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
            continue
        if PG.locate(frame) is None:
            gone += 1
            if gone >= 3:
                if verbose:
                    print(f"  [panel] 已切到目标角色（{time.time()-t0:.1f}s 离开面板）",
                          flush=True)
                time.sleep(2.0)      # 让读条和城镇界面彻底可操作
                return True
        else:
            gone = 0
        time.sleep(0.4)
    if verbose:
        print("  [panel] 等切换读条超时（面板一直没关）", flush=True)
    return False


def confirm_dialog_open(frame) -> bool:
    """「是否要以所选角色进入？」提示框在不在。

    实机特征（2026-12-13 截图）：面板中间弹出一个方框，
    **背景被压暗**（面板整体亮度下降），框里有「提示」标题和确认/取消两个按钮。
    只看按钮文字太脆（不同分辨率/字号），用「中心区域是不是暗了一个方块」更稳。
    """
    if frame is None or frame.size == 0:
        return False
    from char_detect import normalize
    f = normalize(frame)
    h, w = f.shape[:2]
    # 弹窗区域：中心那块
    x0, x1 = int(w * 0.39), int(w * 0.61)
    y0, y1 = int(h * 0.28), int(h * 0.50)
    roi = f[y0:y1, x0:x1, :3]
    if roi.size == 0:
        return False
    gray = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2GRAY)
    # 弹窗是深蓝底、但**比面板背景更暗**；同时框内有亮字（提示/按钮）
    dark = float((gray < 60).mean())
    bright = float((gray > 150).mean())
    return dark > 0.25 and bright > 0.01


def switch_to(ctrl, row: int, verbose: bool = True, timeout: float = 90.0) -> bool:
    """点某一行 → 等「是否要以所选角色进入？」→ 点确认 → 等离开面板。

    2026-12-13 修的两处：
      1. 确认框要靠**画面特征**判（背景压暗的方块），不能只靠 `CD.is_panel`
         —— 面板一直开着，那个判断恒真，等于没判；
      2. 切完不能看「城镇分数」（面板/读条都会让它成立），只看面板标题消失。
    """
    x, y = CD.row_center(row)
    if verbose:
        print(f"  [panel] 切换到第 {row + 1} 行（{(x, y)}）", flush=True)
    click(ctrl, (x, y), settle=1.2)

    # 等确认框弹出来（最多 4 秒）；弹出来才点确认
    popped = False
    for _ in range(10):
        frame = ctrl.post_screencap().wait().get()
        if confirm_dialog_open(frame):
            popped = True
            break
        time.sleep(0.4)
    if not popped:
        if verbose:
            print("  [panel] 没弹出确认框（这一行可能不能切，或点歪了）", flush=True)
        return False
    click(ctrl, CONFIRM_YES, settle=1.2)
    return wait_until_switched(ctrl, timeout=timeout, verbose=verbose)
