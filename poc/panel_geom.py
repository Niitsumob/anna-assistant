"""动态定位「副本状态面板」的几何 —— 不再假设头像永远在 x=24 / 行距 39。

## 为什么需要

2026-12-11 实测：同一次游戏会话里，面板的**位置和大小会漂**（差 10~30px，
还带缩放）。写死坐标时，头像裁歪几个像素，模板匹配分就从 0.95+ 掉到 0.2~0.4，
整页 12 行全部认不出。

## 怎么定位

用面板左上角「副本状态面板」这个标题（连同左边箭头）当锚点：

    poc/assets/panel_title.png   是从规范截图（1280×720）裁的标题，
                                 左上角在规范坐标 (24, 10)

在一块画面上多尺度找这个标题，找到它的位置和缩放后，其余所有坐标都按
「同一缩放 + 平移」映射过去：

    实际点 = (tx + s·(规范x − 24),  ty + s·(规范y − 10))

面板是整体缩放/平移的，所以这个单应（均匀缩放 + 平移）够用。

## 用法

    import panel_geom as PG
    geom = PG.locate(frame)
    if geom is None:
        ... 不是面板 / 认不出
    patch = geom.portrait(frame, row)      # 36×33，已经按 geom 缩放并还原
    x, y = geom.point((1235, 698))         # 「退出」按钮的实际位置
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
TITLE_TPL = WORKSPACE / "poc" / "assets" / "panel_title.png"

#: 模板左上角在 1280×720 规范坐标里的位置（裁模板时用的就是它）
CANON_TITLE = (24, 10)

BASE_W, BASE_H = 1280, 720

# ---- 面板内部的规范坐标（都是 1280×720 下的）
ROWS_PER_PAGE = 12
FIRST_ROW_Y = 175
ROW_PITCH = 39
PORTRAIT_X, PORTRAIT_W, PORTRAIT_H = 24, 36, 33
ATTEMPTS_ROI = (945, 4, 70, 25)        # 逆战波动 列的值：x=945..1015，行内偏移 y+4
CURRENT_ROI = (200, 6, 120, 20)        # 角色名右侧的空白，用来判高亮行
STATUS_ROI = (195, 2, 150, 32)         # 每日/每周列那里可能出现的状态字（勘探中/审核中…）

#: 「逆战波动（1人）」表头模板 —— 用来**在整条表头里找这一列**，
#: 而不是写死 x=945（用户 2026-12-12：不同玩家的列位置不一样）
HEADER_TPL = WORKSPACE / "poc" / "assets" / "panel_hdr_wavegate.png"
HEADER_BAND = (138, 182)               # 表头在规范坐标里的纵向搜索区间
HEADER_MIN_SCORE = 0.70

MIN_MATCH = 0.80                       # 标题匹配阈值（低于这个就不当面板）
#: 标题只可能出现在画面左上区域；用它挡掉别处的误匹配
#: （实测教训：阈值 0.55 时在城市里乱匹配出 score=0.60 / scale=0.88 的假面板，
#:   后面所有坐标都基于假几何，越点越偏、最后把面板拖出屏幕）
TITLE_SEARCH_REGION = (0.0, 0.0, 0.45, 0.35)   # x0,y0,x1,y1（比例）


def _imread(path) -> np.ndarray | None:
    """读图。不能用 cv2.imread：Windows 上中文路径会静默返回 None。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def _gray(img) -> np.ndarray:
    if img.ndim == 2:
        return img
    return cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2GRAY)


_TPL_CACHE: dict[str, np.ndarray] = {}


def title_template() -> np.ndarray | None:
    key = str(TITLE_TPL)
    if key not in _TPL_CACHE:
        img = _imread(TITLE_TPL)
        _TPL_CACHE[key] = _gray(img) if img is not None else None
    return _TPL_CACHE[key]


def normalize(frame):
    """先归一化到 1280×720，几何才是同一个尺度。"""
    if frame is None:
        return None
    h, w = frame.shape[:2]
    if (w, h) == (BASE_W, BASE_H):
        return frame
    return cv2.resize(frame, (BASE_W, BASE_H), interpolation=cv2.INTER_AREA)


class Geom:
    """面板的「缩放 + 平移」映射。"""

    __slots__ = ("scale", "tx", "ty", "score")

    def __init__(self, scale: float, tx: float, ty: float, score: float = 0.0):
        self.scale = float(scale)
        self.tx = float(tx)
        self.ty = float(ty)
        self.score = float(score)

    def __repr__(self) -> str:  # 方便打日志
        return f"Geom(s={self.scale:.3f}, tx={self.tx:.1f}, ty={self.ty:.1f}, score={self.score:.2f})"

    # ---- 坐标映射

    def point(self, xy) -> tuple[int, int]:
        x, y = xy
        return (int(round(self.tx + self.scale * (x - CANON_TITLE[0]))),
                int(round(self.ty + self.scale * (y - CANON_TITLE[1]))))

    def rect(self, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        x0, y0 = self.point((x, y))
        return x0, y0, max(1, int(round(w * self.scale))), max(1, int(round(h * self.scale)))

    def crop(self, frame, x, y, w, h, out_size: tuple[int, int] | None = None):
        """按几何裁一块，可选缩放回规范尺寸。越界返回 None。"""
        frame = normalize(frame)
        if frame is None:
            return None
        x0, y0, ww, hh = self.rect(x, y, w, h)
        H, W = frame.shape[:2]
        if x0 < 0 or y0 < 0 or x0 + ww > W or y0 + hh > H:
            # 越界就贴着边裁，别直接丢掉
            x0, y0 = max(0, x0), max(0, y0)
            ww, hh = min(ww, W - x0), min(hh, H - y0)
            if ww <= 2 or hh <= 2:
                return None
        patch = frame[y0:y0 + hh, x0:x0 + ww, :3]
        if patch.size == 0:
            return None
        if out_size is not None and (ww, hh) != out_size:
            patch = cv2.resize(patch, out_size, interpolation=cv2.INTER_AREA)
        return patch.copy()

    # ---- 面板内部元素

    def portrait(self, frame, row: int, pad: int = 0):
        """一行头像，统一还原成 36×33（跟模板同尺寸，才能直接比）。

        pad > 0 时在**规范坐标**里外扩 pad 像素再裁（返回 (36+2pad)×(33+2pad)），
        交给 matchTemplate 自己滑：面板内部行距本身也会变（实测 38.5~39），
        光靠整体平移补不掉，留点余量最稳。
        """
        return self.crop(frame,
                         PORTRAIT_X - pad,
                         FIRST_ROW_Y + ROW_PITCH * row - pad,
                         PORTRAIT_W + 2 * pad, PORTRAIT_H + 2 * pad,
                         (PORTRAIT_W + 2 * pad, PORTRAIT_H + 2 * pad))

    # ---- 表头定位（不写死列位置）

    def to_canonical(self, frame):
        """按几何把画面反变换回 1280×720 规范坐标（用于在规范空间里找表头/裁值）。"""
        frame = normalize(frame)
        if frame is None:
            return None
        if abs(self.scale - 1.0) < 1e-6 and abs(self.tx - CANON_TITLE[0]) < 1e-6 \
                and abs(self.ty - CANON_TITLE[1]) < 1e-6:
            return frame
        s = self.scale
        M = np.float32([[1.0 / s, 0, CANON_TITLE[0] - self.tx / s],
                        [0, 1.0 / s, CANON_TITLE[1] - self.ty / s]])
        return cv2.warpAffine(frame, M, (BASE_W, BASE_H),
                              flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def attempts_span(self, canon) -> tuple[int, int] | None:
        """在表头里找「逆战波动」那一列，返回 (x0, x1)（规范坐标）。

        用户 2026-12-12：这个列在**别人的布局里位置不一样**，不能直接读 x=945。
        所以在整条表头里用模板找。找不到返回 None，调用方退回兜底 ROI。
        """
        tpl = _imread(HEADER_TPL)
        if canon is None or tpl is None:
            return None
        tg = _gray(tpl)
        y0, y1 = HEADER_BAND
        band = _gray(canon)[y0:y1, :]
        if band.shape[0] < tg.shape[0] or band.shape[1] < tg.shape[1]:
            return None
        res = cv2.matchTemplate(band, tg, cv2.TM_CCOEFF_NORMED)
        _mn, mx, _ml, loc = cv2.minMaxLoc(res)
        if mx < HEADER_MIN_SCORE:
            return None
        x0 = int(loc[0])
        return x0 + 8, x0 + tg.shape[1] - 6      # 往里收一点，避开列边框

    def has_attempts(self, frame, row: int, span: tuple[int, int] | None = None,
                     canon=None) -> bool:
        """逆战波动那列不是红字 = 还有次数（0 次是红字）。

        `span` 是 `attempts_span()` 的结果；不给就用兜底 ROI（老行为）。
        """
        y = FIRST_ROW_Y + ROW_PITCH * row
        if span is not None:
            canon = self.to_canonical(frame) if canon is None else canon
            if canon is None:
                return False
            x0, x1 = span
            roi = canon[y + 4:y + PORTRAIT_H - 4, x0:x1, :3]
        else:
            roi = self.crop(frame, ATTEMPTS_ROI[0], y + ATTEMPTS_ROI[1],
                            ATTEMPTS_ROI[2], ATTEMPTS_ROI[3],
                            (ATTEMPTS_ROI[2], ATTEMPTS_ROI[3]))
        if roi is None or roi.size == 0:
            return False
        b, g, r = roi[..., 0].astype(int), roi[..., 1].astype(int), roi[..., 2].astype(int)
        red = (r > 135) & (g < 105) & (b < 105)
        return int(red.sum()) < 6

    def row_status(self, frame, row: int) -> str:
        """这一行的状态字："" / "red" / "amber"。

        出现过的情况（用户 2026-12-11：这类角色进不了副本，忽略即可）：
            勘探中      橙黄色（实测 RGB≈224,180,0）
            露西申请中   红色
            解雇审核中   红色
        不认字、只认颜色，同色的其它状态也能兜住。
        """
        y = FIRST_ROW_Y + ROW_PITCH * row
        roi = self.crop(frame, STATUS_ROI[0], y + STATUS_ROI[1],
                        STATUS_ROI[2], STATUS_ROI[3])
        if roi is None or roi.size == 0:
            return ""
        b, g, r = roi[..., 0].astype(int), roi[..., 1].astype(int), roi[..., 2].astype(int)
        red = int(((r > 150) & (g < 100) & (b < 100)).sum())
        amber = int(((r > 170) & (g > 110) & (g < 215) & (b < 90)).sum())
        if red > 20:
            return "red"
        if amber > 20:
            return "amber"
        return ""

    def current_row(self, frame) -> int | None:
        """高亮（黄底）的那一行 = 正在操控的角色。"""
        best_row, best_score = None, 0.0
        for row in range(ROWS_PER_PAGE):
            y = FIRST_ROW_Y + ROW_PITCH * row
            roi = self.crop(frame, CURRENT_ROI[0], y + CURRENT_ROI[1],
                            CURRENT_ROI[2], CURRENT_ROI[3])
            if roi is None or roi.size == 0:
                continue
            hsv = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2HSV)
            yellow = ((hsv[..., 0] > 12) & (hsv[..., 0] < 45)
                      & (hsv[..., 1] > 90) & (hsv[..., 2] > 70))
            score = float(yellow.mean())
            if score > best_score:
                best_row, best_score = row, score
        return best_row if best_score > 0.5 else None


def locate(frame, min_scale: float = 0.78, max_scale: float = 1.22) -> Geom | None:
    """在画面里找「副本状态面板」标题，返回几何；找不到返回 None。

    只在画面**左上角**那块区域里找（标题本来就只在那儿），既能提速，
    又能挡掉别处的误匹配 —— 实测吃过亏：阈值松的时候在城市画面里匹配到
    score=0.60 的假标题，后面所有坐标全按假几何算，越点越歪。
    """
    frame = normalize(frame)
    tpl0 = title_template()
    if frame is None or tpl0 is None:
        return None
    gray = _gray(frame)
    h, w = gray.shape
    rx0, ry0, rx1, ry1 = TITLE_SEARCH_REGION
    ox, oy = int(w * rx0), int(h * ry0)
    roi = gray[oy:int(h * ry1), ox:int(w * rx1)]
    rh, rw = roi.shape

    # 粗扫：0.02 一档
    best = None
    s = min_scale
    while s <= max_scale + 1e-9:
        t = cv2.resize(tpl0, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        if t.shape[0] <= rh and t.shape[1] <= rw:
            res = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            if best is None or mx > best[0]:
                best = (float(mx), s, loc[0] + ox, loc[1] + oy)
        s += 0.02
    if best is None or best[0] < MIN_MATCH:
        return None

    # 细扫：在最优附近 0.005 一档
    mx0, s0, x0, y0 = best
    lo, hi = max(min_scale, s0 - 0.02), min(max_scale, s0 + 0.02)
    s = lo
    while s <= hi + 1e-9:
        t = cv2.resize(tpl0, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        if t.shape[0] <= rh and t.shape[1] <= rw:
            res = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            if mx > mx0:
                mx0, s0, x0, y0 = float(mx), s, loc[0] + ox, loc[1] + oy
        s += 0.005

    return Geom(s0, x0, y0, mx0)


def is_canonical(geom: Geom | None, tol_scale: float = 0.02, tol_px: float = 6.0) -> bool:
    """几何是否接近规范值（调试/日志用）。"""
    if geom is None:
        return False
    return (abs(geom.scale - 1.0) <= tol_scale
            and abs(geom.tx - CANON_TITLE[0]) <= tol_px
            and abs(geom.ty - CANON_TITLE[1]) <= tol_px)
