"""模板图的读取。图都在 `anna/data/` 下，是旧项目从实机截图里裁出来的。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from anna.images import read_image

DATA = Path(__file__).resolve().parent.parent / "data"


@lru_cache(maxsize=None)
def template(name: str, gray: bool = False) -> np.ndarray | None:
    """按相对 `anna/data/` 的路径读一张模板图，只读一次。文件不在或读不出来返回 None。

    返回的数组是共用的，不要改它。
    """
    image = read_image(DATA / name)
    if image is None:
        return None
    if gray:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    image.flags.writeable = False
    return image
