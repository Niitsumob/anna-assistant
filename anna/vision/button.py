"""找大小固定的按钮和标题。模板是从 1280×720 的实机画面上裁下来的，不缩放。

搜索范围要尽量给：副本菜单的「脱离作战」不限范围会认到相邻的「角色变更」上（旧项目实测）。
"""

from __future__ import annotations

import cv2

from anna.vision.frame import to_bgr
from anna.vision.templates import template

MIN_SCORE = 0.90


def find(frame, name: str, region: tuple[int, int, int, int] | None = None,
         min_score: float = MIN_SCORE) -> tuple[int, int] | None:
    """按钮的中心，1280×720 的坐标。`region` 是 (左, 上, 宽, 高)，不给就找整幅画面。没有返回 None。"""
    frame = to_bgr(frame)
    if frame is None:
        return None
    left, top, width, height = region or (0, 0, frame.shape[1], frame.shape[0])
    image = template(name)
    _low, score, _at, (x, y) = cv2.minMaxLoc(
        cv2.matchTemplate(frame[top:top + height, left:left + width], image, cv2.TM_CCOEFF_NORMED))
    if score < min_score:
        return None
    return left + x + image.shape[1] // 2, top + y + image.shape[0] // 2
