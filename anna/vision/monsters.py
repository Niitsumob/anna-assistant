"""战斗画面里的怪：头顶的血条、屏幕边上的圆标、脚下的红圈，以及角色自己踩在哪条线上。追怪靠这些决定往哪边走。

全部按 1280×720 的画面写，输入是三通道 BGR。血条长什么样见 `headbar`。

血条分四路认，后一路只补前面没认出来的：

1. `_filled`：还有血的。一行橙红到暗红的渐变，贴着黑边，上面有红名字。旁边认得出等级菱形的放宽要求，
   认不出的（被别的怪挡住、菱形出了屏幕）要求四边的黑框齐全，否则连击文字、红色特效都会混进来。
2. `_by_mark`：血快空了的。先找等级菱形，再到它下面找黑框；黑框也看不清时按名字的中点推位置。
3. `_empty`：血空了、菱形又和背景同色的。一条细长的黑框，左上方有黄色和红名字。
4. `_small`：镜头离得远的图（棒球场），整套东西只有平时的三分之二大，黑边不到一个像素，和亮草地混在一起就没有了。
   不看黑边，看一条细红条正上方有没有居中的红名字。

首领（2026-12-23 录像：玛格娜、杜格娜、火焰狐狸）头顶没有血条，只有等级菱形和红名字，整条血画在屏幕顶上，左边有
「防御」两个字。看到那两个字时（`boss_bar`），菱形的要求放宽，光有菱形和名字也算，见 `_nameplates`。

圆标：怪在屏幕外面时，它那一侧的边上有一个红色鬼脸，外面一圈橙色，尖角朝外。大小随远近变（直径 18 到 37），
几只怪的会叠在一起。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from anna.vision import motion, ocr
from anna.vision.headbar import (all_of, at_least, at_most, blobs, cells, kernel, mark_likeness, regions, runs, without,
                                 yellow_mask)
from anna.vision.stamp import best_match
from anna.vision.templates import template

#: 血条只在这些行里找：上面是地图名和队伍血条，下面是技能栏
TOP, BOTTOM = 64, 576
#: 血条的宽
MIN_WIDTH, MAX_WIDTH = 28, 92
#: 连击提示「浮空！」「击杀！！」固定出现的地方（左、右、上、下）：字是橙红渐变的，横笔画很像血条
COMBO_TEXT = ((225, 440, 160, 210), (225, 440, 330, 375))

#: 脚下的圈最低到哪一行
FLOOR = 575
#: 圈是压扁的，高是宽的多少；离画面中间越远，圈歪得越厉害（每像素）
FLAT = 0.37
TILT = 0.00043


@dataclass(frozen=True)
class Bar:
    x: int                  # 血条横向的中心
    y: int                  # 血条所在的行
    fill: float             # 还剩多少，0 到 1
    boss: bool = False      # 头顶没有血条、只有等级菱形和红名字的首领，血量在屏幕顶上


@dataclass(frozen=True)
class EdgeMark:
    side: int               # -1 左边，1 右边
    y: int


class _Box(NamedTuple):
    """一条血条的框。`_Colours` 那一块画面里的坐标。"""

    left: int
    row: int
    width: int


class _Mark(NamedTuple):
    """一个等级菱形。`right` 是右边的尖角，名字从那里开始；`row` 是中心。"""

    left: int
    right: int
    top: int
    bottom: int
    likeness: float

    @property
    def row(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def bar_width(self) -> int:
        """按菱形的大小推血条有多宽。"""
        return int(np.clip(3.1 * (self.right - self.left), 30, MAX_WIDTH))


class _Colours:
    """一块画面，用得到的颜色先分好。蒙版都是 0 和 1。`top`、`left` 是这一块在整幅画面里的位置。"""

    def __init__(self, band: np.ndarray, top: int = 0, left: int = 0):
        self.top, self.left = top, left
        self.b, self.g, self.r = b, g, r = cv2.split(band)
        over_g, over_b = cv2.subtract(r, g), cv2.subtract(r, b)
        #: 绿色分量超出红色三成的部分：血条和名字里都很小，橙色的东西大
        orange = cv2.subtract(g, cv2.convertScaleAbs(r, alpha=0.3))
        self.fill = all_of(at_least(r, 100), at_most(g, 85), at_most(b, 75), at_least(over_g, 70), at_least(over_b, 75),
                           at_most(orange, 10), at_most(cv2.subtract(b, g), 25))
        self.name = _name_red(b, g, r)
        self.dark = all_of(at_most(r, 76), at_most(g, 56), at_most(b, 62))
        self.yellow = yellow_mask(b, g, r)
        #: 上面、下面几行里最暗的红色分量，用来找黑边
        self.above = cv2.erode(r, kernel(4, 1), anchor=(0, 3))
        self.below = cv2.erode(r, kernel(5, 1), anchor=(0, 0))
        #: 上下连着 7 行以上的红：不是血条
        self.thick = cv2.morphologyEx(self.fill, cv2.MORPH_OPEN, kernel(7, 1))


def _name_red(b: np.ndarray, g: np.ndarray, r: np.ndarray) -> np.ndarray:
    """怪名字的红。血条的填充也都在里面，橙色的墙和天空不在。"""
    return all_of(at_least(r, 85), at_most(g, 85), at_most(b, 80), at_least(cv2.subtract(r, g), 55), at_least(cv2.subtract(r, b), 50),
                  at_most(cv2.subtract(g, cv2.convertScaleAbs(r, alpha=0.3)), 12))


# ---------------------------------------------------------------- 血条
#: 屏幕顶上首领血条左边的徽记和「防御」：图、找它的范围（左、上、右、下）、门槛。字很细，画面缩放过、错开半个像素就对不上，所以
#: 两边都先抹平再比：全屏、模糊、压缩、偏亮偏暗都试过，有首领时最低 0.76，没有时最高 0.54
BOSS_BAR = ("ui/boss_guard.png", (230, 30, 410, 105), 0.66)


def _soft(image: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (5, 5), 1.2)


@lru_cache(maxsize=1)
def _boss_guard() -> np.ndarray:
    return _soft(template(BOSS_BAR[0]))


def boss_bar(frame: np.ndarray) -> bool:
    """屏幕顶上有没有首领的血条。"""
    _name, (left, top, right, bottom), least = BOSS_BAR
    area = frame[top:bottom, left:right]
    if area.shape[:2] != (bottom - top, right - left) or area.max() < 60:          # 字是亮黄色的，全黑的画面不用比
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(_soft(area), _boss_guard(), cv2.TM_CCOEFF_NORMED))[1]) >= least


#: 首领的名字在屏幕顶上这一块里（左、上、右、下），黄字。血条抖的时候它跟着上下跳十几个像素，所以要先找到那一行
BOSS_NAME = (540, 2, 740, 62)
NAME_ROWS = (9, 22)


def boss_name(frame: np.ndarray, reader: ocr.Reader | None = None) -> str:
    """屏幕顶上首领的名字。读不出返回空的。"""
    left, top, right, bottom = BOSS_NAME
    b, g, r = cv2.split(frame[top:bottom, left:right])
    ink = cv2.subtract(cv2.min(r, g), b)                    # 只留黄的：后面透着的红天、白光都去掉
    if ink.size == 0 or ink.max() < 40:
        return ""
    share = (ink > 0.45 * np.percentile(ink, 99)).mean(axis=1)
    rows = np.concatenate([[False], (share > 0.05) & (share < 0.6), [False]])      # 血条也是黄的，但整行都是
    edges = np.flatnonzero(rows[1:] != rows[:-1])
    for start, stop in zip(edges[::2], edges[1::2]):
        if NAME_ROWS[0] <= stop - start <= NAME_ROWS[1]:
            line = cv2.convertScaleAbs(ink[max(0, start - 4):stop + 4], alpha=255 / max(1, int(ink[start:stop].max())))
            image = cv2.cvtColor(255 - cv2.resize(line, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
            read = (reader or ocr.shared()).read_line(image)
            return read[0].strip() if read is not None and read[1] >= 0.3 else ""
    return ""


def find_bars(frame: np.ndarray, boss: bool = False) -> list[Bar]:
    """画面里所有怪的血条，按横坐标排。挤在一起的各算各的，同一条只报一次。`boss` 是正在打首领，头顶没有血条的也要认。"""
    band = np.ascontiguousarray(frame[TOP:BOTTOM])
    b, g, r = cv2.split(band)
    # 先粗看哪里有「一部分是红的」：怪的名字和血条总在里面，整片的红和没有红的地方都不用细看
    red = cells(_name_red(b, g, r))
    bars = set()                                            # 几块的外框会交叠，交叠处的血条两边都会认到
    for top, bottom, left, right in regions((red > 0.05) & (red < 0.97), *b.shape):
        c = _Colours(band[top:bottom, left:right], top + TOP, left)
        marks = _marks(c)
        boxes = _filled(c, marks)
        boxes += _by_mark(c, marks, boxes)
        boxes += _empty(c, boxes)
        boxes += _small(c, boxes)
        bars |= {Bar(box.left + box.width // 2 + c.left, box.row + c.top, _fill(c, box)) for box in boxes}
    for plate in _nameplates(band) if boss else ():
        same = {bar for bar in bars if abs(plate.x - bar.x) < 45 and abs(plate.y - bar.y) < 12}
        if all(bar.fill == 0 for bar in same):              # 只是按菱形推出来的位置，并没有看到血
            bars = bars - same | {plate}
    return sorted(bars, key=lambda bar: (bar.x, bar.y))


def _marks(c: _Colours) -> list[_Mark]:
    """等级菱形，右边要跟着红名字。角色和宠物的菱形一样，但名字是绿的。"""
    other = without(all_of(at_least(cv2.subtract(c.g, c.b), 40), at_least(c.g, 85),
                           cv2.compare(cv2.convertScaleAbs(c.r, alpha=0.42), c.g, cv2.CMP_LE)), c.yellow)
    found = []
    # 黄的是同级怪，画面里看得最多；绿的、橙的是等级差几级的，颜色和草地、火焰一样，要更像才算
    for colour, least in ((c.yellow, 0.4), (other, 0.6)):
        joined = cv2.morphologyEx(colour, cv2.MORPH_CLOSE, kernel(3, 11))
        for x, y, w, h in blobs(joined):
            if not (8 <= w <= 32 and 4 <= h <= 26 and 0.4 * w <= h <= w):
                continue
            if cv2.countNonZero(joined[y:y + h, x:x + w]) < 0.4 * w * h:
                continue
            name = np.s_[y:y + h, x + w:x + w + 34]
            if c.name[name].sum() < 14:
                continue
            # 绿名字：字里有绿，字下面的空当没有。草地上的怪两处都绿，不算
            if _greens(c, name) > max(0.02, 1.2 * _greens(c, np.s_[y + h:y + h + 3, x + w:x + w + 34])):
                continue
            patch = colour[y:y + h, x:x + w]
            likeness = mark_likeness(patch * 255)
            # 菱形中间是写等级的黑底；中间也是黄的是金币图标之类
            if likeness >= least and patch[h // 3:h - h // 3, w // 4:w // 2].mean() < 0.4:
                found.append(_Mark(x, x + w, y, y + h, likeness))
    return found


def _nameplates(band: np.ndarray) -> list[Bar]:
    """首领头顶的等级菱形和红名字。`band` 是 `TOP` 到 `BOTTOM` 的画面。

    比 `_marks` 宽：首领身边总是一片红光，菱形的边常被盖掉一点。颜色只看三种分量的比例，画面偏暗偏亮都一样。
    """
    b, g, r = cv2.split(band)
    low = cv2.min(r, g)
    yellow = all_of(at_least(low, 60), cv2.compare(b, cv2.convertScaleAbs(low, alpha=0.62), cv2.CMP_LE), at_most(cv2.absdiff(r, g), 60))
    red = all_of(at_least(r, 50), cv2.compare(cv2.max(g, cv2.convertScaleAbs(b, alpha=0.8)), cv2.convertScaleAbs(r, alpha=0.42), cv2.CMP_LE))
    joined = cv2.morphologyEx(yellow, cv2.MORPH_CLOSE, kernel(3, 11))
    found = []
    for x, y, w, h in blobs(joined):
        if not (12 <= w <= 32 and 7 <= h <= 26 and 0.4 * w <= h <= w) or cv2.countNonZero(joined[y:y + h, x:x + w]) < 0.28 * w * h:
            continue
        name = red[y:y + h, x + w:x + w + 52]
        if name[:, :34].sum() < 50:
            continue
        green = cv2.subtract(g[y:y + h, x + w:x + w + 34], cv2.max(r, b)[y:y + h, x + w:x + w + 34])
        if (green > 30).mean() > 0.02:                      # 角色和宠物的名字是绿的
            continue
        patch = yellow[y:y + h, x:x + w]
        if mark_likeness(patch * 255) < 0.4 or patch[h // 3:h - h // 3, w // 4:w // 2].mean() >= 0.4:
            continue
        columns = np.flatnonzero(name.any(0))
        gaps = np.flatnonzero(np.diff(columns) > 7)
        end = int(columns[gaps[0]] if len(gaps) else columns[-1])
        found.append(Bar(x + w + (int(columns[0]) + end) // 2, TOP + int(y + h / 2 + 0.67 * w), 1.0, True))
    return found


def _greens(c: _Colours, area) -> float:
    """这一块里绿的占多少。"""
    if not c.g[area].size:
        return 0.0
    return float((cv2.subtract(c.g[area], cv2.max(c.r[area], c.b[area])) > 40).mean())


def _filled(c: _Colours, marks: list[_Mark]) -> list[_Box]:
    half = cv2.convertScaleAbs(c.r, alpha=0.5)
    edge = cv2.compare(half, cv2.min(c.above, c.below), cv2.CMP_GT)
    line = cv2.morphologyEx(cv2.bitwise_and(without(c.fill, c.thick), edge), cv2.MORPH_CLOSE, kernel(1, 4))
    found: list[tuple[int, _Box]] = []
    for y, start, stop in runs(line, 9):
        # 同一条血条的下一行，没有更长就不用再看
        if any(0 < y - box.row <= 3 and box.left - 2 <= start and stop <= box.left + length + 2 for length, box in found[-12:]):
            continue
        for left, right in _split(c.r[y, start:stop]):
            left, right = start + left, start + right
            width, closed = _right_end(c.dark[y], left, right)
            name = c.name[max(0, y - int(0.3 * width) - 2):max(0, y - int(0.09 * width)), left:left + 36]
            if not 14 <= name.sum() <= 0.8 * name.size:
                continue
            mine = [m.bar_width for m in marks if -0.5 * m.bar_width <= left - m.right <= 0.4 * m.bar_width
                    and 0.12 * m.bar_width < y - m.row < 0.33 * m.bar_width]
            if mine and (not closed or width > 1.15 * mine[0]):              # 右端没量到，或者背后也是黑的、量过头了
                width = max(mine[0], right - left)
            if mine or _framed(c, y, left, right, width, closed, name):
                found.append((right - left, _Box(left, y, width)))
    kept: list[tuple[int, _Box]] = []
    for length, box in sorted(found, reverse=True):         # 同一条血条有好几行，长的那行说了算
        overlaps = (abs(box.row - b.row) <= 4 and min(box.left + length, b.left + n) - max(box.left, b.left) > 0.3 * length
                    or abs(box.row - b.row) <= 1 and b.left < box.left < b.left + b.width - 6 for n, b in kept)
        if not any(overlaps):
            kept.append((length, box))
    return [box for _length, box in kept]


def _split(red: np.ndarray) -> list[tuple[int, int]]:
    """一段红里可能有几条叠着的血条：每条都从亮到暗，突然变亮的地方是下一条的开头。

    只留下从左到右确实在变暗的段，9 个像素以上。
    """
    size = len(red)
    smooth = cv2.blur(red.reshape(1, -1), (3, 1), borderType=cv2.BORDER_REPLICATE).ravel().astype(np.int16)
    # 和前面 2 到 8 个像素里最亮的比：框里的刻度线会让颜色暗一下再亮回来，那不算
    padded = np.empty(size + 8, np.int16)
    padded[:8], padded[8:] = smooth[0], smooth
    before = np.lib.stride_tricks.sliding_window_view(padded, 7).max(1)[:size]
    cuts = [0]
    for at in np.flatnonzero(smooth - before > 25).tolist():
        if at - cuts[-1] >= 5:
            cuts.append(at)
    pieces = []
    for left, right in zip(cuts, cuts[1:] + [size]):
        length = right - left
        if length < 9:
            continue
        third = length // 3
        slope = (smooth[left:left + third].mean() - smooth[right - third:right].mean()) / (length - third)
        if 0.9 <= slope <= 16:
            pieces.append((left, right))
    return pieces


def _right_end(dark: np.ndarray, left: int, right: int) -> tuple[int, bool]:
    """从填充的右端往右量到黑框结束，返回 (血条宽, 是不是真的量到了)。中间可以有一段灰白（刚掉的血）。"""
    last = right
    for x in np.flatnonzero(dark[right:left + MAX_WIDTH + 4]).tolist():
        if right + x - last > 14:
            break
        last = right + x + 1
    width = last - left
    if last > right and MIN_WIDTH <= width <= MAX_WIDTH:
        return width, True
    return max(46, right - left), False


def _framed(c: _Colours, y: int, left: int, right: int, width: int, closed: bool, name: np.ndarray) -> bool:
    """认不出菱形的一段红渐变，是不是真的在血条的黑框里。"""
    if y + c.top > 530 or any(a < left + c.left < b and top < y + c.top < bottom for a, b, top, bottom in COMBO_TEXT):
        return False
    box = np.s_[y, left:left + width]
    if (c.above[box] < 90).mean() < 0.8 or (c.below[box] < 115).mean() < 0.7:
        return False
    if c.thick[y, left:right].any() or (c.thick[y - 1:y + 2, left:right].sum(1) > 2).any():
        return False
    if right - left >= 28:
        return True
    # 剩得不多的，一小段红渐变太常见，还要看得出一点菱形（已经出了屏幕左边的除外）
    if not closed or np.count_nonzero(name.any(0)) < 14 or c.name[max(0, y - 6):y - 3, left:right].mean() > 0.35:
        return False
    corner = c.yellow[max(0, y - int(0.33 * width)):max(0, y - int(0.09 * width)), max(0, left - int(0.34 * width)):left]
    return left + c.left < 18 or mark_likeness(corner * 255) >= 0.3


def _by_mark(c: _Colours, marks: list[_Mark], known: list[_Box]) -> list[_Box]:
    ink = cv2.max(c.fill, c.dark)
    height, across = ink.shape
    found: list[_Box] = []
    for m in marks:
        width = m.bar_width
        row = int(m.row + 0.215 * width)
        # 名字和血条的中点对齐
        name = np.flatnonzero(c.name[m.top:m.bottom, m.right:m.right + int(1.6 * width)].any(0))
        gaps = np.flatnonzero(np.diff(name) > 7)
        end = int(name[gaps[0]] if len(gaps) else name[-1])
        guess = _Box(max(0, m.right + (int(name[0]) + end - width) // 2), row, width)
        if any(abs(b.left + b.width // 2 - guess.left - width // 2) < 0.5 * width and abs(b.row - row) <= 5 for b in known):
            continue                                                        # 这只的血条已经认出来了
        top, first = max(0, row - 4), max(0, m.right - int(0.5 * width))
        area = ink[top:min(height, row + 5), first:min(across, m.right + int(1.4 * width))]
        if area.shape[0] < 3:
            continue
        area = cv2.morphologyEx(area, cv2.MORPH_CLOSE, kernel(1, 13))      # 中间灰白的一段连起来
        boxes = [_Box(first + a, top + y, b - a) for y, a, b in runs(area, MIN_WIDTH)
                 if 0.75 * width <= b - a <= 1.25 * width]
        if boxes:
            box = min(boxes, key=lambda box: abs(box.left - guess.left))
        elif m.likeness >= 0.65:
            box = guess
        else:
            continue
        if not any(abs(b.left + b.width // 2 - box.left - box.width // 2) < 14 and abs(b.row - box.row) < 7
                   for b in known + found):
            found.append(box)
    return found


def _empty(c: _Colours, known: list[_Box]) -> list[_Box]:
    height, across = c.dark.shape
    thin = without(c.dark, cv2.morphologyEx(c.dark, cv2.MORPH_OPEN, kernel(9, 1)))
    names = cv2.integral(c.name)

    def reds(top: int, bottom: int, left: int, right: int) -> int:
        top, bottom = (min(height, max(0, v)) for v in (top, bottom))
        left, right = (min(across, max(0, v)) for v in (left, right))
        return int(names[bottom, right] - names[top, right] - names[bottom, left] + names[top, left])

    found: list[_Box] = []
    for y, start, stop in runs(thin, 18):
        if stop - start > MAX_WIDTH or not 26 <= y <= height - 10 or reds(y - 26, y - 4, start - 45, stop) < 20:
            continue
        # 黑的左边可能还有灰白的和一点点红
        left, limit = start, max(0, stop - MAX_WIDTH)
        while left > limit and min(c.b[y, left - 1], c.g[y, left - 1], c.r[y, left - 1]) > 150:
            left -= 1
        white = left
        while left > limit and c.fill[y, left - 1]:
            left -= 1
        if left == white:                                                   # 灰白的左边没有红：那是背景
            left = start
        width = stop - left
        if not MIN_WIDTH <= width <= MAX_WIDTH or left + c.left < 2:
            continue
        if any(a - 25 < left + c.left < b and top < y + c.top < bottom for a, b, top, bottom in COMBO_TEXT):
            continue
        top, bottom, corner = y - int(0.3 * width) - 2, y - int(0.09 * width), left - int(0.3 * width)
        name = c.name[max(0, top):bottom, left:left + 36]
        # 名字是一行字：上下都空着，左边是菱形不是红的，字和字之间有缝
        if (reds(top, bottom, left - 1, left + 34) < 22 or reds(y - 5, y - 3, left, left + 34) > 12
                or reds(top - 3, top + 1, left, left + 34) > 12 or reds(top + 2, bottom, corner, left - 2) > 6
                or np.count_nonzero(name.any(0)) < 14 or name.mean() > 0.8
                or np.count_nonzero(name[:, 1:] != name[:, :-1]) < 2 * len(name)):
            continue
        if c.yellow[max(0, y - int(0.36 * width)):y - int(0.07 * width), max(0, left - int(0.36 * width)):left].sum() < 8:
            continue
        around = np.s_[max(0, y - 7):y + 7, max(0, left - 60):left + width]
        green = cv2.subtract(c.g[around], cv2.max(c.r[around], cv2.convertScaleAbs(c.b[around], alpha=0.8)))
        if np.count_nonzero(green > 45) > 25:                               # 角色自己的血条
            continue
        inside = np.median(c.g[y, start:stop]) + 18
        if (np.median(c.g[y - 6:y - 3, start:stop].max(0)) < inside
                or np.median(c.g[y + 3:y + 8, start:stop].max(0)) < inside):
            continue                                                        # 一大片暗的背景
        if not any(abs(b.left - left) < 16 and abs(b.row - y) < 9 for b in known + found):
            found.append(_Box(left, y, width))
    return found


#: 镜头离得远时血条最窄、最宽多少；填充最少多长才算
SMALL_WIDTH, SMALL_LEAST = (24, 50), 12


def _even(c: _Colours, y: int, left: int, right: int) -> bool:
    """这一段是不是画出来的血条：挨着的两行一模一样、左端齐平，从左到右匀着变暗。伤害数字、名牌、怪身上的红边都不是这样。"""
    if left < 3 or c.fill[y, left - 3:left - 1].any():
        return False
    row = c.r[y, left:right].astype(np.int16)

    def twin(other: int) -> bool:
        return (c.fill[other, left:left + 3].any() and not c.fill[other, left - 3:left - 1].any()
                and np.median(np.abs(c.r[other, left:right].astype(np.int16) - row)) <= 14)

    if not twin(y - 1) and not twin(y + 1):
        return False
    at = np.arange(len(row))
    for _ in range(2):                                      # 第一遍把刻度线挑出去
        slope, start = np.polyfit(at, row, 1)
        off = np.abs(row - (slope * at + start))
        keep = off <= max(12.0, 2 * float(np.median(off)))
        at, row, off = at[keep], row[keep], off[keep]
    return slope < -0.8 and float(np.median(off)) <= 8


def _small(c: _Colours, known: list[_Box]) -> list[_Box]:
    """镜头离得远、黑边不全了的血条：两三行高的一条红渐变，上下都空着，正上方有一行居中的红名字。"""
    height, across = c.fill.shape
    if height < 24:
        return []
    thin = without(c.fill, cv2.morphologyEx(c.fill, cv2.MORPH_OPEN, kernel(5, 1)))
    found: list[_Box] = []
    for y, first, last in runs(cv2.morphologyEx(thin, cv2.MORPH_CLOSE, kernel(1, 4)), SMALL_LEAST):
        if last - first > MAX_WIDTH or not 14 <= y < height - 5 or y + c.top > 530:
            continue
        # 便宜的先看：上下都空着、上面有红字，剩下的才细看
        if c.name[y - 4, first:last].mean() > 0.4 or c.name[y + 3:y + 6, first:last].mean() > 0.4 or c.name[y - 10:y - 5, first:last].sum() < 12:
            continue
        for left, right in _split(c.r[y, first:last]):
            left, right = first + left, first + right
            while left > 0 and c.fill[y, left - 1] and first - left < 4:        # 前面补缝的时候两端会挪一两个像素
                left -= 1
            while right - left > SMALL_LEAST and not c.fill[y, right - 1]:
                right -= 1
            length = right - left
            if not SMALL_LEAST <= length <= SMALL_WIDTH[1] or any(
                    b.left - 4 < right and left < b.left + b.width + 4 and abs(b.row - y) <= 6 for b in known + found):
                continue
            red = c.name[y - 4:y + 6, left:right].mean(1)       # 第 4 行是血条自己：最多三行高，上下马上就空了
            if red[0] > 0.2 or red[7:].max() > 0.2 or not _even(c, y, left, right):
                continue
            near = max(0, left - 6)
            words = c.name[y - 11:y - 4, near:left + SMALL_WIDTH[1] + 6]
            columns = np.flatnonzero(words.any(0))
            for part in np.split(columns, np.flatnonzero(np.diff(columns) > 5) + 1):       # 旁边那只的名字隔着空，各算各的
                if len(part) < 10:
                    continue
                span = int(part[-1] - part[0]) + 1
                inked = words[:, part[0]:part[-1] + 1]
                middle = (int(part[0]) + int(part[-1])) / 2 - (left - near)
                width = int(round(max(length, 2 * middle)))     # 名字和血条的中点对齐：由此推出整条有多宽
                if (SMALL_WIDTH[0] <= width <= SMALL_WIDTH[1] and abs(middle - width / 2) <= 4 and 0.4 * width <= span <= 1.25 * width
                        and 0.25 <= inked.mean() <= 0.85 and np.count_nonzero(inked[:, 1:] != inked[:, :-1]) >= 1.5 * len(inked)
                        # 字是一笔一笔的，没有一长条实心的红：箱子、伤害数字才有
                        and not cv2.erode(inked, kernel(1, 11), borderType=cv2.BORDER_CONSTANT, borderValue=0).any()
                        and not any(a < left + c.left < b and top < y + c.top < bottom for a, b, top, bottom in COMBO_TEXT)):
                    found.append(_Box(left, y, width))
                    break
    return found


def _fill(c: _Colours, box: _Box) -> float:
    """框里从左边起连着红到哪里。刻度线不算断。"""
    left = max(0, box.left - 3)
    area = c.fill[max(0, box.row - 2):box.row + 5, left:box.left + box.width]
    longest = 0
    for row in cv2.morphologyEx(area, cv2.MORPH_CLOSE, kernel(1, 5)):
        start = int(np.argmax(row[:9]))
        if row[start]:
            blank = np.flatnonzero(row[start:] == 0)
            longest = max(longest, start + int(blank[0]) if len(blank) else len(row))
    return round(min(1.0, max(0, longest - (box.left - left)) / box.width), 2)


# ---------------------------------------------------------------- 屏幕边上的圆标
#: 圆标只在离屏幕边多少像素以内、这些行里
STRIP = 45
STRIP_ROWS = (80, 610)
#: 圆标的几种大小：直径
MARK_SIZES = (18, 20, 22, 25, 28, 32, 36)


def edge_marks(frame: np.ndarray) -> list[EdgeMark]:
    """屏幕左右边上的怪物圆标，按左右、从上到下排。"""
    return _side_marks(frame[STRIP_ROWS[0]:STRIP_ROWS[1], :STRIP], -1) + \
        _side_marks(frame[STRIP_ROWS[0]:STRIP_ROWS[1], -STRIP:], 1)


def _side_marks(strip: np.ndarray, side: int) -> list[EdgeMark]:
    b, g, r = cv2.split(strip)
    face = all_of(at_least(r, 130), at_most(g, 54), at_most(b, 69), at_least(cv2.subtract(r, g), 95))
    face = cv2.morphologyEx(face, cv2.MORPH_CLOSE, kernel(3, 3))
    ring = all_of(at_least(r, 150), at_least(cv2.subtract(r, g), 25), at_least(cv2.subtract(g, b), 25), at_least(g, 60))
    seen: list[tuple[float, int]] = []
    for x, y, w, h in blobs(face):
        if w < 7 or h < 7 or w > 34 or h > 90 or cv2.countNonZero(face[y:y + h, x:x + w]) < 0.4 * w * h:
            continue
        top = max(0, y - 14)
        if np.count_nonzero(ring[top:y + h + 14]) < 25:                     # 周围没有橙色的圈：是名字、旗子，不用细比
            continue
        near = strip[top:y + h + 14]
        for size in MARK_SIZES:
            score, x, at = best_match(near, "ui/monster_mark.png", (size, size))
            if score < 0.44:
                continue
            row, rim = top + at, _ring_mask(size)
            # 光像还不够（几只怪的叠在一起、被聊天的字盖住时只有一半像）：脸的中间要是一整块红，外面要有一圈橙的
            middle = face[row + size // 4:row + size // 2, x + size // 3:x + size - size // 3].mean()
            around = (ring[row:row + size, x:x + size] * rim).sum() / rim.sum()
            if middle < 0.85 or around < (0.12 if score >= 0.6 else 0.22):
                continue
            seen.append((score, row + size // 2))
    kept: list[int] = []
    for _score, row in sorted(seen, reverse=True):
        if all(abs(row - other) >= 9 for other in kept):
            kept.append(row)
    return [EdgeMark(side, row + STRIP_ROWS[0]) for row in sorted(kept)]


@lru_cache(maxsize=None)
def _ring_mask(size: int) -> np.ndarray:
    mask = np.zeros((size, size), np.uint8)
    cv2.circle(mask, (size // 2, size // 2), size // 2 - 1, 1, max(2, size // 10))
    return mask


# ---------------------------------------------------------------- 脚下
_TURN = np.deg2rad(np.arange(0, 360, 15))
_COS, _SIN = np.cos(_TURN), np.sin(_TURN)


def monster_ground(frame: np.ndarray, bar: Bar) -> int | None:
    """这只怪脚下红圈的中心在哪一行。圈被挡住、怪太多认不清时返回 None。"""
    top, bottom = bar.y + 90, min(bar.y + 260, FLOOR)
    area = _around(frame, bar.x, top, bottom)
    if area is None:
        return None
    b, g, r = cv2.split(area)
    red = all_of(at_least(cv2.subtract(r, b), 75), at_least(cv2.subtract(r, g), 45), at_least(r, 130),
                 at_most(cv2.subtract(b, g), 15))
    return _ring(cv2.dilate(red, kernel(3, 3)), bar.x, top, bottom, range(20, 105, 4), 0.35)


#: `partial_ground` 要的分数：没有参考时、和参考对得上时；和参考差多少行以内算对得上
ARC_ALONE, ARC_AGREES, ARC_NEAR = 9.0, 5.0, 22


def partial_ground(frame: np.ndarray, bar: Bar, expected: float | None = None) -> int | None:
    """红圈被身体挡住一截时，按露出来的下半圈推圈心在哪一行。认不准返回 None。

    `monster_ground` 要看到大半圈，大个子的怪、挤在一起的怪只露出前面一段，一千张实机画面里只认得出两成多（2026-12-24 诊断记录）。
    `expected` 是按这一场别的怪推出来的脚该在哪一行，给了就只在附近找，弧短一点也认：怪自己身上也有红的，单凭一小段说明不了什么。
    """
    top, bottom = bar.y + 85, min(bar.y + 275, FLOOR)
    if expected is not None:
        top, bottom = max(top, int(expected) - ARC_NEAR), min(bottom, int(expected) + ARC_NEAR + 1)
    if bottom - top < 6 or top < 60 or not 0 <= bar.x < frame.shape[1]:
        return None
    up, side = top - 60, max(0, bar.x - 180)
    b, g, r = cv2.split(frame[up:bottom + 60, side:bar.x + 180])
    red = cv2.dilate(all_of(at_least(cv2.subtract(r, b), 70), at_least(cv2.subtract(r, g), 45), at_least(r, 120),
                            at_most(cv2.subtract(b, g), 20)), kernel(3, 3))
    if cv2.countNonZero(red) < 60:
        return None
    dx, y, radius = (v.ravel() for v in np.meshgrid(np.arange(-32, 33, 8), np.arange(top, bottom, 4), np.arange(26, 111, 7), indexing="ij"))
    lean = (bar.x - 640) * TILT

    def sample(k: float, which=slice(None), turn=slice(None)) -> np.ndarray:
        cos, sin, size = _COS[turn], _SIN[turn], radius[which, None] * k
        rows = np.rint(y[which, None] - up + size * (FLAT * sin + lean * cos)).astype(int)
        columns = np.rint(bar.x - side + dx[which, None] + size * cos).astype(int)
        inside = (columns >= 0) & (columns < red.shape[1]) & (rows >= 0) & (rows < red.shape[0])
        return red[rows * inside, columns * inside] * inside

    # 下半圈里要有连着 60 度全是红的
    low = np.lib.stride_tricks.sliding_window_view(sample(1, turn=slice(0, 13)), 5, axis=1)
    keep = np.flatnonzero(low.all(2).any(1))
    if not len(keep):
        return None
    rim, inner, outer = (sample(k, keep).astype(np.float32) for k in (1, 0.5, 1.28))
    around = inner + outer                                  # 圈里圈外也是红的，就是一整片红
    score = rim.sum(1) - (around * np.where(rim > 0, 0.8, 0.3)).sum(1) - np.abs(dx[keep]) * 0.03
    best = int(score.argmax())
    return int(y[keep[best]]) if score[best] >= (ARC_ALONE if expected is None else ARC_AGREES) else None


def player_ground(frame: np.ndarray, x: int | None) -> int | None:
    """角色脚下那条线在哪一行。`x` 是角色头顶血条的横坐标。

    有的角色脚下是一大片暗紫色的影子，有的是一个绿圈；跳起来时它们留在地上。认不准返回 None。
    """
    head = motion.player_bar(frame)
    if x is None or head is None or abs(head[0] - x) > 30:
        return None
    x, y = head
    top, bottom = y + 70, min(y + 260, FLOOR)
    area = _around(frame, x, top, bottom)
    if area is None:
        return None
    b, g, r = cv2.split(area)
    shadow = all_of(at_least(cv2.subtract(b, g), 9), at_least(cv2.subtract(r, g), 4), at_most(g, 59), at_most(b, 147))
    found = _disc(shadow, x, top, bottom)
    if found is None:
        green = all_of(at_least(cv2.subtract(g, r), 18), at_least(cv2.subtract(g, b), 25), at_least(g, 60))
        found = _ring(cv2.dilate(green, kernel(3, 3)), x, top, min(bottom, y + 200), range(16, 60, 3), 0.4)
    return found


def _around(frame: np.ndarray, x: int, top: int, bottom: int) -> np.ndarray | None:
    """`_ellipses` 要看的那一块：左右各 140，上下各多 40。"""
    if bottom - top < 6 or top < 40 or not 0 <= x < frame.shape[1]:
        return None
    area = frame[top - 40:FLOOR + 40, max(0, x - 140):x + 140]
    left, right = max(0, 140 - x), max(0, x + 140 - frame.shape[1])
    return cv2.copyMakeBorder(area, 0, 0, left, right, cv2.BORDER_CONSTANT) if left or right else area


def _ellipses(mask: np.ndarray, x: int, top: int, bottom: int, radii, step: int, down: int):
    """所有要试的压扁的圆，返回 (横向偏移, 行, 取样)。

    取样(k, 哪些圆, 哪些方向) 是把圆放大 k 倍后，一圈点上蒙版是不是 1；一共 24 个方向，从右边起顺时针。
    """
    dx, y, radius = (v.reshape(-1, 1) for v in np.meshgrid(
        np.arange(-12, 13, step), np.arange(top, bottom, down), np.asarray(radii), indexing="ij"))
    lean = (x - 640) * TILT

    def sample(k: float, which=slice(None), turn=slice(None)) -> np.ndarray:
        cos, sin, size = _COS[turn], _SIN[turn], radius[which] * k
        rows = np.rint(y[which] - top + 40 + size * (FLAT * sin + lean * cos)).astype(int)
        columns = np.rint(140 + dx[which] + size * cos).astype(int)
        inside = (columns >= 0) & (columns < mask.shape[1]) & (rows >= 0) & (rows < mask.shape[0])
        return mask[rows * inside, columns * inside] * inside

    return dx[:, 0], y[:, 0], sample


def _ring(mask: np.ndarray, x: int, top: int, bottom: int, radii, least: float) -> int | None:
    """一个空心的圈：一圈上大半是这个颜色，左右两边和下沿都有，里面和外面没有。"""
    dx, y, sample = _ellipses(mask, x, top, bottom, radii, 4, 3)
    keep = np.flatnonzero(sample(1, turn=slice(0, 24, 3)).sum(1) >= 3)          # 先看 8 个方向，差得远的不用细看
    rim = sample(1, keep)
    cover = rim.mean(1)
    sides = np.minimum(rim[:, [0, 1, 2, 3, 21, 22, 23]].mean(1), rim[:, 9:16].mean(1))
    good = (cover >= 0.42) & (sides >= 0.28) & (rim[:, 3:10].mean(1) >= 0.4)
    keep, cover = keep[good], cover[good]
    if not len(keep):
        return None
    score = cover - 0.7 * sample(0.6, keep).mean(1) - 0.7 * sample(1.3, keep).mean(1) - np.abs(dx[keep]) * 0.004
    best = int(score.argmax())
    return int(y[keep[best]]) if score[best] >= least else None


def _disc(mask: np.ndarray, x: int, top: int, bottom: int) -> int | None:
    """一片实心的影子：里面大半是这个颜色，外面没有。"""
    dx, y, sample = _ellipses(mask, x, top, bottom, range(34, 130, 8), 12, 4)
    some = slice(0, 24, 2)
    inside = (sample(0.55, turn=some).mean(1) + sample(0.85, turn=some).mean(1)) / 2
    score = inside - sample(1.25, turn=some).mean(1) - np.abs(dx) * 0.003
    best = int(score.argmax())
    return int(y[best]) if score[best] >= 0.42 and inside[best] >= 0.6 else None
