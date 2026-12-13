"""找「可以领奖的副本」：地图上那些节点下面挂着一个小宝箱图标。

用户 2026-12-08 的关键提示：
  能领奖的副本，六边形节点**下面会多一个小宝箱标识**（金色圆形徽章）。
  先点那个副本，再点右边的「领取奖励」才有效。

2026-12-13 重写：旧版按「面积 160~900 的金色团块」在整张地图里瞎找，
在实机上**一个都找不到** —— 量过真实徽章：
  - 金色圆直径只有 ~20px（面积 ~300，但 HSV 掩码只抓到边环，实测 ~60）
  - 位置在节点中心**正下方 +45~65px**（旧版按「往上挪 34px」找节点，方向都错了）
  - 节点本身可能是绿色/蓝色，跟宝箱的金色不冲突，所以按颜色找没问题
所以现在改成「以每个已识别的节点为锚，只在它正下方的固定带里找金色圆」，
不会再被地图上别处的金色装饰误伤，也快得多。
"""

from __future__ import annotations

import cv2
import numpy as np

# 金色/橙色范围（HSV）——徽章的环是橙色，中心图标偏浅金
GOLD_LO = (8, 110, 130)
GOLD_HI = (32, 255, 255)

#: 表示「这个副本可领奖」的标记（挂在 gate_scan 的节点字典上）
CHEST_KEY = "chest"

#: 徽章相对节点的位置（按节点高度 h 折算）
BELOW_TOP = 0.60        # 搜索带从节点中心往下 0.60h 开始
BELOW_BOTTOM = 1.80     # 到 1.80h 结束（实测徽章中心在 ~+45~65px，普通节点 h=36）
SIDE_PAD = 22           # 左右各放宽的像素（徽章和节点中心左右对齐）

#: 金色像素最少多少才算数（实测真徽章在带内 ~90+，岛上杂色一般 <30）
MIN_GOLD_PX = 35


def find_badge_below(frame, node) -> bool:
    """这个节点正下方有没有小宝箱徽章。"""
    x, y = int(node["x"]), int(node["y"])
    h = max(30, int(node.get("h") or 36))
    fh, fw = frame.shape[:2]
    y0 = int(y + h * BELOW_TOP)
    y1 = min(fh, int(y + h * BELOW_BOTTOM))
    x0 = max(0, x - SIDE_PAD)
    x1 = min(fw, x + SIDE_PAD)
    if y1 <= y0 or x1 <= x0:
        return False
    roi = frame[y0:y1, x0:x1, :3]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 0] >= GOLD_LO[0]) & (hsv[..., 0] <= GOLD_HI[0])
            & (hsv[..., 1] >= GOLD_LO[1]) & (hsv[..., 2] >= GOLD_LO[2]))
    return int(mask.sum()) >= MIN_GOLD_PX


def mark_chests(frame, nodes: list[dict]) -> list[dict]:
    """给每个节点打上 `chest` 标记（原地改，也返回同样的列表）。"""
    f = frame[..., :3] if frame is not None else None
    for nd in nodes:
        nd[CHEST_KEY] = bool(f is not None and find_badge_below(f, nd))
    return nodes


def find_reward_chests(img_bgr: np.ndarray, nodes: list[dict] | None = None) -> list[tuple[int, int]]:
    """所有可领奖副本的**节点**坐标（已经能直接点）。

    兼容老接口：不传 nodes 就自己识别一次。
    """
    if nodes is None:
        import gate_scan
        nodes = gate_scan.find_nodes(img_bgr)
    f = img_bgr[..., :3]
    out = []
    for nd in nodes:
        if nd.get(CHEST_KEY) or find_badge_below(f, nd):
            out.append((int(nd["x"]), int(nd["y"])))
    return out


def chest_to_node(chest_xy: tuple[int, int]) -> tuple[int, int]:
    """兼容老接口：现在返回的就是节点坐标。"""
    return (int(chest_xy[0]), int(chest_xy[1]))
