"""用地标定位快捷菜单，解决「面板会被拖动」的问题。

M0 实测发现快捷菜单可以被拖到屏幕任意位置。所有「菜单内图标坐标」
都是相对面板的，面板一动就全错。

解决方案：**用面板里的固定地标反推偏移量。**

    「快捷菜单」标题在面板居中时位于 (590, 92)
    找到标题实际位置 (x, y) 后，偏移 = (x - 590, y - 92)
    任意图标坐标 = 默认坐标 + 偏移

实测标题模板在三种位置下的匹配分都是 0.999，非常稳定。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parent.parent
TEMPLATES = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Common"
TITLE_TPL = "quickmenu_title.png"

# 标题在「未拖动」状态下的位置（模板左上角）
TITLE_HOME = (590, 92)
TITLE_THRESHOLD = 0.90

# 未拖动时的默认坐标表
DEFAULT_ANCHORS = {
    "close_x": (784, 48),
    "left_arrow": (296, 292),
    "right_arrow": (990, 292),
    "icon_page1": {
        "character": (394, 200), "bag": (513, 201), "skill": (632, 201),
        "pna": (751, 200), "chip": (870, 200),
        "quest": (394, 294), "chat": (513, 294), "guild": (632, 292),
        "party": (751, 294), "rank": (870, 291),
        "achieve": (394, 382), "pet": (513, 386), "costume": (632, 386),
        "wardrobe": (751, 385), "wardrobe_book": (870, 386),
    },
    "icon_page2": {
        "keybind": (394, 200), "battle_log": (513, 200), "emote": (632, 200),
        "mail": (751, 200), "help": (870, 200),
    },
    "icon_bottom": {
        "settings": (377, 534), "entry_system": (479, 535), "waiting": (579, 534),
        "char_switch": (684, 536), "change_channel": (784, 535), "quit": (887, 534),
    },
}


@dataclass
class MenuFrame:
    offset: tuple[int, int]

    def at(self, xy) -> tuple[int, int]:
        return (xy[0] + self.offset[0], xy[1] + self.offset[1])

    def icon(self, where: str, name: str) -> tuple[int, int]:
        return self.at(DEFAULT_ANCHORS[where][name])


class _Cache:
    tpl = None


def _template():
    if _Cache.tpl is None:
        p = TEMPLATES / TITLE_TPL
        _Cache.tpl = cv2.imread(str(p), cv2.IMREAD_COLOR) if p.exists() else None
    return _Cache.tpl


def locate(img_bgr: np.ndarray) -> MenuFrame | None:
    """找到快捷菜单面板的位置。找不到返回 None。"""
    tpl = _template()
    if tpl is None:
        return None
    frame = img_bgr[..., :3]
    th, tw = tpl.shape[:2]
    if frame.shape[0] < th or frame.shape[1] < tw:
        return None
    res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < TITLE_THRESHOLD:
        return None
    return MenuFrame(offset=(mxl[0] - TITLE_HOME[0], mxl[1] - TITLE_HOME[1]))


def find_close_x(img_bgr: np.ndarray) -> tuple[int, int] | None:
    f = locate(img_bgr)
    return f.at(DEFAULT_ANCHORS["close_x"]) if f else None


def find_icon(img_bgr: np.ndarray, where: str, name: str) -> tuple[int, int] | None:
    f = locate(img_bgr)
    return f.icon(where, name) if f else None
