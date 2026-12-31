"""技能栏识别：从一帧画面读出每个技能格里是什么技能。

技能可以被拖到任意一格，所以战斗时按技能标识去找它在哪一格，不假设「某个键就是某个技能」。

下面的做法都是旧项目在实机上校准的（2026-12-14 起）：

- 格子的位置直接从实机截图量出来：每格 45 宽，图标 40；上排从 x=565 起、下排从 x=520 起；
  左右两组之间多 10 像素。上排 6+5 格，下排 7+5 格。
- 匹配前盖掉格子左上角的键位字和底部的等级字。
- 图标相对模板常有 1~3 像素的整体偏移（格子左边被键位字挤占），不补偏移分数会从 0.88 掉到
  0.32。先在 0 和左右 3 像素三个位置比，分数不到 0.7 再比四个邻点。把 5×5 全比一遍会让
  整条栏从 0.24 秒变成 2 秒，而每次按键前都要等这个识别。
- 空格子只剩底图上半透明的水印，照样能和某个图标比出 0.56~0.63 的分，所以先看格子中间够不
  够亮、颜色够不够浓，不够就当空格。
- 宠物、药水、装备技能只比图标中央的图案，避开宠物的绿框、键名和药水的数量字。外形相同的
  药瓶再比下半部的颜色，分数太接近就放弃。
- 塞特的图标是用户核对过的中文名，比资源代号可信，匹配时加一点分。实测「紧急闪避」0.686 对
  另一个资源图标 0.700，肉眼完全不像，加分后正确的那个胜出。
- 艾莉、银河、李瑟钰、尤莉、莫娅的图标要比颜色：灰度下雨滴、浅水、河流这类发光图案会被当成
  同一个技能。

和旧项目不同的只有算法的写法：旧项目一张图标一张图标地比，这里把一个职业的图标排成矩阵，
一次乘法比完。比的内容和判定的门槛都没变；拿八千多个格子和旧项目对照，名字和分数都一样。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from anna.images import read_image
from anna.platform.keys import normalize_key
from anna.vision import skills
from anna.vision.frame import normalize
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.templates import DATA, template

# ---------------------------------------------------------------- 格子的位置

SLOT = 40
PITCH = 45
GROUP_GAP = 10
#: 左边一组有几格：上排 Q W E R T G，下排 SPACE A S D F C V
TOP_GROUP1 = 6
BOTTOM_GROUP1 = 7
X0_TOP = 565
X0_BOTTOM = 520
TOP_Y = 612
BOTTOM_Y = 658

#: 默认的键位，按格子从左到右。用户可以在界面上重新标定。
TOP_KEYS = ("Q", "W", "E", "R", "T", "G", "1", "2", "3", "4", "TAB")
BOTTOM_KEYS = ("SPACE", "A", "S", "D", "F", "C", "V", "5", "6", "`", "NUMLOCK", "NUMPAD_DIV")

#: 低于这个分数就当认不出。认错比认不出更糟。
MIN_SCORE = 0.50
#: 空格子：格子中间的亮度和饱和度都低于这两个值
EMPTY_V_MAX = 96
EMPTY_S_MAX = 55
#: 用户命名的模板（中文名）相对资源代号模板的加分
NAMED_BONUS = 0.03
#: 匹配时左右试探的偏移（像素）
MATCH_SHIFT = 3
#: 要比颜色的职业
COLOR_CLASSES = frozenset({"DEVILISH", "KNIVES", "CASTER", "RANGER", "GATEKEEPER"})
#: 银河的「回响」状态图标，对应的技能步骤标识
ECHO = "KNIVES_COMMON_KNIVES_MODE"
#: 「A槽」「B槽」标签所在的那一小块，和至少要多像。实机录像 520 帧里，看得见的都在 0.80 以上，认反的最高 0.42
PAGE_AREA = np.s_[608:636, 517:562, :3]
PAGE_MIN = 0.70
#: SHIFT 标记的明暗对比至少是正常时的几倍，才算没有被压暗
LIT_MIN = 0.70
#: SHIFT 标记要多像才算。它后面是透明的，地板很亮的时候只有 0.82 到 0.85，这时旁边的「A槽」「B槽」也认得出就算。以前一律要 0.86：药水那一栏明明
#: 翻过去了，却当成没翻过去，又按了回来，药就没喝（2026-12-29 录像，密室）。八百多帧录像里，看得见的最低 0.67（正在淡出），看不见的全是 0
SHIFT_SURE, SHIFT_LIKELY = 0.86, 0.74
#: 变灰的技能格：三个颜色通道平均最多差多少（变灰的都在 6 以下，亮着的多在 25 以上），「Lv.」字样至少要多像
GREY_MAX = 12
LEVEL_MIN = 0.60
#: 蕾比雅有一个灰色图标的技能，普通流程会把它当成空格
_WITCH_GRAY = "WITCH_CLASS_5_TASKFORCE_SKILL_2"


@dataclass(frozen=True)
class Layout:
    """每个格子绑的键。空字符串表示这一格没有绑键。"""

    top: tuple[str, ...] = TOP_KEYS
    bottom: tuple[str, ...] = BOTTOM_KEYS
    #: 不在技能栏上的键：普通攻击、跳跃、副本技（巴力那种只在副本里才有的）。没填是空的，不猜：每个人改得不一样，按错了会放出别的
    attack: str = ""
    jump: str = ""
    dungeon: str = ""

    @property
    def attack_key(self) -> str:
        """普通攻击键，发键用的规范键名。没填是空字符串。"""
        return normalize_key(self.attack) or ""

    @property
    def dungeon_key(self) -> str:
        """副本技的键，发键用的规范键名。没填是空字符串。"""
        return normalize_key(self.dungeon) or ""

    def key(self, col: int, top: bool) -> str:
        """这一格的键，已经换成发键用的规范键名；没有绑键是空字符串。"""
        keys = self.top if top else self.bottom
        return (normalize_key(keys[col]) or "") if 0 <= col < len(keys) else ""


@dataclass
class Slot:
    """一个格子的识别结果。"""

    row: str                    # "top" / "bottom"
    col: int
    key: str                    # 这一格绑的键（界面上的写法）
    name: str | None = None     # 认出的技能标识
    score: float = 0.0
    ready: bool | None = None   # 只有银河的回响格有：回响现在亮没亮


def slot_x(col: int, top: bool) -> int:
    """格子左边缘的 x。"""
    first_group, x0 = (TOP_GROUP1, X0_TOP) if top else (BOTTOM_GROUP1, X0_BOTTOM)
    return x0 + PITCH * col + (GROUP_GAP if col >= first_group else 0)


def crop_slot(frame: np.ndarray, col: int, top: bool) -> np.ndarray:
    """裁出一格。`frame` 是 1280×720。"""
    x, y = slot_x(col, top), TOP_Y if top else BOTTOM_Y
    return frame[y:y + SLOT, x:x + SLOT]


# ---------------------------------------------------------------- 图标的准备

def _read_icon(path) -> np.ndarray | None:
    """读一张图标，带透明度的铺到深灰底上。"""
    image = read_image(path, cv2.IMREAD_UNCHANGED)
    if image is None:
        return None
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[..., 3:4].astype(np.float32) / 255.0
        return (image[..., :3] * alpha + 24 * (1 - alpha)).astype(np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


def _feature(image: np.ndarray, size: int = 64):
    """盖掉键位字和等级字之后的灰度特征，以及哪些像素有内容。"""
    scaled = cv2.resize(image, (size, size), interpolation=cv2.INTER_CUBIC).copy()
    scaled[0:15, 0:15] = 0                      # 左上角的键位字
    scaled[int(size * 0.72):size, :] = 0        # 底部的等级字
    gray = cv2.GaussianBlur(cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY).astype(np.float32), (3, 3), 0)
    mask = gray > 2
    content = gray[mask]
    return (gray - content.mean()) / (content.std() + 1e-6), mask


@dataclass(frozen=True)
class _GrayBank:
    """一组图标的灰度特征，一行一张。"""

    names: tuple[str, ...]
    bonus: np.ndarray           # 每张图标的加分
    mask: np.ndarray            # 哪些像素有内容
    values: np.ndarray          # 特征，没有内容的像素是 0
    squares: np.ndarray         # 特征的平方


@dataclass(frozen=True)
class _PatchBank:
    """一组同样大小的彩色图案，一行一张。"""

    names: tuple[str, ...]
    flags: tuple[bool, ...]     # 通用图案：是不是宠物；职业图案：是不是回响
    patches: np.ndarray         # 原图，n×高×宽×3
    unit: np.ndarray            # 每个通道减去均值、整体归一之后摊平


def _gray_bank(items) -> _GrayBank:
    names, features, masks = [], [], []
    for name, path in items:
        image = _read_icon(path)
        if image is not None:
            feature, mask = _feature(image)
            names.append(name)
            features.append(feature.ravel().astype(np.float64))
            masks.append(mask.ravel().astype(np.float64))
    mask = np.array(masks).reshape(len(names), 64 * 64)
    values = np.array(features).reshape(len(names), 64 * 64) * mask
    bonus = np.array([0.0 if name.isascii() else NAMED_BONUS for name in names])
    return _GrayBank(tuple(names), bonus, mask, values, values * values)


def _patch_bank(items) -> _PatchBank:
    names, flags, patches = [], [], []
    for name, flag, patch in items:
        names.append(name)
        flags.append(flag)
        patches.append(patch)
    stacked = np.array(patches, dtype=np.uint8)
    if not names:
        return _PatchBank((), (), stacked, np.zeros((0, 0)))
    count, height, width = stacked.shape[:3]
    unit = stacked.transpose(0, 3, 1, 2).reshape(count, 3, height * width).astype(np.float64)
    unit -= unit.mean(axis=2, keepdims=True)
    unit = unit.reshape(count, -1)
    unit /= np.linalg.norm(unit, axis=1, keepdims=True)
    return _PatchBank(tuple(names), tuple(flags), stacked, unit)


@lru_cache(maxsize=2)
def _class_bank(code: str) -> _GrayBank:
    """一个职业的图标特征。旧图标的标识是空字符串：它们胜出时这一格留空。"""
    active = skills.icons(code)
    items = list(active.items())
    if code == "NONAME":
        # 切到杀戮姿态后图标变成紫色，但还是原来的技能、键位和冷却
        stances = (skills.FOLDER / "classes/NONAME/stances").glob("NONAME_*_POWER.PNG")
        items.extend((base, path) for path in stances if (base := path.stem.removesuffix("_POWER")) in active)
    items.extend(("", path) for path in skills.excluded_icons(code))
    return _gray_bank(items)


@lru_cache(maxsize=1)
def _common_bank() -> _PatchBank:
    """宠物、药水、装备技能图标中央的图案，各准备几种大小。"""
    result = []
    for name, path in {**skills.PETS, **skills.POTIONS, **skills.EQUIPMENT}.items():
        source = _read_icon(path) if path.is_file() else None
        if source is None:
            continue
        pet = name in skills.PETS
        for size in ((34, 36, 38, 40) if pet else (38, 40, 42)):
            center = size // 2
            icon = cv2.resize(source, (size, size), interpolation=cv2.INTER_AREA)
            result.append((name, pet, icon[center - 9:center + 11, center - 13:center + 13]))
    return _patch_bank(result)


@lru_cache(maxsize=len(COLOR_CLASSES))
def _color_bank(code: str) -> _PatchBank:
    """要比颜色的职业：每个图标中间的一块彩色图案。

    艾莉强化后的图标算原来的技能；银河的红色图标是回响；旧图标的标识是空字符串。
    """
    patches = []
    sources = list(skills.icons(code).items())
    sources.extend(("", path) for path in skills.excluded_icons(code))
    for name, path in sources:
        variants = [path]
        if code == "KNIVES":
            variants.append(path.parent / "echo" / f"{name}_STACK.PNG")
        elif code == "DEVILISH":
            variants.append(path.parent / "empowered" / f"{name}_P.PNG")
        for source in variants:
            icon = _read_icon(source) if source.is_file() else None
            if icon is None:
                continue
            resized = cv2.resize(icon, (SLOT, SLOT), interpolation=cv2.INTER_AREA)
            echo = code == "KNIVES" and source != path
            patches.append((ECHO if echo else name, echo, resized[9:28, 6:34]))
    return _patch_bank(patches)


# ---------------------------------------------------------------- 一格的匹配

def has_icon(tile: np.ndarray) -> bool:
    """格子里有没有图标。空格子的中间又暗又灰。"""
    if tile.shape[:2] != (SLOT, SLOT):
        return False
    hsv = cv2.cvtColor(tile[6:30, 6:38], cv2.COLOR_BGR2HSV)        # 避开四角的水印
    return not (float(hsv[:, :, 2].mean()) < EMPTY_V_MAX and float(hsv[:, :, 1].mean()) < EMPTY_S_MAX - 10)


def _shifted(tile: np.ndarray, dx: int, dy: int) -> np.ndarray | None:
    """把格子平移几个像素，露出来的边用原来的边缘补。"""
    if dx == 0 and dy == 0:
        return tile
    pad = 4
    big = cv2.copyMakeBorder(tile, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    moved = big[pad + dy:pad + dy + tile.shape[0], pad + dx:pad + dx + tile.shape[1]]
    return moved if moved.shape == tile.shape else None


def _score(tile: np.ndarray, bank: _GrayBank) -> tuple[float, str]:
    """一个位置上最像的图标和分数：只在两边都有内容的像素上算相关系数。"""
    feature, mask = _feature(tile)
    if not mask.any() or not bank.names:
        return 0.0, ""
    here = mask.ravel().astype(np.float64)
    value = feature.ravel().astype(np.float64) * here
    count = bank.mask @ here                                # 每张图标和这一格共有多少像素
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_a, mean_b = (bank.mask @ value) / count, (bank.values @ here) / count
        std_a = np.sqrt(np.maximum((bank.mask @ (value * value)) / count - mean_a * mean_a, 0))
        std_b = np.sqrt(np.maximum((bank.squares @ here) / count - mean_b * mean_b, 0))
        scores = ((bank.values @ value) / count - mean_a * mean_b) / ((std_a + 1e-6) * (std_b + 1e-6)) + bank.bonus
    scores[count < 150] = 0.0
    best = int(np.argmax(scores))
    return (float(scores[best]), bank.names[best]) if scores[best] > 0 else (0.0, "")


def _best_positions(area: np.ndarray, bank: _PatchBank):
    """每张图案在这块区域里最像的位置：(分数, x, y) 三个数组。

    算的是和 `cv2.matchTemplate(..., TM_CCOEFF_NORMED)` 同一个量，只是所有图案一起算。
    """
    height, width = bank.patches.shape[1:3]
    windows = np.lib.stride_tricks.sliding_window_view(area, (height, width), axis=(0, 1))
    rows, cols = windows.shape[:2]
    flat = windows.reshape(rows * cols, 3, height * width).astype(np.float64)
    flat -= flat.mean(axis=2, keepdims=True)
    flat = flat.reshape(rows * cols, -1)
    norm = np.linalg.norm(flat, axis=1)
    norm[norm == 0] = 1.0                                   # 纯色的一块：分数是 0，和谁都不像
    scores = np.clip((flat @ bank.unit.T) / norm[:, None], -1.0, 1.0)
    at = scores.argmax(axis=0)
    return scores[at, np.arange(len(at))], at % cols, at // cols


def _match_gray(tile: np.ndarray, templates: _GrayBank) -> tuple[str, float] | None:
    """按灰度特征认一格。"""
    def best_of(shifts):
        best = (0.0, "")
        for dx, dy in shifts:
            moved = _shifted(tile, dx, dy)
            if moved is not None:
                found = _score(moved, templates)
                if found[0] > best[0]:
                    best = found
        return best

    best = best_of([(0, 0), (MATCH_SHIFT, 0), (-MATCH_SHIFT, 0)])
    if best[0] < 0.7:
        fine = best_of([(MATCH_SHIFT + dx, dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))])
        if fine[0] > best[0]:
            best = fine
    if not best[1] or best[0] < MIN_SCORE:
        return None
    return best[1], round(best[0], 3)


def match_common(tile: np.ndarray) -> tuple[str, float] | None:
    """这一格是不是宠物、药水或装备技能。分不清是哪一个时返回 None。"""
    area = tile[8:34, 3:37]                     # 图案可以左右偏 4 像素、上下偏 3 像素
    bank = _common_bank()
    scores: dict[str, float] = {}
    for corr, x, y, name, pet, patch in zip(*_best_positions(area, bank), bank.names, bank.flags, bank.patches):
        corr = float(corr)
        if corr < (0.66 if pet else 0.74):
            continue
        diff = cv2.absdiff(np.ascontiguousarray(area[y:y + 20, x:x + 26]), patch)
        if diff.mean() > 38:
            continue
        # 金色和绿色的药瓶外形完全相同，靠下半部的颜色区分
        if not pet and diff[10:19, 3:16].mean() > 36:
            continue
        scores[name] = max(scores.get(name, 0), corr - float(diff.mean()) / 500)
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    name, score = ranked[0]
    if len(ranked) > 1 and score - ranked[1][1] < 0.04:
        return None
    return name, round(score, 3)


def _match_color(tile: np.ndarray, code: str) -> tuple[str, float, bool] | None:
    """按彩色图案认一格。返回 (技能标识, 分数, 是不是亮着的回响)。"""
    area = tile[5:32, 2:38]
    bank = _color_bank(code)
    scores: dict[tuple[str, bool], float] = {}
    for score, x, y, name, echo, patch in zip(*_best_positions(area, bank), bank.names, bank.flags, bank.patches):
        score = float(score)
        if code == "KNIVES" and score > 0.60:
            # 原技能和红色的回响图标轮廓接近，用实际的色差区分。变灰的回响只用来定位，不算亮着。
            crop = area[y:y + patch.shape[0], x:x + patch.shape[1]]
            if echo and crop[:, :, 2].mean() < patch[:, :, 2].mean() * 0.70:
                continue
            if echo or name != ECHO:
                score -= float(cv2.absdiff(np.ascontiguousarray(crop), patch).mean()) / 400
        scores[(name, echo)] = max(score, scores.get((name, echo), 0))
    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    if not ranked or ranked[0][1] < 0.66:
        return None
    (name, echo), score = ranked[0]
    if not name:
        return None
    if len(ranked) > 1 and score - ranked[1][1] < (0.02 if code == "KNIVES" else 0.04):
        return None
    if name != ECHO and not has_icon(tile):
        return None
    return name, round(score, 3), echo


def echo_ready(tile: np.ndarray) -> bool:
    """这一格是不是亮着的回响（银河）。"""
    if tile.shape[:2] != (SLOT, SLOT) or not has_icon(tile):
        return False
    match = _match_color(tile, "KNIVES")
    return bool(match and match[2])


# ---------------------------------------------------------------- 整条技能栏

@lru_cache(maxsize=None)
def _witch_template() -> np.ndarray | None:
    path = skills.icons("WITCH").get(_WITCH_GRAY)
    icon = _read_icon(path) if path else None
    if icon is None:
        return None
    return cv2.cvtColor(cv2.resize(icon, (SLOT, SLOT), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)[7:-7, 7:-7]


def _recover_witch_gray(bar: dict[str, list[Slot]], frame: np.ndarray) -> None:
    """蕾比雅的灰色图标会被当成空格。整条栏里没认出它、又正好只有一格像它时，补认这一格。"""
    target = _witch_template()
    matches = []
    for slot in bar["top"] + bar["bottom"]:
        if slot.name == _WITCH_GRAY:
            return
        if slot.name:
            continue
        tile = crop_slot(frame, slot.col, slot.row == "top")
        if target is None or tile.shape[:2] != (SLOT, SLOT):
            continue
        similar = cv2.minMaxLoc(cv2.matchTemplate(cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY), target,
                                                  cv2.TM_CCOEFF_NORMED))[1]
        if similar >= 0.80:
            hit = _match_gray(tile, _class_bank("WITCH"))
            if hit and hit[0] == _WITCH_GRAY and hit[1] >= 0.60:
                matches.append((slot, hit))
    if len(matches) == 1:
        slot, (slot.name, slot.score) = matches[0][0], matches[0][1]


def _keep_best_of_each(bar: dict[str, list[Slot]]) -> None:
    """哲秀：无关的图案偶尔会被认成另一格已有的技能。同一个技能只留分数最高的那一格。"""
    best: dict[str, Slot] = {}
    for slot in bar["top"] + bar["bottom"]:
        if not slot.name or not slot.name.startswith("NONAME_"):
            continue
        other = best.get(slot.name)
        if other is None or slot.score > other.score:
            best[slot.name] = slot
        else:
            other = slot
        if other is not None:
            other.name, other.score = None, 0.0


def recognize(frame: np.ndarray, code: str, layout: Layout = Layout()) -> dict[str, list[Slot]]:
    """认整条技能栏。返回 {"top": [...], "bottom": [...]}，每排按格子从左到右。空格和认不出的格子没有技能标识。"""
    frame = normalize(frame)
    color = code in COLOR_CLASSES
    templates = _color_bank(code) if color else _class_bank(code)
    bar: dict[str, list[Slot]] = {"top": [], "bottom": []}
    for top, keys in ((True, layout.top), (False, layout.bottom)):
        row = "top" if top else "bottom"
        for col, key in enumerate(keys):
            slot = Slot(row, col, key)
            tile = crop_slot(frame, col, top)
            if templates.names and tile.shape[:2] == (SLOT, SLOT):
                # 白发的宠物颜色很淡，会被空格判定挡掉，所以先比通用图案
                found = match_common(tile)
                if not found and color:
                    match = _match_color(tile, code)
                    if match:
                        found = match[:2]
                        if match[0] == ECHO:
                            slot.ready = match[2] and has_icon(tile)
                elif not found and has_icon(tile):
                    found = _match_gray(tile, templates)
                if found:
                    slot.name, slot.score = found
            bar[row].append(slot)
    if code == "WITCH":
        _recover_witch_gray(bar, frame)
    if code == "NONAME":
        _keep_best_of_each(bar)
    return bar


def brightness(frame: np.ndarray, layout: Layout = Layout()) -> dict[str, list[float]]:
    """每一格内容区的平均亮度。冷却中的格子明显变暗，战斗时拿它和可用时的亮度比。`frame` 是 1280×720。"""
    def one(col: int, top: bool) -> float:
        tile = crop_slot(frame, col, top)
        if tile.size == 0:
            return 0.0
        inner = tile[4:SLOT - 8, 4:SLOT - 4]            # 去掉边框和底部的等级字
        return round(float(cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)[:, :, 2].mean()), 1)

    return {"top": [one(col, True) for col in range(len(layout.top))],
            "bottom": [one(col, False) for col in range(len(layout.bottom))]}


def _shift_mark(frame) -> tuple[float, float]:
    """技能栏左边的 SHIFT 标记：(像不像, 明暗对比是正常时的几倍)。"""
    label = template("ui/skillbar_shift.png")
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or not frame.size or label is None:
        return 0.0, 0.0
    area = normalize(frame)[620:660, 500:580, :3]
    _low, score, _where, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, label, cv2.TM_CCOEFF_NORMED))
    return score, float(area[y:y + label.shape[0], x:x + label.shape[1]].std() / label.std())


def shift_visible(frame) -> bool:
    """技能栏左边的 SHIFT 标记在不在。它在就说明技能栏画出来了。"""
    return _really(frame, _shift_mark(frame)[0])


def _really(frame, score: float) -> bool:
    return score >= SHIFT_SURE or score >= SHIFT_LIKELY and page(frame) is not None


def lit(frame) -> bool:
    """技能栏是不是正常亮度。淡入淡出、被界面压暗的时候图标认不全，不能拿来下结论。"""
    score, contrast = _shift_mark(frame)
    return contrast >= LIT_MIN and _really(frame, score)


@lru_cache(maxsize=None)
def _page_label(letter: str) -> tuple[np.ndarray, np.ndarray] | None:
    """「A槽」「B槽」的字样，和哪些像素是字。"""
    image = read_image(DATA / f"ui/skillbar_page_{letter.lower()}.png", cv2.IMREAD_UNCHANGED)
    return None if image is None else (np.ascontiguousarray(image[..., :3]), cv2.merge([image[..., 3] // 255] * 3))


def page(frame) -> str | None:
    """技能栏现在翻在哪一页："A" 或 "B"。标签被挡住、认不准时返回 None。

    标签后面是透明的，所以只比字上的像素。哪一页放主要技能因人而异，这里不判断。
    """
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or not frame.size:
        return None
    area = np.ascontiguousarray(normalize(frame)[PAGE_AREA])
    scores = {}
    for letter in "AB":
        label = _page_label(letter)
        if label is not None:
            found = cv2.matchTemplate(area, label[0], cv2.TM_CCOEFF_NORMED, mask=label[1])
            scores[letter] = float(np.nan_to_num(found, nan=0.0, posinf=0.0, neginf=0.0).max())
    best = max(scores, key=scores.get, default=None)
    return best if best and scores[best] >= PAGE_MIN else None


def grey_skills(frame: np.ndarray, layout: Layout = Layout()) -> int:
    """有几格是变灰的技能（冷却中，或者角色现在不能出招）。`frame` 是 1280×720。

    变灰以后很多图标认不出来，看着像空格子；但技能格底部一直有「Lv.」字样，药水、宠物和空格子没有。
    """
    label = template("ui/skillbar_level.png", gray=True)
    count = 0
    for top, keys in ((True, layout.top), (False, layout.bottom)):
        for col in range(len(keys)):
            tile = crop_slot(frame, col, top)
            if label is None or tile.shape[:2] != (SLOT, SLOT):
                continue
            middle = tile[6:30, 6:38, :3]
            if float((middle.max(axis=2) - middle.min(axis=2)).mean()) >= GREY_MAX:
                continue
            text = cv2.cvtColor(np.ascontiguousarray(tile[24:40, 3:22, :3]), cv2.COLOR_BGR2GRAY)
            count += cv2.minMaxLoc(cv2.matchTemplate(text, label, cv2.TM_CCOEFF_NORMED))[1] >= LEVEL_MIN
    return count


# ---------------------------------------------------------------- 给人看的结果

@dataclass(frozen=True)
class BarSeen:
    """从游戏里读到的技能栏。格子写成 (哪一排, 第几格)。"""

    role: str
    tiles: dict             # 每一格的截图
    found: dict             # 认出来的：格子 → 技能
    unknown: frozenset      # 有图标但是认不出的
    on_screen: bool         # 画面上有没有技能栏


def read_bar(frame, role: str) -> BarSeen:
    """按一个职业认一遍技能栏，每格是什么、哪些认不出。"""
    picture = normalize(frame)
    slots = [slot for row in recognize(picture, CLASS_BY_NAME[role]).values() for slot in row]
    tiles = {(slot.row, slot.col): crop_slot(picture, slot.col, slot.row == "top") for slot in slots}
    found = {(slot.row, slot.col): slot.name for slot in slots if slot.name}
    return BarSeen(role, tiles, found, frozenset(where for where, tile in tiles.items() if where not in found and has_icon(tile)), shift_visible(picture))
