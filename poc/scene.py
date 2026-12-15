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
| 快捷菜单 | 标题模板 `poc/assets/quickmenu_title.png` |
| **干净的城镇** | 城镇 HUD 可见 **且上面四个都不是** |
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
QUICKMENU_TPL = WORKSPACE / "poc" / "assets" / "quickmenu_title.png"
#: 副本结算浮层（通关后自动弹出：「再次战斗 F2」/「移动到区域城市 F3」）
RESULT_TITLE_TPL = WORKSPACE / "poc" / "assets" / "result_menu_title.png"


def _imread(path):
    try:
        data = np.fromfile(str(path), np.uint8)
        return None if data.size == 0 else cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def _norm(frame):
    if frame is None:
        return None
    if frame.shape[:2] != (720, 1280):
        try:
            return cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        except Exception:  # noqa: BLE001
            return None
    return frame


def quickmenu_open(frame) -> bool:
    """「快捷菜单」是不是真的开着（标题模板）。"""
    tpl = _imread(QUICKMENU_TPL)
    f = _norm(frame)
    if f is None or tpl is None:
        return False
    h, w = f.shape[:2]
    band = f[int(h * 0.10):int(h * 0.20), int(w * 0.35):int(w * 0.65)]
    tg = cv2.cvtColor(np.ascontiguousarray(tpl), cv2.COLOR_BGR2GRAY)
    bg = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2GRAY)
    if bg.shape[0] < tg.shape[0] or bg.shape[1] < tg.shape[1]:
        return False
    return float(cv2.matchTemplate(bg, tg, cv2.TM_CCOEFF_NORMED).max()) >= 0.85


def result_menu_open(frame) -> bool:
    """副本结算浮层（通关后自动弹出的「再次战斗 / 移动到区域城市」）是不是开着。

    这**不是**快捷菜单：标题是英文「QUICK MENU」、在右侧竖排，
    和 ESC 呼出的快捷菜单完全不同；而且它盖在副本画面上，按 ESC 不会自动关。
    """
    tpl = _imread(RESULT_TITLE_TPL)
    f = _norm(frame)
    if f is None or tpl is None:
        return False
    h, w = f.shape[:2]
    band = f[int(h * 0.53):int(h * 0.62), int(w * 0.83):int(w * 0.98)]
    tg = cv2.cvtColor(np.ascontiguousarray(tpl), cv2.COLOR_BGR2GRAY)
    bg = cv2.cvtColor(np.ascontiguousarray(band), cv2.COLOR_BGR2GRAY)
    if bg.shape[0] < tg.shape[0] or bg.shape[1] < tg.shape[1]:
        return False
    return float(cv2.matchTemplate(bg, tg, cv2.TM_CCOEFF_NORMED).max()) >= 0.85


def where(frame) -> str:
    """返回场景名：gate / entry / panel / quickmenu / result / town / other。"""
    f = _norm(frame)
    if f is None:
        return "other"
    try:
        import entry_ui
        import gate_scan
        import panel_geom
        if panel_geom.locate(f) is not None:
            return "panel"
        # 菜单要排在 gate 前面：菜单开着时 `gate_scan.is_gate` 可能误判成选图界面
        if quickmenu_open(f):
            return "quickmenu"
        if result_menu_open(f):
            return "result"
        if gate_scan.is_gate(f):
            return "gate"
        # 模板判不出（加载/过渡帧）时用 OCR 认「操作员变更/开始战斗/刷新」
        if entry_ui.is_gate_by_ocr(f):
            return "gate"
        if entry_ui.is_entry(f):
            return "entry"
    except Exception:  # noqa: BLE001
        pass
    try:
        import ui_state
        _st, sc = ui_state.detect(f)
        if float((sc or {}).get("town", 0) or 0) >= 0.5:
            return "town"
    except Exception:  # noqa: BLE001
        pass
    # 最后兜底：右上角文字是城镇独有的「chN. 第N季」就判城镇。
    # 用户 2026-12-15：有些机器上 HUD 模板匹配不出来，人被卡在
    # 「判成非城镇 → 狂按 ESC」的死循环里。文字判据和分辨率/UI 缩放无关。
    try:
        _title = is_town_by_title(f)
        if _title is True:
            return "town"
        # 打进日志：用户端「认不出城镇」时要能看出是 OCR 没读到还是读到了不匹配
        _txt = town_title_text(f)
        if _txt:
            import sys as _sys
            print(f"  [scene] 右上角文字 {_txt} → 不是城镇", file=_sys.stderr,
                  flush=True)
    except Exception as Exc:  # noqa: BLE001
        import sys as _sys
        print(f"  [scene] 城镇 OCR 兜底出错：{Exc}", file=_sys.stderr, flush=True)
    return "other"


# ---------------------------------------------------------------- 城镇 OCR 兜底

import re as _re

#: 城镇右上角副标题的形状：`ch1. 第1季` / `chs. 第2章` 这类。
#: 城镇有、副本没有（副本第二行是「进攻（难度）」）。用户 2026-12-15 确认。
_TOWN_TITLE_RE = _re.compile(r"ch\s*\d+|第\s*\d+\s*[季章]", _re.I)

#: 已知的城镇地名（右上角主标题）。副本的标题是「永庆川」「中央公园」这类
#: 副本名，不会撞。**副标题偶尔 OCR 不出来**（太靠边/被挡），这时靠地名兜底。
#: 2026-12-16 用户日志里就出现过只读到地名、没读到 chN 的情况。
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
    c = _town_ocr_cache
    if c["value"] is not None and now - c["t"] < _TOWN_OCR_TTL:
        return c["value"]
    texts = town_title_text(frame)
    if not texts:
        c.update(t=now, value=None)
        return None
    joined = " ".join(texts)
    # ① 副标题形如 `chN. 第N季` → 确定是城镇
    if _TOWN_TITLE_RE.search(joined):
        c.update(t=now, value=True)
        return True
    # ② 只有主标题时，看是不是已知城镇地名（副标题 OCR 不出来时的兜底）
    for name in _TOWN_NAMES:
        if name in joined:
            c.update(t=now, value=True)
            return True
    c.update(t=now, value=False)
    return False


def is_free_town(frame) -> bool:
    """是不是**干净的城镇**（没有任何浮层）。

    先走快速判据（`where`）；判不出来时用**右上角文字**兜底 ——
    城镇有 `chN. 第N季`，副本没有（用户 2026-12-15 的方案）。
    这样「城镇误判成副本 → 狂按 ESC」就不会再发生。
    """
    if where(frame) == "town":
        return True
    by_title = is_town_by_title(frame)
    return by_title is True
