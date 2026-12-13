"""「整合入场系统」里的导航：按**画面内容**找控件，不写死坐标。

为什么需要（用户 2026-12-12 明确）：
    不同玩家/不同分组的界面里，卡片位置、分类顺序都可能不一样，
    写死「第几行第几个」迟早点到别的东西。所以：
        收藏夹旁边那个「副本分类」标签  →  左边分类里的「特殊」  →  「操作：逆战波动」卡片
    每一步都在画面里**找**出来再点。

模板都在 `poc/assets/`，是从实机截图裁的：
    entry_tab_category.png    顶部「副本分类」标签
    entry_cat_special.png     左侧分类里的「特殊」
    entry_card_wavegate.png   波动门卡片（用卡片画面，不用标题字 —— 更稳）

匹配用多尺度（0.85~1.15），因为不同分辨率下卡片会有缩放；
匹配分数阈值 0.75，低于就当没找到（宁可退回老路径，也不要瞎点）。
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

import char_detect as CD
import ui_coords

WORKSPACE = Path(__file__).resolve().parent.parent
ASSETS = WORKSPACE / "poc" / "assets"

TAB_CATEGORY = ASSETS / "entry_tab_category.png"
CAT_SPECIAL = ASSETS / "entry_cat_special.png"
CARD_WAVEGATE = ASSETS / "entry_card_wavegate.png"
TITLE = ASSETS / "entry_title.png"      # 窗口标题「整合入场系统」

BASE_W, BASE_H = 1280, 720
MIN_SCORE = 0.75
SCALE_RANGE = (0.85, 1.15, 0.05)


def _imread(path) -> np.ndarray | None:
    """读图（不能用 cv2.imread：中文路径会静默失败）。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def locate(frame, tpl_path, min_score: float = MIN_SCORE):
    """在画面里多尺度找模板，返回 (中心x, 中心y, 分数)，坐标是 1280×720 基准。"""
    frame = CD.normalize(frame)
    tpl0 = _imread(tpl_path)
    if frame is None or tpl0 is None:
        return None
    gray = cv2.cvtColor(np.ascontiguousarray(frame), cv2.COLOR_BGR2GRAY)
    tg0 = cv2.cvtColor(tpl0, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    best = None
    s = SCALE_RANGE[0]
    while s <= SCALE_RANGE[1] + 1e-9:
        t = cv2.resize(tg0, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        if 0 < t.shape[0] <= h and 0 < t.shape[1] <= w:
            res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            if best is None or mx > best[0]:
                best = (float(mx), loc[0] + t.shape[1] / 2.0,
                        loc[1] + t.shape[0] / 2.0)
        s += SCALE_RANGE[2]
    if best is None or best[0] < min_score:
        return None
    return best[1], best[2], best[0]


def click_template(ctrl, tpl_path, label: str, verbose: bool = True,
                   settle: float = 0.8, timeout: float = 3.0) -> bool:
    """截一张 → 找模板 → 点它的中心。找不到返回 False（不瞎点）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        frame = ctrl.post_screencap().wait().get()
        hit = locate(frame, tpl_path)
        if hit is not None:
            x, y, score = hit
            if verbose:
                print(f"  点到「{label}」({x:.0f},{y:.0f}) 分数 {score:.2f}", flush=True)
            ui_coords.click(ctrl, (int(x), int(y)), settle=settle)
            return True
        time.sleep(0.35)
    if verbose:
        print(f"  没找到「{label}」，跳过这一步", flush=True)
    return False


def is_entry(frame) -> bool:
    """这一屏是不是「整合入场系统」。

    为什么不靠 `ui_state.detect()` 判：它的 entry 模板跟**哪个标签页高亮**有关 ——
    如果玩家上次停在「副本分类」，`detect` 会判成 `panel`，然后 enter_wavegate
    就会误以为"在副本里"去退出副本。用窗口标题模板最稳（实测两种状态都 0.99+）。
    """
    hit = locate(frame, TITLE, min_score=0.80)
    return hit is not None


def prepare_wavegate(ctrl, verbose: bool = True) -> bool:
    """副本分类 → 特殊 → 波动门卡片。三步全部成功才返回 True。"""
    if not click_template(ctrl, TAB_CATEGORY, "副本分类", verbose, settle=0.9):
        return False
    if not click_template(ctrl, CAT_SPECIAL, "特殊", verbose, settle=0.9):
        return False
    return click_template(ctrl, CARD_WAVEGATE, "波动门卡片", verbose, settle=1.0)
