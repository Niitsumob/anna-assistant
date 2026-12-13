"""奖励图标识别器：能跨「游戏内截图 / 视频截图 / 网图」认同一个图标。

## 为什么需要（2026-12-12 实测过程）

同一个道具，游戏里那格和国际服视频里的图，肉眼一模一样，但：
- 游戏内那格外面有一圈 **UI 边框**
- 视频/网图压过一遍，**更亮更糊**
- 两者**尺寸和裁切**都不同

直接比只有 0.58。加上三步之后到 **0.943**：

1. **按比例去掉四周边框**（游戏内 0.22、参考图 0.16 —— 对不齐时扫一遍取最好）
2. 统一缩放到 64×64
3. **灰度 + 均值方差归一**（对亮度和对比度的线性变化免疫）
4. 平移搜索（允许 ±10px 错位）

## 用法

    from reward_match import IconMatcher
    m = IconMatcher()
    name, score = m.best_of(crop)          # 在一堆模板里找最像的
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
ICON_DIR = WORKSPACE / "poc" / "assets" / "reward_icons"

#: 去边框比例候选（游戏内那格边框更宽）
FRAME_FRACS = (0.10, 0.14, 0.18, 0.22, 0.26)
SIZE = 64
PAD = 10


def imread(path):
    try:
        d = np.fromfile(str(path), np.uint8)
        return None if d.size == 0 else cv2.imdecode(d, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def strip_frame(img, frac: float):
    h, w = img.shape[:2]
    dy, dx = int(h * frac), int(w * frac)
    if h - 2 * dy < 8 or w - 2 * dx < 8:
        return img
    return img[dy:h - dy, dx:w - dx]


def gnorm(img, size: int = SIZE) -> np.ndarray:
    """统一尺寸 + 灰度 + 均值方差归一 + 轻微模糊。"""
    small = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    return cv2.GaussianBlur(g, (3, 3), 0)


@dataclass
class Template:
    name: str
    color: str
    feat: np.ndarray


class IconMatcher:
    """把一张图标跟一堆模板比，返回最像的那个。"""

    def __init__(self, icon_dir: Path | str | None = None):
        self.dir = Path(icon_dir) if icon_dir else ICON_DIR
        self.templates: list[Template] = []
        self._load()

    def _load(self) -> None:
        if not self.dir.exists():
            return
        for p in sorted(self.dir.glob("*.png")):
            img = imread(p)
            if img is None:
                continue
            color, _, name = p.stem.partition("_")
            self.templates.append(Template(name, color, gnorm(strip_frame(img, 0.18))))

    def match_one(self, crop, tmpl: Template, frac: float) -> float:
        feat = gnorm(strip_frame(crop, frac))
        big = cv2.copyMakeBorder(tmpl.feat, PAD, PAD, PAD, PAD, cv2.BORDER_REPLICATE)
        return float(cv2.matchTemplate(big, feat, cv2.TM_CCOEFF_NORMED).max())

    def best_of(self, crop, min_score: float = 0.75):
        """在一堆模板里找最像的；返回 (名字, 分数)。"""
        if crop is None or not self.templates:
            return None, 0.0
        best_name, best = None, -1.0
        for t in self.templates:
            # 边框比例扫一遍取最好（不同来源边框宽度不一样）
            score = max(self.match_one(crop, t, f) for f in FRAME_FRACS)
            if score > best:
                best_name, best = t.name, score
        return (best_name if best >= min_score else None), best
