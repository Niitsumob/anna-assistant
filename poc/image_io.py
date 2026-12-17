"""用 Python 处理文件路径，OpenCV 只负责编解码。"""
import logging
from pathlib import Path

import cv2
import numpy as np

_log = logging.getLogger(__name__)
_warned = set()


def read_image(path, flags=cv2.IMREAD_COLOR):
    try:
        data = Path(path).read_bytes()
        img = cv2.imdecode(np.frombuffer(data, np.uint8), flags) if data else None
        if img is None:
            raise ValueError("图片为空或格式无效")
        return img
    except (OSError, ValueError, cv2.error) as exc:
        if str(path) not in _warned:
            _warned.add(str(path))
            _log.warning("[图像] 无法读取 %s (%s)", path, exc)
        return None


def write_image(path, img):
    path = Path(path)
    try:
        ok, buf = cv2.imencode(path.suffix or ".png", img)
        if not ok:
            raise ValueError("编码失败")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buf.tobytes())
        return True
    except (OSError, ValueError, cv2.error) as exc:
        _log.warning("[图像] 无法保存 %s (%s)", path, exc)
        return False
