"""用「人工扣好的图标包」当模板库来识别游戏内奖励格。

用户 2026-12-12 提供了 `D:\\Downloads\\道具图标提取包.zip`：
49 个 34×34 的干净图标，按颜色分目录（01_蓝门…06_彩门），文件名是 `序号_名字x数量`。
这比从总图上自动切好太多（自动切的会带上名字文字）。

关系：
    图标包（干净、无边框）  ←→  游戏内格子（带 UI 边框、偏暗）

所以匹配要做的处理和之前验证过的一样：
- **查询侧**（游戏格子）：按比例去掉边框（扫 0.10~0.26 取最好）
- **模板侧**（图标包）：本身就是干净的，不用去边框
- 两边都转灰度 + 均值方差归一（对亮度免疫）+ 平移搜索
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
RAW_DIR = WORKSPACE / "poc" / "assets" / "catalog_icons_new"
CLEAN_DIR = WORKSPACE / "poc" / "assets" / "catalog_icons"     # 符号化后的统一命名

#: 目录名 → 颜色代码
COLOR_DIRS = {"蓝门": "blue", "绿门": "green", "黄门": "yellow",
              "橙门": "red", "紫门": "purple", "彩门": "rainbow"}

#: 文件名 `01_原始芯片箱x10.png` / `03_普通D重铸零件_时装x1.png`
NAME_RE = re.compile(r"^\d+_(?P<name>.+?)(?:\s*[xX×]\s*(?P<qty>\d+))?$")

SIZE = 64
PAD = 10
QUERY_FRACS = (0.10, 0.14, 0.18, 0.22, 0.26)


def imread(path):
    try:
        d = np.fromfile(str(path), np.uint8)
        return None if d.size == 0 else cv2.imdecode(d, cv2.IMREAD_UNCHANGED)
    except Exception:  # noqa: BLE001
        return None


def to_bgr(img):
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        # 有透明通道就把它贴到黑底上（图标包可能是透明底）
        alpha = img[..., 3:4].astype(np.float32) / 255.0
        rgb = img[..., :3].astype(np.float32)
        return (rgb * alpha + 20 * (1 - alpha)).astype(np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img


def strip_frame(img, frac: float):
    h, w = img.shape[:2]
    dy, dx = int(h * frac), int(w * frac)
    if h - 2 * dy < 10 or w - 2 * dx < 10:
        return img
    return img[dy:h - dy, dx:w - dx]


def gnorm(img, size: int = SIZE) -> np.ndarray:
    small = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    return cv2.GaussianBlur(g, (3, 3), 0)


def normalize_package(src: Path = RAW_DIR, dst: Path = CLEAN_DIR) -> int:
    """把用户提供的图标包整理成 `catalog_icons/<颜色>_<名字>.png`。"""
    if not src.exists():
        return 0
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for folder in sorted(src.iterdir()):
        if not folder.is_dir():
            continue
        color = None
        for key, code in COLOR_DIRS.items():
            if key in folder.name:
                color = code
                break
        if color is None:
            continue
        for f in sorted(folder.glob("*.png")):
            m = NAME_RE.match(f.stem)
            if not m:
                continue
            name = m.group("name").replace("_", "：")
            tier = "yellow" if name == "灿烂超能纤维" and m.group("qty") == "30" else color
            target = dst / f"{tier}_{name}.png"
            shutil.copyfile(f, target)
            n += 1
    return n


@dataclass
class CatalogTmpl:
    name: str
    color: str
    feat: np.ndarray


class CatalogMatcher:
    """图标包模板库。"""

    def __init__(self, icon_dir: Path | str | None = None):
        self.dir = Path(icon_dir) if icon_dir else CLEAN_DIR
        self.templates: list[CatalogTmpl] = []
        self._load()

    def _load(self) -> None:
        if not self.dir.exists():
            return
        for p in sorted(self.dir.glob("*.png")):
            img = to_bgr(imread(p))
            if img is None or img.size == 0:
                continue
            color, _, name = p.stem.partition("_")
            # 增量更新可能残留旧橙门模板，不能再作为橙门候选。
            if color == "red" and name == "灿烂超能纤维":
                continue
            name = name.removesuffix("(Lv.95-100)")
            # 图标包是干净的，不需要去边框
            self.templates.append(CatalogTmpl(name, color, gnorm(img)))

    def best_of(self, crop, min_score: float = 0.0, color: str | None = None):
        """拿游戏里的一格（带边框）去认；返回 (名字, 分数)。

        `color` 给了就**只在同颜色的模板里找** —— 颜色是单独识别出来的，
        而且同一个颜色档里不会出现别档的奖励，所以这样能直接消掉
        「觉醒机制自选箱 Lv.1 / Lv.20 互相串」这类问题（用户 2026-12-12 指出的）。
        """
        if crop is None or not self.templates:
            return None, 0.0
        pool = [t for t in self.templates if t.color == color] if color else []
        if not pool:
            pool = self.templates
        best = (-1.0, None, None)
        for frac in QUERY_FRACS:
            feat = gnorm(strip_frame(to_bgr(crop), frac))
            for t in pool:
                big = cv2.copyMakeBorder(t.feat, PAD, PAD, PAD, PAD,
                                         cv2.BORDER_REPLICATE)
                s = float(cv2.matchTemplate(big, feat, cv2.TM_CCOEFF_NORMED).max())
                if s > best[0]:
                    best = (s, t.name, t.color)
        score, name, _color = best
        return (name if score >= min_score else None), score
