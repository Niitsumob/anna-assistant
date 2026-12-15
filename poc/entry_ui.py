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


#: 各控件的**限定搜索区**（1280×720）。不限定的话小模板会撞到画面别处的相似块：
#: 实测「特殊」(62×28) 全屏乱找会命中右下角的副本卡片「堕落之妃的安息处」，
#: 点下去直接进本 —— 用户 2026-12-16 反馈的问题就是这个。
ROI_TAB = (60, 0, 360, 55)           # 顶部「收藏夹组 / 副本分类」
ROI_SIDEBAR = (0, 50, 200, 660)      # 左侧分类列表
ROI_CARDS = (220, 50, 1280, 620)     # 中间卡片区


def locate(frame, tpl_path, min_score: float = MIN_SCORE,
           roi: tuple[int, int, int, int] | None = None):
    """在画面里多尺度找模板，返回 (中心x, 中心y, 分数)，坐标是 1280×720 基准。

    `roi`：限定搜索矩形 (x0, y0, x1, y1)。小模板**必须**限定，否则会命中
    画面里别处的相似块（见 ROI_* 注释）。
    """
    frame = CD.normalize(frame)
    tpl0 = _imread(tpl_path)
    if frame is None or tpl0 is None:
        return None
    ox = oy = 0
    if roi is not None:
        x0, y0, x1, y1 = roi
        ox, oy = max(0, x0), max(0, y0)
        frame = frame[oy:y1, ox:x1]
        if frame.size == 0:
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
                best = (float(mx), loc[0] + t.shape[1] / 2.0 + ox,
                        loc[1] + t.shape[0] / 2.0 + oy)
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


# ---------------------------------------------------------------- 固定坐标（1280×720）

#: 顶部「副本分类」Tab 中心。面板有记忆，可能已经是高亮态 —— 照样点一下没坏处。
TAB_CATEGORY_XY = (154, 26)
#: 左侧分类列表：**用固定坐标点**，不靠模板。
#: 2026-12-16 实测「特殊」模板全屏会命中右侧的副本卡片「堕落之妃」，
#: 点下去直接进本（用户反馈的问题）。列表位置是固定的，坐标比模板可靠。
CATEGORY_XY = {
    "全部": (100, 88),
    "推荐副本": (100, 130),
    "特殊": (100, 196),
    "活动": (100, 240),
    "军团长讨伐": (100, 284),
    "整合副本": (100, 328),
    "军团长调查": (100, 372),
    "纪念任务": (100, 416),
    "格瑞莫": (100, 460),
    "古龙遗迹": (100, 504),
}


def _split_wavegate_candidates(ctrl, verbose: bool = True):
    """在**卡片区**里找波动门卡片，返回 (坐标, 分数) 或 (None, 0)。

    只在 `ROI_CARDS` 里找，不全区乱找 —— 否则会把右侧的普通副本卡片
    （堕落之妃之类，长得也很像）当成波动门。
    """
    frame = ctrl.post_screencap().wait().get()
    hit = locate(frame, CARD_WAVEGATE, roi=ROI_CARDS)
    if hit is None:
        return None, 0.0
    x, y, score = hit
    return (int(x), int(y)), score


#: 卡片网格（1280×720）：3 列 × 2 行
CARD_COLS_X = (232, 588, 944)        # 三列的左边缘
CARD_ROW_TITLES = (62, 348)          # 两行标题带的 y 起点
CARD_TITLE_H = 33                    # 标题带高度
CARD_AREA_X1 = 1280

#: 波动门卡片的标题关键字（用户 2026-12-16：直接认字比模板稳）
WAVEGATE_KEYWORDS = ("逆战波动", "逆戰波動", "波动")


def find_wavegate_card(ctrl, verbose: bool = True):
    """OCR 卡片标题，找出波动门那张，返回它的卡片中心坐标。

    为什么用 OCR 不用模板（2026-12-16 用户建议 + 实测）：
      - 模板匹配：波动门 0.99，但「堕落之妃的安息处」也有 0.80 —— 分不开；
      - OCR 标题：`操作：逆战波动` (1.00) vs `堕落之妃的安息处` (0.96)，
        内容完全不同，直接按名字找，命中即点。
    """
    import gate_scan as GS
    eng = GS._ocr()
    if eng is None:
        if verbose:
            print("     [ocr] 引擎不可用，退回模板匹配", flush=True)
        xy, score = _split_wavegate_candidates(ctrl)
        return xy if score >= 0.88 else None

    frame = ctrl.post_screencap().wait().get()
    f = CD.normalize(frame)
    if f is None:
        return None
    for row_i, y0 in enumerate(CARD_ROW_TITLES):
        y1 = y0 + CARD_TITLE_H
        strip = f[y0:y1, 220:CARD_AREA_X1]
        if strip.size == 0:
            continue
        big = cv2.resize(strip, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        try:
            results, _ = eng(big)
        except Exception:  # noqa: BLE001
            continue
        for box, text, score in (results or []):
            if not text or (score or 0) < 0.5:
                continue
            if not any(k in text for k in WAVEGATE_KEYWORDS):
                continue
            # OCR 坐标是 2 倍放大后的；x 换算回 1280 基准
            cx = box[0][0] / 2.0 + 220
            # 找到最接近的列，点该卡片中心
            col = min(range(len(CARD_COLS_X)),
                      key=lambda i: abs(CARD_COLS_X[i] + 140 - cx))
            card_cx = CARD_COLS_X[col] + 140
            card_cy = y0 + 135          # 卡片竖直中心（标题到卡片底的中段）
            if verbose:
                print(f"     卡片「{text}」→ 第 {row_i+1} 行第 {col+1} 列 "
                      f"({card_cx},{card_cy})", flush=True)
            return (card_cx, card_cy)
    return None


def prepare_wavegate(ctrl, verbose: bool = True) -> bool:
    """固定流程：副本分类 → 特殊 → 波动门卡片。

    **每一步都不依赖「界面变了」这个信号**（2026-12-16 用户提醒）：
    面板有记忆，进来时可能就停在「特殊」，点它不会产生任何变化。
    所以判据只看**终态**：卡片区里有没有波动门卡片。

    - Tab 和分类列表位置固定 → 用坐标点，避免小模板在画面别处误命中
      （实测「特殊」模板会命中右侧的副本卡片，点下去直接进本）；
    - 点完「特殊」后如果没看到波动门卡片，**重点最多 3 次**（点歪/被动画吞掉）；
    - 波动门卡片只在卡片区找，且分数要 ≥ 0.88（实测波动门 0.99、
      普通副本卡片只有 0.80，这个阈值能把两者分开）。
    """
    # ① 点「副本分类」（已经在这页时点了也无害）
    if verbose:
        print("  [entry] ① 副本分类", flush=True)
    ui_coords.click(ctrl, TAB_CATEGORY_XY, settle=0.9)

    # ②③ 点「特殊」→ 找波动门卡片。本来就在特殊时，第一轮就能找到。
    for attempt in range(3):
        if verbose:
            print(f"  [entry] ② 特殊（第 {attempt + 1} 次）", flush=True)
        ui_coords.click(ctrl, CATEGORY_XY["特殊"], settle=1.0)
        deadline = time.time() + 3.0
        while time.time() < deadline:
            xy = find_wavegate_card(ctrl, verbose=verbose)
            if xy is not None:
                if verbose:
                    print(f"  [entry] ③ 点波动门卡片 {xy}", flush=True)
                ui_coords.click(ctrl, xy, settle=1.0)
                return True
            time.sleep(0.4)
        if verbose:
            print("     没看到波动门卡片（可能还没切到特殊），重点一次", flush=True)

    if verbose:
        print("  [entry] 三次都没找到波动门卡片，放弃", flush=True)
    return False

