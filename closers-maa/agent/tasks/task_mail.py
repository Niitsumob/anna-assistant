"""每日任务：邮件领取（Daily_Mail）。

流程：
    城镇 → ESC 开快捷菜单 → 翻到第 2 页 → 点「邮件」
        → 邮件窗口出现 → 勾「全部选中」→ 点「选择接收」
        → 关窗口 → 回城

安全约束（全部只用鼠标点已确认无害的按钮）：
  只点「全部选中」「选择接收」「关闭 X」
  绝不点「选择删除」

实测要点：
  - 快捷菜单会被拖动，所以图标位置每次都要用模板匹配现找（menu3.py）
  - 邮件窗口是**左侧小面板**，不是全屏窗口
  - 「选择接收」在面板底部，需要先勾选
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from tasks import menu3

PROJECT = Path(__file__).resolve().parents[2]   # agent/tasks/x.py -> closers-maa
MAIL_TPL_DIR = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Daily"
SHOTS = PROJECT / "closers-maa" / "tests" / "screens" / "Daily"

THRESHOLD = 0.85

# 邮件窗口里的元件
MAIL_MARKERS = {
    "title": "mail_title.png",
    "chk_all": "mail_chk_all.png",
    "btn_receive": "mail_btn_receive.png",
    "close_x": "mail_close_x.png",
}

_cache: dict[str, np.ndarray | None] = {}


def _tpl(name: str):
    if name not in _cache:
        p = MAIL_TPL_DIR / name
        _cache[name] = cv2.imread(str(p), cv2.IMREAD_COLOR) if p.exists() else None
    return _cache[name]


def find(img_bgr: np.ndarray, key: str) -> tuple[int, int] | None:
    name = MAIL_MARKERS.get(key)
    if not name:
        return None
    tpl = _tpl(name)
    if tpl is None:
        return None
    frame = img_bgr[..., :3]
    th, tw = tpl.shape[:2]
    if frame.shape[0] < th or frame.shape[1] < tw:
        return None
    res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < THRESHOLD:
        return None
    return mxl[0] + tw // 2, mxl[1] + th // 2


def is_mail_open(img_bgr: np.ndarray) -> bool:
    return find(img_bgr, "title") is not None


def press(ctrl, xy, hold_ms: int = 60, settle: float = 0.0):
    """点击。**必须先 move 再 down** —— 否则会被当成拖拽（2026-12-08 实测）。"""
    ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.25)
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    if hold_ms:
        time.sleep(hold_ms / 1000)
    ctrl.post_touch_up().wait()
    if settle:
        time.sleep(settle)


@dataclass
class MailResult:
    opened: bool = False
    received: bool = False
    closed: bool = False
    steps: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.opened and self.closed

    def __str__(self) -> str:
        return (f"opened={self.opened} received={self.received} "
                f"closed={self.closed} steps={self.steps} {self.note}")


def open_mail(ctrl, max_try: int = 3) -> bool:
    """打开邮件窗口。假定当前在城镇。"""
    frame = ctrl.post_screencap().wait().get()
    if is_mail_open(frame):
        return True

    # 快捷菜单没开就开
    if menu3.page_of(frame) is None:
        ctrl.post_click_key(0x1B).wait()
        time.sleep(1.2)
        frame = ctrl.post_screencap().wait().get()
        if menu3.page_of(frame) is None:
            return False

    if not menu3.goto_page(ctrl, 2):
        return False

    for _ in range(max_try):
        frame = ctrl.post_screencap().wait().get()
        xy = menu3.find(frame, "mail")
        if xy is None:
            return False
        press(ctrl, xy, hold_ms=80)
        time.sleep(2.0)
        after = ctrl.post_screencap().wait().get()
        if is_mail_open(after):
            return True
    return is_mail_open(ctrl.post_screencap().wait().get())


def receive_all(ctrl) -> bool:
    """勾选「全部选中」再点「选择接收」。

    注意：勾选框有「未选 / 已选」两种外观，模板只录了未选的样子。
    如果找不到勾选框，说明可能**已经勾上了**，此时直接点「选择接收」即可，
    不要因为找不到勾选框就判失败。
    """
    frame = ctrl.post_screencap().wait().get()
    chk = find(frame, "chk_all")
    if chk is not None:
        press(ctrl, chk, hold_ms=60, settle=0.5)
    else:
        # 找不到勾选框：先确认邮件窗口在，且按钮在，就当已勾选
        if find(frame, "btn_receive") is None:
            return False

    frame = ctrl.post_screencap().wait().get()
    btn = find(frame, "btn_receive")
    if btn is None:
        return False
    press(ctrl, btn, hold_ms=60, settle=1.8)
    return True


def close_mail(ctrl) -> bool:
    """关掉邮件窗口。

    **优先用 ESC**：邮件窗口的 X 按钮点击经常不生效（实测点了 3 次都没关），
    而 ESC 一次就关掉了。原因不明，可能是 X 的命中区比看到的图形小。
    ESC 在这里不会误开快捷菜单——因为邮件窗口吃掉这一次 ESC。
    """
    frame = ctrl.post_screencap().wait().get()
    if not is_mail_open(frame):
        return True

    for _ in range(3):
        ctrl.post_click_key(0x1B).wait()
        time.sleep(1.2)
        if not is_mail_open(ctrl.post_screencap().wait().get()):
            return True

    # 再试点 X
    frame = ctrl.post_screencap().wait().get()
    x = find(frame, "close_x")
    if x is not None:
        press(ctrl, x, hold_ms=60, settle=1.2)
    return not is_mail_open(ctrl.post_screencap().wait().get())


def run(ctrl, do_receive: bool = True) -> MailResult:
    """完整流程。ctrl 是 MaaFramework 控制器。"""
    res = MailResult()
    if not open_mail(ctrl):
        res.note = "打不开邮件窗口"
        res.steps.append("open=fail")
        return res
    res.opened = True
    res.steps.append("open=ok")

    SHOTS.mkdir(parents=True, exist_ok=True)
    frame = ctrl.post_screencap().wait().get()
    cv2.imwrite(str(SHOTS / "mail_before_receive.png"), frame)

    if do_receive:
        res.received = receive_all(ctrl)
        res.steps.append(f"receive={'ok' if res.received else 'fail'}")
        time.sleep(1.0)
        cv2.imwrite(str(SHOTS / "mail_after_receive.png"),
                    ctrl.post_screencap().wait().get())

    res.closed = close_mail(ctrl)
    res.steps.append(f"close={'ok' if res.closed else 'fail'}")
    return res
