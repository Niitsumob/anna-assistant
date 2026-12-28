"""饥饿之王的宴会厅的首领「盲目的君主巴力」：站在哪、血条什么样、倒计时条在不在。

别的首领头顶有等级菱形和红名字，巴力什么都没有，`monsters` 认不出他。他身上的颜色也靠不住：中了减益会整个染成青的、红的，
第二阶段全身紫焰，场地上又到处是紫的、红的光。所以按整个身形认：一对角、浅色的肩、黑衣黑腿，用三段录像里核对过的六百来个
身影训练了一个很小的网络（一层 64 个），存在 `data/baal.npz`。角色的特效一亮就会盖住他，单张画面只认得出三四成，但认出来的很少错：
没参加训练的第四段录像（另一个人、另一个角色，画面还被系统放大过）上，到 `SURE` 这条线的 20 次全对。

`Follow` 把前后几张画面合起来看，没到线、但连着两次都在同一个地方的也算。

他绝大多数时候就站在场地正中（用户 2026-12-24；五段录像里认准了的一千多次，左右一半在 8 像素以内）。后墙两根柱子上的火把正好
夹着正中，所以看不见他的时候照火把也知道该往哪走，见 `Middle`。
"""

from __future__ import annotations

from collections import deque
from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from anna.vision import monsters
from anna.vision.headbar import all_of, at_least, blobs, kernel, without
from anna.vision.templates import DATA, template

#: 看多大的窗口（格）、脚在第几行。窗口里首领正好 16 格高
WIDE, HIGH, FEET = 14, 20, 18
BODY = 16
#: 首领在画面里有多高（像素）：越靠下越近、越大。飞起来的时候按脚离地的位置算，差得不多
HEIGHTS = (105, 125, 148, 175)
#: 脚在画面哪些行里找，身体中心在哪些列里找（两边是一圈藤蔓）
ROWS, COLUMNS = (330, 600), (60, 1190)
#: 分数到这么多才信；同一个地方连着看到两次时，到后一个就信
SURE, LIKELY = 4.0, 2.0
#: 多近算同一个地方（像素），隔多久以内算连着（秒）
SAME, SOON = 70, 0.6


#: 他头顶上方那面墙总是暗的。放大招时滑进来的立绘从上到下占满半边，里面什么形状都有：上面这几行里亮的占到这么多，就不看那一块
WALL, WALL_LIT = (110, 260), 0.3
#: 左下角聊天栏里的字有时像他，而且一直在同一个地方（2026-12-24 录像：开局对着左边墙角打了五十秒）。在它右边界以左、
#: 这一行以下的，要更像才算
CHAT, CHAT_LESS = (330, 430), 2.5
#: 离正中这么远（像素）就出了场地；正好在正中的更容易信
ARENA, CENTRE_MORE = 900, 1.0


class Spot(NamedTuple):
    """首领在画面里的位置（1280×720）。"""

    x: int          # 身体中心
    foot: int       # 脚在哪一行，差二三十像素很平常
    sure: float     # 有多像


class Bar(NamedTuple):
    """屏幕顶上首领的血条。"""

    empty: bool     # 一点血都没有了（刚掉的白色那截可能还没缩完）
    hurt: bool      # 有一截白的：刚刚掉的血，正打中他
    unknown: bool   # 写着「不明种类」：出场动画里，或者还没打过


# ---------------------------------------------------------------- 站在哪

@lru_cache(maxsize=1)
def _net() -> tuple:
    with np.load(DATA / "baal.npz") as saved:
        weights, bias, out, base = (saved[name].astype(np.float32) for name in ("weights", "bias", "out", "base"))
    pixels = weights[:-2]
    return pixels, pixels.sum(0), weights[-2:], bias, out, float(base)


def _score(windows: np.ndarray) -> np.ndarray:
    """每个窗口有多像他。`windows` 是 (几个, 高×宽×3) 的画面。先按窗口自己的明暗和反差拉平，画面偏亮偏暗都一样。"""
    pixels, total, rest, bias, out, base = _net()
    values = windows.astype(np.float32)
    mean = values.mean(1, keepdims=True)
    spread = np.sqrt(np.maximum(np.einsum("ij,ij->i", values, values)[:, None] / values.shape[1] - mean ** 2, 0)) / 255 + 0.06
    mean /= 255
    hidden = (values @ pixels / 255 - mean * total) / spread + np.hstack([mean * 2 - 0.6, spread * 3 - 0.6]) @ rest + bias
    return np.maximum(hidden, 0) @ out + base


def _look(frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """整片场地都看一遍：(分数, 每个窗口的 (横坐标, 脚的行))。"""
    windows, places = [], []
    for height in HEIGHTS:
        scale = BODY / height
        near = (height + 31) / 0.4                          # 脚在这一行的首领大约这么高
        first, last = max(ROWS[0], near - 32), min(ROWS[1], near + 32)
        top = max(0, int(first - (FEET + 2) / scale))       # 只缩用得到的几行
        band = frame[top:int(last + (HIGH - FEET + 2) / scale), :, :3]
        small = cv2.resize(band, (round(1280 * scale), round(band.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        small = cv2.copyMakeBorder(small, 0, HIGH, 0, 0, cv2.BORDER_CONSTANT)
        count = (small.shape[1] - WIDE) // 2 + 1
        x = (np.arange(count) * 2 + WIDE / 2) / scale
        inside = np.flatnonzero((x >= COLUMNS[0]) & (x <= COLUMNS[1]))
        for foot in np.arange(first, last, 1.5 / scale):
            row = int(round((foot - top) * scale - FEET))
            strip = np.lib.stride_tricks.sliding_window_view(small[row:row + HIGH], (HIGH, WIDE, 3))[0, inside * 2, 0]
            windows.append(strip.reshape(len(inside), -1))
            places.append(np.column_stack([x[inside], np.full(len(inside), foot)]))
    return _score(np.concatenate(windows)), np.concatenate(places)


def find(frame: np.ndarray, hero_x: int | None = None, least: float = SURE, centre: Spot | None = None) -> Spot | None:
    """巴力站在哪。认不准返回 None。`hero_x` 是角色的横坐标：正好重在角色身上的要更像才算，免得把穿黑衣服的角色当成他。
    `centre` 是场地正中在画面里的哪里，知道的话场地外面的不算，正中的更容易信。

    场上还有和他长得差不多的分身时，返回最像的那个：分身也打得到，朝它放技能不算错。
    """
    if frame is None or frame.shape[:2] != (720, 1280):
        return None
    scores, places = _look(frame)
    lit = (frame[WALL[0]:WALL[1], :, 1] > 110).mean(0, dtype=np.float32)
    lit = cv2.blur(lit.reshape(1, -1), (121, 1), borderType=cv2.BORDER_REPLICATE)[0]
    scores = np.where(lit[places[:, 0].astype(int)] > WALL_LIT, -np.inf, scores)
    if hero_x is not None:
        scores = scores - (np.abs(places[:, 0] - hero_x) < 25)
    scores = scores - CHAT_LESS * ((places[:, 0] < CHAT[0]) & (places[:, 1] > CHAT[1]))
    if centre is not None:
        away = np.abs(places[:, 0] - centre.x)
        scores = np.where(away > ARENA, -np.inf, scores + CENTRE_MORE * ((away < SAME) & (np.abs(places[:, 1] - centre.foot) < SAME)))
    best = int(scores.argmax())
    if scores[best] < least or places[best, 1] <= ROWS[0]:      # 最像的正好在找的范围的边上：是更上面的别的东西，他站不到那么高
        return None
    return Spot(int(places[best, 0]), int(places[best, 1]), round(float(scores[best]), 2))


class Follow:
    """连着看几张画面。没到 `SURE`、但刚才也在同一个地方看到过的，一样算数。"""

    def __init__(self) -> None:
        self.seen: deque = deque(maxlen=6)

    def look(self, frame: np.ndarray, t: float, hero_x: int | None = None, centre: Spot | None = None) -> Spot | None:
        """看一张。`t` 是秒数。"""
        spot = find(frame, hero_x, LIKELY, centre)
        again = spot is not None and any(t - stamp <= SOON and abs(old.x - spot.x) <= SAME for stamp, old in self.seen)
        if spot is not None:
            self.seen.append((t, spot))
        return spot if spot is not None and (again or spot.sure >= SURE) else None


# ---------------------------------------------------------------- 场地正中

#: 火把在哪些行、哪些列里找。他放大招时镜头往上抬、拉远，火把落到 215 到 265 行，以前只找到 215，一段录像里有近三十秒因此不知道正中在哪。
#: 刚进图认镜头归位的时候照旧只找 `PLAIN_ROWS`
TORCH_ROWS, TORCH_COLUMNS = (90, 275), (40, 1240)
PLAIN_ROWS = (90, 215)
#: 两支火把隔多远（像素）：角色越靠前，镜头越远，隔得越近；上下最多差多少。站到后墙跟前时隔到 460，以前只认到 420，人在后面就
#: 不知道正中在哪了（2026-12-24 录像）。刚进图认镜头归位的时候照旧只认到 `PLAIN_GAP`
TORCH_LEVEL = 8
PLAIN_GAP = 420
#: 一对火把合不合理：在哪些行里，就该隔多远。平常在 158 行上下；镜头抬高时在下面，隔得也近
TORCH_USUAL, TORCH_LIFTED = ((90, 200), (283, 480)), ((200, 268), (236, 345))
#: 人贴着后墙时隔到 535，这一对几乎在平常那一行上。以前认不出，人就在后墙跟前打转（2026-12-25 录像，一整次分身都没回来）
TORCH_CLOSE = (148, 175), (480, 560)
#: 平常火把在哪一行。镜头抬高、晃动时整个画面一起往下挪，地板正中也跟着挪这么多
TORCH_LINE = 158
#: 和刚才那一对比，上下最多挪多少还算是同一对（像素）
TORCH_SHIFT = 40
#: 紫光里的火把：比周围一圈红多少、周围要多紫、自己多红、比绿多多少
TINTED = 52, -25, 150, 70
#: 连击的字「浮空！」写在这一块（左、上、右、下），红的，和紫光里的火把一样
AIRBORNE = (285, 164, 395, 200)
#: 火把隔 `gap`、正中在 `mid` 时，地板正中在画面里的 (640 + (mid - 640) / z, FLOOR + RISE * gap / z)，z = 1 - DEPTH * gap。
#: 四段录像里一千次认准了的位置拟合出来的：左右有一半在 8 像素以内，上下有一半在 13 像素以内
DEPTH, FLOOR, RISE = 0.00177, 194.0, 0.291
#: 火把隔得很远时 z 接近 0，算出来的数没有边：最小当成这么多
NEAREST = 0.2
#: 地板正中最低在哪一行
LOWEST = 590
#: 火把正中离画面正中一像素，火把隔 `gap` 时，人要左右走 ACROSS / gap 像素。人走近走远，自己在画面里总是一样大，所以这个数只和火把隔多远有关。
#: 录像里往上直走的一段：前后都是 140 像素。照正中在画面里的位置算会从 81 变到 145，在后墙跟前还会算成实际的两倍
ACROSS = 1133.0
#: 只看见一支时，离刚才那支多近才算同一支（像素）；一支都看不见时，刚才的还能用多久（秒）
TORCH_NEAR, TORCH_LAST = 45, 2.0


def torches(frame: np.ndarray, rows: tuple[int, int] = TORCH_ROWS) -> list[tuple[float, float]]:
    """后墙柱子上的火把：每支的 (横坐标, 行)。橙色的伤害数字有时也混在里面。"""
    (top, bottom), (left, right) = rows, TORCH_COLUMNS
    b, g, r = cv2.split(frame[top:bottom, left:right, :3])
    flame = all_of(at_least(r, 201), at_least(cv2.subtract(r, g), 61), at_least(cv2.subtract(g, b), 16), at_least(g, 71))
    flame = cv2.morphologyEx(flame, cv2.MORPH_CLOSE, kernel(5, 3))
    return [(left + x + w / 2, top + y + h / 2) for x, y, w, h in blobs(flame) if 8 <= w <= 34 and 10 <= h <= 44]


def tinted_torches(frame: np.ndarray) -> list[tuple[float, float]]:
    """罩在紫色大招里的火把。颜色全变了，只剩比周围红。"""
    (top, bottom), (left, right) = TORCH_ROWS, TORCH_COLUMNS
    more, around, least, green = TINTED
    b, g, r = (one.astype(np.int16) for one in cv2.split(frame[top:bottom, left:right, :3]))
    base = cv2.blur(r - b, (91, 51), borderType=cv2.BORDER_REPLICATE)
    flame = ((r - b - base >= more) & (base <= around) & (r >= least) & (r - g >= green)).astype(np.uint8) * 255
    flame = cv2.morphologyEx(flame, cv2.MORPH_CLOSE, kernel(5, 3))
    spots = [(left + x + w / 2, top + y + h / 2) for x, y, w, h in blobs(flame) if 7 <= w <= 34 and 9 <= h <= 44]
    return [(x, y) for x, y in spots if not (AIRBORNE[0] <= x <= AIRBORNE[2] and AIRBORNE[1] <= y <= AIRBORNE[3])]


def _pairs(found: list) -> list[tuple]:
    """哪两个像是那一对火把：(左边那支, 右边那支)。"""
    def those(*places) -> list[tuple]:
        return [(one, other) for one in found for other in found if abs(one[1] - other[1]) <= TORCH_LEVEL and any(
                    rows[0] <= (one[1] + other[1]) / 2 <= rows[1] and gaps[0] <= other[0] - one[0] <= gaps[1] for rows, gaps in places)]

    return those(TORCH_USUAL, TORCH_LIFTED) or those(TORCH_CLOSE)       # 隔得最开的少见，有别的像的就不用它


class Middle:
    """场地正中在画面里的哪里。火把常被大招盖住：露出一支时按刚才的认是哪一支，都盖住时先用刚才的。

    `plain` 是只认看得清清楚楚的：入场动画里镜头乱转，认松了会提早当成放完了。
    """

    def __init__(self, plain: bool = False) -> None:
        self.plain = plain
        self.fresh = False                                      # 上一次 `look` 是真看到了，不是用刚才的
        self.floor = 0.0                                        # 地板正中在哪一行，在画面下面也照实算：照它知道还要往下走多少
        self.across = 0.0                                       # 人要往右走多少像素才到正中（按人在画面正中算），左边是负的
        self.seen: tuple[float, float, float, float] | None = None      # (时刻, 左边那支, 右边那支, 在哪一行)

    def hold(self, t: float) -> None:
        """这一张不能看（他喊话的橙色大字和火把一样高、一样的颜色）：刚才那一对先留着，喊完接着用。"""
        self.fresh = False
        if self.seen is not None:
            self.seen = t, *self.seen[1:]

    def _again(self, pairs: list, found: list) -> list:
        """刚才看到过一对：挑出还是那一对的。只露出一支时，另一支照刚才的算。"""
        _t, left, right, row = self.seen

        def moved(pair) -> tuple[float, float, float]:
            return abs(pair[0][0] - left), abs(pair[1][0] - right), abs((pair[0][1] + pair[1][1]) / 2 - row)

        near = [pair for pair in pairs if max(moved(pair)[:2]) <= 2 * TORCH_NEAR and moved(pair)[2] <= TORCH_SHIFT]
        if near:
            return [min(near, key=lambda pair: sum(moved(pair)))]
        if pairs:
            return pairs
        alone = [(x - old, y) for x, y in found for old in (left, right) if abs(x - old) <= TORCH_NEAR and abs(y - row) <= TORCH_SHIFT]
        return [((left + alone[0][0], alone[0][1]), (right + alone[0][0], alone[0][1]))] if len(alone) == 1 else []

    def look(self, frame: np.ndarray, t: float) -> Spot | None:
        """看一张。可能在画面外；好一阵没看到火把返回 None。"""
        found = torches(frame, PLAIN_ROWS if self.plain else TORCH_ROWS)
        pairs = [pair for pair in _pairs(found) if not self.plain or pair[1][0] - pair[0][0] <= PLAIN_GAP]
        if self.seen is not None and t - self.seen[0] > TORCH_LAST:
            self.seen = None
        guessed = not pairs and not self.plain
        if guessed:
            pairs = _pairs(found + tinted_torches(frame))
        if self.seen is not None:
            pairs = self._again(pairs, found)
        if guessed and len(pairs) == 1 and (pairs[0][0][1] + pairs[0][1][1]) / 2 > TORCH_USUAL[0][1] and (
                self.seen is None or abs(pairs[0][0][0] - self.seen[1]) > 2 * TORCH_NEAR):
            pairs = []                                          # 紫光里、又在下面的：红的东西太多，接得上刚才的才信
        self.fresh = len(pairs) == 1                            # 分不清是哪两个就当没看见
        if self.fresh:
            one, other = pairs[0]
            self.seen = t, one[0], other[0], (one[1] + other[1]) / 2
        if self.seen is None:
            return None
        _t, left, right, row = self.seen
        gap = right - left
        z = max(NEAREST, 1 - DEPTH * gap)
        self.across = ((left + right) / 2 - 640) * ACROSS / gap
        shift = row - TORCH_LINE if row > TORCH_USUAL[0][1] else 0
        self.floor = FLOOR + RISE * gap / z + shift
        return Spot(round(640 + ((left + right) / 2 - 640) / z), min(LOWEST, round(self.floor)), 0.0)


#: 他喊话的时候，立绘占着左半边、橙色大字挡着火把，只有右半边的后墙一直看得见：在哪一块里比（上、下、左、右）
BACKDROP = 195, 330, 640, 1230
#: 两张之间最多挪多少（像素）；上下留多少余地；多像才算
BACKDROP_REACH, BACKDROP_SLACK, BACKDROP_SURE = 150, 24, 0.7
#: 左半块、右半块各有多宽，挪的最多差多少（像素）；差得多就是镜头被技能拉走了，这以后多久都不信（秒）
BACKDROP_HALF, BACKDROP_AGREE, BACKDROP_UPSET = 144, 8, 0.5


class Backdrop:
    """后墙在两张画面之间左右挪了多少像素：看不到火把时靠它知道人走了多远。

    自己的一些技能、首领的技能带镜头效果，画面会拉近、切走，看着像挪了几百像素（用户 2026-12-28；十五次喊话的录像里有三次）：那时左右两半挪得不一样，人在走的时候两半是一样的。
    人前后跑得多的时候也不太准，等看得到火把了再校正。
    """

    def __init__(self) -> None:
        self.last: np.ndarray | None = None
        self.upset = float("-inf")          # 上一次两半对不上的时刻

    def look(self, frame: np.ndarray, t: float) -> float | None:
        """比上一张往右挪了多少。头一张、看不准是 None。"""
        top, bottom, left, right = BACKDROP
        gray = cv2.GaussianBlur(cv2.cvtColor(frame[top:bottom, left:right, :3], cv2.COLOR_BGR2GRAY), (0, 0), 1.2)
        now = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        last, self.last = self.last, now
        if last is None:
            return None
        reach, slack = BACKDROP_REACH // 2, BACKDROP_SLACK // 2
        right, half = now.shape[1] - reach, BACKDROP_HALF // 2

        def moved(one: int, other: int) -> tuple[float, float]:
            _least, best, _at, (x, _y) = cv2.minMaxLoc(cv2.matchTemplate(now, last[slack:-slack, one:other], cv2.TM_CCOEFF_NORMED))
            return best, 2.0 * (x - one)
        (best, shift), (_, west), (_, east) = moved(reach, right), moved(reach, reach + half), moved(right - half, right)
        if best < BACKDROP_SURE or max(abs(west - east), abs(shift - west), abs(shift - east)) > BACKDROP_AGREE:
            self.upset = t
        return None if t - self.upset < BACKDROP_UPSET else shift


# ---------------------------------------------------------------- 血条和倒计时条

#: 倒计时条左边那张狮面：图、找它的范围（左、上、右、下）、门槛
FACE = ("ui/baal_gauge.png", (474, 466, 536, 528), 0.75)
#: 倒计时条从狮面左上角往右、往下多远开始，有多长（像素）
GAUGE = (53, 25, 251, 6)
#: 首领的血条从徽记左上角往右、往下多远开始，看多长（右端写着还剩几条，不看）
HEALTH = (50, 11, 570, 7)


def _soft(image: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (5, 5), 1.2)


@lru_cache(maxsize=None)
def _shape(name: str) -> np.ndarray:
    return _soft(template(name))


def _where(frame: np.ndarray, name: str, area: tuple, least: float) -> tuple[int, int] | None:
    """一个界面图案的左上角。两边都抹平再比，画面缩放过、错开半个像素也认得出。"""
    left, top, right, bottom = area
    patch = frame[top:bottom, left:right, :3]
    if patch.shape[:2] != (bottom - top, right - left) or patch.max() < 60:
        return None
    _low, score, _at, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(_soft(patch), _shape(name), cv2.TM_CCOEFF_NORMED))
    return (left + x, top + y) if score >= least else None


def _strip(frame: np.ndarray, at: tuple[int, int], offset: tuple) -> np.ndarray:
    """横条里每一列的颜色：几行里取中间值，刻度线和细小的光不影响。"""
    x, y, wide, high = at[0] + offset[0], at[1] + offset[1], offset[2], offset[3]
    return np.median(frame[y:y + high, x:x + wide, :3], axis=0).astype(np.int16)


def _longest(mask: np.ndarray) -> int:
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
    return int((edges[1::2] - edges[::2]).max()) if len(edges) else 0


def bar(frame: np.ndarray) -> Bar | None:
    """屏幕顶上首领的血条。没有血条（没在打首领，或者被大招的立绘盖住了）返回 None。"""
    at = _where(frame, *monsters.BOSS_BAR)
    if at is None:
        return None
    strip = _strip(frame, at, HEALTH)
    dark, white = strip.max(1) < 62, strip.min(1) > 175
    red = (strip[:, 2] > 90) & (strip[:, 1] < 70) & (strip[:, 0] < 80)
    pieces = np.count_nonzero(np.diff(np.r_[0, red.astype(np.int8)]) > 0)
    unknown = bool(dark.mean() > 0.6 and pieces >= 4)       # 黑底上一段一段的红字；剩一点血时是最左边连着的一段
    gone = dark.mean() > 0.1 and (dark | white).mean() > 0.97      # 白的那截已经掉了，只是还没缩回去；整条都白是被强光盖住了
    return Bar(empty=bool(gone and not unknown), hurt=_longest(white) >= 8, unknown=unknown)


def gauge_left(frame: np.ndarray) -> float | None:
    """倒计时条还剩多少，0 到 1。没有倒计时条返回 None。每个机制都有这么一条。"""
    at = _where(frame, *FACE)
    if at is None:
        return None
    strip = _strip(frame, at, GAUGE)
    red = np.flatnonzero((strip[:, 2] - np.maximum(strip[:, 0], strip[:, 1]) > 55) & (strip[:, 2] > 85))
    return round(float(red[-1] + 1) / len(strip), 2) if len(red) else 0.0


def gauge(frame: np.ndarray) -> bool:
    """有没有倒计时条：正在走某个机制。"""
    return _where(frame, *FACE) is not None


#: 每个机制的倒计时条上面都写着一句话，照字认是哪一个：召唤分身「无论以何种方式…」；陨石、水晶都是「蝼蚁们…接受你们的终末吧」。
#: 八段录像、四十三条倒计时的六百多张，一张都没认错：该认的最低 0.55 以上，不该认的一次都没到
WORDS = {"clones": "ui/baal_clones.png", "mortals": "ui/baal_mortals.png"}
#: 字在狮面左上角的右边、下面多远（左、上、右、下，像素），多像才算
WORDS_AT, WORDS_MIN = (45, 0, 185, 24), 0.5
#: 召唤分身之前两三秒，画面上方先出一句「掌管者们啊。是时候翻过最后一页了。」：图、找它的范围、多像才算。十三次分身前面全都有，
#: 0.7 以上；别的时候四千多张最高 0.33
FORETOLD = ("ui/baal_last_page.png", (364, 140, 912, 186), 0.6)


def _crisp(image: np.ndarray) -> np.ndarray:
    """只留笔画和描边，底下透出来的场景抹掉。"""
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = gray.astype(np.float32)
    return np.clip(gray - cv2.GaussianBlur(gray, (0, 0), 2.5), -40, 40)


@lru_cache(maxsize=None)
def _letters(name: str) -> np.ndarray:
    return _crisp(template(name))


def words(frame: np.ndarray) -> str:
    """倒计时条上写的是 `WORDS` 里的哪一句。没有倒计时条、写的是别的，返回空的。"""
    at = _where(frame, *FACE)
    if at is None:
        return ""
    left, top, right, bottom = WORDS_AT
    patch = _crisp(frame[at[1] + top:at[1] + bottom, at[0] + left:at[0] + right, :3])
    scores = {name: cv2.minMaxLoc(cv2.matchTemplate(patch, _letters(file), cv2.TM_CCOEFF_NORMED))[1] for name, file in WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= WORDS_MIN else ""


def finale(frame: np.ndarray) -> bool:
    """他召唤分身的那个机制：倒计时在走，四个分身正朝他走过去。

    以前认「血条空了、倒计时在走」。血还没打空他也会召唤，那一次整场的五大就没放（2026-12-25 录像），现在照字认。
    """
    return words(frame) == "clones"


def foretold(frame: np.ndarray) -> bool:
    """正说着「是时候翻过最后一页了」：再过两三秒就召唤分身。"""
    name, (left, top, right, bottom), least = FORETOLD
    patch = frame[top:bottom, left:right, :3]
    if patch.shape[:2] != (bottom - top, right - left):
        return False
    return bool(cv2.minMaxLoc(cv2.matchTemplate(_soft(patch), _shape(name), cv2.TM_CCOEFF_NORMED))[1] >= least)


# ---------------------------------------------------------------- 陨石

#: 陨石头上那条血条有多宽、在哪些行里（像素）；血条到地面多高
METEOR_BAR, METEOR_ROWS, METEOR_DROP = 106, (194, 300), 245
#: 剩下的血至少还有这么长才认得出（像素）
METEOR_LEAST = 16
#: 血条最低在哪一行
METEOR_LOWEST = 252


def meteor(frame: np.ndarray) -> Spot | None:
    """「盲目的宇宙」那个机制里从传送门飞出来的陨石。没有返回 None。

    它从右边飞到左边，约十秒；这段时间首领是无敌的，躲在左边的传送门后面。认它头上那条细血条：从橙红到暗红，四五个像素高，
    后面是陨石的紫光。和怪的血条一样，但是没有等级和名字，所以 `monsters` 不认。只该在倒计时条在的时候问。
    """
    top, bottom = METEOR_ROWS
    area = frame[top:bottom, 60:1220, :3]
    b, g, r = cv2.split(area)
    bright = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
    red = all_of(at_least(r, 105), at_least(cv2.subtract(r, g), 60), at_least(cv2.subtract(r, b), 18))
    line = cv2.morphologyEx(cv2.morphologyEx(red, cv2.MORPH_CLOSE, kernel(1, 5)), cv2.MORPH_OPEN, kernel(2, METEOR_LEAST))
    line = without(line, cv2.morphologyEx(line, cv2.MORPH_OPEN, kernel(8, 1)))          # 上下连着一大片的红是大招、地上的圈
    best = None
    for x, y, w, h in blobs(line):
        if w > METEOR_BAR + 14 or h > 7 or y > METEOR_LOWEST - top:
            continue
        # 空掉的那一截是黑框，比上下都暗；刚掉的是白的
        rest = slice(min(x + w + 3, x + METEOR_BAR - 4), x + METEOR_BAR - 3)
        if METEOR_BAR - w > 12:
            inside = bright[y + h // 2, rest].astype(int)
            outside = np.minimum(bright[max(0, y - 4), rest], bright[y + h + 4, rest]).astype(int)
            if len(inside) < 5 or ((inside < outside - 8) | (inside > 190)).mean() < 0.6:
                continue
        glow = area[y + h + 8:y + h + 40, x:x + METEOR_BAR].reshape(-1, 3)
        if len(glow) < 900 or best is not None and w <= best[2]:
            continue
        blue, green, _red = glow.mean(0)
        if blue - green >= 30 and blue >= 70:                                           # 血条下面是陨石的紫光
            best = x, y, w
    if best is None:
        return None
    x, y, w = best
    return Spot(60 + x + METEOR_BAR // 2, top + y + METEOR_DROP, round(w / METEOR_BAR, 2))
