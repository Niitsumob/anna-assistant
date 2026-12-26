"""「角色信息」窗口里的战斗力，和「天赋」窗口里装着哪个 PNA。都是认字，位置按 2026-12-23 用户的截图。

窗口能被拖走，所以每次先看标题在不在平时的地方，不在就认整个画面的字找到它，后面的位置跟着挪（`place`）。

「天赋」右边的列表每一行有两个小按钮：升级和**删除**。这里给出的位置只有图标和名字，绝不靠近那两个按钮（`DANGER_X`）。
"""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import NamedTuple

import cv2
import numpy as np

from anna.vision import entry, ocr
from anna.vision.frame import to_bgr

#: 窗口往右、往下偏了多少
Offset = tuple[int, int]

INFO_TITLE = entry.Spot("角色信息", 69, 42, 78)
TALENT_TITLE = entry.Spot("天赋", 279, 82, 56)
#: 快捷菜单第一页的两项。点图标，图标在字上面
MENU_INFO = entry.Spot("角色信息", 396, 245, 78)
MENU_PNA = entry.Spot("PNA", 752, 245, 50)
MENU_ICON_ABOVE = 45

#: 战斗力的数字（左、上、右、下）
POWER_BOX = (222, 418, 322, 442)
#: 「异形机制」那一页的标签：中心，和字的范围
TAB = (513, 125)
TAB_BOX = (482, 114, 544, 136)
#: 装着的那个：中间的大图标，和「因子效果」下面第一行字
EQUIPPED = (566, 200)
EFFECT_BOX = (406, 286, 712, 306)
#: 右边的列表：图标的横坐标，名字的范围，第一行的中心，行距，看得到几行
ROW_ICON_X, ROW_NAME_X = 761, (788, 985)
FIRST_ROW, ROW_PITCH, ROWS = 162, 51.8, 9
#: 从这里往右是升级和删除的按钮，点击绝不能落进去
DANGER_X = 1000
#: 左下角的「保存页面」和「撤销」
SAVE, UNDO = (285, 628), (410, 628)

#: 放鼠标的空白处：说明下面，什么都不会弹出来
REST = (566, 480)

WANTED = "巴力的遮蔽视网膜"
#: 名字按次序对上几个字才算（一共八个）。识别偶尔错一两个（「巴力的遮酸视网膜」）
SAME_NAME = 6
#: 首领掉的 PNA 名字都是「某某的某某」，真正分得开的是这两个字：至少要认出一个
TELLING = "遮蔽"
#: 名字到这里为止：等级、冒号
NAME_END = re.compile(r"[LlIi1][vVxXyY]|[：:]|[.．]|\s*\d")


class Pna(NamedTuple):
    """列表里的一行。"""

    name: str
    level: int
    at: tuple[int, int]         # 图标在画面里的位置


def place(frame, title: entry.Spot, reader=None) -> Offset | None:
    """窗口开着没有、偏了多少。没开返回 None。标题不在平时的地方时要认整个画面，好几秒。"""
    if entry.at(frame, title, reader) is not None:
        return 0, 0
    return None


def find_moved(texts, title: entry.Spot) -> Offset | None:
    """窗口被拖走了：在认出来的字里找标题。快捷菜单里也有「角色信息」，所以只要窗口的那种：不在平时菜单的地方。"""
    for item in texts:
        if item.text.strip() == title.text and not (abs(item.x - MENU_INFO.x) < 20 and abs(item.y - MENU_INFO.y) < 12):
            return round(item.x) - title.x, round(item.y) - title.y
    return None


def _shift(box, offset: Offset) -> tuple[int, int, int, int]:
    return box[0] + offset[0], box[1] + offset[1], box[2] + offset[0], box[3] + offset[1]


def moved(xy, offset: Offset) -> tuple[int, int]:
    return xy[0] + offset[0], xy[1] + offset[1]


def parse_power(text: str) -> int | None:
    """「275,439.392」→ 275439392。逗号常被读成点；分组不对说明漏读了数字，不能用。"""
    text = re.sub(r"\s", "", text)
    if not re.fullmatch(r"\d{1,3}(?:[,.，。、]\d{3})*", text):
        return None
    return int(re.sub(r"\D", "", text))


def power(frame, offset: Offset, reader=None) -> int | None:
    """综合战斗力。放大几种倍数各读一遍，至少两遍一样才算，免得把一位数字读错。"""
    found = [parse_power(ocr.line(frame, _shift(POWER_BOX, offset), reader, scale)) for scale in (1.5, 2.0, 2.5, 3.0)]
    value, times = Counter(found).most_common(1)[0]
    if value is None:
        rest = Counter(one for one in found if one is not None).most_common(1)
        value, times = rest[0] if rest else (None, 0)
    return value if times >= 2 else None


def on_page(frame, offset: Offset) -> bool:
    """「异形机制」这一页是不是亮着：选中的标签是青色的字，没选中的是白的。"""
    left, top, right, bottom = _shift(TAB_BOX, offset)
    words = to_bgr(frame)[top:bottom, left:right].reshape(-1, 3).astype(int)
    if not len(words):
        return False
    bright = words[words.max(axis=1) >= max(90, 0.75 * words.max())]
    return bool(len(bright)) and float(np.mean(bright[:, 0] - bright[:, 2])) > 0.25 * float(np.mean(bright[:, 0]))


def name_of(text: str) -> str:
    """一行字开头的名字，后面的等级和说明不要。"""
    text = re.sub(r"\s", "", text)
    end = NAME_END.search(text)
    return text[:end.start()] if end else text


def is_wanted(text: str) -> bool:
    """是不是要的那个。只看名字，字还得按次序对上。

    以前是在整行里数出现过几个字，八个里有五个就算：别的 PNA 名字里有「的」，说明里有「攻击力」「视」这些字，凑一凑就够了，
    于是装着别的也当成是它，不去换（2026-12-25 用户转来的反馈，没有截图）。
    """
    name = name_of(text)
    if len(name) > len(WANTED) + 2 or not any(letter in name for letter in TELLING):
        return False
    return sum(block.size for block in SequenceMatcher(None, WANTED, name, autojunk=False).get_matching_blocks()) >= SAME_NAME


def equipped(frame, offset: Offset, reader=None) -> str:
    """装着的 PNA 的说明，开头就是名字。没装时游戏写「无」。"""
    return ocr.line(frame, _shift(EFFECT_BOX, offset), reader, 2.0, least=0.25)


def is_empty(text: str) -> bool:
    return len(text) <= 2


def find_wanted(frame, offset: Offset, reader=None) -> Pna | None:
    """列表里看得到的、要的那个 PNA。有好几个时取等级最高的。"""
    found = []
    for row in range(ROWS):
        y = round(FIRST_ROW + ROW_PITCH * row)
        text = ocr.line(frame, _shift((ROW_NAME_X[0], y - 12, ROW_NAME_X[1], y + 12), offset), reader)
        if is_wanted(text):
            level = re.search(r"(\d+)\D*$", text)
            found.append(Pna(text, int(level[1]) if level else 0, moved((ROW_ICON_X, y), offset)))
    return max(found, key=lambda one: one.level, default=None)


def list_mark(frame, offset: Offset) -> np.ndarray:
    """列表图标那一条，用来看滚轮滚动了没有。"""
    left, top, right, bottom = _shift((ROW_ICON_X - 16, FIRST_ROW - 20, ROW_ICON_X + 16, FIRST_ROW + round(ROW_PITCH * (ROWS - 1)) + 20), offset)
    return cv2.cvtColor(to_bgr(frame)[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
