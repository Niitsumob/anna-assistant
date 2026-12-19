"""场景判定：现在到底在哪。

## 为什么单独搞一个（2026-12-13 踩的坑）

`ui_state.detect` 给的是「**像什么**」，不是「**现在在哪**」：

- **波动门选图界面**是盖在城镇上的浮层，城镇 HUD（右下那排按钮）**依然可见**，
  所以 `town` 分数一样是 0.98；
- 纯城镇下它又会把 `panel` / `quickmenu` 匹配成 1.0（HUD 图标撞模板）。

于是 `back_to_town` 判成「已在城镇」直接返回，人其实站在选图界面，
后面点「副本状态面板」当然点不开 —— 表现就是「在城镇却一直按 ESC」「面板打不开」。

所以这里用**各自的精确检测**来判：

| 场景 | 判据 |
|---|---|
| 选图界面 | `gate_scan.is_gate()`（刷新按钮/节点）或 `dungeon_gate.no_attempts_left()` |
| 整合入场系统 | `entry_ui.is_entry()`（窗口标题模板） |
| 副本状态面板 | `panel_geom.locate()`（面板标题模板） |
| 快捷菜单 | 紧贴文字的标题或完整标题 |
| 结算浮层 | 右侧移动到区域城市 F3 按钮或 QUICK MENU 标题 |
| **干净的城镇** | 没有上述浮层且城镇 HUD 或城镇标题可见 |
"""

from __future__ import annotations

from pathlib import Path

from image_io import read_image
import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
MENU_TEXT = WORKSPACE / "closers-maa/assets/resource/image/Common/quickmenu_title.png"
RESULT_MOVE_TPL = WORKSPACE / "poc/assets/result_move_town.png"
QUICKMENU_TPL = WORKSPACE / "poc" / "assets" / "quickmenu_title.png"
#: 副本结算浮层（通关后自动弹出：「再次战斗 F2」/「移动到区域城市 F3」）
RESULT_TITLE_TPL = WORKSPACE / "poc" / "assets" / "result_menu_title.png"


def _imread(path):
    return read_image(path)


def _norm(frame):
    if frame is None:
        return None
    if frame.shape[:2] != (720, 1280):
        try:
            return cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        except Exception:  # noqa: BLE001
            return None
    return frame


def _match(frame, path, rect):
    """在规范坐标的指定区域内返回模板得分和中心点。"""
    tpl = _imread(path)
    if frame is None or tpl is None:
        return 0.0, None
    x, y, right, bottom = rect
    roi = frame[y:bottom, x:right]
    h, w = tpl.shape[:2]
    if roi.shape[0] < h or roi.shape[1] < w:
        return 0.0, None
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    tg = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
    _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(gray, tg, cv2.TM_CCOEFF_NORMED))
    return score, (x + dx + w // 2, y + dy + h // 2)


def quickmenu_open(frame, *, details=None) -> bool:
    """优先匹配紧贴文字的标题，减少城镇背景透过菜单边缘造成的干扰。"""
    f = _norm(frame)
    text, _ = _match(f, MENU_TEXT, (185, 0, 1095, 345))
    if text >= 0.90:
        if details is not None:
            details.append(f"快捷菜单文字 {text:.3f}")
        return True
    title, _ = _match(f, QUICKMENU_TPL, (448, 72, 832, 144))
    if details is not None and (title >= 0.75 or text >= 0.80):
        details.append(f"快捷菜单文字 {text:.3f} 标题 {title:.3f}")
    return title >= 0.85


def result_move_xy(frame, *, details=None):
    """右侧「移动到区域城市 F3」可直接确认结算页，返回可点击的规范坐标。"""
    score, xy = _match(_norm(frame), RESULT_MOVE_TPL, (1040, 455, 1280, 535))
    if details is not None:
        details.append(f"F3 {score:.3f}")
    return xy if score >= 0.78 else None


def result_menu_open(frame, *, details=None) -> bool:
    """结算标题是半透明的，亮背景下可能只有 0.82，此时仍能认出 F3。"""
    f = _norm(frame)
    if result_move_xy(f, details=details) is not None:
        return True
    score, _ = _match(f, RESULT_TITLE_TPL, (1040, 370, 1280, 450))
    if details is not None and score >= 0.70:
        details.append(f"结算标题 {score:.3f}")
    return score >= 0.85


def town_buttons(frame):
    """拍照模板失配时，复核右下角紫色面板、橙色入口、青色拍照的相对位置。"""
    f = _norm(frame)
    if f is None:
        return False
    from hud_probe import hud_present
    if hud_present(f) < .15:
        return False
    hsv = cv2.cvtColor(f[515:720, 1110:1280], cv2.COLOR_BGR2HSV)
    centers = [(77, 100, 140, 162), (85, 145, 0, 19), (120, 108, 80, 99)]
    candidates = None
    for x, y, lo, hi in centers:
        mask = cv2.inRange(hsv, (lo, 100, 115), (hi, 255, 255))
        density = cv2.boxFilter(mask, cv2.CV_32F, (38, 38), normalize=True)
        # 同一组偏移量匹配三枚按钮，允许 HUD 整排上下漂移。
        hits = density[y-68:y+39, x-22:x+21] > 60
        candidates = hits if candidates is None else candidates & hits
    return bool(candidates.any())


def where(frame, *, details: list[str] | None = None) -> str:
    """返回场景名：gate / entry / panel / quickmenu / result / town / other。"""
    def detected(name, reason):
        if details is not None:
            details.append(reason)
        return name

    f = _norm(frame)
    if f is None:
        return detected("other", "未获取到画面")
    # 遮挡层优先，不能让背后的城镇 HUD 或地名覆盖结算/菜单判定。
    if quickmenu_open(f, details=details):
        return "quickmenu"
    if result_menu_open(f, details=details):
        return "result"
    try:
        import entry_ui
        import gate_scan
        import panel_geom
        if panel_geom.locate(f) is not None:
            return detected("panel", "副本状态面板标题")
        if gate_scan.is_gate(f):
            return detected("gate", "选图模板")
        # 模板判不出（加载/过渡帧）时用 OCR 认「操作员变更/开始战斗/刷新」
        if entry_ui.is_gate_by_ocr(f):
            return detected("gate", "选图 OCR")
        if entry_ui.is_entry(f):
            return detected("entry", "整合入场标题")
    except Exception as exc:
        if details is not None:
            details.append(f"面板检测异常 {type(exc).__name__}")
    try:
        import ui_state
        _st, sc = ui_state.detect(f)
        town_score = float((sc or {}).get("town", 0) or 0)
        if details is not None:
            details.append(f"城镇 HUD {town_score:.2f}/0.50")
        if town_score >= 0.5:
            return "town"
        if town_buttons(f):
            return detected("town", "城镇按钮组合")
    except Exception as exc:
        if details is not None:
            details.append(f"HUD 检测异常 {type(exc).__name__}")
    # 最后兜底：右上角文字是城镇独有的「chN. 第N季」就判城镇。
    # 用户 2026-12-15：有些机器上 HUD 模板匹配不出来，人被卡在
    # 「判成非城镇 → 狂按 ESC」的死循环里。文字判据和分辨率/UI 缩放无关。
    try:
        town = is_town_by_title(f)
        if details is not None:
            texts = " ".join(_town_ocr_cache.get("texts", []))[:60]
            details.append(f"城镇 OCR「{texts or '未读到文字'}」")
        if town is True:
            return "town"
    except Exception as exc:
        if details is not None:
            details.append(f"城镇 OCR 异常 {type(exc).__name__}")
    return "other"


# ---------------------------------------------------------------- 城镇 OCR 兜底

import re as _re

#: 城镇右上角副标题的形状：`ch1. 第1季` / `chs. 第2章` 这类。
#: 城镇有、副本没有（副本第二行是「进攻（难度）」）。用户 2026-12-15 确认。
_TOWN_TITLE_RE = _re.compile(r"ch\s*\d+|第\s*\d+\s*[季章]", _re.I)

#: 只认完整地名。「归来的九老地铁站」也含「九老」，但它是副本。
_TOWN_NAMES = (
    "诺亚的博物馆", "博物馆",
    "新首尔", "首尔", "九老", "永登浦", "江南",
)

#: 右上角文字区域（1280×720 基准）
TOWN_TITLE_ROI = (1040, 0, 1280, 48)
#: OCR 结果缓存：避免连续帧重复跑（单次 600~700ms）
_town_ocr_cache: dict = {"t": 0.0, "value": None}
_TOWN_OCR_TTL = 3.0          # 秒


def town_title_text(frame) -> list[str]:
    """OCR 读右上角的主标题 + 副标题（`诺亚的博物馆` / `ch1. 第1季`）。"""
    f = _norm(frame)
    if f is None:
        return []
    import gate_scan as GS
    eng = GS._ocr()
    if eng is None:
        return []
    x0, y0, x1, y1 = TOWN_TITLE_ROI
    crop = f[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    try:
        results, _ = eng(big)
    except Exception:  # noqa: BLE001
        return []
    return [str(t) for _b, t, s in (results or []) if t and (s or 0) >= 0.5]


def is_town_by_title(frame, now: float | None = None) -> bool | None:
    """用右上角文字判「在不在城镇」。

    返回 True = 确定在城镇；False = 确定不是（副本/选图/入场系统都有不同的副标题）；
    None = 读不出来（OCR 不可用 / 文字被遮挡）。

    **带 3 秒缓存**：OCR 单次 600~700ms，不能每帧都跑。
    读到 `chN` 或 `第N季/章` 就认定城镇 —— 这两个在副本里不会出现。
    """
    import time as _time
    now = _time.monotonic() if now is None else now
    f = _norm(frame)
    if f is None:
        return None
    x0, y0, x1, y1 = TOWN_TITLE_ROI
    key = f[y0:y1, x0:x1].tobytes()
    c = _town_ocr_cache
    if c.get("key") == key and now - c["t"] < _TOWN_OCR_TTL:
        return c["value"]
    texts = town_title_text(f)
    joined = "".join("".join(t.split()) for t in texts)
    if not joined:
        value = None
    elif "进攻" in joined:
        value = False
    else:
        value = bool(_TOWN_TITLE_RE.search(joined)) or joined in _TOWN_NAMES
    c.update(t=now, key=key, texts=texts, value=value)
    return value


def is_free_town(frame) -> bool:
    """where 已含城镇 OCR 兜底，不能再用背景地名推翻浮层判定。"""
    return where(frame) == "town"
