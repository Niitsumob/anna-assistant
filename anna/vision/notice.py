"""会自己弹出来的提示：城镇公告（两种版式）、活动介绍（友情大特训）、「道具过期」提醒，每天重置时的「每日作战区域入场限制已初始化」，打完副本的「额外奖励」，还有「某某没有作战区域入场道具」。

都要求标题（或提示文字）和按钮同时出现、相对位置也对得上，免得把别的对话框当成公告点掉。
位置关系和分数线来自旧项目的实机截图。
"""

from __future__ import annotations

import re

import cv2

from anna.vision import button, ocr
from anna.vision.frame import to_bgr
from anna.vision.templates import template

#: 公告的标题：模板、标题出现的范围、确认按钮的范围相对标题中心的偏移
TOWN_NOTICES = (
    ("ui/town_notice_title.png", (450, 0, 420, 160), (-90, 432)),
    ("ui/town_snow_title.png", (550, 95, 460, 205), (-190, 259)),
)
TOWN_OK = "ui/town_notice_ok.png"
TOWN_OK_SIZE = (180, 54)

#: 活动介绍的弹窗，进城镇时弹出来，多在换完角色以后（用户 2026-12-30 截图，活动到 2027-03-25）：标题的模板、找它的范围，
#: 「确认」两个字的模板、找它的范围相对标题中心的偏移和大小。它挡住了后面的按钮，后面的城镇照样认得出来，所以不关掉会一直点空
EVENT_TITLE = ("ui/event_training_title.png", (640, 150, 270, 160))
EVENT_OK = ("ui/event_training_ok.png", (-150, 235, 112, 42))
EVENT_MIN = 0.80

EXPIRY_HINT = ("ui/expiry_today.png", (470, 515, 340, 185), 0.84)
EXPIRY_OK = "ui/expiry_ok.png"
EXPIRY_UNCHECKED = "ui/expiry_unchecked.png"

#: 每日重置的提示，来自用户 2026-12-22 的截图。这种提示框很多地方都用，确认按钮也一样（刷新要花钱的那个也是），
#: 所以先认那一行字，再看按钮在不在字的正下方
RESET_TEXT = "ui/daily_reset_text.png"
RESET_OK = "ui/leave_confirm_btn.png"
RESET_REGION = (380, 160, 520, 400)
#: 按钮中心相对那行字中心的偏移，允许差几个像素
RESET_OK_OFFSET, RESET_OK_SLACK = (5, 54), 8
#: 先抹平一点再比：全屏的画面缩小到 720 线时，字会错开半个像素。这样比，同一行字最低 0.92，换成别的字最高 0.57
RESET_TEXT_MIN, RESET_OK_MIN = 0.80, 0.85
#: 每一帧都要看，所以先缩小一半粗看一遍（1.4 毫秒，细看要 7 毫秒）。有这行字时最低 0.60，没有时最高 0.30
RESET_GLANCE_MIN = 0.45

#: 没有门票的提示，来自用户 2026-12-24 的截图；组队时谁没有，所有人都会弹。前面的昵称长短不一，只认后面这半句。它和每日重置那句有
#: 六个字一样，整句能像到 0.87，所以头上的「没有」、末尾的「道具。」还要各自对得上：真的有 0.95，别的字最高 0.86
TICKET_TEXT = "ui/no_ticket_text.png"
TICKET_TEXT_MIN, TICKET_PART_MIN = 0.85, 0.90
TICKET_PARTS = ((0, 26), (95, 134))
#: 确认按钮在弹窗正中：横着在哪一段、比那行字低多少
TICKET_OK = (580, 700, 32, 76)

#: 正中的提示框写的什么：从确认按钮中心往上读哪一块（左、上、右、下）
PROMPT_TEXT = (-128, -92, 128, -28)

#: 只有一个按钮的提示框，按钮离正中最多差几个像素；写着这些字的是在问要不要，或者要花钱，不能随便点
ONLY_BUTTON = 14
ASKING = ("吗", "？", "?", "是否", "金币", "点券", "购买", "消耗", "花费", "支付")

#: 没做前置任务、问要不要强行入场的提示：确认按钮横着在哪一段，从它的中心往上读哪一块，写着哪几个字才算
SPOILER_OK = (520, 650)
SPOILER_TEXT = (-90, -100, 220, -24)
SPOILER_WORDS = ("前置任务", "强行入场", "剧情剧透")

#: 打完副本弹出来的「额外奖励」：标题的模板、找它的范围、右上角的叉相对标题中心在哪（2026-12-23 用户截图）
BONUS_TITLE = "ui/bonus_title.png"
BONUS_REGION = (520, 40, 260, 260)
BONUS_CLOSE = (193, -37)


def bonus(frame) -> tuple[int, int] | None:
    """「额外奖励」窗口右上角的叉在哪。没有弹出来返回 None。东西已经进背包了，只要关掉。"""
    at = button.find(frame, BONUS_TITLE, BONUS_REGION, 0.80)
    return None if at is None else (at[0] + BONUS_CLOSE[0], at[1] + BONUS_CLOSE[1])


def town_notice(frame) -> tuple[int, int] | None:
    """城镇公告、活动介绍的确认按钮在哪。没有返回 None。"""
    for title, region, (dx, dy) in TOWN_NOTICES:
        at = button.find(frame, title, region)
        if at:
            return button.find(frame, TOWN_OK, (at[0] + dx, at[1] + dy, *TOWN_OK_SIZE))
    return event_notice(frame)


def event_notice(frame) -> tuple[int, int] | None:
    """活动介绍（友情大特训）的确认按钮在哪。没有返回 None。"""
    frame = to_bgr(frame)
    if frame is None:
        return None
    at = _soft_find(frame, EVENT_TITLE[0], EVENT_TITLE[1])
    if at is None:
        return None
    name, (dx, dy, width, height) = EVENT_OK
    return _soft_find(frame, name, (at[0] + dx, at[1] + dy, width, height))


def _soft_find(frame, name: str, region: tuple[int, int, int, int]) -> tuple[int, int] | None:
    left, top, width, height = region
    score, (x, y) = _soft_match(cv2.cvtColor(frame[top:top + height, left:left + width], cv2.COLOR_BGR2GRAY), name)
    return (left + x, top + y) if score >= EVENT_MIN else None


def expiry_notice(frame) -> tuple[tuple[int, int], tuple[int, int] | None] | None:
    """道具过期提醒：(确认按钮, 「今天不再提示」前面的空框)。框已经勾上、或者看不清时第二项是 None。"""
    name, region, min_score = EXPIRY_HINT
    at = button.find(frame, name, region, min_score)
    if not at:
        return None
    x, y = at
    ok = button.find(frame, EXPIRY_OK, (x - 56, y - 75, 92, 50), 0.88)
    if not ok:
        return None
    return ok, button.find(frame, EXPIRY_UNCHECKED, (x - 74, y - 13, 28, 27))


def _soft_match(gray, name: str) -> tuple[float, tuple[int, int]]:
    return _soft(gray, template(name, gray=True))


def _soft(gray, image) -> tuple[float, tuple[int, int]]:
    """(分数, 中心)。图比模板小时分数是 0。"""
    if gray.shape[0] < image.shape[0] or gray.shape[1] < image.shape[1]:
        return 0.0, (0, 0)
    scores = cv2.matchTemplate(cv2.GaussianBlur(gray, (3, 3), 0), cv2.GaussianBlur(image, (3, 3), 0), cv2.TM_CCOEFF_NORMED)
    _low, score, _at, (x, y) = cv2.minMaxLoc(scores)
    return float(score), (x + image.shape[1] // 2, y + image.shape[0] // 2)


def _half(gray):
    return cv2.resize(gray, (gray.shape[1] // 2, gray.shape[0] // 2), interpolation=cv2.INTER_AREA)


def daily_reset(frame) -> tuple[int, int] | None:
    """「每日作战区域入场限制已初始化」提示框的确认按钮在哪。没有这个提示返回 None。"""
    frame = to_bgr(frame)
    if frame is None:
        return None
    left, top, width, height = RESET_REGION
    middle = cv2.cvtColor(frame[top:top + height, left:left + width], cv2.COLOR_BGR2GRAY)
    if cv2.minMaxLoc(cv2.matchTemplate(_half(middle), _half(template(RESET_TEXT, gray=True)), cv2.TM_CCOEFF_NORMED))[1] < RESET_GLANCE_MIN:
        return None
    score, (x, y) = _soft_match(middle, RESET_TEXT)
    if score < RESET_TEXT_MIN:
        return None
    half_height, half_width = (size // 2 + RESET_OK_SLACK for size in template(RESET_OK, gray=True).shape)
    left, top = left + x + RESET_OK_OFFSET[0] - half_width, top + y + RESET_OK_OFFSET[1] - half_height
    score, (x, y) = _soft_match(cv2.cvtColor(frame[top:top + 2 * half_height, left:left + 2 * half_width], cv2.COLOR_BGR2GRAY), RESET_OK)
    return (left + x, top + y) if score >= RESET_OK_MIN else None


def no_ticket(frame) -> tuple[int, int] | None:
    """「某某没有作战区域入场道具。」的确认按钮在哪。没有这个提示返回 None。"""
    frame = to_bgr(frame)
    if frame is None:
        return None
    left, top, width, height = RESET_REGION
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    middle = gray[top:top + height, left:left + width]
    text = template(TICKET_TEXT, gray=True)
    if middle.shape != (height, width) or cv2.minMaxLoc(cv2.matchTemplate(_half(middle), _half(text), cv2.TM_CCOEFF_NORMED))[1] < RESET_GLANCE_MIN:
        return None
    score, (x, y) = _soft_match(middle, TICKET_TEXT)
    if score < TICKET_TEXT_MIN:
        return None
    x, y = left + x - text.shape[1] // 2, top + y - text.shape[0] // 2          # 那行字的左上角
    for start, end in TICKET_PARTS:
        part = gray[y - 1:y + text.shape[0] + 1, x + start - 1:x + end + 1]
        if part.shape[1] < end - start or _soft(part, text[:, start:end])[0] < TICKET_PART_MIN:
            return None
    ok_left, ok_right, below, lowest = TICKET_OK
    y += text.shape[0] // 2
    score, (dx, dy) = _soft_match(gray[y + below:y + lowest, ok_left:ok_right], RESET_OK)
    return (ok_left + dx, y + below + dy) if score >= RESET_OK_MIN else None


def prompt(frame, reader: ocr.Reader | None = None) -> tuple[tuple[int, int], str] | None:
    """画面正中「提示」框的 (确认按钮, 写的字)。没有返回 None。字是认出来的，里面可能有别人的昵称，不要写进日志。"""
    frame = to_bgr(frame)
    if frame is None:
        return None
    left, right = TICKET_OK[:2]
    top, bottom = RESET_REGION[1], RESET_REGION[1] + RESET_REGION[3]
    score, (x, y) = _soft_match(cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY), RESET_OK)
    if score < RESET_OK_MIN:
        return None
    x, y = left + x, top + y
    x0, y0, x1, y1 = (x + PROMPT_TEXT[0], y + PROMPT_TEXT[1], x + PROMPT_TEXT[2], y + PROMPT_TEXT[3])
    lines = (reader or ocr.shared()).read(frame[y0:y1, x0:x1], scale=2.0)
    return (x, y), "".join(line.text for line in sorted(lines, key=lambda line: line.y))


def reset_prompt(frame, reader: ocr.Reader | None = None) -> tuple[int, int] | None:
    """次数重置的提示，不止「每日」那一句：周六凌晨还会多弹一个每周的（用户 2027-01-02）。返回确认按钮在哪。

    每周那个没有见过画面，所以按字认：正中只有一个确认按钮，写着每日、每周，又说初始化、重置、刷新，还不是在问要不要。
    """
    said = prompt(frame, reader)
    return said[0] if said is not None and _only_button(said[0]) and about_reset(said[1]) else None


def about_reset(text: str) -> bool:
    return not _asks(text) and ("初始化" in text or "周" in text or "每日" in text) and any(word in text for word in ("初始化", "重置", "刷新"))


def plain(frame, reader: ocr.Reader | None = None) -> tuple[int, int] | None:
    """只是说一声的提示框：正中只有一个确认按钮，不是在问要不要、不花钱。返回确认按钮在哪。

    写着疲劳度、入场道具、掉落道具、再次战斗的不算：各个副本要看它们说了什么，自己处理。
    """
    said = prompt(frame, reader)
    if said is None or not _only_button(said[0]) or _asks(said[1]) or about_fatigue(said[1]) or about_time_up(said[1]):
        return None
    return None if any(word in said[1] for word in ("入场道具", "掉落道具", "拾取", "取完")) else said[0]


def _only_button(at: tuple[int, int]) -> bool:
    """按钮在正中，就只有它一个；有「取消」的，确认会偏左。"""
    return abs(at[0] - 640) <= ONLY_BUTTON


def _asks(text: str) -> bool:
    return any(word in text for word in ASKING)


def spoiler(frame, reader: ocr.Reader | None = None) -> tuple[int, int] | None:
    """「这是尚未完成前置任务的作战区域。要无视剧情剧透强行入场吗？」的确认按钮在哪。没有返回 None。

    选好图按开始时弹出来（2026-12-25 反馈包）。按钮有两个，确认在左边。
    """
    frame = to_bgr(frame)
    if frame is None:
        return None
    left, right = SPOILER_OK
    top, bottom = RESET_REGION[1], RESET_REGION[1] + RESET_REGION[3]
    score, (x, y) = _soft_match(cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY), RESET_OK)
    if score < RESET_OK_MIN:
        return None
    x, y = left + x, top + y
    x0, y0, x1, y1 = (x + SPOILER_TEXT[0], y + SPOILER_TEXT[1], x + SPOILER_TEXT[2], y + SPOILER_TEXT[3])
    text = "".join(line.text for line in (reader or ocr.shared()).read(frame[max(y0, 0):y1, x0:x1], scale=2.0))
    return (x, y) if any(words in text for words in SPOILER_WORDS) else None


def about_time_up(text: str) -> bool:
    """「时间结束，无法再次战斗。」：确认框弹出来以后没人准备，过了时间（2026-12-25 录像）。"""
    return "再次战斗" in text or "时间结束" in text


def about_fatigue(text: str) -> bool:
    """说的是不是疲劳度的事。「疲」字笔画多，常读错，只要求后面的「劳度」「劳值」。"""
    return re.search("劳[度值]", text) is not None
