"""「整合入场系统」的收藏夹：有几个副本、分别是什么、还有没有次数、选中了哪个。

卡片每行三张，左右隔 258，上下隔 211（2026-12-23 用户截图）。每张收藏了的卡片左上角都有一颗金色的星，数星星就知道
有几个副本；只认星星旁边的那一行字，一张不到 50 毫秒，不用认整个画面。
"""

from __future__ import annotations

import cv2
import numpy as np

from anna.vision import entry, ocr
from anna.vision.frame import to_bgr
from anna.vision.templates import template

STAR = "ui/favorite_star.png"
STAR_MIN = 0.75
#: 第一颗星的左上角；卡片左右、上下隔多远；每行几张；屏幕上看得到几行
FIRST_STAR = (262, 116)
PITCH = (258, 211)
PER_ROW, ROWS = 3, 2
#: 星星允许偏几个像素
SLACK = 6
#: 相对星星：标题那一行（左、上、右、下）、次数那一行、左边框、点哪里
#: 名字裁多宽、放大几倍：短名字裁窄一点、放得小一点最准，长名字要裁宽。挨个试，读到认得的就停
NAME_BOX = (13, -5, 0, 18)
NAME_READS = ((100, 1.5), (100, 2.0), (190, 2.0), (190, 1.5))
COUNT_BOX = (15, 143, 107, 158)
BORDER_BOX = (-9, 40, 0, 170)
#: 选中的绿边：边框那一带有一列，绿色是另外两种颜色的几倍。选中的至少 5 倍，没选中的不到 1 倍（2026-12-31 反馈包和三段录像）
GREEN_TIMES = 2
CLICK_AT = (120, 95)

#: 左上角「收藏夹组」标签
TAB_SPOT = entry.Spot("收藏夹组", 115, 94, 74)
#: 下面的第一组。只按位置点，不认字：玩家能给它改名（2026-12-23 另一位玩家的叫「日常」）
FIRST_GROUP = (152, 129)
#: 「开始战斗F5」按钮
START = "开始战斗"
START_SPOT = entry.Spot(START, 566, 577, 110)

#: 右上角写着地图的名字
MAP_TITLE = (1090, 3, 1280, 25)
#: 名字里的字对上几成才算
SAME_NAME = 0.6


def slots() -> list[tuple[int, int]]:
    """屏幕上那六张卡片的星星平时在哪。「副本分类」里的卡片也是这样摆的，没收藏的星星是暗的，所以按位置找。"""
    return [(FIRST_STAR[0] + PITCH[0] * (slot % PER_ROW), FIRST_STAR[1] + PITCH[1] * (slot // PER_ROW)) for slot in range(PER_ROW * ROWS)]


def spots(frame) -> list[tuple[int, int]]:
    """卡片上星星的位置，从左到右、从上到下。中间不会空着，所以第一个没有的后面不再看。"""
    frame = to_bgr(frame)
    star = template(STAR)
    found = []
    height, width = star.shape[:2]
    for slot in range(PER_ROW * ROWS):
        x, y = FIRST_STAR[0] + PITCH[0] * (slot % PER_ROW), FIRST_STAR[1] + PITCH[1] * (slot // PER_ROW)
        around = frame[y - SLACK:y + height + SLACK, x - SLACK:x + width + SLACK]
        _low, score, _at, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(around, star, cv2.TM_CCOEFF_NORMED))
        if score < STAR_MIN:
            break
        found.append((x - SLACK + dx, y - SLACK + dy))
    return found


def _around(star, box) -> tuple[int, int, int, int]:
    return star[0] + box[0], star[1] + box[1], star[0] + box[2], star[1] + box[3]


def title(frame, star, names=(), reader=None) -> str:
    """这张卡片写的是什么。读不出返回空的。读到 `names` 里的一个就停，不然换个裁法再读。"""
    left, top, _right, bottom = _around(star, NAME_BOX)
    text = ""
    for width, scale in NAME_READS:
        text = ocr.line(frame, (left, top, left + width, bottom), reader, scale) or text
        if names and which(text, names) is not None:
            break
    return text


def has_attempts(frame, star) -> bool | None:
    """这张卡片「每个角色 天 1 / 1」还有没有次数：有是黄字，没有是红字。看不出来返回 None。"""
    left, top, right, bottom = _around(star, COUNT_BOX)
    blue, green, red = (to_bgr(frame)[top:bottom, left:right, channel].astype(int) for channel in range(3))
    # 字很细，后面透着卡片的图，所以数像素，不看平均。只看三种颜色的比例，画面亮一点暗一点都一样
    spent = int(((red > 60) & (np.maximum(green, blue) < 0.62 * red)).sum())
    fresh = int(((red > 60) & (green > 0.8 * red) & (blue < 0.72 * green)).sum())
    if max(spent, fresh) < 20:
        return None
    return fresh > spent


def is_selected(frame, star) -> bool:
    """选中的卡片是绿边。边框只有一两个像素宽，`slots` 给的位置又可能差几个像素，所以在那一带一列一列地找，不看整块的颜色：
    以前只看固定的两列，舞会排在第三张时正好看到了边框里面，明明选中了却当成没选中（2026-12-31 反馈包）。
    """
    left, top, right, bottom = _around(star, BORDER_BOX)
    blue, green, red = np.median(to_bgr(frame)[top:bottom, left:right], axis=0).T
    return bool(((green > 50) & (green > GREEN_TIMES * np.maximum(blue, red))).any())


def click_at(star) -> tuple[int, int]:
    return star[0] + CLICK_AT[0], star[1] + CLICK_AT[1]


def map_title(frame, reader=None) -> str:
    """右上角的地图名字。"""
    return ocr.line(frame, MAP_TITLE, reader)


def which(text: str, names) -> int | None:
    """读到的字是这几个名字里的哪一个。识别偶尔错一两个字（「玛格斑的悲剧」），取最像的那个。都不像返回 None。"""
    letters = [sum(letter in text for letter in name) / len(name) for name in names]
    best = int(np.argmax(letters))
    alone = sum(share == letters[best] for share in letters) == 1
    return best if letters[best] >= SAME_NAME and alone else None
