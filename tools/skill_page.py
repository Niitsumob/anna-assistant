"""看游戏的技能页（按 K 打开的那个窗口）：窗口在哪、列表里有哪些技能、提示框在哪、演示视频播完一轮没有。只看不动。

坐标都按 1280×720 写，以标题「技能」在 (32, 15) 时为准；窗口能被拖动，所以每次都先找标题，再平移过去。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import cv2
import numpy as np

from anna.vision.frame import normalize
from anna.vision.templates import template

TITLE = "ui/skill_page_title.png"
TITLE_AT = (32, 15)
TITLE_MIN = 0.85

#: 「主动」那一页的标签
ACTIVE_TAB = (55, 51)
#: 列表露出来的范围（左、上、右、下），图标中心的横坐标，图标多大，行距
LIST = (24, 97, 300, 512)
ICON_X, ICON_SIZE = 56, 44
PITCH = 59.5
#: 写技能名的那一栏；字在图标中心上面多少
NAMES_X = (84, 294)
NAME_ABOVE = 16
#: 列表右下角往下翻的小箭头
DOWN_ARROW = (314, 509)
#: 演示视频，右边整个窗口（左、上、右、下）
DEMO = (331, 37, 629, 203)
DETAIL = (325, 4, 636, 372)
#: 核心图标中心的纵坐标，和下面那行字；第一个图标的横坐标，隔多远一个，最多几个
CORES_Y, CORE_X, CORE_PITCH, CORE_SLOTS, CORE_SIZE = 234, 440, 46.8, 4, 36
CORE_LABELS = (395, 254, 632, 270)
#: 下面「属性」那一排：「属性核心」「觉醒核心」
ELEMENT_CORES = (("属性核心", (426, 318)), ("觉醒核心", (473, 318)))
#: 放鼠标的地方：两个窗口外面，什么都不会弹出来
REST = (700, 420)

#: 两个图标这么像才算同一个技能
SAME_ICON = 0.90
#: 提示框的宽度，标题条的高度
TIP_WIDTH = (282, 300)
TIP_TITLE = 27
TIP_CORNER = 11
TIP_MIN_HEIGHT = 50


@dataclass(frozen=True)
class Page:
    """技能页在画面里往右、往下偏了多少。"""

    dx: int = 0
    dy: int = 0

    def point(self, xy) -> tuple[int, int]:
        return int(round(xy[0] + self.dx)), int(round(xy[1] + self.dy))

    def crop(self, frame, box) -> np.ndarray:
        left, top, right, bottom = box
        return frame[max(0, top + self.dy):max(0, bottom + self.dy), max(0, left + self.dx):max(0, right + self.dx)]


def locate(frame) -> Page | None:
    """技能页开没开着、在哪。"""
    frame, title = normalize(frame), template(TITLE)
    if frame is None or frame.ndim != 3 or title is None:
        return None
    _low, score, _at, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(np.ascontiguousarray(frame[..., :3]), title, cv2.TM_CCOEFF_NORMED))
    return Page(x - TITLE_AT[0], y - TITLE_AT[1]) if score >= TITLE_MIN else None


def still_at(frame, page: Page) -> bool:
    """技能页还开着、没被挪动。只看标题那一小块，比 `locate` 快得多。"""
    title = template(TITLE)
    height, width = title.shape[:2]
    patch = page.crop(frame, (TITLE_AT[0] - 1, TITLE_AT[1] - 1, TITLE_AT[0] + width + 1, TITLE_AT[1] + height + 1))
    if patch.shape[0] < height or patch.shape[1] < width:
        return False
    return float(cv2.matchTemplate(np.ascontiguousarray(patch), title, cv2.TM_CCOEFF_NORMED).max()) >= TITLE_MIN


# ---------------------------------------------------------------- 列表

@dataclass(frozen=True)
class Skill:
    """列表里的一行。`y` 是图标中心，按标准位置算。`index` 是从最上面数第几个，从 1 开始。"""

    y: float
    name: str
    level: int
    icon: np.ndarray = field(compare=False, repr=False)
    index: int = 0

    @property
    def at(self) -> tuple[float, float]:
        return ICON_X, self.y


def _lines(texts) -> list[tuple[float, str]]:
    """同一行的字拼起来，从上到下。"""
    rows: list[list] = []
    for item in sorted(texts, key=lambda text: text.y):
        if rows and item.y - rows[-1][0].y < 10:
            rows[-1].append(item)
        else:
            rows.append([item])
    return [(sum(item.y for item in row) / len(row), " ".join(item.text for item in sorted(row, key=lambda text: text.x))) for row in rows]


def split_name(text: str) -> tuple[int, str]:
    """「Lv. 10超能解放I:塞特」→ (10, 「超能解放I：塞特」)。没有等级是 0。"""
    found = re.match(r"\s*[LI1l][Vv][^\d]{0,3}(\d+)\s*(?:[（(][^）)]*[）)])?\s*(.*)", text)
    level, name = (int(found[1]), found[2]) if found else (0, text)
    return level, re.sub(r"\s*[:：]\s*", "：", name).strip()


def _icon(frame, page: Page, y: float) -> np.ndarray:
    half = ICON_SIZE // 2
    middle = int(round(y))
    return page.crop(frame, (ICON_X - half, middle - half, ICON_X + half, middle + half))


def read_list(frame, page: Page, reader) -> list[Skill]:
    """列表里整个露出来的技能，从上到下。只露一半的不算。"""
    left, top, right, bottom = NAMES_X[0], LIST[1], NAMES_X[1], LIST[3]
    texts = reader.read(page.crop(frame, (left, top, right, bottom)), 2.0, (left, top))
    half = ICON_SIZE / 2
    named = [(y + NAME_ABOVE, *split_name(text)) for y, text in _lines(texts)]
    leveled = [y for y, level, _name in named if level] or [y for y, _level, _name in named]
    if not leveled:
        return []
    # 行距是固定的，所以认出几行就知道所有行在哪。单靠认字会整行漏掉（试录时漏了第一个「紧急闪避」）
    turn = np.exp(2j * np.pi * np.array(leveled) / PITCH)
    phase = float(np.angle(np.median(turn.real) + 1j * np.median(turn.imag)) / (2 * np.pi) * PITCH) % PITCH
    found: list[Skill] = []
    for row in range(int(bottom / PITCH) + 1):
        y = phase + PITCH * row
        if not top + half - 1 <= y <= bottom - half + 1:
            continue
        level, name = next(((level, name) for at, level, name in named if abs(at - y) < 12), (0, ""))
        icon = _icon(frame, page, y)
        if icon.shape[:2] == (ICON_SIZE, ICON_SIZE) and icon.std() > 25:
            found.append(Skill(y, name, level, icon.copy()))
    return found


def icon_column(frame, page: Page) -> np.ndarray:
    """列表里图标那一条。滚轮滚动了没有就看它变没变：别的地方是半透明的，背后的城镇一直在动。"""
    half = ICON_SIZE // 2
    return page.crop(frame, (ICON_X - half + 3, LIST[1], ICON_X + half - 3, LIST[3])).copy()


def icon_likeness(a: np.ndarray, b: np.ndarray) -> float:
    """两个图标有多像，允许错开几个像素。"""
    return float(cv2.matchTemplate(a, b[4:-4, 4:-4], cv2.TM_CCOEFF_NORMED).max())


def number(previous: list[Skill], seen: list[Skill]) -> list[Skill] | None:
    """往下滚了以后，给看到的技能接着编号。`previous` 是滚之前看到的，已经编好了。接不上返回 None。"""
    best = None
    for shift in range(len(previous)):
        pairs = list(zip(previous[shift:], seen))
        likeness = [icon_likeness(a.icon, b.icon) for a, b in pairs]
        if likeness and min(likeness) >= SAME_ICON and (best is None or np.mean(likeness) > best[0]):
            best = float(np.mean(likeness)), previous[shift].index
    if best is None:
        return None
    return [replace(skill, index=best[1] + offset) for offset, skill in enumerate(seen)]


def is_selected(frame, page: Page, skill: Skill) -> bool:
    """这一行有没有金色的框。"""
    middle = int(round(skill.y))
    edge = page.crop(frame, (26, middle - 24, 33, middle + 24)).astype(int)
    return bool(edge.size) and float(((edge[..., 2] > 150) & (edge[..., 0] < 110)).mean()) > 0.2


# ---------------------------------------------------------------- 核心

def core_spots(frame, page: Page, reader) -> list[tuple[str, tuple[int, int]]]:
    """右边窗口里可能有核心的地方：(名字, 位置)。按图标下面的字找，没认出字的再看格子里有没有图。

    宁可多给：鼠标移上去没有提示框弹出来，就知道不是。
    """
    left, top, _right, _bottom = CORE_LABELS
    found = [(item.text.strip(), (int(round(item.x)), CORES_Y)) for item in reader.read(page.crop(frame, CORE_LABELS), 3.0, (left, top))]
    half = CORE_SIZE // 2
    for slot in range(CORE_SLOTS):
        x = int(round(CORE_X + CORE_PITCH * slot))
        patch = page.crop(frame, (x - half, CORES_Y - half, x + half, CORES_Y + half))
        if patch.size and patch.std() > 45 and all(abs(x - at[0]) > CORE_PITCH / 2 for _name, at in found):
            found.append(("", (x, CORES_Y)))
    return sorted(found, key=lambda spot: spot[1][0]) + list(ELEMENT_CORES)


# ---------------------------------------------------------------- 提示框

def _tip_corner(frame) -> tuple[int, int, int] | None:
    """提示框的左上角和宽度。

    提示框是半透明的，后面是城镇时底色一点也不黑，不能按黑不黑来认（2026-12-23 塞特试录，多数提示框因此漏掉）。
    看得准的只有边：左上角一个不透明的青色三角，标题条右边一条青色竖线。两样都对上才算。
    """
    blue, green, red = (frame[..., channel].astype(np.int16) for channel in range(3))
    corner = ((abs(blue - 200) < 26) & (abs(green - 170) < 26) & (red < 40)).astype(np.float32)
    height, width = corner.shape
    size = TIP_CORNER
    inside = np.fromfunction(lambda y, x: x + y < size - 1, (size, size)).astype(np.float32)
    hits = cv2.filter2D(corner, cv2.CV_32F, inside, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)
    # 竖线在核心的提示框上很亮，在技能详细上是半透明的，所以看它比左边亮多少
    line = np.zeros(blue.shape, bool)
    line[:, 2:] = (blue[:, 2:] > 100) & (green[:, 2:] > 85) & (blue[:, 2:] - red[:, 2:] > 60) & (green[:, 2:] - green[:, :-2] > 22)
    best = None
    for y, x in zip(*np.nonzero(hits >= inside.sum() * 0.9)):
        for right in range(x + TIP_WIDTH[0], min(x + TIP_WIDTH[1], width)):
            share = float(line[y + 8:y + TIP_TITLE - 2, right].mean()) if y + TIP_TITLE < height else 0.0
            if share >= 0.8 and (best is None or (hits[y, x], share) > best[0]):
                best = (hits[y, x], share), (int(x), int(y), int(right + 1))
    return best[1] if best else None


def _row_shades(image) -> np.ndarray:
    """每一行的底色有多亮。取偏暗的那些像素，免得被字带高。"""
    return np.percentile(image.max(axis=2), 40, axis=1)


def find_tip(frame, before) -> tuple[int, int, int, int] | None:
    """提示框在哪（左、上、右、下）。`before` 是它弹出来之前的画面：被它盖住的每一行都比原来暗得多，不暗了就是到底了。"""
    found = _tip_corner(frame)
    if found is None:
        return None
    left, top, right = found
    start = top + TIP_TITLE
    now, was = _row_shades(frame[start:, left:right]), _row_shades(before[start:, left:right])
    # 每一行投票：暗下来的 +1，没变的 -1，原来就黑、看不出来的不算。加到最高的地方就是底边，中间错几行不要紧
    votes = np.where(was < 8, 0, np.where(now < was * 0.6, 1, np.where(now > was * 0.75, -1, 0)))
    total = np.cumsum(votes)
    if not len(total) or total.max() < TIP_MIN_HEIGHT / 2:
        return left, max(0, top - 1), right, frame.shape[0]             # 整块都是黑底，量不出底边：宁可多裁
    bottom = int(np.flatnonzero(total == total.max())[-1]) + 1
    return left, max(0, top - 1), right, start + bottom


def darkened(frame, before) -> bool:
    """有没有一大片变暗了：提示框弹出来了，只是没认出它的边。"""
    return int(((frame.max(axis=2) < before.max(axis=2) * 0.5) & (before.max(axis=2) > 20)).sum()) > 15000


# ---------------------------------------------------------------- 演示视频播完一轮没有

THUMB = (60, 32)
BLOCK = 4


class Loop:
    """一帧一帧看演示视频，判断是不是已经从头放过一轮了。

    做法：看最近 `WINDOW` 秒是不是和更早的某一段一模一样。只比有动静的那一段：角色站着不动的时候，任何两段都很像。
    视频是录好的，重放时每一帧都一样；现场画的东西做不到，所以不会把连续几下一样的招式当成重放。
    """

    WINDOW = 1.6                # 比多长一段（秒）
    SHORTEST = 2.5              # 一轮至少这么长
    STEP = 0.1                  # 每隔多久取一帧来比
    SAME = 0.4                  # 两段的差别不到画面自己动静的这么多倍，算一样：截图的时刻对不齐，动得越快差得越多
    MOVING = 6.0                # 相邻两次取的帧，最不一样的那一小块差得比这多，算有动静
    STILL_SECONDS = 5.0         # 动过以后这么久没动静，算放完就停住了
    NOTHING_SECONDS = 8.0       # 一直没动静，算没有演示

    def __init__(self) -> None:
        self.times: list[float] = []
        self._thumbs = np.empty((256, THUMB[1], THUMB[0]), np.float32)
        self._picked: list[int] = []            # 每隔 `STEP` 取的是第几帧
        self._motion: list[float] = []          # 和前一次取的差多少
        self._costs: list[np.ndarray] = []      # 每次取的那一帧和之前所有帧差多少
        self.moved_at: float | None = None      # 最后一次有动静
        self.period: float | None = None        # 一轮多长

    @staticmethod
    def _shrink(image) -> np.ndarray:
        return cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), THUMB, interpolation=cv2.INTER_AREA).astype(np.float32)

    @staticmethod
    def _gap(history: np.ndarray, thumb: np.ndarray) -> np.ndarray:
        height, width = thumb.shape
        apart = np.abs(history - thumb).reshape(len(history), height // BLOCK, BLOCK, width // BLOCK, BLOCK)
        return apart.mean(axis=(2, 4)).max(axis=(1, 2))

    def add(self, t: float, image) -> str:
        """看一帧。返回空的表示接着录；不然是停下的原因：「一轮」「停住」「没有演示」。"""
        thumb = self._shrink(image)
        self.times.append(t)
        count = len(self.times)
        if count > len(self._thumbs):
            self._thumbs = np.concatenate([self._thumbs, np.empty_like(self._thumbs)])
        self._thumbs[count - 1] = thumb
        if self._picked and t - self.times[self._picked[-1]] < self.STEP * 0.9:
            return ""
        gaps = self._gap(self._thumbs[:count], thumb)
        motion = float(gaps[self._picked[-1]]) if self._picked else 0.0
        self._picked.append(len(self.times) - 1)
        self._motion.append(motion)
        self._costs.append(gaps)
        if motion > self.MOVING:
            self.moved_at = t
        if self.moved_at is None:
            return "没有演示" if t - self.times[0] >= self.NOTHING_SECONDS else ""
        if t - self.moved_at >= self.STILL_SECONDS:
            return "停住"
        self.period = self._repeated()
        return "一轮" if self.period else ""

    def _repeated(self) -> float | None:
        now = self.times[-1]
        window = [k for k in range(len(self._picked)) if now - self.times[self._picked[k]] <= self.WINDOW]
        if now - self.times[0] < self.WINDOW + self.SHORTEST or sum(self._motion[k] > self.MOVING for k in window) < 4:
            return None
        times = np.array(self.times)
        lags = np.arange(self.SHORTEST, now - self.times[0] - self.WINDOW, 0.03)
        worst = np.zeros(len(lags))
        total = np.zeros(len(lags))
        for k in window:
            costs = self._costs[k]
            wanted = self.times[self._picked[k]] - lags
            near = np.searchsorted(times[:len(costs)], wanted)
            here = np.min([costs[np.clip(near + step, 0, len(costs) - 1)] for step in (-2, -1, 0, 1)], axis=0)
            worst, total = np.maximum(worst, here), total + here
        average = total / len(window)
        motion = float(np.mean([self._motion[k] for k in window]))
        fine = (average < self.SAME * motion + 1) & (worst < 1.5 * motion + 3)
        return float(lags[np.where(fine, average, np.inf).argmin()]) if fine.any() else None
