"""通关奖励的识别：选中一个节点后，右边「通关奖励」第一格里是什么。

奖励的图标就显示在界面上，不用把鼠标悬停上去。奖励只出现在第一格（旧项目实测）。

两套图标，先准后糙，顺序和旧项目一样：

1. 图标包（`data/rewards/catalog/`）：人工扣好的 49 个干净图标，六种门色都有，文件名是
   「门色_名字」。游戏里的格子带边框、偏暗，所以把格子四周按比例切掉一圈（10%~26% 试五档）
   再比；两边都转灰度并做均值方差归一，亮度不影响；模板四周补 10 像素，容许位置有偏差。
   实测跨分辨率、跨亮度都在 0.8~0.96。只在节点颜色那一档里找：颜色是单独认出来的，同一档
   里不会出现别档的奖励，这样「觉醒机制自选箱 Lv.1 / Lv.20」这类长得一样的不会互相串。
2. 游戏里采集的格子截图（`data/rewards/captured/`）：和运行时是同一套界面渲染，分数接近
   1.0，但只有十几个。里面混着两批：早期以鼠标为中心裁的 60×60，后来按格子位置裁的 51×51，
   所以认的时候给整帧，每张模板按自己的尺寸去裁。直接给裁好的图会因为框的大小不同而错位
   （实测掉到 0.27）。

两套都认不出来就当作不知道。筛选的规则是「认不出就放行」（库里缺东西时，认不出就不打会
白白少拿资源）。

和旧项目不同的两处。

一是空的格子。拿一张没有图案的图（纯色）去比，OpenCV 的相关系数不管和谁比都给满分 1.0。旧
项目没有防这个：格子是空的、中间一片纯色时，会被当成那一档里排第一个的奖励，而且是满分。
这里把没有图案的图直接算作认不出。

二是第三路。旧项目在两套都认不出时，还会拿客户端解包的 779 张图标（79 MB）再比
一遍，认出来的是资源代号（如 HQ_1001_CHIP）。筛选清单里用的是中文名，资源代号永远对不上，
结果反而把这个节点当成「奖励不在勾选范围内」筛掉，和「认不出就放行」的本意相反。旧项目
自己的注释也说这一路基本认不出来。这里不带入这一路和那 79 MB 图标。

奖励清单（`data/rewards/tiers.json`）是旧项目采集出来的：每种门色有哪些奖励、数量多少。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from anna.images import read_image
from anna.vision import gate
from anna.vision.templates import DATA

CATALOG_FOLDER = DATA / "rewards/catalog"
CAPTURED_FOLDER = DATA / "rewards/captured"
TIERS = DATA / "rewards/tiers.json"

CATALOG_SIZE = 64
CATALOG_PAD = 10
#: 游戏里的格子四周切掉多少再比
CATALOG_TRIMS = (0.10, 0.14, 0.18, 0.22, 0.26)
CATALOG_MIN_SCORE = 0.78
#: 灰度的起伏不到这么多，就是没有图案（空格子）
FLAT_STD = 1.0
CAPTURED_SIZE = 48
CAPTURED_MIN_SCORE = 0.72


# ---------------------------------------------------------------- 图标包

def _opaque(image: np.ndarray | None) -> np.ndarray | None:
    """带透明度的图铺到深色底上。"""
    if image is None:
        return None
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[..., 3:4].astype(np.float32) / 255.0
        return (image[..., :3].astype(np.float32) * alpha + 20 * (1 - alpha)).astype(np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


def _trim(image: np.ndarray, fraction: float) -> np.ndarray:
    """四周各切掉一圈。切完太小就不切。"""
    height, width = image.shape[:2]
    dy, dx = int(height * fraction), int(width * fraction)
    if height - 2 * dy < 10 or width - 2 * dx < 10:
        return image
    return image[dy:height - dy, dx:width - dx]


def _feature(image: np.ndarray) -> np.ndarray | None:
    """比较用的样子：缩到 64×64、灰度、均值方差归一、轻微模糊。没有图案的图返回 None。"""
    small = cv2.resize(image, (CATALOG_SIZE, CATALOG_SIZE), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if gray.std() < FLAT_STD:
        return None
    return cv2.GaussianBlur((gray - gray.mean()) / (gray.std() + 1e-6), (3, 3), 0)


class Catalog:
    """图标包。"""

    def __init__(self, folder: Path | str = CATALOG_FOLDER):
        #: (名字, 门色, 四周补过边的特征)
        self.icons: list[tuple[str, str, np.ndarray]] = []
        folder = Path(folder)
        for path in sorted(folder.glob("*.png")) if folder.is_dir() else ():
            image = _opaque(read_image(path, cv2.IMREAD_UNCHANGED))
            if image is None or image.size == 0:
                continue
            color, _sep, name = path.stem.partition("_")
            if color == "red" and name == "灿烂超能纤维":
                continue                        # 这个奖励已经挪到黄门，旧文件可能还留在磁盘上
            feature = _feature(image)
            if feature is None:
                continue
            pad = CATALOG_PAD
            padded = cv2.copyMakeBorder(feature, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
            self.icons.append((name.removesuffix("(Lv.95-100)"), color, padded))

    def best(self, crop, min_score: float = 0.0, color: str | None = None) -> tuple[str | None, float]:
        """拿游戏里的一格去认，返回 (名字, 分数)。给了门色就只在那一档里找；那一档没有图标时在全部里找。

        没法比的时候（没有图、没有图标、格子里没有图案）返回 (None, 0.0)。
        """
        if crop is None:
            return None, 0.0
        pool = [icon for icon in self.icons if icon[1] == color] if color else []
        pool = pool or self.icons
        crop = _opaque(crop)
        best_score, best_name = 0.0, None
        compared = False
        for fraction in CATALOG_TRIMS:
            feature = _feature(_trim(crop, fraction))
            if feature is None:
                continue
            for name, _color, padded in pool:
                score = float(cv2.matchTemplate(padded, feature, cv2.TM_CCOEFF_NORMED).max())
                if not compared or score > best_score:
                    best_score, best_name, compared = score, name, True
        return (best_name if compared and best_score >= min_score else None), best_score


# ---------------------------------------------------------------- 采集的格子图

#: 名字前面常粘上的杂字（提示框左边有个箭头或竖条，会被读成「前」「|」之类）
_LEAD_NOISE = "前丨|、·:： "
#: 界面上的字，不是道具名
_UI_WORDS = {"触发器", "装备宠物", "菜单", "快速更换", "保养", "领取奖励", "通关奖励",
             "刷新", "开始战斗", "操作员变更", "固定单人", "推荐综合战斗力"}


def clean_name(text: str) -> str | None:
    """把识别出来的一行字清洗成道具名；不像道具名返回 None。"""
    if not text:
        return None
    name = text.strip().lstrip(_LEAD_NOISE)
    # 提示框上方的「当前超能装备等级280」会连进来，名字变成「当前原始芯片」
    for prefix in ("当前", "丨", "|", "I", "，", ",", "、", "。", ":"):
        while name.startswith(prefix):
            name = name[len(prefix):].lstrip(_LEAD_NOISE)
    # 去掉「×30」「x300」这样的数量
    for separator in ("×", "x", "X"):
        if separator in name:
            head = name.split(separator, 1)[0]
            if head.strip():
                name = head.strip()
            break
    # 去掉末尾粘上的 2~4 位数字（旁边的「装备等级280」）。名字里带 Lv 的不动。
    if "Lv" not in name and "lv" not in name:
        name = re.sub(r"(?<=[\u4e00-\u9fff])\d{2,4}$", "", name).strip()
    name = re.sub(r"[（(][^）)]*[）)]\s*$", "", name).strip()
    if not name or name in _UI_WORDS:
        return None
    if sum(1 for char in name if "\u4e00" <= char <= "\u9fff") < 2:
        return None
    return name


def _bare(name: str) -> str:
    """比较名字用：只留汉字、字母和数字。存成文件名时标点被去掉了，两边都这样处理才对得上。"""
    return "".join(char for char in (name or "") if char.isalnum() or "\u4e00" <= char <= "\u9fff").lower()


@dataclass(frozen=True)
class Captured:
    name: str
    color: str
    patch: np.ndarray           # 缩到 48×48、轻微模糊
    width: int                  # 原始截图的大小
    height: int


class Library:
    """游戏里采集的奖励格截图。只载入奖励清单里有、并且找得到截图的那些。"""

    def __init__(self, folder: Path | str = CAPTURED_FOLDER, tiers: Path | str = TIERS):
        self.items: list[Captured] = []
        folder = Path(folder)
        if not folder.is_dir():
            return
        files = {path.stem: path for path in folder.glob("*.png")}
        seen: set[tuple[str, str]] = set()
        for color, entries in load_tiers(tiers).items():
            for entry in entries:
                name = entry.get("name")
                if not name or (color, name) in seen:
                    continue
                path = self._file_for(files, color, name)
                image = read_image(path) if path else None
                if image is None or image.size == 0:
                    continue
                seen.add((color, name))
                small = cv2.resize(image, (CAPTURED_SIZE, CAPTURED_SIZE), interpolation=cv2.INTER_AREA)
                self.items.append(Captured(name, color, cv2.GaussianBlur(small, (3, 3), 0), image.shape[1], image.shape[0]))

    @staticmethod
    def _file_for(files: dict[str, Path], color: str, name: str) -> Path | None:
        """清单里的一个奖励对应哪张截图：先按「门色_名字」找，再按清洗后的名字找。

        清单里还记着一个截图文件名，但它带扩展名，旧项目拿它去和不带扩展名的文件名比，从来
        对不上，所以实际起作用的只有下面这两步。这里保持一样。
        """
        if f"{color}_{name}" in files:
            return files[f"{color}_{name}"]
        wanted = _bare(name)
        for stem, path in files.items():
            file_color, _sep, raw = stem.partition("_")
            if file_color == color and _bare(clean_name(raw) or raw) == wanted:
                return path
        return None

    def names(self) -> list[str]:
        """库里有哪些奖励，不重复。"""
        return list(dict.fromkeys(item.name for item in self.items))

    def identify_at(self, frame, cx: int, cy: int, min_score: float = CAPTURED_MIN_SCORE) -> tuple[str | None, float]:
        """以 (cx, cy) 为中心，在整帧上认一个奖励格。每张模板按自己的尺寸裁。"""
        if frame is None or not self.items:
            return None, 0.0
        frame_height, frame_width = frame.shape[:2]
        best_name, best = None, -1.0
        for item in self.items:
            x0, y0 = int(cx - item.width // 2), int(cy - item.height // 2)
            if x0 < 0 or y0 < 0 or x0 + item.width > frame_width or y0 + item.height > frame_height:
                continue
            score = self._score(frame[y0:y0 + item.height, x0:x0 + item.width], item)
            if score > best:
                best_name, best = item.name, score
        return (best_name if best >= min_score else None), best

    @staticmethod
    def _score(slot: np.ndarray, item: Captured) -> float:
        """把裁下来的格子缩到和模板同一个比例再比，四周留一点平移的余量。"""
        scale = CAPTURED_SIZE / float(item.width)
        probe = cv2.resize(slot, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        pad = max(3, int(round(6 * scale)))
        probe = cv2.GaussianBlur(cv2.copyMakeBorder(probe, pad, pad, pad, pad, cv2.BORDER_REPLICATE), (3, 3), 0)
        if probe.shape[0] < item.patch.shape[0] or probe.shape[1] < item.patch.shape[1]:
            return -1.0
        return float(cv2.matchTemplate(probe, item.patch, cv2.TM_CCOEFF_NORMED).max())


# ---------------------------------------------------------------- 奖励清单

def load_tiers(path: Path | str = TIERS) -> dict[str, list[dict]]:
    """读奖励清单：门色 → [{name, qty, ...}]。读不了就是空的。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {color: [entry for entry in entries if isinstance(entry, dict)]
            for color, entries in data.items() if not color.startswith("_") and isinstance(entries, list)}


def short_name(name: str, tiers: dict[str, list[dict]]) -> str:
    """图标的名字 → 清单里的名字：`yellow_当前宠物核心级` → `宠物核心`。

    图标包的文件名是「门色_名字」，游戏里截图的名字末尾多一个「级」、前面可能多一个「当前」。
    """
    short = str(name or "").strip()
    for color in gate.COLORS:
        if short.startswith(color + "_"):
            short = short[len(color) + 1:]
            break
    short = short.removesuffix("级")
    known = {str(entry.get("name") or "").strip() for entries in tiers.values() for entry in entries} - {""}
    if short not in known and short.startswith("当前") and short[2:] in known:
        return short[2:]
    return short or "?"


def quantity(name: str, color: str, tiers: dict[str, list[dict]]) -> int | None:
    """清单里这个奖励一次给多少。没给门色就在所有门色里找第一个。查不到返回 None。"""
    for key, entries in tiers.items():
        if color and key != color:
            continue
        for entry in entries:
            if str(entry.get("name") or "") == name:
                amount = entry.get("qty")
                return int(amount) if isinstance(amount, (int, float)) else None
    return None


def claim_record(raw_name: str, color: str = "", tiers: dict[str, list[dict]] | None = None) -> dict:
    """认出来的图标名 → 一条领奖记录：门色、清单里的名字、数量。"""
    tiers = shared_tiers() if tiers is None else tiers
    color = str(color or "")
    if not color:
        color = next((code for code in gate.COLORS if str(raw_name or "").startswith(code + "_")), "")
    name = short_name(raw_name, tiers) if raw_name else ""
    return {"color": color, "reward": name, "qty": quantity(name, color, tiers)}


# ---------------------------------------------------------------- 读一个节点的奖励

@lru_cache(maxsize=1)
def shared_catalog() -> Catalog:
    return Catalog()


@lru_cache(maxsize=1)
def shared_library() -> Library:
    return Library()


@lru_cache(maxsize=1)
def shared_tiers() -> dict[str, list[dict]]:
    return load_tiers()


def read(frame, geom: gate.Geom | None = None, color: str | None = None,
         catalog: Catalog | None = None, library: Library | None = None) -> list[str]:
    """当前选中的节点给什么奖励。认不出来是空列表。

    `color` 是这个节点的门色；`geom` 是奖励区的位置，不给就现找。
    """
    frame = gate.to_bgr(frame)
    if frame is None:
        return []
    geom = geom or gate.locate_reward_panel(frame)
    if geom is None:
        return []
    x, y = geom.point((gate.CANON_SLOT0[0] + gate.SLOT_W / 2.0, gate.CANON_SLOT0[1] + gate.SLOT_H / 2.0))
    slot = frame[y - 30:y + 30, x - 30:x + 30]
    if not slot.size:
        return []
    name, _score = (catalog or shared_catalog()).best(slot, CATALOG_MIN_SCORE, color)
    if not name:
        name, _score = (library or shared_library()).identify_at(frame, x, y)
    return [name] if name else []
