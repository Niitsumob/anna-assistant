"""测试用的合成画面。不含任何游戏素材，只按识别代码认的颜色和位置画色块。"""

from __future__ import annotations

import cv2
import numpy as np


def hsv(h: int, s: int, v: int) -> tuple[int, int, int]:
    """HSV（OpenCV 的标度）→ BGR。"""
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])


HP_COLOUR = hsv(55, 200, 200)
MP_COLOUR = hsv(92, 200, 220)


def blank(seed: int = 0, size=(720, 1280), level: int = 40) -> np.ndarray:
    """暗的杂色底。"""
    return np.random.default_rng(seed).integers(0, level, (*size, 3), dtype=np.uint8)


def textured(seed: int = 0, size=(720, 1280)) -> np.ndarray:
    """有很多角点的画面，位移看得出来。"""
    rng = np.random.default_rng(seed)
    frame = np.full((*size, 3), 30, np.uint8)
    for _ in range(600):
        x, y = int(rng.integers(0, size[1])), int(rng.integers(0, size[0]))
        w, h = int(rng.integers(8, 40)), int(rng.integers(8, 40))
        colour = tuple(int(c) for c in rng.integers(40, 220, 3))
        cv2.rectangle(frame, (x, y), (x + w, y + h), colour, -1)
    return frame


def draw_bars(frame: np.ndarray, hp: float | None = 1.0, mp: float | None = 1.0) -> np.ndarray:
    """画底部的血条和蓝条。`frame` 是 1280×720；None 表示不画这一条。"""
    if hp:
        frame[668:686, 249:249 + int(round(248 * hp))] = HP_COLOUR
    if mp:
        frame[688:702, 249:249 + int(round(248 * mp))] = MP_COLOUR
    return frame


def draw_skill_bar(frame: np.ndarray, fill: float = 0.5) -> np.ndarray:
    """在技能栏区域画高饱和的色块，占区域的 `fill`。"""
    height, width = frame.shape[:2]
    top, bottom, left, right = int(.88 * height), int(.99 * height), int(.38 * width), int(.72 * width)
    frame[top:bottom, left:left + int((right - left) * fill)] = hsv(140, 220, 200)
    return frame


def battle(hp: float | None = 1.0, mp: float | None = 1.0, seed: int = 0, skill_bar: float = 0.5,
           size=(720, 1280)) -> np.ndarray:
    """一张战斗画面：暗底、血蓝条、技能栏。`size` 不是 720p 时整张缩放过去。"""
    frame = draw_bars(draw_skill_bar(blank(seed), skill_bar), hp, mp)       # 条画在技能栏色块上面
    if size != (720, 1280):
        frame = cv2.resize(frame, (size[1], size[0]), interpolation=cv2.INTER_NEAREST)
    return frame


def shifted(texture: np.ndarray, dx: int) -> np.ndarray:
    """把画面横向平移 `dx` 像素（正数向右），露出的边用原画面的边缘补。"""
    return cv2.warpAffine(texture, np.float32([[1, 0, dx], [0, 1, 0]]), (texture.shape[1], texture.shape[0]),
                          borderMode=cv2.BORDER_REPLICATE)


# ---------------------------------------------------------------- 副本状态面板

GOLD = hsv(25, 180, 200)
RED_TEXT = (40, 40, 220)
AMBER_TEXT = (0, 180, 224)


def panel_canvas(seed: int = 0, header_x: int | None = 937) -> np.ndarray:
    """规范位置上的一张副本状态面板：只有标题和「逆战波动」表头，行里是空的。"""
    from anna.vision.templates import template

    canvas = blank(seed)
    title, header = template("ui/panel_title.png"), template("ui/panel_hdr_wavegate.png")
    canvas[10:10 + title.shape[0], 24:24 + title.shape[1]] = title
    if header_x is not None:
        canvas[150:150 + header.shape[0], header_x:header_x + header.shape[1]] = header
    return canvas


def row_y(row: int) -> int:
    return 175 + 39 * row


def place_panel(canvas: np.ndarray, scale: float = 1.0, tx: float = 24, ty: float = 10) -> np.ndarray:
    """把规范面板缩放、平移后放进画面，标题左上角落在 (tx, ty)。"""
    matrix = np.float32([[scale, 0, tx - 24 * scale], [0, scale, ty - 10 * scale]])
    return cv2.warpAffine(canvas, matrix, (1280, 720), flags=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)


def plain(seed: int = 0, size=(720, 1280)) -> np.ndarray:
    """灰色的杂色底：没有颜色，所以不会被当成任何有色的界面元素。"""
    grey = np.random.default_rng(seed).integers(40, 80, (*size, 1), dtype=np.uint8)
    return np.repeat(grey, 3, axis=2)


# ---------------------------------------------------------------- 选门界面

NODE_HUES = {"red": 4, "yellow": 24, "green": 55, "blue": 105, "purple": 145}


def paste(frame: np.ndarray, image: np.ndarray, x: int, y: int, scale: float = 1.0) -> np.ndarray:
    """把一张图贴到画面上，(x, y) 是左上角。"""
    if scale != 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    frame[y:y + image.shape[0], x:x + image.shape[1]] = image
    return frame


def draw_node(frame: np.ndarray, x: int, y: int, color="blue", size=(33, 37)) -> np.ndarray:
    """画一个六边形节点，(x, y) 是中心。`color` 是色带的名字、一个色相，或者一组色相（竖条纹，彩色）。"""
    width, height = size
    points = np.array([(x, y - height // 2), (x + width // 2, y - height // 4), (x + width // 2, y + height // 4),
                       (x, y + height // 2), (x - width // 2, y + height // 4), (x - width // 2, y - height // 4)], np.int32)
    hues = color if isinstance(color, (list, tuple)) else [NODE_HUES.get(color, color)]
    mask = np.zeros(frame.shape[:2], np.uint8)
    cv2.fillPoly(mask, [points], 255)
    stripe = max(1, -(-(width + 1) // len(hues)))
    for index, hue in enumerate(hues):
        band = np.zeros_like(mask)
        band[:, x - width // 2 + index * stripe:x - width // 2 + (index + 1) * stripe] = 255
        frame[(mask > 0) & (band > 0)] = hsv(hue, 220, 230)
    return frame


def gate_canvas(nodes=(), title=(838, 286), refresh=(682, 494), seed: int = 0) -> np.ndarray:
    """一张选门界面。`nodes` 是 (x, y, 颜色) 或 (x, y, 颜色, 大小)；`title`、`refresh` 给 None 就不画。"""
    from anna.vision.templates import template
    frame = plain(seed) // 2
    for node in nodes:
        draw_node(frame, *node)
    if title is not None:
        paste(frame, template("ui/gate_reward_title.png"), *title)
    if refresh is not None:
        paste(frame, template("ui/gate_refresh.png"), *refresh)
    return frame


FIVE_NODES = ((220, 324, "blue"), (390, 324, "green"), (560, 324, "yellow"), (220, 409, "red"), (390, 409, "purple"))
