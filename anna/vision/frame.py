"""画面的基准尺寸。

识别用的坐标都按 1280×720 写。游戏可能是 1280×720 窗口，也可能全屏；截图工具给出的尺寸
还会再变一次（旧项目实测到过 1317×720）。所以需要固定坐标的识别先把画面缩到基准尺寸。
"""

from __future__ import annotations

import cv2
import numpy as np

BASE_W, BASE_H = 1280, 720


def to_bgr(frame) -> np.ndarray | None:
    """缩到 1280×720 的三通道画面。"""
    if not isinstance(frame, np.ndarray) or frame.ndim not in (2, 3) or frame.size == 0:
        return None
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    elif frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    if frame.shape[:2] == (BASE_H, BASE_W):
        return frame
    return cv2.resize(frame, (BASE_W, BASE_H), interpolation=cv2.INTER_AREA)


def normalize(frame) -> np.ndarray | None:
    """把一帧缩到 1280×720。已经是这个尺寸就原样返回；不是画面或缩不了返回 None。"""
    if not isinstance(frame, np.ndarray) or frame.ndim < 2:
        return None
    height, width = frame.shape[:2]
    if (width, height) == (BASE_W, BASE_H):
        return frame
    try:
        return cv2.resize(frame, (BASE_W, BASE_H), interpolation=cv2.INTER_AREA)
    except cv2.error:
        return None
