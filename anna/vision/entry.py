"""「整合入场系统」：认出这个界面，并在里面按字找到要点的地方。

去波动门的路是：顶部的「副本分类」标签 → 左边分类里的「特殊」→「操作：逆战波动」卡片。

为什么按字找（旧项目 2026-12-16 推倒重做后的做法）：

- 按固定坐标点：坐标是照某一张截图标的，界面缩放或分辨率一变就全歪。
- 左边的分类列表内容不固定：停在「收藏夹组」标签时列的是日常、周本，切到「副本分类」才有
  全部、推荐副本、特殊。
- 用小模板找：62×28 的「特殊」在整帧里会撞到别处相似的一块，实测点到过右下角的副本卡片，
  直接进了别的副本。

所以每一步都先识别屏幕上的字，再点字所在的位置；找的时候限定区域，防止别处有同样的字。

判断是不是这个界面用的是窗口标题模板，不用 `state.detect`：后者的入场模板和哪个标签页高亮
有关，玩家上次停在「副本分类」时会判成别的界面。标题模板两种状态实测都在 0.99 以上。

选门界面也在这里按字认：「操作员变更」「开始战斗」「刷新」三个里出现两个就是。加载和过渡的
那几帧里节点和刷新按钮的模板都对不上，字却是稳定的。

找字很慢：整帧认一遍要 2 到 6 秒，因为先要在画面上找哪里有字。知道字该在哪时只认那一行，不到 20 毫秒
（2026-12-23 实测）。所以每一处都先看平时的位置（`Spot`），读到的确实是那几个字才算；对不上，比如界面
缩放过，再认整帧。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from anna.vision import ocr
from anna.vision.frame import normalize
from anna.vision.templates import template

TITLE = "ui/entry_title.png"
#: 标题平时在画面的左上角（宽、高），在这一块里不像的最高 0.67，真的有 0.96 以上
TITLE_CORNER = (330, 130)
TITLE_MIN_SCORE = 0.80
#: 窗口能被拖走，所以别处也找，但要像得多：暗色的地图里到处能凑出 0.85（2026-12-23 录像），战斗里会以为窗口开着
ELSEWHERE_MIN_SCORE = 0.92
#: 整帧识别前放大的倍数
READ_SCALE = 2.0

#: 顶部的标签。只在画面最上面一条里找。
TAB = "副本分类"
TAB_REGION = {"y_max": 120}
#: 左边的分类。只在左边一列、标签以下找。
CATEGORY = "特殊"
CATEGORY_REGION = {"x_max": 260, "y_min": 100}
#: 波动门卡片标题里的字，普通副本的标题里不会有
WAVEGATE = "逆战波动"
#: 标题在卡片顶部。往下挪到卡片中部再点，免得点到标题栏上的按钮。
CARD_CLICK_DY = 70
#: 选门界面上独有的字
GATE_ANCHORS = ("操作员变更", "开始战斗", "刷新")


@dataclass(frozen=True)
class Spot:
    """一处文字平时在哪：写的是什么、中心的位置、裁多宽。"""

    text: str
    x: int
    y: int
    width: int


#: 一行字裁多高
LINE_H = 26
#: 单行识别偶尔错一个字（「副本公类」「操作：战波动」），对上这么多就算
SAME_TEXT = 0.7
TAB_SPOT = Spot(TAB, 188, 93, 96)
CATEGORY_SPOT = Spot(CATEGORY, 148, 204, 70)
CARD_SPOT = Spot(WAVEGATE, 568, 333, 230)
GATE_SPOTS = (Spot(GATE_ANCHORS[0], 103, 511, 110), Spot(GATE_ANCHORS[1], 997, 422, 150), Spot(GATE_ANCHORS[2], 749, 511, 70))


def at(frame, spot: Spot, reader: ocr.Reader | None = None) -> ocr.Text | None:
    """平时的位置上是不是写着这几个字。`frame` 是整帧画面。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    left, top = max(0, spot.x - spot.width // 2), spot.y - LINE_H // 2
    line = frame[top:top + LINE_H, left:left + spot.width, :3]
    read = (reader or ocr.shared()).read_line(cv2.resize(line, None, fx=READ_SCALE, fy=READ_SCALE, interpolation=cv2.INTER_CUBIC))
    if read is None or read[1] < ocr.MIN_SCORE or sum(letter in read[0] for letter in spot.text) < SAME_TEXT * len(spot.text):
        return None
    return ocr.Text(spot.x, spot.y, spot.text, read[1])


def gate_at_usual_place(frame, reader: ocr.Reader | None = None) -> bool:
    """选门界面的那几处字在不在平时的位置：三处里有两处就是。"""
    found = 0
    for index, spot in enumerate(GATE_SPOTS):
        found += at(frame, spot, reader) is not None
        if found >= 2 or found + len(GATE_SPOTS) - 1 - index < 2:
            break
    return found >= 2


def _scales():
    scale = 0.85
    while scale <= 1.15 + 1e-9:
        yield scale
        scale += 0.05


def _title_score(frame: np.ndarray) -> float:
    """窗口标题模板在这块画面里最高的匹配分。界面可能缩放过，所以几个大小都试。"""
    title = template(TITLE, gray=True)
    if title is None:
        return 0.0
    gray = cv2.cvtColor(np.ascontiguousarray(frame), cv2.COLOR_BGR2GRAY)
    best = 0.0
    for scale in _scales():
        scaled = cv2.resize(title, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if 0 < scaled.shape[0] <= gray.shape[0] and 0 < scaled.shape[1] <= gray.shape[1]:
            best = max(best, float(cv2.minMaxLoc(cv2.matchTemplate(gray, scaled, cv2.TM_CCOEFF_NORMED))[1]))
    return best


def is_open(frame) -> bool:
    """这一帧是不是整合入场系统。"""
    frame = normalize(frame)
    if frame is None:
        return False
    return _title_score(frame[:TITLE_CORNER[1], :TITLE_CORNER[0]]) >= TITLE_MIN_SCORE or _title_score(frame) >= ELSEWHERE_MIN_SCORE


def texts(frame, reader: ocr.Reader | None = None) -> list[ocr.Text]:
    """识别整帧上的字，位置按 1280×720 算。"""
    frame = normalize(frame)
    if frame is None:
        return []
    return (reader or ocr.shared()).read(frame, READ_SCALE)


def find(items, keyword: str, *, x_min=None, x_max=None, y_min=None, y_max=None) -> ocr.Text | None:
    """第一段含有这些字、又落在指定范围里的文字。"""
    for item in items:
        if keyword not in item.text:
            continue
        if (x_min is not None and item.x < x_min) or (x_max is not None and item.x > x_max):
            continue
        if (y_min is not None and item.y < y_min) or (y_max is not None and item.y > y_max):
            continue
        return item
    return None


def tab(items) -> ocr.Text | None:
    """顶部的「副本分类」标签。"""
    return find(items, TAB, **TAB_REGION)


def category(items) -> ocr.Text | None:
    """左边分类里的「特殊」。"""
    return find(items, CATEGORY, **CATEGORY_REGION)


def wavegate_card(items) -> tuple[int, int] | None:
    """波动门卡片上该点的位置。"""
    title = find(items, WAVEGATE)
    return None if title is None else (int(title.x), int(title.y) + CARD_CLICK_DY)


def gate_anchors(items) -> list[str]:
    """选门界面独有的那几处字，这一帧上出现了哪些。"""
    return [anchor for anchor in GATE_ANCHORS if any(anchor in item.text for item in items)]


def is_gate(items, need: int = 2) -> bool:
    """按字判断这一帧是不是波动门的选门界面。"""
    return len(gate_anchors(items)) >= need
