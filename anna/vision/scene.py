"""现在到底在哪：快捷菜单、结算页、副本状态面板、选门界面、整合入场系统、城镇，还是别的地方。

`state.detect` 回答的是画面「像什么」，这里回答「在哪」。两者不一样（旧项目 2026-12-13 踩过）：

- 波动门的选门界面是盖在城镇上的一层，城镇右下角那排按钮照样看得见，所以「像城镇」的分数
  一样有 0.98；
- 纯城镇下，城镇的图标又会撞上别的面板的模板。

当时的表现是：角色站在选门界面，却被当成已经回到城镇，接下来去点副本状态面板当然点不开，
看上去就是「在城镇却一直按 ESC」。所以这里用每个界面自己的精确判据，一个一个按顺序判，盖在
上面的先判，不让背后的城镇图标或地名盖过它们：

1. 快捷菜单：紧贴文字的标题（0.90），或者完整的标题（0.85）。先比紧贴文字的那张，城镇背景
   从菜单边缘透出来时它受的干扰小。
2. 结算页（通关后自动弹出的「再次战斗 F2 / 移动到区域城市 F3」）：右边的 F3 按钮（0.78），
   或者标题（0.85）。标题是半透明的，背景亮的时候只有 0.82，这时还认得出 F3。
3. 副本状态面板：面板标题。
4. 选门界面：先看模板（刷新按钮或者节点够多）；加载和过渡的那几帧两样都没有，再按字认
   （2026-12-16：认不出时会被当成还在副本里，把自己的流程打断）。先只看平时写着那几个字的地方。
5. 整合入场系统：窗口标题。
6. 城镇，三个判据满足一个就算：
   - 右下角紫色面板、橙色入口、青色拍照三枚按钮的相对位置，整排可以上下移动。选门界面盖在上面时它们是暗的，
     不会认错（2026-12-23 录像里的 631 张画面），又只要 1 毫秒，所以最先看，看到了就不用再认字；
   - 拍照图标的分数不低于 0.5。选门界面盖着时也有 0.7 到 0.95，所以要等按字排除了选门界面以后才能看；
   - 右上角的字是「ch1. 第1季」这样的（2026-12-15：有的电脑上图标怎么也对不上，角色被卡在
     「判成不在城镇，一直按 ESC」里。认字和分辨率、界面缩放都没关系）。副本里第二行是
     「进攻（难度）」，不会出现这样的字。

认整帧的字要 2 到 6 秒，是最后的办法：前面都认不出、技能栏又是暗的，才可能是界面缩放过的选门界面。

模板、范围、门槛都是旧项目实测定下的，原样带入。
"""

from __future__ import annotations

import re
import time

import cv2
import numpy as np

from anna.vision import entry, gate, hud, ocr, panel, skillbar, state
from anna.vision.frame import normalize
from anna.vision.templates import template

#: 模板、搜索范围 (左, 上, 右, 下)、门槛
QUICKMENU_TEXT = ("ui/quickmenu_text.png", (185, 0, 1095, 345), 0.90)
QUICKMENU_TITLE = ("ui/quickmenu_title.png", (448, 72, 832, 144), 0.85)
RESULT_MOVE = ("ui/result_move_town.png", (1040, 455, 1280, 535), 0.78)
RESULT_TITLE = ("ui/result_title.png", (1040, 370, 1280, 450), 0.85)

TOWN_SCORE_MIN = 0.5
#: 右下角那一块 (左, 上)，下面三枚按钮的位置是相对它的
TOWN_CORNER = (1110, 515)
#: 三枚按钮：(x, y, 色相下限, 色相上限)。紫色面板、橙色入口、青色拍照。
TOWN_BUTTONS = ((77, 100, 140, 162), (85, 145, 0, 19), (120, 108, 80, 99))
#: 技能栏的彩色图标占比不到它、SHIFT 标记也不在，就不是游戏里的正常画面，不看按钮
TOWN_HUD_MIN = 0.15

#: 技能栏这么亮、又有血条，上面就没有盖着选门界面。盖着的时候最多 0.10
HUD_CLEAR = 0.25

#: 右上角的字，和两行字各自的上下范围
TOWN_TITLE_REGION = (1040, 0, 1280, 48)
TOWN_TITLE_LINES = ((2, 24), (19, 41))
#: 认一次字要 600~700 毫秒，结果记这么多秒
TOWN_TITLE_TTL = 3.0
#: 城镇副标题的样子：`ch1. 第1季`、`chs. 第2章`。比之前已经去掉了所有空白。
_TOWN_SUBTITLE = re.compile(r"ch\d+|第\d+[季章]", re.I)
#: 只认完整的地名。「归来的九老地铁站」也含「九老」，但它是副本。
_TOWN_NAMES = ("诺亚的博物馆", "博物馆", "新首尔", "首尔", "九老", "永登浦", "江南")


def _bgr(frame):
    """缩到 1280×720、去掉透明通道。不是画面返回 None。"""
    frame = normalize(frame)
    if frame is None or frame.ndim != 3:
        return None
    return frame[..., :3]


def _match(frame, rule) -> tuple[float, tuple[int, int] | None]:
    """模板在它的范围里的最高分，和那个位置的中心点。"""
    name, (left, top, right, bottom), _minimum = rule
    image = template(name, gray=True)
    if frame is None or image is None:
        return 0.0, None
    height, width = image.shape
    gray = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
    result = cv2.matchTemplate(gray, image, cv2.TM_CCOEFF_NORMED)
    _low, score, _at, (x, y) = cv2.minMaxLoc(result)
    return float(score), (left + x + width // 2, top + y + height // 2)


def _note(details: list[str] | None, text: str) -> None:
    if details is not None:
        details.append(text)


def quickmenu_open(frame, details: list[str] | None = None) -> bool:
    """快捷菜单开着没有。"""
    frame = _bgr(frame)
    text, _at = _match(frame, QUICKMENU_TEXT)
    if text >= QUICKMENU_TEXT[2]:
        _note(details, f"快捷菜单文字 {text:.3f}")
        return True
    title, _at = _match(frame, QUICKMENU_TITLE)
    if title >= 0.75 or text >= 0.80:
        _note(details, f"快捷菜单文字 {text:.3f} 标题 {title:.3f}")
    return title >= QUICKMENU_TITLE[2]


def result_move_point(frame, details: list[str] | None = None) -> tuple[int, int] | None:
    """结算页右边「移动到区域城市 F3」的位置，点它就能确认结算页。不在返回 None。"""
    score, at = _match(_bgr(frame), RESULT_MOVE)
    _note(details, f"F3 {score:.3f}")
    return at if score >= RESULT_MOVE[2] else None


def result_open(frame, details: list[str] | None = None) -> bool:
    """结算页开着没有。"""
    frame = _bgr(frame)
    if result_move_point(frame, details) is not None:
        return True
    score, _at = _match(frame, RESULT_TITLE)
    if score >= 0.70:
        _note(details, f"结算标题 {score:.3f}")
    return score >= RESULT_TITLE[2]


#: 右下角的「副本快捷入口」：城镇里有，打完副本的那一刻也会冒出来，战斗中没有
QUICK_ENTRY = ("ui/quick_entry.png", (1168, 630, 1230, 695), 0.80)


def quick_entry(frame) -> bool:
    """右下角有没有「副本快捷入口」。"""
    return _match(_bgr(frame), QUICK_ENTRY)[0] >= QUICK_ENTRY[2]


def hud_clear(frame) -> bool:
    """技能栏和血条都亮着，上面没有盖着别的界面。"""
    return hud.hud_present(frame) >= HUD_CLEAR and hud.hp_ratio(frame) > 0


def town_buttons(frame) -> bool:
    """右下角是不是城镇的那三枚按钮：紫色面板、橙色入口、青色拍照，相对位置对得上。"""
    frame = _bgr(frame)
    if frame is None:
        return False
    if hud.hud_present(frame) < TOWN_HUD_MIN and not skillbar.shift_visible(frame):
        return False
    hsv = cv2.cvtColor(frame[TOWN_CORNER[1]:, TOWN_CORNER[0]:], cv2.COLOR_BGR2HSV)
    together = None
    for x, y, low, high in TOWN_BUTTONS:
        mask = cv2.inRange(hsv, (low, 100, 115), (high, 255, 255))
        density = cv2.boxFilter(mask, cv2.CV_32F, (38, 38), normalize=True)
        # 三枚按钮用同一组偏移量去对，整排上下移动也对得上
        hits = density[y - 68:y + 39, x - 22:x + 21] > 60
        together = hits if together is None else together & hits
    return bool(together.any())


def town_title_text(frame, reader: ocr.Reader | None = None) -> list[str]:
    """右上角的主标题和副标题，例如「诺亚的博物馆」「ch1. 第1季」。"""
    frame = _bgr(frame)
    if frame is None:
        return []
    left, top, right, bottom = TOWN_TITLE_REGION
    return [item.text for item in (reader or ocr.shared()).read(frame[top:bottom, left:right], 2.0)]


def _title_lines(frame, reader: ocr.Reader | None = None) -> list[str]:
    """右上角的两行字，只认字、不找字，比 `town_title_text` 快几十倍，但偶尔会读错。"""
    frame = _bgr(frame)
    left, _top, right, _bottom = TOWN_TITLE_REGION
    lines = []
    for top, bottom in TOWN_TITLE_LINES:
        line = frame[top:bottom, left:right]
        columns = np.flatnonzero((line.max(axis=2) > 150).sum(axis=0) >= 2)         # 字靠右，左边是背景
        if len(columns):
            gaps = np.flatnonzero(np.diff(columns) > 24)
            start = max(0, int(columns[gaps[-1] + 1] if len(gaps) else columns[0]) - 6)
            line = line[:, start:]
        read = (reader or ocr.shared()).read_line(cv2.resize(line, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
        if read and read[1] >= ocr.MIN_SCORE:
            lines.append(read[0])
    return lines


class TownTitle:
    """按右上角的字判断在不在城镇。右上角没变、又没过 3 秒时直接用上一次的结果。"""

    def __init__(self, reader: ocr.Reader | None = None, clock=time.monotonic):
        self._reader = reader
        self._clock = clock
        self._key: bytes | None = None
        self._at = 0.0
        self._value: bool | None = None
        self._thorough = False          # 上一次的结果是不是仔细找过的
        #: 最近一次读到的字
        self.texts: list[str] = []

    def check(self, frame, now: float | None = None, *, thorough: bool = True) -> bool | None:
        """True 是城镇，False 肯定不是（副本），None 是读不出来。

        先直接认那两行字；得不出结论、`thorough` 又为真时，再在右上角仔细找一遍（要一秒多）。
        """
        now = self._clock() if now is None else now
        frame = _bgr(frame)
        if frame is None:
            return None
        left, top, right, bottom = TOWN_TITLE_REGION
        key = frame[top:bottom, left:right].tobytes()
        if key == self._key and now - self._at < TOWN_TITLE_TTL and (self._thorough or not thorough or self._value is not None):
            return self._value
        self.texts = _title_lines(frame, self._reader)
        value = self._judge()
        if not (value or "进攻" in "".join(self.texts)):
            value = None                # 读到的字下不了结论
            if thorough:
                self.texts = town_title_text(frame, self._reader)
                value = self._judge()
        self._key, self._at, self._value, self._thorough = key, now, value, thorough
        return value


    def _judge(self) -> bool | None:
        joined = "".join("".join(text.split()) for text in self.texts)
        if not joined:
            return None
        return "进攻" not in joined and (bool(_TOWN_SUBTITLE.search(joined)) or joined in _TOWN_NAMES)


_title = TownTitle()


def where(frame, details: list[str] | None = None, reader: ocr.Reader | None = None,
          title: TownTitle | None = None, *, thorough: bool = True) -> str:
    """返回 quickmenu / result / panel / gate / entry / town / other。

    给了 `details` 就把判断的依据一条条记进去，写日志用。`thorough` 为假时不认整帧的字，快但有可能漏掉缩放过的选门界面。
    """
    frame = _bgr(frame)
    if frame is None:
        _note(details, "未获取到画面")
        return "other"
    if quickmenu_open(frame, details):
        return "quickmenu"
    if result_open(frame, details):
        return "result"
    if panel.locate(frame) is not None:
        _note(details, "副本状态面板标题")
        return "panel"
    if gate.is_gate(frame):
        _note(details, "选图模板")
        return "gate"
    if entry.gate_at_usual_place(frame, reader):
        _note(details, "选图文字")
        return "gate"
    if entry.is_open(frame):
        _note(details, "整合入场标题")
        return "entry"
    if town_buttons(frame):
        _note(details, "城镇按钮组合")
        return "town"
    if thorough and not hud_clear(frame) and entry.is_gate(entry.texts(frame, reader)):
        _note(details, "选图 OCR")
        return "gate"
    town = state.scores(frame)["town"]
    _note(details, f"城镇 HUD {town:.2f}/0.50")
    if town >= TOWN_SCORE_MIN and (thorough or hud_clear(frame)):
        return "town"
    title = title or _title
    by_title = title.check(frame, thorough=thorough)
    _note(details, f"城镇 OCR「{' '.join(title.texts)[:60] or '未读到文字'}」")
    return "town" if by_title is True else "other"
