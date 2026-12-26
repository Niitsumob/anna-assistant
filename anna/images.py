"""图片读写。路径交给 Python 处理，OpenCV 只负责编解码，这样中文路径不出问题。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def read_image(path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """读一张图，读不出来返回 None。"""
    try:
        return cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), flags)
    except (OSError, ValueError, cv2.error):
        return None


def write_image(path, image: np.ndarray) -> bool:
    """写一张图，按后缀决定格式，成功返回 True。"""
    path = Path(path)
    try:
        ok, buffer = cv2.imencode(path.suffix or ".png", image)
        if not ok:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buffer.tobytes())
        return True
    except (OSError, ValueError, cv2.error):
        return False
