"""画面有没有在动：世界区域的小格子，以及角色位置和背景位移。

旧项目的结论：

- 判断撞墙不能逐像素比整幅画面。副本里聊天栏、任务提示、技能冷却、怪物和特效一直在变，
  站着不动也有几万个像素不同。只取世界区域、缩成 64×36 的小格子，比两帧格子亮度差的
  中位数：角色在跑时整个画面平移，中位数是 16~44；放技能只动角色附近几格，中位数接近 0
  （2026-12-09）。
- 角色头顶有一条绿色血条，下面紧跟一条蓝条，再上面是绿色的名字；血条的中点就是角色的位置。
  认不准或者画面里不止一个人时不猜。
- 背景位移只采用分布在画面多处、来回跟踪结果一致的特征点。
"""

from __future__ import annotations

from contextlib import contextmanager

import cv2
import numpy as np

from anna.vision.frame import normalize
from anna.vision.headbar import all_of, at_least, at_most, blobs, cells, kernel, mark_likeness, regions, without, yellow_mask

#: 世界区域，按画面比例：左、上、右、下
WORLD_REGION = (0.25, 0.08, 0.92, 0.80)
#: 把世界区域缩成多少格：宽、高
WORLD_GRID = (64, 36)


def world_grid(frame, region=None, grid=None) -> np.ndarray | None:
    """世界区域缩成的灰度小格子。画面不可用或区域太小返回 None。"""
    if frame is None or not getattr(frame, "size", 0):
        return None
    left, top, right, bottom = tuple(region or WORLD_REGION)
    grid = tuple(int(v) for v in (grid or WORLD_GRID))
    height, width = frame.shape[:2]
    y0, y1 = int(top * height), int(bottom * height)
    x0, x1 = int(left * width), int(right * width)
    if y1 - y0 < 8 or x1 - x0 < 8:
        return None
    small = cv2.resize(frame[y0:y1, x0:x1, :3], grid, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def grid_difference(a: np.ndarray, b: np.ndarray) -> float:
    """两张小格子的亮度差中位数，0 到 255。越小说明越没动。"""
    return float(np.median(cv2.absdiff(a, b)))


#: 角色头顶的血条只在这些行里找：上面是地图名和队伍血条，下面是技能栏
HEAD_ROWS = (96, 560)


#: 蓝条最宽量到多少：背后也是蓝的时候会量过头
WIDEST = 70


def _green(b: np.ndarray, g: np.ndarray, r: np.ndarray) -> np.ndarray:
    return all_of(at_least(cv2.subtract(g, b), 45), at_least(cv2.subtract(g, r), 18), at_least(g, 95))


def _blue(b: np.ndarray, g: np.ndarray, r: np.ndarray) -> np.ndarray:
    return all_of(at_least(cv2.subtract(b, r), 45), at_least(cv2.subtract(b, g), 8), at_least(b, 95),
                  at_least(cv2.subtract(g, r), 10))


#: 镜头离得远的图上，自己的血条有多宽、多高；上面的绿名字最少几个像素
FAR_WIDTH, FAR_THICK, FAR_NAME = (26, 50), (2, 4), 10


def _far_heads(b: np.ndarray, g: np.ndarray, blue: np.ndarray, raw: np.ndarray) -> list[tuple[float, int, int]]:
    """镜头离得远的图（天浮岛、棒球场）：血条只有四十来个像素宽，黑边不到一个像素，站的位置不巧就一点都画不出来，绿条直接挨着草地。

    不看黑边：血条的绿几乎不含蓝，草没有这么纯；再看它是不是匀着变暗，下面紧挨着的蓝条左端和它对齐。返回的和 `_heads` 一样。
    """
    pure = all_of(raw * 255, at_most(b, 45))
    thin = cv2.morphologyEx(pure, cv2.MORPH_CLOSE, kernel(1, 5))
    thin = without(thin, cv2.morphologyEx(thin, cv2.MORPH_OPEN, kernel(6, 1)))
    found = []
    for left, top, length, thick in blobs(cv2.morphologyEx(thin, cv2.MORPH_OPEN, kernel(2, 7))):
        if not (FAR_WIDTH[0] <= length <= FAR_WIDTH[1] and FAR_THICK[0] <= thick <= FAR_THICK[1]) or left < 4 or top < 14 or top + thick + 3 > len(b):
            continue
        row = top + thick // 2
        under = blue[top + thick:top + thick + 3, left - 4:left + length].any(0)
        if thin[row, left - 4:left - 2].any() or under[:2].any() or not under[3:7].any() or np.count_nonzero(under[4:]) < 0.3 * length:
            continue
        if np.count_nonzero(pure[row - 13:row - 4, max(0, left - 4):left + int(0.8 * length)]) < FAR_NAME:
            continue
        line, third = g[row, left:left + length].astype(np.int16), length // 3
        first, middle, last = (float(np.median(line[at:at + third])) for at in (0, third, length - third))
        if first - last >= 30 and first + 5 >= middle >= last - 5:
            found.append((2.5, left + length // 2, row))
    return found


def _heads(band: np.ndarray) -> list[tuple[float, int, int]]:
    """这一块画面里像角色血条的：(有多像, 中心, 行)。"""
    b, g, r = cv2.split(band)
    bright = cv2.max(cv2.max(b, g), r)
    raw = _green(b, g, r)
    green = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, kernel(1, 5))
    green = without(green, cv2.morphologyEx(green, cv2.MORPH_OPEN, kernel(9, 1)))   # 上下连着的绿是草地、树
    blue = cv2.morphologyEx(_blue(b, g, r), cv2.MORPH_CLOSE, kernel(1, 5))
    lines = cv2.morphologyEx(green, cv2.MORPH_OPEN, kernel(2, 7))
    height, across = green.shape
    yellow = None
    found: list[tuple[float, int, int]] = []
    for left, top, length, thick in blobs(lines):
        if thick > 8 or length > 92 or top + thick + 8 > height:
            continue
        area = cv2.countNonZero(lines[top:top + thick, left:left + length])
        if area < 0.5 * length * thick:
            continue
        spot = np.s_[top:top + thick, left:left + length]
        _b, greens, reds, _none = cv2.mean(band[spot], mask=lines[spot])
        if reds < 0.36 * greens:                            # 血条是黄绿色的，纯绿的是选中框、名字、树
            continue
        row, right = top + thick // 2, left + length
        under = blue[top + thick:top + thick + 7, left:left + 90].any(0)
        blues = int(np.count_nonzero(under[:length + 2]))
        blank = np.flatnonzero(~under[2:])
        blue_run = int(blank[0]) if len(blank) else len(under)
        edge = (bright[max(0, top - 3):top + 1, left:right].min(0) < 85).mean()     # 上面的黑边
        split = (bright[top + thick - 1:top + thick + 4, left:right].min(0) < 95).mean()    # 绿条和蓝条之间的黑线
        # 血条的宽：绿的、蓝的哪条长算哪条；绿的后面接着黑的（少掉的血）就量到黑的结束
        width = max(length, min(blue_run, WIDEST))
        if width < 40:
            width = 52
        end = right
        while end < min(across, left + 92) and (bright[row, end] < 75 or green[row, end]):
            end += 1
        if width < end - left <= 90:
            width = end - left
        above = slice(max(0, row - int(0.33 * width)), max(0, row - int(0.09 * width)))
        name = int(np.count_nonzero(raw[above, max(0, left - width // 10):left + int(0.8 * width)]))
        framed, both = min(edge, split), min(blues, 10) / 10
        sure = (length >= 22 and blues >= 0.6 * length and framed >= 0.5 and (name >= 8 or length >= 38)
                or length >= 20 and blues >= 10 and framed >= 0.55 and name >= 20 and thick <= 6
                or length >= 36 and blues >= 25 and max(edge, split) >= 0.4 and name >= 20
                or length >= 40 and blues >= 2 and framed >= 0.7 and name >= 20 and thick >= 3 and area >= 0.85 * length * thick
                or blue_run >= 38 and framed >= 0.5 and name >= 12
                or length >= 14 and blue_run >= 38 and split >= 0.9 and name >= 8)      # 名牌的装饰盖住了上面的黑边
        if not sure and name >= 12 and (framed >= 0.5 or both >= 0.4):
            if yellow is None:
                yellow = yellow_mask(b, g, r) * 255
            size = int(0.33 * width)
            sure = any(mark_likeness(yellow[above, max(0, at):max(0, at + size)]) >= 0.5
                       for at in (left - size + int(shift * width) for shift in (-0.1, 0, 0.1, 0.2)))
        if sure:
            found.append((framed + both + min(length, 40) / 40 + min(name, 20) / 20, left + width // 2, row))
    return found or _far_heads(b, g, blue, raw)


#: `same_frame` 期间已经找过的：(哪张画面, 结果)
_found: list = []
_sharing = False


def _which(frame: np.ndarray) -> tuple:
    return frame.__array_interface__["data"][0], frame.shape


@contextmanager
def same_frame():
    """这期间同一张画面只找一次角色的血条：追怪看一帧要用到三次，每次 10 到 20 毫秒。期间不能改画面。"""
    global _sharing
    _found.clear()
    _sharing = True
    try:
        yield
    finally:
        _sharing = False
        _found.clear()


def player_bar(frame: np.ndarray) -> tuple[int, int] | None:
    """角色头顶血条的位置，见 `_player_bar`。"""
    if not _sharing:
        return _player_bar(frame)
    if not _found or _found[0] != _which(frame):
        _found[:] = _which(frame), _player_bar(frame)
    return _found[1]


def _player_bar(frame: np.ndarray) -> tuple[int, int] | None:
    """角色头顶血条的位置（1280×720）：横向的中心、所在的行。认不准返回 None。

    先找细长的绿条，再看它四周：上下有没有黑边，下面有没有蓝条，上面有没有绿名字和等级菱形。
    买了特效名牌的，名牌盖在血条上沿，等级菱形也换了样子（2026-12-23 另一位玩家的录像）：这时只看绿条下面隔一条黑线、
    紧跟着一条长长的蓝条，这一点什么名牌都一样。
    被挡住一截、血少了、蓝少了、背后有白光时总有一两样看不清，所以有好几种凑法，够一种就算。
    """
    band = np.ascontiguousarray(frame[HEAD_ROWS[0]:HEAD_ROWS[1], :, :3])
    b, g, r = cv2.split(band)
    # 先粗看哪里既有绿又有蓝，只细看那几块
    active = (cells(_green(b, g, r)) > 0.02) & (cv2.dilate(cells(_blue(b, g, r)), kernel(3, 3)) > 0.007)
    found: list[tuple[float, int, int]] = []
    for top, bottom, left, right in regions(active, *b.shape, up=3, down=2, side=5):
        found += [(score, x + left, y + top + HEAD_ROWS[0]) for score, x, y in _heads(band[top:bottom, left:right])]
    if not found:
        return None
    best, x, y = max(found)
    # 差不多一样像、又离得远的还有一条：分不清哪个是自己
    if any(abs(other - x) > 40 and score > best - 0.5 for score, other, _y in found):
        return None
    return x, y


def player_x(frame: np.ndarray) -> int | None:
    """角色在画面里的横向位置（1280×720 的像素）。认不准返回 None。"""
    head = player_bar(frame)
    return head[0] if head else None


def track_sample(frame: np.ndarray) -> tuple[int | None, np.ndarray]:
    """一帧里用来跟踪位移的东西：角色的横向位置，和缩小的灰度世界画面。"""
    frame = normalize(frame)
    small = cv2.resize(frame[100:548, 272:1216, :3], (472, 224), interpolation=cv2.INTER_AREA)
    return player_x(frame), cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def background_dx(before: np.ndarray, after: np.ndarray) -> float | None:
    """背景在两帧之间横向移动了多少（1280×720 的像素）。看不准返回 None。"""
    shift = background_shift(before, after)
    return None if shift is None else shift[0]


def background_shift(before: np.ndarray, after: np.ndarray) -> tuple[float, float] | None:
    """背景在两帧之间横着、竖着各移动了多少（1280×720 的像素），右和下是正的。看不准返回 None。

    `before`、`after` 是 `track_sample` 给的灰度画面。
    """
    points = cv2.goodFeaturesToTrack(before, 100, .012, 10)
    if points is None or len(points) < 12:
        return None
    moved, found, error = cv2.calcOpticalFlowPyrLK(before, after, points, None)
    back, found_back, _ = cv2.calcOpticalFlowPyrLK(after, before, moved, None)
    keep = (found & found_back).ravel().astype(bool) & (error.ravel() < 15)
    keep &= np.linalg.norm((points - back).reshape(-1, 2), axis=1) < 1.5
    if keep.sum() < 12:
        return None
    delta = (moved - points)[keep, 0]
    center = np.median(delta, axis=0)
    inliers = np.linalg.norm(delta - center, axis=1) < 3
    if inliers.sum() < max(12, len(delta) * .65):
        return None
    if np.ptp(points[keep, 0, 0][inliers]) < before.shape[1] * .45:
        return None
    return round(2 * float(center[0]), 1), round(2 * float(center[1]), 1)
