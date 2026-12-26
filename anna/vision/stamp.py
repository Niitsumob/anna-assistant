"""带透明度的界面图案：只比图案本身，不比它周围和透出来的背景。

模板是 `anna/data/` 下的四通道 PNG，第四个通道是「这个像素算不算」。
"""

from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from anna.images import read_image
from anna.vision.templates import DATA


@lru_cache(maxsize=None)
def stamp(name: str, size: tuple[int, int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """读一张图案，缩到 `size`（宽、高），返回三通道的图和单通道的蒙版（都是 float32）。"""
    image = read_image(DATA / name, cv2.IMREAD_UNCHANGED)
    if image is None:
        raise FileNotFoundError(f"缺少识别用的图：anna/data/{name}")
    image = image.astype(np.float32)
    mask = image[..., 3] / 255
    color = image[..., :3] * mask[..., None]                  # 先乘上透明度再缩，边上的像素才不会混进底色
    if size:
        color = cv2.resize(color, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, size, interpolation=cv2.INTER_AREA)
    color = color / np.maximum(mask, 1e-3)[..., None]
    return color, (mask > 0.5).astype(np.float32)


def best_match(area: np.ndarray, name: str, size: tuple[int, int] | None = None) -> tuple[float, int, int]:
    """在 `area` 里找最像的位置，返回 (相似度, 左, 上)。相似度 1 是完全一样，整体变亮变暗不影响。"""
    color, mask = stamp(name, size)
    if area.shape[0] < color.shape[0] or area.shape[1] < color.shape[1]:
        return 0.0, 0, 0
    scores = cv2.matchTemplate(area.astype(np.float32), color, cv2.TM_CCOEFF_NORMED, mask=mask)
    scores[~np.isfinite(scores) | (np.abs(scores) > 1.001)] = 0    # 一片纯色没有图案可比，算出来的数没有意义
    _low, score, _where, (x, y) = cv2.minMaxLoc(scores)
    return float(score), x, y
