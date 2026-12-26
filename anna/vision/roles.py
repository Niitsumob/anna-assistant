"""认角色：把副本状态面板里一行的头像和头像模板比。

为什么用面板里的头像（旧项目 2026-12-11）：城镇和副本界面上的头像是当前皮肤，每个人不一样
还会换；面板里画的是原皮，同一个角色永远一样。

旧项目校准的结论（2026-12-12）：

- 用彩色比。转成灰度会丢掉发色和瞳色，四页 36 行只认对 19 行；彩色加轻微模糊后 36 行全对。
- 模板大多是客户端的高清立绘缩到 36×33 的，和面板里的头像有重采样差异，两边都先做一次
  9×9 的高斯模糊再比。
- 莫娅没有立绘，模板是从面板截图里裁的，本来就锐利。给她也模糊的话会和未来、VR、露西这些
  白发角色混在一起，所以她的模板和待认的头像都不模糊。哪些模板来自立绘记在 `_style.json`。
- 门槛 0.80：认对的最低 0.832，认错的最高 0.79。
- 待认的头像四周多裁了几个像素，让模板在里面滑动找最佳位置。只有模板比待认的图还大时
  才缩模板；把待认的图缩到模板大小会毁掉这个滑动余量，分数从 1.00 掉到 0.33。

名字用游戏角色名（塞特、李瑟钰……），不是玩家昵称。
"""

from __future__ import annotations

import json
from functools import lru_cache

import cv2
import numpy as np

from anna.vision.templates import DATA, template

FOLDER = "characters"
MATCH_THRESHOLD = 0.80
MATCH_BLUR = 9

#: 角色名 → 职业代号。技能图标按职业代号分目录。
CLASS_BY_NAME = {
    "塞特": "BEAST", "缇娜": "ARMS", "蕾比雅": "WITCH", "尤莉": "RANGER",
    "李瑟钰": "CASTER", "莫娅": "GATEKEEPER", "未来": "REAPER", "露娜": "AEGIS",
    "艾莉": "DEVILISH", "索玛": "ASTRA", "白": "MYSTIC", "歌姬": "IDOL",
    "VR": "LIBRARIAN", "露西": "ALTEREGO", "银河": "KNIVES", "薇尔莉": "VALKYRIE",
    "J": "FIGHTER", "哈比": "ROGUE", "李世赫": "STRIKER", "特莉丝": "VAGABOND",
    "米斯丁": "LANCER", "纳塔": "HUNTER", "哲秀": "NONAME",
}


def _three_channels(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3 and image.shape[2] == 4:
        image = image[..., :3]
    elif image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return np.ascontiguousarray(image, dtype=np.uint8)


def _blurred(image: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(_three_channels(image), (MATCH_BLUR, MATCH_BLUR), 0)


@lru_cache(maxsize=None)
def names() -> tuple[str, ...]:
    """有头像模板的角色名。"""
    return tuple(sorted(path.stem for path in (DATA / FOLDER).glob("*.png")))


@lru_cache(maxsize=None)
def _from_artwork() -> frozenset[str]:
    """哪些模板是高清立绘缩的（比的时候要模糊）。"""
    try:
        data = json.loads((DATA / FOLDER / "_style.json").read_text(encoding="utf-8"))
        return frozenset(data.get("hd") or [])
    except (OSError, ValueError, AttributeError):
        return frozenset()


@lru_cache(maxsize=None)
def _prepared(name: str) -> np.ndarray | None:
    """一个角色的模板，已经按它的来源处理好。"""
    image = template(f"{FOLDER}/{name}.png")
    if image is None:
        return None
    return _blurred(image) if name in _from_artwork() else _three_channels(image)


def identify(patch, candidates=None, threshold: float | None = None) -> tuple[str | None, float]:
    """这张头像是谁。返回 (角色名, 最高分)；最高分不到门槛时角色名是 None。

    `candidates` 限定只在这些角色里找，不给就在所有模板里找。
    """
    if patch is None or patch.size == 0:
        return None, 0.0
    blurred = _blurred(patch)
    sharp = None
    best_name, best = None, -1.0
    for name in (candidates if candidates is not None else names()):
        image = _prepared(name)
        if image is None:
            continue
        if name in _from_artwork():
            probe = blurred
        else:
            sharp = _three_channels(patch) if sharp is None else sharp
            probe = sharp
        if image.shape[0] > probe.shape[0] or image.shape[1] > probe.shape[1]:
            image = cv2.resize(image, (min(probe.shape[1], image.shape[1]), min(probe.shape[0], image.shape[0])),
                               interpolation=cv2.INTER_AREA)
        score = float(cv2.matchTemplate(probe, image, cv2.TM_CCOEFF_NORMED).max())
        if score > best:
            best_name, best = name, score
    limit = MATCH_THRESHOLD if threshold is None else threshold
    return (best_name if best >= limit else None), best
