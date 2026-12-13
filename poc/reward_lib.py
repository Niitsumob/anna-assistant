"""奖励图标库：把「采集到的格子截图」当模板，运行时直接认。

## 为什么这样做（用户 2026-12-12 指出）

容器右边「通关奖励」本来就显示了图标，不需要悬停。悬停只是为了**给每张图标起名字**
（OCR 读提示框），那是离线采集阶段一次性的工作。

采完之后，我们手里就有：
    `poc/reward_icons/blue_原始芯片.png`  ← 直接从游戏画面裁的格子图
运行时把同样位置的格子裁下来，跟这批图比 —— **同一套 UI 渲染、同样的尺寸**，
匹配分数比拿客户端素材去比高得多（实测客户端素材最高 0.63，这个能到 0.95+）。

## 用法

    from reward_lib import RewardLibrary
    lib = RewardLibrary()
    name, score = lib.identify(slot_bgr)     # slot_bgr 是格子截图
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
ICON_DIR = WORKSPACE / "poc" / "assets" / "reward_icons"
#: 采集脚本写出来的「颜色 → 奖励（含规范名和截图文件名）」
TIERS = WORKSPACE / "poc" / "wavegate_rewards_by_color.json"

sys.path.insert(0, str(WORKSPACE / "poc"))
try:
    from collect_rewards import clean_name
except Exception:  # noqa: BLE001   单独运行时兜底
    def clean_name(t):  # type: ignore
        return (t or "").strip() or None

#: 文件名形如 `blue_原始芯片.png` / `green_普通D重铸零件装备.png`
_NAME_RE = re.compile(r"^(blue|green|yellow|red|purple|rainbow)_(.+)$")


@dataclass
class RewardIcon:
    name: str
    color: str
    path: Path
    patch: np.ndarray      # 统一缩放后的 BGR 小图（SIZE×SIZE）
    src_w: int = 0         # 原始截图宽度（新旧采集尺寸不一样，缩放要按它算）
    src_h: int = 0


def _norm(name: str) -> str:
    """比较用的归一化：只留中文和字母数字（去掉冒号、空格等标点）。

    文件名保存时会过滤掉标点（`普通D重铸零件：装备` → `...零件装备`），
    所以两边都要归一化后才能对上。
    """
    return "".join(ch for ch in (name or "")
                   if ch.isalnum() or "\u4e00" <= ch <= "\u9fff").lower()


def _imread(path) -> np.ndarray | None:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        return img
    except Exception:  # noqa: BLE001
        return None


class RewardLibrary:
    """采集到的奖励图标库。

    数据来源是 `poc/wavegate_rewards_by_color.json`（采集脚本写的，里面有规范名字
    和对应截图文件名）。**不去改文件名、也不删文件** —— 采集时同一张图可能存了好几份
    不同名字的副本，这里按 JSON 的 `icon` 字段精确取，取不到就在目录里模糊找一个。
    """

    SIZE = 48          # 统一比对这个尺寸

    def __init__(self, icon_dir: Path | str | None = None,
                 tiers_path: Path | str | None = None):
        self.dir = Path(icon_dir) if icon_dir else ICON_DIR
        self.tiers_path = Path(tiers_path) if tiers_path else TIERS
        self.items: list[RewardIcon] = []
        self._by_stem = {}
        self._load()

    def _load(self) -> None:
        if not self.dir.exists():
            return
        for p in self.dir.glob("*.png"):
            self._by_stem[p.stem] = p

        try:
            data = json.loads(self.tiers_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}

        seen: set[tuple[str, str]] = set()
        for color, items in data.items():
            if color.startswith("_") or not isinstance(items, list):
                continue
            for it in items:
                name = it.get("name")
                if not name or (color, name) in seen:
                    continue
                path = self._find_icon(color, name, it.get("icon") or "")
                if path is None:
                    continue
                img = _imread(path)
                if img is None or img.size == 0:
                    continue
                seen.add((color, name))
                self.items.append(RewardIcon(name, color, path, self._prep(img),
                                             img.shape[1], img.shape[0]))

    def _find_icon(self, color: str, name: str, hint: str) -> Path | None:
        """按 JSON 里记的文件名找；找不到就按「颜色 + 清洗后的名字」找。

        文件名保存时会过滤掉标点（`普通D重铸零件：装备` → `...零件装备`），
        所以比较时两边都去掉标点再比。
        """
        if hint and hint in self._by_stem:
            return self._by_stem[hint]
        want = f"{color}_{name}"
        if want in self._by_stem:
            return self._by_stem[want]
        key = _norm(name)
        for stem, p in self._by_stem.items():
            c, _, raw = stem.partition("_")
            if c != color:
                continue
            if _norm(clean_name(raw) or raw) == key:
                return p
        return None

    def _prep(self, img) -> np.ndarray:
        """统一成 SIZE×SIZE 并轻微模糊（抹平数量角标/底框的细微差别）。"""
        small = cv2.resize(img, (self.SIZE, self.SIZE), interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(small, (3, 3), 0)

    def names(self) -> list[str]:
        seen, out = set(), []
        for it in self.items:
            if it.name not in seen:
                seen.add(it.name)
                out.append(it.name)
        return out

    def identify_at(self, frame, cx: int, cy: int, min_score: float = 0.72):
        """在整帧画面上，以 (cx, cy) 为中心认一个奖励格。

        为什么要给整帧而不是裁好的图：库里混着两批采集 —— 早期是「以鼠标为中心
        60×60」，后来改成「按槽位几何 51×51」。所以**每条模板按自己的尺寸裁**，
        两种都能用。直接给裁好的图会因为框大小不同而错位（实测掉到 0.27）。
        """
        if frame is None or not self.items:
            return None, 0.0
        h, w = frame.shape[:2]
        best_name, best = None, -1.0
        for it in self.items:
            cw = it.src_w or self.SIZE
            ch = it.src_h or self.SIZE
            x0, y0 = int(cx - cw // 2), int(cy - ch // 2)
            if x0 < 0 or y0 < 0 or x0 + cw > w or y0 + ch > h:
                continue
            slot = frame[y0:y0 + ch, x0:x0 + cw]
            name, score = self._match(slot, it)
            if score > best:
                best_name, best = name, score
        return (best_name if best >= min_score else None), best

    def _match(self, slot_bgr, it: "RewardIcon"):
        """把查询格缩放到这条模板的尺寸再比（留一点平移余量）。"""
        src_w = it.src_w or self.SIZE
        scale = self.SIZE / float(src_w)
        probe = cv2.resize(slot_bgr, None, fx=scale, fy=scale,
                           interpolation=cv2.INTER_AREA)
        pad = max(3, int(round(6 * scale)))
        probe = cv2.copyMakeBorder(probe, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        probe = cv2.GaussianBlur(probe, (3, 3), 0)
        if probe.shape[0] < it.patch.shape[0] or probe.shape[1] < it.patch.shape[1]:
            return it.name, -1.0
        score = float(cv2.matchTemplate(probe, it.patch,
                                        cv2.TM_CCOEFF_NORMED).max())
        return it.name, score

    def identify(self, slot_bgr, min_score: float = 0.72):
        """认一个已经裁好的奖励格（同尺寸的模板优先）。

        注意：如果库里有多种裁剪尺寸，用 `identify_at()` 更准（它会按尺寸重新裁）。
        """
        if slot_bgr is None or getattr(slot_bgr, "size", 0) == 0 or not self.items:
            return None, 0.0
        best_name, best = None, -1.0
        for it in self.items:
            name, score = self._match(slot_bgr, it)
            if score > best:
                best_name, best = name, score
        return (best_name if best >= min_score else None), best
