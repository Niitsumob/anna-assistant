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


# ---------------------------------------------------------------- 全 OCR 流程
#
# 2026-12-16 推倒重做：以前用「固定坐标 + 模板匹配」两套混着，问题一堆：
#   - 坐标是照某一张截图标的，用户界面缩放/分辨率一变就全歪；
#   - 左侧分类列表**内容不固定**（收藏夹组 Tab 下是「日常/周本/收藏夹组3/4」，
#     副本分类 Tab 下才是「全部/推荐副本/特殊/活动/…」）；
#   - 小模板（62×28）在全屏里会撞到别处的相似块（实测点到了副本卡片）。
# 现在全部按**屏幕上的文字**定位，和分辨率、缩放、列表内容都无关。

#: 面板里出现这个就说明「整合入场系统」开着
ENTRY_TITLE_KEYWORD = "整合入场系统"
#: 我们要点的那两个标签 / 分类（按文字匹配，不用坐标）
TAB_TARGET = "副本分类"
CATEGORY_TARGET = "特殊"
#: 波动门卡片的标题关键字
WAVEGATE_KEYWORDS = ("逆战波动", "逆戰波動")


def _ocr_all(frame, scale: float = 2.0):
    """整帧 OCR，返回 [(中心x, 中心y, 文字, 分数)]（坐标已换算回 1280×720）。"""
    import gate_scan as GS
    eng = GS._ocr()
    if eng is None:
        return []
    f = CD.normalize(frame)
    if f is None:
        return []
    big = cv2.resize(f, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    try:
        results, _ = eng(big)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for box, text, score in (results or []):
        if not text or (score or 0) < 0.5:
            continue
        xs = [pt[0] / scale for pt in box]
        ys = [pt[1] / scale for pt in box]
        out.append((sum(xs) / len(xs), sum(ys) / len(ys), str(text), float(score)))
    return out


def _find_text(items, keyword: str, y_min=None, y_max=None,
               x_min=None, x_max=None):
    """在 OCR 结果里找含关键词的一条，可限定区域。返回 (x, y, text, score)。"""
    for x, y, text, score in items:
        if keyword not in text:
            continue
        if y_min is not None and y < y_min:
            continue
        if y_max is not None and y > y_max:
            continue
        if x_min is not None and x < x_min:
            continue
        if x_max is not None and x > x_max:
            continue
        return x, y, text, score
    return None


def find_wavegate_card(ctrl, verbose: bool = True):
    """OCR 找波动门的卡片标题，返回卡片中心坐标。

    卡片标题里带「逆战波动」，普通副本不会出现这四个字。
    """
    frame = ctrl.post_screencap().wait().get()
    items = _ocr_all(frame)
    hit = _find_text(items, "逆战波动")
    if hit is None:
        return None
    x, y, text, score = hit
    if verbose:
        print(f"     卡片「{text}」({score:.2f}) @ ({x:.0f},{y:.0f})", flush=True)
    # 标题在卡片顶部，点击点往下挪到卡片中部（避免点到标题栏的关闭按钮）
    return (int(x), int(y) + 70)


def prepare_wavegate(ctrl, verbose: bool = True) -> bool:
    """全 OCR 流程：副本分类 → 特殊 → 波动门卡片。

    每一步都先截图 OCR，按**屏幕上的文字**定位再点，不用坐标、不用小模板。
    这样界面缩放、分辨率、左侧列表内容变化都不影响。

    点「特殊」后如果没看到波动门卡片会重点，最多 3 次。
    """
    def _click_text(keyword: str, label: str, **region) -> bool:
        frame = ctrl.post_screencap().wait().get()
        items = _ocr_all(frame)
        if not items:
            if verbose:
                print(f"  [entry] 找不到「{label}」：OCR 没读到任何文字"
                      f"（引擎不可用或画面被遮挡）", flush=True)
            return False
        hit = _find_text(items, keyword, **region)
        if hit is None:
            area = "、".join(f"{k}={v}" for k, v in region.items()) or "全屏"
            if verbose:
                print(f"  [entry] 找不到「{label}」（限定 {area}），"
                      f"OCR 读到的前 10 条：[{[t for _x, _y, t, _s in items][:10]}]",
                      flush=True)
            return False
        x, y, text, score = hit
        if verbose:
            print(f"  [entry] 点「{text}」({score:.2f}) @ ({x:.0f},{y:.0f})",
                  flush=True)
        ui_coords.click(ctrl, (int(x), int(y)), settle=1.0)
        return True

    # ① 副本分类 Tab（在顶部，y < 120）
    if not _click_text(TAB_TARGET, "副本分类", y_max=120):
        return False

    # ②③ 特殊 → 波动门卡片
    for attempt in range(3):
        if verbose:
            print(f"  [entry] 特殊（第 {attempt + 1} 次）", flush=True)
        _click_text(CATEGORY_TARGET, "特殊", x_max=260, y_min=100)
        deadline = time.time() + 3.0
        while time.time() < deadline:
            xy = find_wavegate_card(ctrl, verbose=verbose)
            if xy is not None:
                if verbose:
                    print(f"  [entry] 点波动门卡片 {xy}", flush=True)
                ui_coords.click(ctrl, xy, settle=1.0)
                return True
            time.sleep(0.4)
        if verbose:
            print("     没看到波动门卡片，重点一次", flush=True)

    if verbose:
        print("  [entry] 三次都没找到波动门卡片，放弃", flush=True)
    return False


# ---------------------------------------------------------------- 选图界面判定

#: 波动门选图界面的**专属**文字锚点（用户 2026-12-16 建议）。
#: 「操作员变更」左下角固定出现；「开始战斗F5」「刷新」也是这一屏独有。
#: 三个里任意两个命中就认定是选图界面 —— 比模板稳，且不受画面明暗影响。
GATE_ANCHORS = ("操作员变更", "开始战斗", "刷新")


def is_gate_by_ocr(frame, need: int = 2, verbose: bool = False) -> bool:
    """用 OCR 判「现在是不是波动门选图界面」。

    2026-12-16：模板判定在**加载/过渡帧**会失败（`gate_scan.is_gate`
    要求节点数 ≥3 或找到刷新按钮，过渡帧两者都没有），于是
    `enter_wavegate` 掉进「尝试退出副本」把自己的流程打断。
    OCR 认文字在多帧里都稳定（实测两张图 0.99+）。
    """
    items = _ocr_all(frame)
    if not items:
        return False
    texts = [t for _x, _y, t, _s in items]
    hits = [a for a in GATE_ANCHORS if any(a in t for t in texts)]
    if verbose and hits:
        print(f"     [gate-ocr] 命中 {hits}", flush=True)
    return len(hits) >= need
