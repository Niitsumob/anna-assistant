"""判断「当前选中的副本能不能领奖」—— 用「领取奖励」按钮的高亮状态。

2026-12-13 用户补齐的判据（图 4/图 5）：
  - **可领取**：右上角「领取奖励」按钮是亮蓝色、字发白；
  - **不可领取**：同一个按钮是灰的、字也灰。
  宝箱识别是主判据（快、不用点），这是**兜底**：
  宝箱没认出来时，逐个点节点看这个按钮亮不亮，就能知道哪个能领。

实现上量过：按钮区域里「高亮中性像素」（V>170 且 S<80）的数量
**亮时 ~89、灰时 0**，几乎零误判。

坐标：选图界面的地图和右侧面板是**固定布局**（和 gate_scan 的
CANON_TITLE / CANON_SLOT 同属 1280×720 规范坐标），所以按钮位置写常量。
之后界面若改版，`CALIB` 里这几个数重画一下就行。
"""

from __future__ import annotations

import cv2
import numpy as np

#: 「领取奖励」按钮在 1280×720 规范坐标里的 bbox（x, y, w, h）。
#: 多张实机截图模板匹配位置完全一致（1115,286,65×22）。
CLAIM_BTN_RECT = (1115, 286, 65, 22)

#: 高亮中性像素（按钮文字发白）的判据
BRIGHT_V_MIN = 170
BRIGHT_S_MAX = 80
#: 数量阈值（实测亮 ~89、灰 0；取 20 留余量）
BRIGHT_MIN_PIXELS = 20


def normalize(frame):
    if frame is None:
        return None
    if frame.shape[:2] != (720, 1280):
        try:
            return cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        except Exception:  # noqa: BLE001
            return None
    return frame


def claim_btn_state(frame) -> dict:
    """返回 {"bright": 高亮像素数, "claimable": bool}。

    `claimable` 为 True 表示当前选中副本的「领取奖励」按钮是高亮的。
    """
    f = normalize(frame)
    if f is None:
        return {"bright": 0, "claimable": False}
    x, y, w, h = CLAIM_BTN_RECT
    roi = f[y:y + h, x:x + w, :3]
    if roi.size == 0:
        return {"bright": 0, "claimable": False}
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    bright = int(((hsv[..., 2] > BRIGHT_V_MIN)
                  & (hsv[..., 1] < BRIGHT_S_MAX)).sum())
    return {"bright": bright, "claimable": bright >= BRIGHT_MIN_PIXELS}


def find_claimable(ctrl, nodes, settle: float = 1.2, verbose: bool = True):
    """逐个点节点，返回**第一个「领取奖励」高亮**的节点坐标；找不到返回 None。

    调用方在「宝箱一个都没认出来」时用它兜底。每个节点点完都会停一下，
    让右侧面板刷新。
    """
    import gate_scan

    for nd in nodes:
        gate_scan.click_node(ctrl, nd, settle=settle)
        frame = ctrl.post_screencap().wait().get()
        st = claim_btn_state(frame)
        if verbose:
            print(f"  [claim] 试节点 ({nd['x']},{nd['y']}) {nd['color']} "
                  f"按钮亮={st['bright']} -> "
                  f"{'可领' if st['claimable'] else '不可领'}", flush=True)
        if st["claimable"]:
            return (int(nd["x"]), int(nd["y"]))
    return None
