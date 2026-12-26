"""文字识别。

有些界面只能按字来认：入场系统里分类的顺序、卡片的位置每个账号都不一样；选门界面在加载的
那几帧里模板对不上，字却已经出来了；城镇右上角的地名在不同机器上最稳。

引擎是 RapidOCR。旧项目的用法原样保留：

- 引擎第一次用到时才加载（约 1.6 秒）。加载不了就一直当作没有，不再重试。
- 分数不到 0.5 的字不要。
- 引擎装不上、识别出错，都当作没读到字。文字识别只是各处判定的补充，不能因为它让任务中断。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from anna.vision.frame import to_bgr

MIN_SCORE = 0.5


@dataclass(frozen=True)
class Text:
    """一段识别出来的字，位置是文字框的中心。"""

    x: float
    y: float
    text: str
    score: float


def _load_rapidocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


class Reader:
    """文字识别引擎的外壳。`engine` 不给就在第一次用到时加载 RapidOCR。"""

    def __init__(self, engine=None, load=_load_rapidocr):
        self._engine = engine
        self._load = load

    def _get(self):
        if self._engine is None:
            try:
                self._engine = self._load()
            except Exception:  # noqa: BLE001 - 没装、模型文件缺失、运行库不兼容，都一样处理
                self._engine = False
        return self._engine or None

    @property
    def available(self) -> bool:
        return self._get() is not None

    def read(self, image, scale: float = 1.0, origin: tuple[float, float] = (0, 0)) -> list[Text]:
        """找出图里所有的字。

        先把图放大 `scale` 倍再识别（界面上的字小，放大后认得准）。返回的位置换回放大前的
        坐标，再加上 `origin`（这张图在整帧里的左上角）。
        """
        engine = self._get()
        if engine is None or not isinstance(image, np.ndarray) or image.size == 0:
            return []
        if scale != 1.0:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        try:
            results, _elapsed = engine(image)
        except Exception:  # noqa: BLE001
            return []
        found = []
        for box, text, score in results or []:
            if not text or (score or 0) < MIN_SCORE:
                continue
            xs, ys = [point[0] / scale for point in box], [point[1] / scale for point in box]
            found.append(Text(sum(xs) / len(xs) + origin[0], sum(ys) / len(ys) + origin[1], str(text), float(score)))
        return found

    def read_line(self, image) -> tuple[str, float] | None:
        """识别一张已经裁好的单行字，不做找字的那一步。读不出返回 None。"""
        engine = self._get()
        if engine is None:
            return None
        try:
            results, _elapsed = engine(image, use_det=False, use_cls=False)
            text, score = results[0]
            return str(text), float(score)
        except Exception:  # noqa: BLE001
            return None


def line(frame, box: tuple[int, int, int, int], reader: Reader | None = None, scale: float = 2.0, least: float = 0.4) -> str:
    """画面里一块（左、上、右、下）写着的一行字。读不出、把握不到 `least` 返回空的。只要 20 毫秒左右。"""
    frame = to_bgr(frame)
    if frame is None:
        return ""
    left, top, right, bottom = box
    patch = frame[max(0, top):max(0, bottom), max(0, left):max(0, right)]
    if not patch.size:
        return ""
    read = (reader or shared()).read_line(cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    return read[0].strip() if read is not None and read[1] >= least else ""


_shared = Reader()


def shared() -> Reader:
    """整个进程共用的那一个。引擎只加载一次。"""
    return _shared
