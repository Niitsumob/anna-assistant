"""「副本状态面板」在画面里的位置和大小。

旧项目 2026-12-11 实测：同一次游戏里面板的位置和大小会漂，差 10~30 像素，还带缩放。
坐标写死时头像裁歪几个像素，匹配分就从 0.95 掉到 0.2~0.4，整页 12 行全部认不出。

所以先找面板左上角的标题（连同左边的箭头）。标题模板是从 1280×720 的规范截图里裁的，
左上角在 (24, 10)。找到它的位置和缩放后，面板里其余的点都按同一个缩放和平移换算：

    实际点 = (tx + s·(规范x − 24), ty + s·(规范y − 10))

- 标题只在画面左上角找。门槛放松到 0.55 时在城镇画面里匹配出过 0.60 分的假标题，
  之后所有坐标都按假的位置算，越点越偏，最后把面板拖出了屏幕。
- 「逆战波动」那一列在不同玩家的布局里位置不一样，用表头模板在整条表头里找，
  不直接读固定的 x（2026-12-12）。
- 面板能被拖动：点灰掉的翻页按钮，点击会穿到面板背景上，把面板拖走 1 像素，有的机器不会弹回来，越点越偏
  （2026-12-23 用户反馈）。所以翻页前要先从页脚读出现在第几页、一共几页、哪个按钮亮着，见 `read_pager`。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from anna.vision import button, ocr, roles
from anna.vision.frame import BASE_H, BASE_W, normalize
from anna.vision.templates import template

TITLE = "ui/panel_title.png"
HEADER = "ui/panel_hdr_wavegate.png"

#: 标题模板的左上角在规范坐标里的位置
CANON_TITLE = (24, 10)
#: 标题匹配的门槛
MIN_MATCH = 0.80
#: 标题的搜索范围，按画面比例：左、上、右、下
TITLE_REGION = (0.0, 0.0, 0.45, 0.35)
#: 缩放的搜索范围和两遍搜索的步长
SCALE_RANGE = (0.78, 1.22)
COARSE_STEP = 0.02
FINE_STEP = 0.005
#: 原大小就有这么像时，不用再试别的缩放。面板几乎总是原大小，每次点击之前都要重新量，得快
EXACT_MATCH = 0.97
#: 标题出了画面多少像素还接着找。出界的部分当成黑的，匹配分会低一些，但位置是对的；不补的话，会在别的缩放上
#: 匹配出一个假的位置，点歪以后越拖越偏
OVERHANG = 24
#: 缩放过的面板要更像才算。真的缩放过的有 0.99；标题出界太多时，会在 0.8 倍左右匹配出 0.87 分的假位置
MIN_SCALED_MATCH = 0.93

# 面板内部的规范坐标
ROWS_PER_PAGE = 12
FIRST_ROW_Y = 175
ROW_PITCH = 39
PORTRAIT_X, PORTRAIT_W, PORTRAIT_H = 24, 36, 33
#: 找不到表头时读次数的位置：x、行内的 y 偏移、宽、高
ATTEMPTS_ROI = (945, 4, 70, 25)
#: 状态字（勘探中、审核中等）可能出现的位置
STATUS_ROI = (195, 2, 150, 32)
#: 表头在规范坐标里的纵向范围，和表头匹配的门槛
HEADER_BAND = (138, 182)
HEADER_MIN_SCORE = 0.70
#: 看一行底色的地方：x 的范围和行内 y 的范围。从昵称后半段到任务百分比，字少，不碰头像
SHADE_X = (130, 320)
SHADE_Y = (6, 32)
#: 底色是金色：红色通道至少这么亮，绿色至少是红色的几成。确认框弹出时面板变暗，红色从 86 降到 41
GOLD_MIN_RED = 30
GOLD_MIN_GREEN = 0.7
#: 鼠标停着的那一行叠了一层蓝，蓝比绿至少多这么多。没停着的行最多 19
HOVER_MIN_BLUE = 25


def _gray(image: np.ndarray) -> np.ndarray:
    return image if image.ndim == 2 else cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_BGR2GRAY)


def _row_y(row: int) -> int:
    return FIRST_ROW_Y + ROW_PITCH * row


@dataclass(frozen=True)
class Geom:
    """面板的缩放和平移。"""

    scale: float
    tx: float
    ty: float
    score: float = 0.0

    def __str__(self) -> str:
        return f"面板(缩放={self.scale:.3f}, 位置=({self.tx:.1f}, {self.ty:.1f}), 匹配={self.score:.2f})"

    @property
    def canonical(self) -> bool:
        """是不是基本在规范位置上。只用于日志。"""
        return (abs(self.scale - 1.0) <= 0.02 and abs(self.tx - CANON_TITLE[0]) <= 6.0
                and abs(self.ty - CANON_TITLE[1]) <= 6.0)

    # ------------------------------------------------------------ 坐标换算

    def point(self, xy) -> tuple[int, int]:
        """规范坐标 → 画面（1280×720）上的实际位置。"""
        return (int(round(self.tx + self.scale * (xy[0] - CANON_TITLE[0]))),
                int(round(self.ty + self.scale * (xy[1] - CANON_TITLE[1]))))

    def rect(self, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        x0, y0 = self.point((x, y))
        return x0, y0, max(1, int(round(w * self.scale))), max(1, int(round(h * self.scale)))

    def crop(self, frame, x, y, w, h, out_size: tuple[int, int] | None = None) -> np.ndarray | None:
        """裁出规范坐标里的一块，可以缩回指定尺寸。出界的部分贴着边裁，剩得太少返回 None。"""
        frame = normalize(frame)
        if frame is None:
            return None
        x0, y0, width, height = self.rect(x, y, w, h)
        frame_h, frame_w = frame.shape[:2]
        if x0 < 0 or y0 < 0 or x0 + width > frame_w or y0 + height > frame_h:
            x0, y0 = max(0, x0), max(0, y0)
            width, height = min(width, frame_w - x0), min(height, frame_h - y0)
            if width <= 2 or height <= 2:
                return None
        patch = frame[y0:y0 + height, x0:x0 + width, :3]
        if patch.size == 0:
            return None
        if out_size is not None and (width, height) != out_size:
            patch = cv2.resize(patch, out_size, interpolation=cv2.INTER_AREA)
        return patch.copy()

    def to_canonical(self, frame) -> np.ndarray | None:
        """把整幅画面变回规范位置，之后可以直接用规范坐标裁。"""
        frame = normalize(frame)
        if frame is None:
            return None
        if (abs(self.scale - 1.0) < 1e-6 and abs(self.tx - CANON_TITLE[0]) < 1e-6
                and abs(self.ty - CANON_TITLE[1]) < 1e-6):
            return frame
        s = self.scale
        matrix = np.float32([[1.0 / s, 0, CANON_TITLE[0] - self.tx / s],
                             [0, 1.0 / s, CANON_TITLE[1] - self.ty / s]])
        return cv2.warpAffine(frame, matrix, (BASE_W, BASE_H), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REPLICATE)

    # ------------------------------------------------------------ 面板里的东西

    def portrait(self, frame, row: int, pad: int = 0) -> np.ndarray | None:
        """一行的头像，还原成 36×33。

        `pad` 大于 0 时四周各多裁这么多规范像素，交给模板匹配自己滑：面板内部的行距也会变
        （实测 38.5~39），整体平移补不掉。
        """
        size = (PORTRAIT_W + 2 * pad, PORTRAIT_H + 2 * pad)
        return self.crop(frame, PORTRAIT_X - pad, _row_y(row) - pad, *size, size)

    def attempts_span(self, canon, column: str = HEADER) -> tuple[int, int] | None:
        """某个副本那一列在规范画面里的横向范围 (x0, x1)。找不到返回 None。

        `canon` 是 `to_canonical` 的结果，`column` 是那一列的表头图片，默认是「逆战波动」。
        """
        header = template(column, gray=True)
        if canon is None or header is None:
            return None
        band = _gray(canon)[HEADER_BAND[0]:HEADER_BAND[1], :]
        if band.shape[0] < header.shape[0] or band.shape[1] < header.shape[1]:
            return None
        _low, score, _at, where = cv2.minMaxLoc(cv2.matchTemplate(band, header, cv2.TM_CCOEFF_NORMED))
        if score < HEADER_MIN_SCORE:
            return None
        x0 = int(where[0])
        return x0 + 8, x0 + header.shape[1] - 6            # 往里收一点，避开列的边框

    def has_attempts(self, frame, row: int, span: tuple[int, int] | None = None, canon=None) -> bool:
        """这一行还有没有波动门次数。0 次是红字，不是红字就算有。

        `span` 是 `attempts_span` 的结果；不给就读固定位置。
        """
        y = _row_y(row)
        if span is not None:
            canon = self.to_canonical(frame) if canon is None else canon
            if canon is None:
                return False
            roi = canon[y + 4:y + PORTRAIT_H - 4, span[0]:span[1], :3]
        else:
            x, dy, w, h = ATTEMPTS_ROI
            roi = self.crop(frame, x, y + dy, w, h, (w, h))
        if roi is None or roi.size == 0:
            return False
        b, g, r = (roi[..., i].astype(int) for i in range(3))
        return int(((r > 135) & (g < 105) & (b < 105)).sum()) < 6

    def row_status(self, frame, row: int) -> str:
        """这一行的状态字是什么颜色：""、"red" 或 "amber"。

        旧项目见过的：勘探中是橙黄色（约 RGB 224,180,0），露西申请中、解雇审核中是红色。
        这些角色进不了副本。只认颜色不认字，同色的其他状态也能兜住。
        """
        x, dy, w, h = STATUS_ROI
        roi = self.crop(frame, x, _row_y(row) + dy, w, h)
        if roi is None or roi.size == 0:
            return ""
        b, g, r = (roi[..., i].astype(int) for i in range(3))
        if int(((r > 150) & (g < 100) & (b < 100)).sum()) > 20:
            return "red"
        if int(((r > 170) & (g > 110) & (g < 215) & (b < 90)).sum()) > 20:
            return "amber"
        return ""

    def _shades(self, frame) -> np.ndarray | None:
        """每一行底色的蓝、绿、红，取中位数，盖在上面的字和金色光点不影响。"""
        canon = self.to_canonical(frame)
        if canon is None:
            return None
        return np.array([np.median(canon[_row_y(row) + SHADE_Y[0]:_row_y(row) + SHADE_Y[1], SHADE_X[0]:SHADE_X[1], :3], axis=(0, 1))
                         for row in range(ROWS_PER_PAGE)])

    def current_row(self, frame) -> int | None:
        """当前角色在第几行：那一行是金色底。正好一行有才算数。

        不能看色相：鼠标停在这一行时整行叠一层蓝，金色变成灰绿色，但红色通道不变，别的行都是 0。
        「解雇审核中」的行是红底，红色一样亮，绿色很低。
        """
        shades = self._shades(frame)
        if shades is None:
            return None
        _blue, green, red = shades.T
        found = np.flatnonzero((red >= GOLD_MIN_RED) & (green >= GOLD_MIN_GREEN * red))
        return int(found[0]) if len(found) == 1 else None

    def hovered_row(self, frame) -> int | None:
        """鼠标停在第几行，或者确认框问的是第几行：那一行叠了一层蓝。游戏有时不画，看不出来返回 None。"""
        shades = self._shades(frame)
        if shades is None:
            return None
        found = np.flatnonzero(shades[:, 0] - shades[:, 1] >= HOVER_MIN_BLUE)
        return int(found[0]) if len(found) == 1 else None


def _best_match(roi: np.ndarray, title: np.ndarray, low: float, high: float, step: float, best):
    """在一段缩放范围里找分数最高的匹配。`best` 是 (分数, 缩放, x, y) 或 None，只在更高时替换。"""
    scale = low
    while scale <= high + 1e-9:
        scaled = cv2.resize(title, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if scaled.shape[0] <= roi.shape[0] and scaled.shape[1] <= roi.shape[1]:
            _low, score, _at, where = cv2.minMaxLoc(cv2.matchTemplate(roi, scaled, cv2.TM_CCOEFF_NORMED))
            if best is None or score > best[0]:
                best = (float(score), scale, where[0], where[1])
        scale += step
    return best


def locate(frame) -> Geom | None:
    """在画面里找副本状态面板，返回它的位置和缩放；没有面板返回 None。"""
    frame = normalize(frame)
    title = template(TITLE, gray=True)
    if frame is None or title is None:
        return None
    gray = _gray(frame)
    height, width = gray.shape
    left, top, right, bottom = TITLE_REGION
    roi = gray[int(height * top):int(height * bottom), int(width * left):int(width * right)]
    roi = cv2.copyMakeBorder(roi, OVERHANG, 0, OVERHANG, 0, cv2.BORDER_CONSTANT)
    x0, y0 = int(width * left) - OVERHANG, int(height * top) - OVERHANG
    exact = _best_match(roi, title, 1.0, 1.0, COARSE_STEP, None)
    if exact[0] >= EXACT_MATCH:
        return Geom(1.0, exact[2] + x0, exact[3] + y0, exact[0])
    best = _best_match(roi, title, *SCALE_RANGE, COARSE_STEP, None)
    if best[0] < MIN_MATCH:
        return None
    fine_low = max(SCALE_RANGE[0], best[1] - COARSE_STEP)
    fine_high = min(SCALE_RANGE[1], best[1] + COARSE_STEP)
    score, scale, x, y = _best_match(roi, title, fine_low, fine_high, FINE_STEP, best)
    if score < MIN_SCALED_MATCH or x + x0 < 0 or y + y0 < 0:       # 出了界的标题说不准缩放，只认原大小
        score, scale, x, y = exact
        if min(x, y) == 0:                                          # 顶到了补出来的边上，真的位置还在外面
            return None
    return Geom(scale, x + x0, y + y0, score) if score >= MIN_MATCH else None


# ---------------------------------------------------------------- 逐行读取

#: 裁头像时四周多裁的规范像素
PORTRAIT_PAD = 6
#: 当前行有金色高亮和粒子特效盖在头像上，匹配分会低 0.2 左右，门槛相应放宽
HIGHLIGHT_THRESHOLD = 0.68
#: 第一行昵称的位置：x、y、宽、高。昵称的行距比头像的小一点，按头像的行距裁，到最后几行会裁进上面的等级
NICKNAME_ROI = (61, 191, 134, 15)
NICKNAME_PITCH = 38.7
#: 算作白字的像素：最暗的通道至少这么亮，三个通道相差不到这么多
NICKNAME_MIN, NICKNAME_MAX_TINT = 110, 70
#: 前后两帧同一行的头像至少这么像。画面过曝时同一个头像也只有 0.86（2026-12-27 用户反馈），不同角色的最高 0.76
SAME_PORTRAIT = 0.80


@dataclass(frozen=True)
class Column:
    """面板里某个副本的那一列：名字、表头上那几个字的图、次数的中心在字的中心右边多少像素、至少多像才算（0 是用 `COLUMN_MIN_SCORE`）。"""

    name: str
    image: str
    shift: int
    least: float = 0.0


@dataclass(frozen=True)
class Columns:
    """同时看好几个副本的次数，有一个还有就算有。等级不到 `min_level` 的角色进不去，面板里却照样写着有次数。

    `items` 是空的就不看次数，只看等级。
    """

    items: tuple[Column, ...]
    min_level: int = 0


@dataclass
class Several:
    """几个任务合着打时，一次把各自的次数都看了：任务名 → 它看哪一列（和单独打时一样）。

    面板的 1组 里缺列的任务记在 `absent` 里（任务名 → 缺哪几列），别的任务照看。
    """

    parts: dict[str, str | Columns]
    absent: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def items(self) -> tuple[Column, ...]:
        return tuple(dict.fromkeys(one for part in self.parts.values() if isinstance(part, Columns) for one in part.items))


#: 只差一个字的表头也有 0.89 分（「玛格娜的悲剧」和「杜格娜的喜剧」），所以光过门槛不够，还要是那个位置上最像的
#: 比之前两边都抹平一点，全屏缩小过的画面字会错开半个像素
COLUMN_MIN_SCORE = 0.80
#: 次数「1 / 1」左右各看多宽
COUNT_HALF = 20
#: 等级「Lv 95」的位置，和读它至少要多大把握
LEVEL_ROI = (58, 178, 38, 14)
LEVEL_MIN_SCORE = 0.70


def find_columns(canon, columns: Columns) -> dict[str, tuple[int, int]]:
    """每个副本的次数在规范画面里的横向范围。面板里没有的不在里面。"""
    if canon is None:
        return {}
    band = cv2.GaussianBlur(_gray(canon)[HEADER_BAND[0]:HEADER_BAND[1], :], (3, 3), 0.8)
    maps = {one.name: cv2.matchTemplate(band, cv2.GaussianBlur(template(one.image, gray=True), (3, 3), 0.8), cv2.TM_CCOEFF_NORMED).max(axis=0)
            for one in columns.items}
    found = {}
    for one in columns.items:
        x = int(maps[one.name].argmax())
        score = float(maps[one.name][x])
        rival = max((float(other[max(0, x - 12):x + 13].max(initial=0.0)) for name, other in maps.items() if name != one.name), default=0.0)
        if score >= (one.least or COLUMN_MIN_SCORE) and score > rival:
            middle = x + template(one.image).shape[1] // 2 + one.shift
            found[one.name] = middle - COUNT_HALF, middle + COUNT_HALF
    return found


def _count_left(canon, row: int, span: tuple[int, int]) -> bool:
    """这一格还有没有次数：有是白字，0 次是红字，进不去的没有字。"""
    y = _row_y(row)
    cell = canon[y + 6:y + PORTRAIT_H - 4, max(0, span[0]):span[1], :3].astype(int)
    blue, green, red = (cell[..., channel] for channel in range(3))
    # 字很细，落在半个像素上时只有灰白色，画面还可能偏暗，所以和这一格的底色比亮多少，再看红是不是比别的多得多
    light = cell.max(axis=2)
    ink = light > np.median(light) + 30
    ruddy = np.maximum(green, blue) < 0.6 * red
    return int((ink & ~ruddy).sum()) >= 8 and int((ink & ruddy).sum()) < 6


def read_level(canon, row: int, reader: ocr.Reader | None = None) -> int | None:
    """这一行的等级。读不准返回 None。"""
    x, y, w, h = LEVEL_ROI
    y += int(round(NICKNAME_PITCH * row))
    read = (reader or ocr.shared()).read_line(cv2.resize(canon[y:y + h, x:x + w, :3], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC))
    found = re.search(r"(\d{2,3})\D*$", read[0]) if read is not None and read[1] >= LEVEL_MIN_SCORE else None
    return int(found[1]) if found else None


@dataclass(frozen=True)
class Row:
    """面板里的一行。"""

    page: int
    row: int
    name: str | None            # 认出的角色名
    score: float                # 头像匹配分
    attempts: bool              # 要打的副本还有没有次数
    status: str                 # 状态字的颜色："" / "red" / "amber"
    current: bool               # 是不是当前角色
    signature: tuple[int, ...]  # 昵称的点阵，一列一个整数，最低位是最上面一行。用来区分同职业的角色
    open: frozenset[str] | None = None      # 几个任务合着打时，哪几个还有次数（任务名）；只打一种的是 None

    @property
    def blocked(self) -> bool:
        """有状态字的角色（勘探中、申请中、审核中）进不了副本。"""
        return bool(self.status)


def similarity(a, b) -> float:
    """两张同尺寸图的相关程度，不同尺寸或没有图时是 0。

    其中一张是纯色时相关系数没有意义（OpenCV 会给 0 或者满分），这时只看两张是不是一模一样。
    """
    if a is None or b is None or a.size == 0 or b.size == 0 or a.shape[:2] != b.shape[:2]:
        return 0.0
    a, b = _gray(a), _gray(b)
    if a.min() == a.max() or b.min() == b.max():
        return 1.0 if np.array_equal(a, b) else 0.0
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max())


def is_blank(frame, geom: Geom, row: int) -> bool:
    """这一行是不是空位：头像的位置几乎没有亮的像素。最后一页不满时后面都是空位。"""
    portrait = geom.portrait(frame, row)
    if portrait is None or portrait.size == 0:
        return True
    return float((_gray(portrait) > 90).mean()) < 0.10


def read_nickname(canon: np.ndarray, row: int) -> tuple[int, ...]:
    """一行昵称的点阵。`canon` 是 `to_canonical` 的结果。

    只要接近白色的像素：上面的等级是黄字，下面的经验条是紫色，当前行有金色光点，鼠标停着的行是蓝底，都不算。
    """
    x, y, w, h = NICKNAME_ROI
    y += int(round(NICKNAME_PITCH * row))
    text = canon[y:y + h, x:x + w, :3].astype(int)
    low, high = text.min(axis=2), text.max(axis=2)
    ink = (low > NICKNAME_MIN) & (high - low < NICKNAME_MAX_TINT)
    return tuple(int(column) for column in (ink * (1 << np.arange(h))[:, None]).sum(axis=0))


def _left_in(frame, geom: Geom, canon, column: str | Columns):
    """返回一个函数：第几行的角色，这一列还有没有次数。"""
    many = find_columns(canon, column) if isinstance(column, Columns) else {}
    span = geom.attempts_span(canon, column) if column and not isinstance(column, Columns) else None
    # 找不到表头时读的固定位置只对「逆战波动」成立。别的副本读不到就先当作有次数，进了选关界面再看
    readable = column == HEADER or span is not None

    def left(row: int) -> bool:
        if isinstance(column, Columns):
            if column.items and (canon is None or not any(_count_left(canon, row, one) for one in many.values())):
                return False
            level = read_level(canon, row) if column.min_level and canon is not None else None
            return level is None or level >= column.min_level
        return not readable or geom.has_attempts(frame, row, span=span, canon=canon)
    return left


def read_rows(frame, geom: Geom, page: int = 1, candidates=None, column: str | Columns | Several = HEADER) -> list[Row]:
    """读出这一帧里面板的每一行，空位跳过。`column` 是看哪一列的次数，空的表示面板里没有这个副本的次数。"""
    current = geom.current_row(frame)
    canon = geom.to_canonical(frame)
    several = isinstance(column, Several)
    looks = {key: _left_in(frame, geom, canon, one) for key, one in (column.parts.items() if several else [("", column)])}
    rows: list[Row] = []
    for row in range(ROWS_PER_PAGE):
        if is_blank(frame, geom, row):
            continue
        portrait = geom.portrait(frame, row, pad=PORTRAIT_PAD)
        if portrait is None:
            continue
        name, score = roles.identify(portrait, candidates, HIGHLIGHT_THRESHOLD if row == current else None)
        opened = frozenset(key for key, left in looks.items() if left(row))
        rows.append(Row(page, row, name, round(float(score), 3),
                        bool(opened),
                        geom.row_status(frame, row), row == current, read_nickname(canon, row), opened if several else None))
    return rows


def same_portrait(before, before_geom: Geom, after, after_geom: Geom, row: int) -> bool:
    """两帧里这一行的头像是不是同一个。比的是形状，确认框弹出时面板变暗不影响。"""
    return similarity(before_geom.portrait(before, row), after_geom.portrait(after, row)) >= SAME_PORTRAIT


# ---------------------------------------------------------------- 页脚：第几页，哪个翻页按钮亮着

#: 数字和斜杠的模板：从左到右是 0 到 9 和 /，每个 8×12。还没见过的数字那一格是黑的，遇到了靠文字识别
DIGITS = "ui/panel_digits.png"
DIGIT_ORDER = "0123456789/"
DIGIT_W = 8
#: 认对的最低 0.94，把 2 认成 3 这样认错的最高 0.81。门槛要高：没有模板的数字不能被当成别的数字
DIGIT_MIN_SCORE = 0.88
#: 页码「1 / 4」的位置：x、y、宽、高
PAGE_ROI = (612, 655, 62, 22)
#: 页码的字是白的，亮度到最亮的几成才算字；最亮的也不到这么亮就是没有字
INK = 0.35
INK_MIN = 70
#: 两个翻页按钮左上角没有箭头、也不会被鼠标指针盖住的一小块：x、y、宽、高
PREVIOUS_ROI = (557, 658, 9, 6)
NEXT_ROI = (698, 658, 9, 6)
#: 亮着的按钮是青绿色，绿比红多绿的一半左右；灰按钮红绿蓝一样多
LIT, GREY = 0.25, 0.10
#: 页数不会比这个多，多了就是读错了
MAX_PAGES = 30


@dataclass(frozen=True)
class Pager:
    """页脚：现在第几页，一共几页。读得出来就已经和两个翻页按钮的亮灰核对过了。"""

    page: int
    total: int


def _lit(patch) -> bool | None:
    """翻页按钮亮不亮。说不准返回 None。"""
    if patch is None:
        return None
    _blue, green, red = np.median(patch.reshape(-1, 3), axis=0)
    share = (green - red) / max(green, 1)
    return True if share >= LIT else False if share <= GREY else None


def _glyph(patch: np.ndarray) -> str:
    """一个字是哪个数字，或者斜杠。认不出返回空的。"""
    strip = template(DIGITS, gray=True)
    scores = []
    for index, name in enumerate(DIGIT_ORDER):
        cell = strip[:, index * DIGIT_W:(index + 1) * DIGIT_W]
        if cell.any():
            scores.append((float(cv2.matchTemplate(patch, cell, cv2.TM_CCOEFF_NORMED).max()), name))
    score, name = max(scores)
    return name if score >= DIGIT_MIN_SCORE else ""


def _page_by_shape(patch) -> tuple[int, int] | None:
    """按数字的形状读页码：先按列把字分开，再逐个比。比认字快得多，认字还常把斜杠读成别的。"""
    if patch is None:
        return None
    gray = _gray(patch).astype(np.float32)
    top = float(gray.max())
    if top < INK_MIN:
        return None
    ink = np.concatenate([[False], (gray > INK * top).any(axis=0), [False]])
    edges = np.flatnonzero(ink[1:] != ink[:-1])
    dark = float(np.median(gray))
    gray = np.clip((gray - dark) * 255 / (top - dark), 0, 255).astype(np.uint8)
    text = ""
    for left, right in zip(edges[::2], edges[1::2]):
        # 只留这一个字，四周补黑：两位数的字离得很近，旁边的字会混进来
        margin = max(2, DIGIT_W - int(right - left))
        name = _glyph(cv2.copyMakeBorder(gray[:, left:right], 2, 2, margin, margin, cv2.BORDER_CONSTANT))
        if not name:
            return None
        text += name
    found = re.fullmatch(r"(\d+)/(\d+)", text)
    return (int(found[1]), int(found[2])) if found else None


def _page_by_text(patch, reader: ocr.Reader | None) -> tuple[int, int] | None:
    """用文字识别读页码。斜杠常被读成 1 或分号，所以只要左右两段的数字。"""
    if patch is None:
        return None
    middle = patch.shape[1] / 2
    left, right = [], []
    for item in (reader or ocr.shared()).read(patch, 3):
        found = re.search(r"\d+", item.text)
        if found:
            (left if item.x < middle else right).append(int(found[0]))
    return (left[0], right[0]) if len(left) == len(right) == 1 else None


def read_pager(frame, geom: Geom, reader: ocr.Reader | None = None) -> Pager | None:
    """现在第几页、一共几页。读不出来，或者和翻页按钮的亮灰对不上，都返回 None：宁可不翻，也不能点到灰按钮。"""
    previous, following = (_lit(geom.crop(frame, *roi)) for roi in (PREVIOUS_ROI, NEXT_ROI))
    if previous is None or following is None:
        return None
    patch = geom.crop(frame, *PAGE_ROI, PAGE_ROI[2:])
    for read in (_page_by_shape, lambda image: _page_by_text(image, reader)):
        found = read(patch)
        if found:
            page, total = found
            if 1 <= page <= total <= MAX_PAGES and previous == (page > 1) and following == (page < total):
                return Pager(page, total)
    return None


# ---------------------------------------------------------------- 标题出界、确认框

#: 面板上半部的字。量不到标题时，至少认出其中两处才算面板开着
WORDS = ("重命名", "每日任务", "2组", "3组", "4组")


def title_lost(texts) -> bool:
    """标题量不到时，按画面上的字看面板是不是其实开着：被拖得太偏，标题已经出了屏幕。`texts` 是认出来的字。"""
    return sum(any(word in item.text for item in texts) for word in WORDS) >= 2


#: 「是否要以所选角色进入？」上「确认」按钮的模板、找它的范围，和「取消」在它右边多远
CONFIRM = "ui/leave_confirm_btn.png"
CONFIRM_REGION = (440, 180, 400, 260)
CANCEL_OFFSET = 115


def confirm_button(frame) -> tuple[int, int] | None:
    """「是否要以所选角色进入？」的「确认」按钮的中心，没有弹出来返回 None。

    这个框总在屏幕正中，不跟着面板偏移，所以找按钮本身，不按面板的位置换算。
    """
    return button.find(frame, CONFIRM, CONFIRM_REGION)
