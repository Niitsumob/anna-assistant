"""合成的战斗场地。前一半画画面（角色、怪的血条和名字、脚下的红圈），画法对着识别规则来；
后一半是能走能打的地图，用来看追怪的策略能不能把仗打完。只在测试里用。"""

from dataclasses import dataclass
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

import cv2
import numpy as np

from anna.vision.templates import template


def ground(seed: int = 20261221, shift: int = 0) -> np.ndarray:
    """平滑的灰色纹理：不会被当成血条、前进提示或技能栏，又看得出横向移动。`shift` 是镜头往右移了多少。"""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(70, 150, (45, 80), dtype=np.uint8)
    wide = cv2.resize(np.tile(coarse, (1, 2)), (2560, 720), interpolation=cv2.INTER_CUBIC)
    frame = np.repeat(wide[:, 640:1920, None], 3, axis=2)
    return np.roll(frame, -shift, axis=1) if shift else frame.copy()


def draw_player(frame: np.ndarray, x: int = 637, head: int = 369, shadow: bool = True) -> np.ndarray:
    """角色：头顶的绿条、下面的蓝条（中心在 x），上面的绿名字；脚下的暗紫色影子（头顶往下约 100 像素）。"""
    left = x - 26
    frame[head - 3:head + 7, left - 1:left + 53] = 12
    frame[head - 1:head + 2, left:left + 52] = (20, 225, 120)
    frame[head + 3:head + 5, left:left + 44] = (230, 185, 8)
    for offset in range(4, 40, 4):
        frame[head - 15:head - 6, left + offset:left + offset + 2] = (20, 200, 60)
    if shadow:
        cv2.ellipse(frame, (x, head + 101), (52, 20), 0, 0, 360, (50, 10, 35), -1)
    return frame


def draw_bar(frame: np.ndarray, x: int, row: int, fill: float = 1.0, width: int = 54) -> np.ndarray:
    """怪的血条：中心在 x、所在的行是 row。黑框里一段从亮到暗的红，上面是黄色的等级菱形和红名字。"""
    left = x - width // 2
    frame[row - 3:row + 4, max(0, left - 1):left + width + 1] = 12
    for offset in range(int(width * fill)):
        red = 240 - 2 * offset
        frame[row - 1:row + 2, max(0, left + offset)] = (red // 6, red // 5, red)
    mark = cv2.resize(template("ui/level_mark.png", gray=True), (18, 12), interpolation=cv2.INTER_AREA) > 110
    corner = frame[row - 17:row - 5, max(0, left - 18):max(0, left)]
    corner[mark[:, 18 - corner.shape[1]:]] = (20, 200, 215)
    for offset in range(4, 40, 4):
        frame[row - 16:row - 7, left + offset:left + offset + 2] = (20, 20, 215)
    return frame


def grass(seed: int = 20261221) -> np.ndarray:
    """亮的草地：棒球场那张图。"""
    frame = ground(seed).astype(np.int16)
    return np.clip(frame * 0.25 + np.array((45, 130, 85)), 0, 255).astype(np.uint8)


def draw_far_player(frame: np.ndarray, x: int = 640, head: int = 450) -> np.ndarray:
    """镜头离得远时的角色：整套东西小三分之一，黑边一点都没画出来。绿条从亮到暗，下面紧挨着蓝条。"""
    left = x - 20
    for offset in range(41):
        frame[head - 1:head + 2, left + offset] = (8, 240 - 3 * offset, 140 - 2 * offset)
    frame[head + 2:head + 4, left:left + 27] = (210, 150, 5)
    for offset in range(4, 32, 4):
        frame[head - 11:head - 6, left + offset:left + offset + 2] = (15, 190, 35)
    return frame


def draw_far_bar(frame: np.ndarray, x: int, row: int, width: int = 38, fill: float = 1.0) -> np.ndarray:
    """镜头离得远时怪的血条：两行高的一条红渐变，没有黑边，等级菱形是灰的。"""
    left = x - width // 2
    for offset in range(int(width * fill)):
        red = 240 - int(95 * offset / (width * fill))
        frame[row:row + 2, left + offset] = (red // 14, red // 6, red)
    frame[row - 9:row - 4, left:left + 5] = 120
    start = left + width // 2 - 10
    for offset in range(0, 21, 4):
        frame[row - 9:row - 4, start + offset:start + offset + 2] = (15, 15, 205)
    return frame


def draw_ring(frame: np.ndarray, x: int, foot: int, radius: int = 64) -> np.ndarray:
    """怪脚下的红圈：压扁的椭圆，里面是暗的。"""
    height = int(round(radius * 0.39))
    cv2.ellipse(frame, (x, foot), (radius, height), 0, 0, 360, (25, 33, 25), -1)
    cv2.ellipse(frame, (x, foot), (radius, height), 0, 0, 360, (15, 70, 225), 4)
    return frame


def draw_monster(frame: np.ndarray, x: int, foot: int = 470, ring: bool = False, fill: float = 1.0) -> np.ndarray:
    """一只怪：血条在脚上方 130 像素，可以带脚下的红圈。"""
    if ring:
        draw_ring(frame, x, foot)
    return draw_bar(frame, x, foot - 130, fill)


def draw_sign(frame: np.ndarray, sign) -> np.ndarray:
    """「前进」「区域突破」：`advance` 里记着图案和位置。"""
    name, (x, y) = sign
    image = template(name)
    height, width = image.shape[:2]
    frame[y:y + height, x:x + width] = image[:, :, :3]
    return frame


# ---------------------------------------------------------------- 会动的场地

class Bar(NamedTuple):
    """和 `monsters.Bar` 一样。"""

    x: int
    y: int
    fill: float
    boss: bool = False


@dataclass
class Monster:
    x: float                        # 在地图上的横坐标
    foot: float = 480
    hp: float = 1.0
    ring: bool = True               # 脚下的红圈认不认得出
    speed: float = 0.0              # 横向走动的速度，走到地图边上为止


class World:
    """一张能走能打的地图：角色照按着的方向键走，技能只打得到同一条线上的怪，镜头跟着角色横移。

    识别直接给答案（`install` 换掉那几个函数），所以快，也不受画法影响；要的是看策略对画面的反应能不能
    把仗打完。`areas` 里每一项是一个区域的怪；打完一个区域，右边出现「前进」（一个周期 1.2 秒，亮 0.8 秒），
    走到最右边进下一个。最后一个区域打完就回到选门界面。
    """

    WALK, DEPTH = 330.0, 170.0      # 横着、竖着每秒走多少像素
    REACH, THICK = 260, 45          # 技能横向打多远、上下差多少以内打得到
    CAST = 0.2                      # 放一个技能站住多久

    def __init__(self, *areas, width: int = 2600, x: float = 300, foot: float = 480, walls=(), damage: float = 0.25,
                 feet: bool = True, lanes=(400, 550)):
        self.areas = [list(area) for area in areas]
        self.width, self.x, self.foot, self.walls = width, x, foot, list(walls)     # walls：(左, 右, 上, 下) 走不进去的方块
        self.damage, self.feet, self.lanes = damage, feet, lanes
        self.now = self.start = 100.0
        self.area = 0
        self.entered_at = -99.0
        self.busy = 0.0             # 放技能放到什么时候
        self.held: dict[str, float] = {}        # 按着的键 → 什么时候按下的
        self.events: list[tuple] = []           # (时刻, "down"/"up"/"tap", 键, 角色横坐标, 角色脚)
        self.state = "fight"        # fight / gate / dead
        self.shots = 0
        self.path: list[tuple] = []             # 每截一帧记一次 (时刻, 横坐标, 脚)

    # ---- 时间
    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        end = self.now + max(0.0, seconds)
        while self.now < end - 1e-9:
            step = min(0.02, end - self.now)
            self.now += step
            self._move(step)
        self.now = max(self.now, end)

    def _blocked(self, x: float, foot: float) -> bool:
        return (not 20 <= x <= self.width - 20 or not self.lanes[0] <= foot <= self.lanes[1]
                or any(left < x < right and top < foot < bottom for left, right, top, bottom in self.walls))

    def _move(self, step: float) -> None:
        for monster in self.monsters:
            monster.x = min(max(monster.x + monster.speed * step, 40), self.width - 40)
        if self.now < self.busy or self.state != "fight":
            return
        dx = (("RIGHT" in self.held) - ("LEFT" in self.held)) * self.WALK * step
        dy = (("DOWN" in self.held) - ("UP" in self.held)) * self.DEPTH * step
        if dx and not self._blocked(self.x + dx, self.foot):
            self.x += dx
        if dy and not self._blocked(self.x, self.foot + dy):
            self.foot += dy
        if self.clear and self.x > self.width - 60:
            if self.area + 1 < len(self.areas):
                self.area += 1
                self.x, self.entered_at = 100, self.now

    # ---- 键盘
    def down(self, key):
        self.events.append((round(self.now - self.start, 2), "down", key, round(self.x), round(self.foot)))
        self.held[key] = self.now
        return True

    def up(self, key):
        self.events.append((round(self.now - self.start, 2), "up", key, round(self.x), round(self.foot)))
        self.held.pop(key, None)
        return True

    def tap(self, key, hold_ms=30):
        self.events.append((round(self.now - self.start, 2), "tap", key, round(self.x), round(self.foot)))
        self.sleep(hold_ms / 1000)
        self.busy = self.now + self.CAST
        for monster in self.monsters:
            if abs(monster.x - self.x) < self.REACH and abs(monster.foot - self.foot) < self.THICK:
                monster.hp -= self.damage
        self.areas[self.area] = [monster for monster in self.monsters if monster.hp > 0]
        if self.clear and self.area + 1 == len(self.areas):
            self.state = "gate"
        return True

    # ---- 画面
    @property
    def monsters(self) -> list:
        return self.areas[self.area]

    @property
    def clear(self) -> bool:
        return not self.monsters

    @property
    def camera(self) -> float:
        return min(max(self.x - 637, 0), max(self.width - 1280, 0))

    def capture(self):
        self.shots += 1
        self.sleep(0.02)
        self.path.append((round(self.now - self.start, 2), round(self.x), round(self.foot)))
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[0, 0] = self.shots % 250          # 每一帧都不一样
        frame[0, 1] = self.shots // 250
        return frame

    def bars(self) -> list:
        spots = [(monster, monster.x - self.camera) for monster in self.monsters]
        return [Bar(int(x), int(monster.foot - 130), max(0.05, monster.hp)) for monster, x in spots if 10 < x < 1270]

    def marks(self) -> list:
        spots = [monster.x - self.camera for monster in self.monsters]
        sides = {-1 if x <= 10 else 1 for x in spots if not 10 < x < 1270}
        return [SimpleNamespace(side=side, y=360) for side in sorted(sides)]

    def arrow(self):
        lit = self.clear and self.area + 1 < len(self.areas) and (self.now - self.start) % 1.2 < 0.8
        return SimpleNamespace(side="right" if lit else "none")

    def ground_of(self, bar):
        for monster in self.monsters:
            if monster.ring and abs(monster.x - self.camera - bar.x) < 2 and abs(monster.foot - 130 - bar.y) < 2:
                return int(monster.foot)
        return None

    def install(self, test) -> "World":
        """在这个测试里，把识别换成照着这张地图回答。"""
        from anna.combat import fight, pursuit
        spot = lambda: int(self.x - self.camera)                                # noqa: E731
        for target, name, value in (
            (pursuit.motion, "track_sample", lambda frame: (spot(), self.camera)),
            (pursuit.motion, "background_dx", lambda before, after: before - after),
            (pursuit.motion, "background_shift", lambda before, after: (before - after, 0.0)),
            (pursuit.motion, "player_bar", lambda frame: (spot(), int(self.foot - 101))),
            (pursuit.monsters, "find_bars", lambda frame, boss=False: self.bars()),
            (pursuit.monsters, "boss_bar", lambda frame: False),
            (pursuit.monsters, "edge_marks", lambda frame: self.marks()),
            (pursuit.monsters, "player_ground", lambda frame, x: int(self.foot) if self.feet else None),
            (pursuit.monsters, "monster_ground", lambda frame, bar: self.ground_of(bar)),
            (pursuit, "detect_advance", lambda frame: self.arrow()),
            (pursuit, "is_area_break", lambda frame: 0.3 < self.now - self.entered_at < 1.8),
            (fight.gate, "on_screen", lambda frame: self.state == "gate"),
            (fight.death, "is_dead", lambda frame: self.state == "dead"),
        ):
            test.enterContext(patch.object(target, name, value, create=True))
        return self
