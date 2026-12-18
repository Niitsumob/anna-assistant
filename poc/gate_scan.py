"""波动门选图界面：节点识别（颜色档）+ 通关奖励图标识别。

## 界面长什么样（1280×720 基准，见 `poc/out/gate_now.png`）

左边是地图，上面 5~7 个六边形副本节点，**位置随机**；
选中某个节点后，右边「通关奖励」那一行会显示这一关的奖励（最多 5 格）；
地图右下是「刷新」按钮，点一次把这一批节点**整体重随**（消耗金币）。

    选中节点            638, 233   黄色（会画得更大、带光晕）
    未选中节点          220,324 / 730,324 / 220,409 / 390,409 / 645,409 / 730,409
    通关奖励 4~5 格      (846, 315) 起，每格 49×47，间距 62.5
    刷新按钮             中心 (746, 511)

## 识别思路（为什么不写死坐标）

1. **节点**：节点是**高饱和 + 高亮度**的六边形；地图底纹和发光线都是暗的
   （实测地图线 V≈30~100，节点 V≈180~250）。所以

       mask = (S > 90) & (V > 150)

   就能把节点整块摘出来，再用尺寸/实心度/长宽比筛掉地图碎片和左侧立绘。

2. **颜色档**：对节点内部的高饱和像素统计「红/黄/绿/蓝/紫」五个**色带**的占比，
   占比最大的那个 ≥45% 就是它；两个以上色带都 ≥25% 判成「彩」。
   实测 7 个节点每个都是 1.00 / 0.00 —— 干净得可以直接当判据。
   （客户端素材里只有五色徽章，没有独立的彩虹纹理，所以「彩」只能靠这个混色判据，
     拿不准时输出 "?"，见 `MANIFEST.md` §5.3）

3. **选中态**：选中的那个节点被画得更大（实测 43×48 vs 33×37，面积 1.65 倍），
   而且外面有一圈光晕（外环平均亮度 88 vs 28）。两个信号各自独立，先看面积、
   面积不够区分再看光晕。

4. **奖励区**：**不写死格子坐标**。先用 `gate_reward_title.png`（「通关奖励」四个字）
   在右上区域多尺度找锚点，得到「缩放 + 平移」，再把规范坐标映射过去 ——
   跟 `poc/panel_geom.py` 同一个思路（面板会漂、会缩，写死就点歪）。

5. **奖励图标**：779 张模板逐个 matchTemplate 太慢，见 `RewardMatcher`。

## 干跑

`scan(ctrl, dry_run=True)` 只截图、**不点任何东西**：节点颜色照常识别，
奖励只读当前面板上那一份（归属给选中节点），其它节点标 `rewards_known=False`。

## 重新裁模板

界面改版时用新截图重裁：

    python poc/gate_scan.py --make-templates poc/out/gate_now.png
"""

from __future__ import annotations

import re
import sys
import time
import zlib
from pathlib import Path

from image_io import read_image, write_image
import cv2
import numpy as np

POC_DIR = Path(__file__).resolve().parent
WORKSPACE = POC_DIR.parent
ASSETS = WORKSPACE / "poc" / "assets"
REWARD_DIR = WORKSPACE / "poc" / "assets" / "extracted" / "rewards"

#: `poc/` 里的模块之间是**平铺 import**（`import ui_coords`），
#: 被 tools/ui 那边 import 时要先把 poc 目录塞进 sys.path
if str(POC_DIR) not in sys.path:
    sys.path.insert(0, str(POC_DIR))

BASE_W, BASE_H = 1280, 720

# ---------------------------------------------------------------- 节点

#: 地图区域（1280×720）。左边留 30px 是为了挡住左下角的操作员立绘
#: （立绘是红色长发，V 只有 60~120，本来就过不了 V>150，这里再挡一层）
MAP_ROI = (30, 55, 780, 570)          # x, y, w, h
NODE_S_MIN = 90                       # 饱和度下限
NODE_V_MIN = 150                      # 亮度下限（地图发光线最高只到 ~100）
NODE_MIN_W, NODE_MAX_W = 24, 56
NODE_MIN_H, NODE_MAX_H = 26, 60
NODE_MIN_AREA = 500
NODE_MIN_SOLIDITY = 0.55              # 面积 / 外接矩形面积
NODE_ASPECT = (0.75, 1.35)            # w / h
#: 一批节点 5~7 个（用户 2026-12-12）。少于这个数就不是选图界面 / 认崩了 ——
#: 实测拿别的截图喂进来会误认 1~2 个（彩色 UI 按钮、角色头像），
#: 用条数卡一道比放宽形状判据干净。
MIN_NODES = 3

#: 六色档。顺序 = 界面上的展示顺序 = 配置里的默认优先级（彩最好、蓝最差）
COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")
COLOR_LABELS = {
    "blue": "蓝", "green": "绿", "yellow": "黄",
    "red": "橙", "purple": "紫", "rainbow": "彩",
}

#: OpenCV 的 H 是 0..180。红跨 0 度，所以分两段
COLOR_BANDS: dict[str, tuple[tuple[int, int], ...]] = {
    "red": ((0, 12), (165, 180)),
    "yellow": ((13, 35),),
    "green": ((36, 80),),
    "blue": ((85, 125),),
    "purple": ((126, 164),),
}
#: 主色带占比低于这个 → 认不出（"?"）
BAND_MIN_SHARE = 0.45
#: 两个以上色带都超过这个 → 「彩」
BAND_MIX_SHARE = 0.25
#: 主色带认不出时，至少这么多个色带各自超过 BAND_FAINT_SHARE 也算「彩」
BAND_FAINT_SHARE = 0.12
BAND_FAINT_COUNT = 3

#: 选中态：面积 >= 中位面积 × 这个倍数
SELECTED_AREA_RATIO = 1.25
#: 面积区分不出来时，看外环光晕亮度倍数
SELECTED_GLOW_RATIO = 1.6

# ---------------------------------------------------------------- 奖励区

TITLE_TPL_NAME = "gate_reward_title.png"
REFRESH_TPL_NAME = "gate_refresh.png"

#: 模板左上角在 1280×720 规范坐标里的位置（裁模板时用的就是它）
CANON_TITLE = (838, 286)              # gate_reward_title.png，54×20
CANON_REFRESH = (682, 494)            # gate_refresh.png，128×34
CANON_REFRESH_CENTER = (746, 511)     # 刷新按钮中心（模板找不到时的兜底）

#: 「通关奖励」那 5 个格子在规范坐标里的位置
CANON_SLOT0 = (846, 315)
SLOT_W, SLOT_H = 49, 47
SLOT_PITCH = 62.5
SLOT_COUNT = 5                        # 实测 gate_now.png 是 5 格（不是 4 格）
SLOT_INSET = 3                        # 去掉边框

#: 模板搜索区（比例，相对 1280×720）。收窄是为了快 ——
#: 锚点本来就只会出现在右上那块面板里，放宽只会让 matchTemplate 白跑。
TITLE_SEARCH_REGION = (0.60, 0.35, 0.96, 0.53)
REFRESH_SEARCH_REGION = (0.46, 0.62, 0.70, 0.84)
TITLE_MIN_SCORE = 0.70
REFRESH_MIN_SCORE = 0.72

# ---------------------------------------------------------------- 匹配器

#: 奖励图标统一缩到这个尺寸再比（三通道，**不能只用灰度**：
#: 芯片类图标形状一样、只有颜色不同，灰度下几乎是同一个东西）
MATCH_SIZE = 48
#: 粗筛缩到 12×12×3 = 432 维，先挑 top-K 再全尺寸精确匹配
COARSE_SIZE = 12
TOP_K = 8
#: 查询窗要试的「平移」（像素，相对规范坐标）
QUERY_OFFSETS = (-2, 0, 2)
#: 查询窗要试的「裁剪尺寸」。实测这一步**非常敏感**：
#: 同一张图 43×41 直接拉到 48×48 得 0.98，多切 2 行成 43×43 再拉只剩 0.70 ——
#: 图标里全是高频细节，5% 的尺度差就能毁掉匹配。
#: 所以正负各来一档，宁可多算 3 倍。
QUERY_SIZES = ((43, 41), (41, 39), (45, 43))
#: 查询窗基准边长（比最大变体再外扩，保证 27 个变体都切得出来）
SLOT_BASE = 51
#: 比对前先高斯模糊。图标里全是高频细节，不模糊时**位置差 1px 就掉 0.2 分**
#: （实测 jitter=0 全中，jitter=1 只剩 55%）；模糊后同一个抖动还能有 92~95%。
BLUR_SIGMA = 1.0
#: 全尺寸相关系数低于这个就认为「不认识」（宁可输出 "?"，也别报错名字）
MIN_SCORE = 0.80
#: 空格的灰度标准差上限（实测空格 5.0~8.5，有图标 23.5）
EMPTY_STD = 10.0
#: 空格的饱和度上限（空格底色是灰蓝，S 均值 ~71，有图标 ~126）
EMPTY_SAT = 130.0


# ================================================================ 基础


def _imread(path) -> np.ndarray | None:
    return read_image(path)


def normalize(frame) -> np.ndarray | None:
    """先归一化到 1280×720，几何才是同一个尺度。"""
    if frame is None:
        return None
    frame = np.asarray(frame)
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    elif frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    h, w = frame.shape[:2]
    if (w, h) == (BASE_W, BASE_H):
        return frame
    return cv2.resize(frame, (BASE_W, BASE_H), interpolation=cv2.INTER_AREA)


def grab(ctrl) -> np.ndarray | None:
    """从控制器抓一帧。"""
    try:
        return ctrl.post_screencap().wait().get()
    except Exception:  # noqa: BLE001
        try:
            return ctrl.screencap()
        except Exception:  # noqa: BLE001
            return None


def is_ctrl(src) -> bool:
    return not isinstance(src, np.ndarray) and hasattr(src, "post_screencap")


# ================================================================ 几何


class Geom:
    """「缩放 + 平移」映射（跟 panel_geom.Geom 同一个意思）。

    找到锚点模板的左上角 (tx, ty) 和缩放 s 之后：

        实际点 = (tx + s·(规范x − canon_x),  ty + s·(规范y − canon_y))

    奖励格是整体跟着面板缩放的，所以这个单应（均匀缩放 + 平移）够用。
    """

    __slots__ = ("scale", "tx", "ty", "score", "canon")

    def __init__(self, scale: float, tx: float, ty: float, score: float = 0.0,
                 canon: tuple[int, int] = CANON_TITLE):
        self.scale = float(scale)
        self.tx = float(tx)
        self.ty = float(ty)
        self.score = float(score)
        self.canon = canon

    def __repr__(self) -> str:
        return (f"Geom(s={self.scale:.3f}, tx={self.tx:.1f}, ty={self.ty:.1f}, "
                f"score={self.score:.2f})")

    def point(self, xy) -> tuple[int, int]:
        x, y = xy
        cx, cy = self.canon
        return (int(round(self.tx + self.scale * (x - cx))),
                int(round(self.ty + self.scale * (y - cy))))

    def rect(self, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        x0, y0 = self.point((x, y))
        return (x0, y0,
                max(1, int(round(w * self.scale))),
                max(1, int(round(h * self.scale))))

    def crop(self, frame, x, y, w, h, out_size: tuple[int, int] | None = None):
        """按几何裁一块，可选缩放回规范尺寸。越界贴着边裁，彻底没内容返回 None。"""
        frame = normalize(frame)
        if frame is None:
            return None
        x0, y0, ww, hh = self.rect(x, y, w, h)
        H, W = frame.shape[:2]
        if x0 >= W or y0 >= H or x0 + ww <= 0 or y0 + hh <= 0:
            return None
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


def _tpl(name: str) -> np.ndarray | None:
    return _imread(ASSETS / name)


def _gray(img) -> np.ndarray:
    img = np.ascontiguousarray(img)
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def match_template(frame_bgr, tpl_bgr, region=None, scales=None,
                   min_score: float = 0.7, half: bool = True,
                   fine_half: bool = True, prefer: float | None = 1.0,
                   prefer_accept: float = 0.86):
    """在 frame 里找 tpl，返回 (score, scale, x, y)（x,y 是模板左上角）。

    **三段**（先快后准，只有必要时才走慢路径）：

      0. 先按 `prefer`（默认 1.0）在**原分辨率**试一次。画面已经归一化到
         1280×720，UI 正常情况下缩放就是 1.0 —— 命中直接返回，一次
         matchTemplate（~2ms）。实测这一档分数 1.00，阈值 0.86 很安全。
      1. 没命中才做多尺度粗扫，在**半分辨率**上跑 0.02 一档
         （像素只有 1/4、模板只有 1/4，单次快 16 倍）。
      2. 半分辨率先细扫定 scale，再回全分辨率确认（top-2 候选各一次）定位置。

    为什么半分辨率只能用来**定 scale**：标题模板才 54×20，缩一半就是 27×10，
    分数面已经不平滑了，直接拿它给的 scale 当答案会偏 5~10%
    （实测选到 1.085，导致奖励格全部切歪）。所以最后一定要回全分辨率复核。

    `region` 是比例 (x0, y0, x1, y1)；给区域既能提速，也能挡掉别处的误匹配。
    """
    frame = normalize(frame_bgr)
    if frame is None or tpl_bgr is None:
        return None
    fg = _gray(frame)
    tg0 = _gray(tpl_bgr)
    h, w = fg.shape

    ox = oy = 0
    roi = fg
    if region is not None:
        rx0, ry0, rx1, ry1 = region
        ox, oy = int(w * rx0), int(h * ry0)
        roi = fg[oy:int(h * ry1), ox:int(w * rx1)]
    if roi.size == 0:
        return None

    scales = list(scales or [1.0])
    lo, hi = min(scales), max(scales)

    def _sweep(img, tpl, a, b, step, best, sx=1.0, sy=1.0, tpl_k=1.0):
        """在 img 上扫 scale；返回 (score, scale, x, y)（坐标已按 sx,sy 还原）。

        `tpl_k` 是 img 相对原图的分辨率倍率：img 缩了一半，模板也得跟着缩一半，
        否则「s=1.0」在半分辨率上等于把模板放大了一倍。
        """
        rh, rw = img.shape
        s = a
        while s <= b + 1e-9:
            k = s * tpl_k
            t = cv2.resize(tpl, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            if 2 <= t.shape[0] <= rh and 2 <= t.shape[1] <= rw:
                res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
                _mn, mx, _ml, loc = cv2.minMaxLoc(res)
                if best is None or mx > best[0]:
                    best = (float(mx), float(s),
                            int(round(loc[0] * sx)) + ox,
                            int(round(loc[1] * sy)) + oy)
            s += step
        return best

    # ---- 0) 先试「正常缩放」
    if prefer is not None and lo <= prefer <= hi:
        hit = _sweep(roi, tg0, prefer, prefer, 1.0, None)
        if hit is not None and hit[0] >= max(min_score, prefer_accept):
            return hit

    # ---- 1) 多尺度
    if len(scales) == 1:
        best = _sweep(roi, tg0, scales[0], scales[0], 1.0, None)
    elif half and not fine_half:
        # 全程半分辨率（位置精度 ±2px 无所谓时用，例如「刷新」按钮）
        small = cv2.resize(roi, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        best = _sweep(small, tg0, lo, hi, 0.02, None, sx=2.0, sy=2.0, tpl_k=0.5)
    elif half:
        small = cv2.resize(roi, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        coarse = _sweep(small, tg0, lo, hi, 0.02, None, sx=2.0, sy=2.0, tpl_k=0.5)
        best = None
        cands = []
        if coarse is not None:
            s0 = coarse[1]
            fine = _sweep(small, tg0, max(lo, s0 - 0.02), min(hi, s0 + 0.02),
                          0.005, None, sx=2.0, sy=2.0, tpl_k=0.5)
            cands = [s0] + ([fine[1]] if fine is not None else [])
        for cand in cands:
            got = _sweep(roi, tg0, cand, cand, 1.0, None)
            if got is not None and (best is None or got[0] > best[0]):
                best = got
    else:
        best = _sweep(roi, tg0, lo, hi, 0.02, None)
        if best is not None:
            s0 = best[1]
            best = _sweep(roi, tg0, max(lo, s0 - 0.02), min(hi, s0 + 0.02),
                          0.005, best)

    if best is None or best[0] < min_score:
        return None
    return best


def locate_reward_panel(frame) -> Geom | None:
    """在画面右上区域找「通关奖励」标题，返回几何；找不到返回 None。"""
    hit = match_template(frame, _tpl(TITLE_TPL_NAME),
                         region=TITLE_SEARCH_REGION,
                         scales=(0.85, 1.15), min_score=TITLE_MIN_SCORE)
    if hit is None:
        return None
    score, scale, x, y = hit
    return Geom(scale, x, y, score, CANON_TITLE)


def locate_refresh(frame) -> tuple[int, int] | None:
    """找「刷新」按钮，返回按钮中心坐标；找不到返回 None。

    按钮 128×34，全分辨率扫一遍要 5~6ms，所以**全程半分辨率**
    （位置误差 ±2px 对一个 120px 宽的按钮无所谓）。
    """
    hit = match_template(frame, _tpl(REFRESH_TPL_NAME),
                         region=REFRESH_SEARCH_REGION,
                         scales=(0.90, 1.10), min_score=REFRESH_MIN_SCORE,
                         fine_half=False)
    if hit is None:
        return None
    _score, scale, x, y = hit
    tpl = _tpl(REFRESH_TPL_NAME)
    cx = x + tpl.shape[1] * scale / 2.0
    cy = y + tpl.shape[0] * scale / 2.0
    return int(round(cx)), int(round(cy))


# ================================================================ 节点识别


def _color_share(hues: np.ndarray) -> dict[str, float]:
    """每个色带占多少（0~1）。hues 是 OpenCV 的 0..180。"""
    total = int(hues.size)
    if total == 0:
        return {name: 0.0 for name in COLOR_BANDS}
    out = {}
    for name, spans in COLOR_BANDS.items():
        c = 0
        for lo, hi in spans:
            c += int(((hues >= lo) & (hues <= hi)).sum())
        out[name] = c / float(total)
    return out


def classify_colors(shares: dict[str, float]) -> tuple[str, float]:
    """色带占比 → (颜色名, 置信度)。认不出返回 ("?", 占比)。"""
    ranked = sorted(shares.items(), key=lambda kv: -kv[1])
    best, best_share = ranked[0]
    if best_share >= BAND_MIN_SHARE:
        mixed = [n for n, v in ranked if v >= BAND_MIX_SHARE]
        if len(mixed) >= 2:
            return "rainbow", best_share
        return best, best_share
    faint = [n for n, v in ranked if v >= BAND_FAINT_SHARE]
    if len(faint) >= BAND_FAINT_COUNT:
        return "rainbow", best_share
    return "?", best_share


def find_nodes(frame) -> list[dict]:
    """找地图上所有六边形副本节点。

    返回按「从上到下、从左到右」排好序的列表，每项：

        {"x", "y", "color", "share", "shares", "selected",
         "w", "h", "area", "glow"}
    """
    frame = normalize(frame)
    if frame is None:
        return []
    x0, y0, w, h = MAP_ROI
    roi = frame[y0:y0 + h, x0:x0 + w, :3]
    if roi.size == 0:
        return []

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    hue = hsv[..., 0].astype(np.int32)
    sat = hsv[..., 1].astype(np.int32)
    val = hsv[..., 2].astype(np.int32)
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

    mask = ((sat > NODE_S_MIN) & (val > NODE_V_MIN)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    n, lab, stats, _cents = cv2.connectedComponentsWithStats(mask, 8)
    nodes: list[dict] = []
    for i in range(1, n):
        bx, by, bw, bh, area = (int(stats[i][0]), int(stats[i][1]),
                                int(stats[i][2]), int(stats[i][3]),
                                int(stats[i][4]))
        if not (NODE_MIN_W <= bw <= NODE_MAX_W and NODE_MIN_H <= bh <= NODE_MAX_H):
            continue
        if area < NODE_MIN_AREA:
            continue
        solidity = area / float(bw * bh)
        if solidity < NODE_MIN_SOLIDITY:
            continue

        # 「节点 + 下方宝箱徽章」会连成一块（2026-12-13 用户截图实测）：
        # 高度被拉长、长宽比掉到 0.6 左右，按纯节点判会被整个漏掉。
        # 宝箱徽章在节点正下方、和节点左右居中，所以把它裁掉再判。
        nb_h = bh
        merged = bw / float(bh) < NODE_ASPECT[0]
        if merged:
            nb_h = _node_height(hsv, lab, i, bx, by, bw, bh)
            if not (NODE_ASPECT[0] <= bw / float(nb_h) <= NODE_ASPECT[1]):
                continue
        # 徽章每个节点都要查：连体时是「是不是节点」的佐证，
        # 不连体时（徽章被选中放大挤开等）也照样要标 chest。
        badge = _has_badge(frame, x0 + bx + bw // 2,
                           y0 + by + nb_h // 2, bw, nb_h)
        if merged and not badge:
            # 高瘦但不是「节点+宝箱」：多半是地图上的别的东西，不是节点
            continue

        sub = (lab[by:by + nb_h, bx:bx + bw] == i)
        hues = hue[by:by + nb_h, bx:bx + bw][sub]
        sats = sat[by:by + nb_h, bx:bx + bw][sub]
        hues = hues[sats > NODE_S_MIN]
        shares = _color_share(hues)
        color, share = classify_colors(shares)

        # 外环光晕：bbox 外扩 6px 那一圈的平均亮度（选中态有光晕）
        pad = 6
        gy0, gy1 = max(0, by - pad), min(roi.shape[0], by + bh + pad)
        gx0, gx1 = max(0, bx - pad), min(roi.shape[1], bx + bw + pad)
        ring = gray[gy0:gy1, gx0:gx1]
        ring_mask = np.ones(ring.shape, dtype=bool)
        ring_mask[(by - gy0):(by - gy0 + bh), (bx - gx0):(bx - gx0 + bw)] = False
        glow = float(ring[ring_mask].mean()) if ring_mask.any() else 0.0

        nodes.append({
            "x": x0 + bx + bw // 2,
            "y": y0 + by + nb_h // 2,
            "color": color,
            "share": round(float(share), 3),
            "shares": {k: round(v, 3) for k, v in shares.items()},
            "selected": False,
            "w": bw, "h": nb_h, "area": area,
            "glow": round(glow, 1),
            "chest": badge,
        })

    _mark_selected(nodes)
    nodes.sort(key=lambda nd: (nd["y"] // 40, nd["x"]))
    return nodes


#: 宝箱徽章模板（2026-12-13 从实机截图裁的）
BADGE_TPL_PATH = WORKSPACE / "poc" / "assets" / "wavegate_chest_badge.png"
_badge_tpl: np.ndarray | None | bool = False


def _badge_template():
    global _badge_tpl
    if _badge_tpl is False:
        _badge_tpl = _imread(BADGE_TPL_PATH) if BADGE_TPL_PATH.exists() else None
    return _badge_tpl


def _badge_gray(im) -> np.ndarray:
    """把徽章转成「只看图案、不看背景」的灰度图。

    2026-12-16 用户反馈宝箱没认出来：模板背景是深色，而实机徽章贴在
    **绿色节点边缘**上，直接灰度相关只有 0.68（阈值 0.8）。
    做法：只保留**金色像素**（徽章本体），其余置 0 —— 背景色就不影响了。
    """
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    gold = ((h >= 8) & (h <= 38) & (s > 80) & (v > 90)).astype(np.float32)
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return gray * gold


def _template_gray(im) -> np.ndarray:
    return _badge_gray(im)


def _has_badge(frame, cx, cy, bw, bh) -> bool:
    """节点下方有没有宝箱徽章。

    比的是**金色图案**而不是整块图（见 `_badge_gray`）：
    同一张徽章贴在深色/绿色背景上都能认出来。
    """
    tpl = _badge_template()
    if tpl is None:
        return False
    fh, fw = frame.shape[:2]
    y0 = max(0, int(cy - bh // 2))
    y1 = min(fh, int(cy + bh // 2 + 40))
    x0 = max(0, int(cx - bw))
    x1 = min(fw, int(cx + bw))
    roi = frame[y0:y1, x0:x1, :3]
    if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
        return False
    t = _template_gray(tpl)
    r = _badge_gray(roi)
    # 模板里金色像素太少说明模板本身有问题，退回原来的整块匹配
    if (t > 0).sum() < 80:
        res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
        return float(res.max()) >= BADGE_SCORE
    res = cv2.matchTemplate(r, t, cv2.TM_CCOEFF_NORMED)
    return float(res.max()) >= BADGE_GOLD_SCORE


#: 徽章模板匹配阈值（真 0.99 / 假 ≤0.37，0.8 足够分干净）
BADGE_SCORE = 0.80
#: 只比金色图案时的阈值（背景已去掉，分数会更高；见 `_has_badge`）
BADGE_GOLD_SCORE = 0.55


def _node_height(hsv, lab, i, bx, by, bw, bh) -> int:
    """去掉底部连着的徽章后，节点本身的像素高度。

    从连通块底部往上找**最早那行**明显变窄的位置（<= 最宽行的 60%），
    更上面的杂点（阴影、地图纹理）不会把它带偏。
    """
    sub = (lab[by:by + bh, bx:bx + bw] == i)
    sat = hsv[..., 1][by:by + bh, bx:bx + bw]
    solid = (sub & (sat > NODE_S_MIN)).sum(axis=1)
    peak = max(1, int(solid.max()))
    for r in range(int(bh * 0.5), bh):
        if solid[r] <= peak * 0.60:
            return max(1, r)
    return max(1, bh)


def _mark_selected(nodes: list[dict]) -> None:
    """标出「当前选中」那个：先看面积，面积分不出来再看外环光晕。"""
    if not nodes:
        return
    for nd in nodes:
        nd["selected"] = False
    if len(nodes) == 1:
        nodes[0]["selected"] = True
        return
    areas = sorted(nd["area"] for nd in nodes)
    med = areas[len(areas) // 2] or 1
    biggest = max(nodes, key=lambda nd: nd["area"])
    if biggest["area"] >= SELECTED_AREA_RATIO * med:
        biggest["selected"] = True
        return
    glows = sorted(nd["glow"] for nd in nodes)
    med_g = glows[len(glows) // 2] or 1.0
    brightest = max(nodes, key=lambda nd: nd["glow"])
    if brightest["glow"] >= SELECTED_GLOW_RATIO * med_g:
        brightest["selected"] = True


# ================================================================ 奖励匹配


class RewardMatcher:
    """779 张奖励图标的匹配器（**识别速度的关键**）。

    ## 为什么不能直接暴力比

    779 张模板逐个 `cv2.matchTemplate`：一个格子 779 次调用（读盘另算），
    4 个格子就是 3000+ 次，实测秒级，不可接受。

    ## 分层做法

    1. **一次性预计算**（第一次用到时，之后常驻内存）：
       每张模板 `INTER_AREA` 缩到 48×48 **三通道** → 去均值 + L2 归一化，
       存成 (779, 48, 48, 3) 的 uint8（5.4MB）；再另存一份 12×12×3 = 432 维的
       粗特征 (779, 432) float32。
       归一化后「两个向量的点积」= 皮尔逊相关 = `TM_CCOEFF_NORMED`
       （同尺寸时），于是精确匹配退化成一次矩阵乘法。

    2. **粗筛**：查询图同样做 432 维粗特征，`coarse @ q` 一次算出 779 个分数
       （779×432 ≈ 34 万次乘加 → 0.2ms），取 top-8。

    3. **精筛**：top-8 再用 48×48 全尺寸点积精确比。

    4. **对齐容错**：查询窗在规范坐标里试 3×3 个平移（±2px）× 3 个裁剪尺寸
       （±5%），共 27 个变体，取最高分。这一步是刚需：
       实测同一张图 43×41 直接拉到 48×48 得 0.98，只多切 2 行成 43×43 就掉到 0.70。

    5. **只匹配非空格子**：空格子是灰蓝渐变（灰度 std ≈5~8、S 均值 ≈71），
       先按 `EMPTY_STD` / `EMPTY_SAT` 剔掉。

    6. **结果缓存**：同一批节点刷新前奖励不变，用「格子图的 crc32」当 key。

    ## 准确性

    全尺寸分数 < `MIN_SCORE` 时返回 `"?"`（宁可不认识，也不报错名字）。
    """

    def __init__(self, tpl_dir: Path | str = REWARD_DIR, size: int = MATCH_SIZE,
                 coarse: int = COARSE_SIZE, top_k: int = TOP_K):
        self.dir = Path(tpl_dir)
        self.size = int(size)
        self.coarse = int(coarse)
        self.top_k = int(top_k)
        self.names: list[str] = []
        self._raw: np.ndarray | None = None       # (N, size, size, 3) uint8
        self._coarse: np.ndarray | None = None    # (N, coarse*coarse*3) 归一化
        self._cache: dict[int, dict] = {}
        self.build_ms = 0.0

    # ---- 预计算

    @staticmethod
    def _norm_vec(img) -> np.ndarray:
        v = np.asarray(img, dtype=np.float32).ravel()
        v = v - v.mean()
        n = float(np.linalg.norm(v))
        return v / n if n > 1e-6 else v

    def _prep(self, img_bgr) -> np.ndarray:
        """缩到 size×size 的三通道 uint8，再轻微模糊（抗位移，见 BLUR_SIGMA）。"""
        img = np.asarray(img_bgr)
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        if img.shape[:2] != (self.size, self.size):
            img = cv2.resize(img, (self.size, self.size),
                             interpolation=cv2.INTER_AREA)
        img = np.ascontiguousarray(img, dtype=np.uint8)
        if BLUR_SIGMA > 0:
            img = cv2.GaussianBlur(img, (3, 3), BLUR_SIGMA)
        return img

    def _coarse_of(self, img48: np.ndarray) -> np.ndarray:
        small = cv2.resize(img48, (self.coarse, self.coarse),
                           interpolation=cv2.INTER_AREA)
        return self._norm_vec(small)

    def _ensure(self) -> None:
        if self._raw is not None:
            return
        t0 = time.perf_counter()
        names: list[str] = []
        raw: list[np.ndarray] = []
        coarse: list[np.ndarray] = []
        for path in sorted(self.dir.glob("*.PNG")):
            img = _imread(path)
            if img is None or img.size == 0:
                continue
            r = self._prep(img)
            names.append(path.stem)
            raw.append(r)
            coarse.append(self._coarse_of(r))
        self.names = names
        self._raw = (np.asarray(raw, dtype=np.uint8) if raw
                     else np.zeros((0, self.size, self.size, 3), np.uint8))
        self._coarse = (np.vstack(coarse).astype(np.float32) if coarse
                        else np.zeros((0, self.coarse * self.coarse * 3), np.float32))
        self.build_ms = (time.perf_counter() - t0) * 1000.0

    @property
    def count(self) -> int:
        self._ensure()
        return len(self.names)

    # ---- 查询变体

    @staticmethod
    def variants(base: np.ndarray) -> list[np.ndarray]:
        """从 51×51 基准窗切 27 个 48×48 变体（9 平移 × 3 尺寸）。

        模糊必须跟模板那边一致（`_prep` 里也模糊），否则分数对不上。
        """
        out: list[np.ndarray] = []
        mid = base.shape[0] / 2.0
        for (w, h) in QUERY_SIZES:
            for dy in QUERY_OFFSETS:
                for dx in QUERY_OFFSETS:
                    x0 = int(round(mid - w / 2.0 + dx))
                    y0 = int(round(mid - h / 2.0 + dy))
                    patch = base[y0:y0 + h, x0:x0 + w]
                    if patch.shape[0] != h or patch.shape[1] != w:
                        continue
                    v = cv2.resize(patch, (MATCH_SIZE, MATCH_SIZE),
                                   interpolation=cv2.INTER_AREA)
                    v = np.ascontiguousarray(v, dtype=np.uint8)
                    if BLUR_SIGMA > 0:
                        v = cv2.GaussianBlur(v, (3, 3), BLUR_SIGMA)
                    out.append(v)
        return out

    #: 变体列表里「正中那个」的下标：第 1 个尺寸块的 (0,0) 偏移 = 4
    CENTER_VARIANT = 4

    # ---- 匹配

    def match(self, base: np.ndarray, detail: bool = False) -> dict:
        """认一个格子。`base` 是 51×51（规范尺寸）的格子窗。

        返回 {"name", "score", "top"}；认不出时 name 是 "?"。
        """
        self._ensure()
        base = np.ascontiguousarray(base)
        key = zlib.crc32(base.tobytes())
        hit = self._cache.get(key)
        if hit is None:
            vs = self.variants(base)
            if not vs or not self.names:
                hit = {"name": "?", "score": 0.0, "top": []}
            else:
                q_c = self._coarse_of(vs[self.CENTER_VARIANT])
                cs = self._coarse @ q_c
                k = min(self.top_k, cs.shape[0])
                idx = np.argpartition(-cs, k - 1)[:k]
                q_f = np.vstack([self._norm_vec(v) for v in vs])   # (27, D)
                t_f = np.vstack([self._norm_vec(self._raw[int(i)])
                                 for i in idx])                    # (k, D)
                scores = q_f @ t_f.T                               # (27, k)
                flat = np.argmax(scores)
                vi, ki = np.unravel_index(flat, scores.shape)
                best = float(scores[vi, ki])
                order = np.argsort(-scores.max(axis=0))
                top = [(self.names[int(idx[j])],
                        round(float(scores[:, j].max()), 4)) for j in order]
                hit = {"name": self.names[int(idx[ki])] if best >= MIN_SCORE else "?",
                       "best": self.names[int(idx[ki])],
                       "score": round(best, 4),
                       "top": top[:5]}
            if len(self._cache) > 512:
                self._cache.clear()
            self._cache[key] = hit
        if detail:
            return dict(hit)
        return {"name": hit["name"], "score": hit["score"],
                "best": hit.get("best", hit["name"])}

    def match_many(self, bases, detail: bool = False) -> list[dict]:
        return [self.match(b, detail=detail) for b in bases]


_MATCHER: RewardMatcher | None = None


def reward_matcher() -> RewardMatcher:
    """全进程共用一个匹配器（模板特征只算一次）。"""
    global _MATCHER
    if _MATCHER is None:
        _MATCHER = RewardMatcher()
    return _MATCHER


def is_empty_slot(patch_bgr) -> bool:
    """空格子判据：灰蓝渐变、几乎没有结构。

    实测：空格 std ≈5.0~8.5、S 均值 ≈71；有图标的格子 std ≈23.5、S 均值 ≈126。
    """
    if patch_bgr is None or patch_bgr.size == 0:
        return True
    g = cv2.cvtColor(np.ascontiguousarray(patch_bgr), cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(np.ascontiguousarray(patch_bgr), cv2.COLOR_BGR2HSV)
    return bool(g.std() < EMPTY_STD and hsv[..., 1].mean() < EMPTY_SAT)


def slot_patches(frame, geom: Geom | None = None) -> list[tuple[int, np.ndarray]]:
    """切出所有奖励格，返回 [(格号, 51×51 基准窗)]（**空格也在里面**）。

    空/非空由调用方用 `is_empty_slot()` 判 —— 这里统一给基准窗，
    匹配器要在这上面切 27 个变体。
    """
    frame = normalize(frame)
    if frame is None:
        return []
    geom = geom or locate_reward_panel(frame)
    if geom is None:
        geom = Geom(1.0, CANON_TITLE[0], CANON_TITLE[1], 0.0, CANON_TITLE)
    out = []
    for i in range(SLOT_COUNT):
        cx = CANON_SLOT0[0] + i * SLOT_PITCH + SLOT_W / 2.0
        cy = CANON_SLOT0[1] + SLOT_H / 2.0
        base = geom.crop(frame, cx - SLOT_BASE / 2.0, cy - SLOT_BASE / 2.0,
                         SLOT_BASE, SLOT_BASE, (SLOT_BASE, SLOT_BASE))
        if base is None:
            continue
        out.append((i, base))
    return out


def slot_interior(base: np.ndarray) -> np.ndarray:
    """从 51×51 基准窗里取出格子内部（43×41，用来判空）。"""
    h, w = base.shape[:2]
    bw, bh = QUERY_SIZES[0]
    x0 = (w - bw) // 2
    y0 = (h - bh) // 2
    return base[y0:y0 + bh, x0:x0 + bw]


def read_rewards(frame, geom: Geom | None = None, detail: bool = False) -> dict:
    """读「通关奖励」那一行的图标。

    返回 {"ok": bool, "items": [{"slot","name","score","top"?}], "geom": Geom|None}。
    `ok=False` 表示奖励区没定位到（geometry 认不出），items 为空。
    `name` 为 "?" 表示这一格有东西但认不出（见 item["best"] / item["score"]）。
    """
    frame = normalize(frame)
    if frame is None:
        return {"ok": False, "items": [], "geom": None, "reason": "空画面"}
    geom = geom or locate_reward_panel(frame)
    if geom is None:
        return {"ok": False, "items": [], "geom": None, "reason": "没找到「通关奖励」"}
    patches = [(i, b) for i, b in slot_patches(frame, geom)
               if not is_empty_slot(slot_interior(b))]
    if not patches:
        return {"ok": True, "items": [], "geom": geom}
    res = reward_matcher().match_many([b for _i, b in patches], detail=detail)
    items = []
    for (slot, _base), m in zip(patches, res):
        item = {"slot": slot, "name": m["name"], "score": m["score"]}
        if m.get("best") and m["best"] != m["name"]:
            item["best"] = m["best"]
        if detail and "top" in m:
            item["top"] = m["top"]
        items.append(item)
    return {"ok": True, "items": items, "geom": geom}


# ================================================================ 主入口


def is_gate(frame) -> bool:
    """选图界面有刷新按钮，或同时出现通关奖励面板和地图节点。

    城镇的 NPC 图标也可能被认成三个节点，不能只凭数量判断。
    """
    frame = normalize(frame)
    if frame is None:
        return False
    if locate_refresh(frame) is not None:
        return True
    panel = locate_reward_panel(frame)
    # 日常任务页也可能匹配到「通关奖励」，但位置偏右约 230px。
    return (panel is not None and abs(panel.tx - CANON_TITLE[0]) <= 60
            and abs(panel.ty - CANON_TITLE[1]) <= 35 and len(find_nodes(frame)) >= 3)


_REWARD_LIB = None


#: 「1人副本奖励可获得次数」那一行在 1280×720 里的位置（右下）
ATTEMPTS_ROI = (900, 480, 1060, 540)
_OCR = None


def _ocr():
    global _OCR
    if _OCR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR()
        except Exception:  # noqa: BLE001
            _OCR = False
    return _OCR or None


def read_attempts(frame):
    """读「奖励可获得次数 N / 6」，返回 (当前, 上限)；读不到返回 (None, None)。

    用户 2026-12-12：次数上限 6、每天恢复 3。次数还在 4~6 的时候换号会亏次数，
    所以要把它读出来，让主循环决定「先随便打几把把次数耗到 3」。
    """
    frame = normalize(frame)
    eng = _ocr()
    if frame is None or eng is None:
        return None, None
    x0, y0, x1, y1 = ATTEMPTS_ROI
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return None, None
    big = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    try:
        results, _ = eng(big)
    except Exception:  # noqa: BLE001
        return None, None
    for _box, text, score in (results or []):
        if not text or score is None or score < 0.5:
            continue
        t = text.replace(" ", "")
        m = re.match(r"^(\d+)\s*/\s*(\d+)$", t)
        if m:
            return int(m.group(1)), int(m.group(2))
        digits = [int(x) for x in re.findall(r"\d+", t)[:2]]
        if len(digits) == 2:
            return digits[0], digits[1]
    return None, None


def reward_lib():
    """奖励图标库（懒加载）。找不到就返回 None，调用方退回素材池那条老路。"""
    global _REWARD_LIB
    if _REWARD_LIB is None:
        try:
            import reward_lib as RL
            _REWARD_LIB = RL.RewardLibrary()
        except Exception:  # noqa: BLE001
            _REWARD_LIB = False
    return _REWARD_LIB or None


_CATALOG = None


def catalog_matcher():
    """人工扣好的图标包（49 个，全颜色档齐全）—— 首选识别器。"""
    global _CATALOG
    if _CATALOG is None:
        try:
            import catalog_lib as CL
            _CATALOG = CL.CatalogMatcher()
        except Exception:  # noqa: BLE001
            _CATALOG = False
    return _CATALOG or None


def _node_reward_names(frame, geom, color=None) -> list[str]:
    """读一个节点右侧「通关奖励」里的名字。

    三条路，从准到糙：
    1. **人工扣的图标包**（46 个，6 个颜色档齐全）—— 跨分辨率/亮度都能认（实测 0.8~0.96）
    2. 游戏内采集的格子图（26 个，缺得多但同源，分数接近 1.0）
    3. 客户端素材池（基本认不出来，仅兜底）

    2026-12-12 用户提醒：奖励图标本来就显示在右边，不用悬停 —— 悬停只是采集阶段
    用来「给图标起名字」的。
    """
    try:
        g = geom or locate_reward_panel(frame)
        if g is not None:
            cx = CANON_SLOT0[0] + SLOT_W / 2.0
            cy = CANON_SLOT0[1] + SLOT_H / 2.0
            px, py = g.point((cx, cy))
            # 奖励只出现在第一格（用户实测）
            slot = frame[py - 30:py + 30, px - 30:px + 30]
            m = catalog_matcher()
            if m is not None and slot.size:
                name, _score = m.best_of(slot, min_score=0.78, color=color)
                if name:
                    return [name]
            lib = reward_lib()
            if lib is not None and slot.size:
                name, _score = lib.identify_at(frame, px, py)
                if name:
                    return [name]
    except Exception:  # noqa: BLE001
        pass
    res = read_rewards(frame, geom)
    if not res["ok"]:
        return []
    return [it["name"] for it in res["items"] if it["name"] != "?"]


def _ui_coords():
    """拿 ui_coords（**所有点击都必须走它**：先移指针再原地 swipe，不然会拖窗口）。"""
    import ui_coords
    return ui_coords


def click_node(ctrl, node, settle: float = 0.6) -> None:
    """点一个节点（原位 swipe，走 ui_coords）。"""
    _ui_coords().click(ctrl, (int(node["x"]), int(node["y"])), settle=settle)


def refresh_anchor(frame):
    """从确认按钮模板定位弹窗。按钮也可能属于别的弹窗，不能单独作为付款依据。"""
    frame = normalize(frame)
    if frame is None:
        return None
    tpl = _imread(ASSETS / "gate_confirm.png")
    if tpl is None:
        return None
    roi = cv2.cvtColor(frame[331:432, 435:870], cv2.COLOR_BGR2GRAY)
    gray = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(roi, gray, cv2.TM_CCOEFF_NORMED))
    if score < 0.85:
        return None
    return x + 435 + gray.shape[1] // 2, y + 331 + gray.shape[0] // 2


def has_refresh_dialog(frame) -> bool:
    return refresh_anchor(frame) is not None


def read_refresh_count(frame, anchor=None):
    """只识别弹窗左下的「刷新次数N」。两档缩放和数字墨迹宽度必须一致。"""
    anchor = anchor or refresh_anchor(frame)
    if not anchor:
        return None
    x, y = anchor
    crop = normalize(frame)[y-44:y-26, x-113:x-32]
    # 数字从第 46 列开始，每个字符约 6px。防止 10 被识别成 0。
    ink = np.flatnonzero((crop[:, 46:].min(axis=2) > 110).sum(axis=0) >= 2)
    if not ink.size or ink[0] > 3:
        return None
    # 单位数右侧留白太多时，识别器会把 7 读成问号。先量宽度再收紧裁剪。
    engine = _ocr()
    if not engine:
        return None
    if ink[-1] < 7:
        return _read_count_text(engine, crop[2:-1, 1:60], 1, crop[1:-1, 1:60])
    width = 2 if ink[-1] < 13 else 3
    if abs(int(ink[-1]) - (6 * width - 2)) > 2:
        return None
    return _read_count_text(engine, crop, width)


def _read_count_text(engine, crop, width, alternate=None):
    digits = None
    for scale in (3, 5):
        big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        try:
            result, _ = engine(big, use_det=False, use_cls=False)
            text, score = result[0]
            match = re.fullmatch(r"刷新次数(0|[1-9][0-9]{0,2})", "".join(text.split()))
            if not match or not (0.85 <= float(score) <= 1.0):
                if digits is None and alternate is not None:
                    return _read_count_text(engine, alternate, width)
                return None
        except Exception:  # OCR 不可用时绝不按零次处理
            return None
        number = match[1]
        if digits is not None and digits != number:
            return None
        if len(number) != width:
            return None
        digits = number
    return int(digits)


def _wait_map(ctrl):
    """等弹窗消失且连续两帧都恢复节点，等待期间不发任何输入。"""
    stable = 0
    for _ in range(28):
        frame = grab(ctrl)
        if (frame is not None and not has_refresh_dialog(frame)
                and len(find_nodes(frame)) >= MIN_NODES):
            stable += 1
            if stable >= 2:
                return True
        else:
            stable = 0
        time.sleep(0.15)
    return False


def refresh_once(ctrl, limit, used=0, frame=None, settle=1.2):
    """返回 (动作, 已用次数, 原因, 刷新按钮)。一次调用至多确认一次。"""
    if used >= limit:
        return "limit", used, "本角色刷新已达上限", None
    ui = _ui_coords()
    frame = frame if frame is not None else grab(ctrl)
    xy = locate_refresh(frame) if frame is not None else None
    if xy is None or len(find_nodes(frame)) < MIN_NODES or has_refresh_dialog(frame):
        return "error", used, "未确认选图界面及刷新按钮，未点击", None
    ui.click(ctrl, xy, settle=min(settle, 0.35))
    for _ in range(12):
        f = grab(ctrl)
        anchor = refresh_anchor(f)
        if anchor:
            count = read_refresh_count(f, anchor)
            if count is not None:
                break
        time.sleep(0.16)
    else:
        return "error", used, "未读清刷新次数，未确认刷新", xy

    # 首次 OCR 可能需要加载模型，确认前必须保证同一个弹窗仍然在场。
    check = grab(ctrl)
    if refresh_anchor(check) != anchor or read_refresh_count(check, anchor) != count:
        return "error", used, "刷新弹窗或次数发生变化，未确认刷新", xy
    x, y = anchor
    if count >= limit or count < used:
        ui.click(ctrl, (x + 110, y), settle=0.25)
        if not _wait_map(ctrl):
            return "error", max(used, count), "取消刷新后未恢复选图界面", xy
        if count < used:
            return "error", used, f"界面次数 {count} 小于本轮已用 {used}，已取消刷新", xy
        return "limit", count, f"游戏已刷新 {count} 次，达到设置上限 {limit}，已取消刷新", xy

    ui.click(ctrl, anchor, settle=1.6)
    if not _wait_map(ctrl):
        return "error", count, "确认刷新后选图界面未恢复，已停止，未重复确认", xy
    return "refreshed", count + 1, "", xy


def click_refresh(ctrl, frame=None, settle=1.2):
    """旧采样工具仍按各自指定的采样轮数刷新。"""
    action, _, _, xy = refresh_once(ctrl, float("inf"), frame=frame, settle=settle)
    return xy if action == "refreshed" else None


#: 「奖励名」的常见前缀写法 → 规范短名（`当前宠物核心` → `宠物核心` 这类）。
#: 来源是 `wavegate_rewards_by_color.json` 的规范名表；认不出就原样保留。
_REWARD_ALIASES: dict[str, str] = {}


def _load_reward_aliases() -> None:
    try:
        import json
        data = json.loads((WORKSPACE / "poc" / "wavegate_rewards_by_color.json")
                          .read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    for color, items in data.items():
        if not isinstance(items, list):
            continue
        for it in items:
            full = str(it.get("name") or "").strip()
            if full:
                _REWARD_ALIASES.setdefault(full, full)


_load_reward_aliases()


def reward_short(name: str, color: str = "") -> str:
    """模板名 → 给人看的短名：`yellow_当前宠物核心级` → `宠物核心`。

    图标包的命名是 `<颜色>_<名字>`，游戏内截图的命名末尾多一个「级」。
    规范表（tiers）里的名字优先；表里没有就只去颜色前缀和末尾「级」。
    """
    s = str(name or "").strip()
    for code in COLORS:
        if s.startswith(code + "_"):
            s = s[len(code) + 1:]
            break
    if s.endswith("级"):
        s = s[:-1]
    if s in _REWARD_ALIASES:
        return s
    # 表里的规范名去掉「当前」前缀后能对上的（`当前宠物核心` 这种旧截图名）
    for full in _REWARD_ALIASES:
        if full and s == "当前" + full:
            return full
    return s or "?"


def _claim_ctx() -> dict:
    """当前这张图标包里「颜色 / 奖励」的上下文（scan 时记下，领奖时用）。"""
    return dict(_CLAIM_CTX)


_CLAIM_CTX: dict = {"color": "", "reward": ""}


def note_claim_context(color: str = "", reward: str = "") -> None:
    _CLAIM_CTX["color"] = color or ""
    _CLAIM_CTX["reward"] = reward or ""


def reward_qty(name: str, color: str = "") -> int | None:
    """从 tiers 表里查某个奖励的规范数量（查不到返回 None）。"""
    try:
        import json
        data = json.loads((WORKSPACE / "poc" / "wavegate_rewards_by_color.json")
                          .read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    for key, items in data.items():
        if not isinstance(items, list):
            continue
        if color and key != color:
            continue
        for it in items:
            if str(it.get("name") or "") == name:
                q = it.get("qty")
                return int(q) if isinstance(q, (int, float)) else None
    return None


def claim_record(raw_name: str, color: str = "") -> dict:
    """面板上认出来的模板名 → 领奖记录（颜色 + 规范名 + 数量）。"""
    color = str(color or "")
    if not color:
        for code in COLORS:
            if str(raw_name or "").startswith(code + "_"):
                color = code
                break
    name = reward_short(raw_name, color=color) if raw_name else ""
    return {"color": color, "reward": name, "qty": reward_qty(name, color)}


#: 历史记录只追加。本次任务用回调接收已确认的奖励，避免混入历史同趟号记录。
claim_listener = None
CLAIMS_PATH = WORKSPACE / "poc" / "out" / "claims.jsonl"

#: 当前趟的上下文（趟号 / 角色名），由 `run_once` 设置、`record_claim` 写入每条记录
_CLAIM_RUN: dict = {"run": 0, "char": ""}


def set_claim_run(run: int, char: str = "") -> None:
    _CLAIM_RUN["run"] = int(run)
    _CLAIM_RUN["char"] = str(char or "")


def record_claim(claims_path=None, color: str = "", reward: str = "",
                 qty=None) -> None:
    """把「这一趟进了什么、领到了什么」追加到侧信道文件（界面运行日志读它）。

    2026-12-13 用户要「一轮跑完能看到这轮拿到多少奖励、按门颜色着色」。
    奖励名在领奖**之前**从面板读（领完就切走了），领到之后追加一行：
        {"at": "12:34:56", "color": "blue", "reward": "宠物核心", "qty": 20}
    写失败不影响刷图 —— 这是纯展示数据。
    """
    try:
        import json
        from datetime import datetime
        path = Path(claims_path or CLAIMS_PATH)
        rec = {"at": datetime.now().strftime("%H:%M:%S"),
               "run": _CLAIM_RUN.get("run", 0),
               "char": _CLAIM_RUN.get("char", ""),
               "color": str(color or ""), "reward": str(reward or ""),
               "qty": qty}
        if claim_listener is not None:
            claim_listener(rec)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def read_claims(claims_path=None) -> list[dict]:
    """读侧信道文件里的领奖记录（坏行跳过）。"""
    import json
    path = Path(claims_path or CLAIMS_PATH)
    out: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(rec, dict):
                out.append(rec)
    except Exception:  # noqa: BLE001
        return []
    return out


def scan(src, dry_run: bool = True, read_reward_icons: bool = True,

         verbose: bool = False, only_idxs: list[int] | None = None) -> dict:
    """扫一帧，输出这批节点。

    `src` 可以是:
      - numpy 画面（1280×720 或任意尺寸，会自动归一化）→ 只读，不点
      - 控制器（有 post_screencap）→ `dry_run=False` 时逐个点节点读奖励

    `only_idxs`：真扫时**只点这些下标的节点**读奖励（None = 全部）。
    筛选流程里候选节点只有几个，没必要把地图上每个副本都点一遍
    （2026-12-13 用户观察：选完一轮后程序把每个副本看了两三遍）。

    返回::

        {"ok": True,
         "nodes": [{"x","y","color","rewards","selected",
                    "share","shares","rewards_known","w","h","area","glow"}, ...],
         "geom": Geom|None, "ms": 耗时}

    颜色 `color` ∈ blue/green/yellow/red/purple/rainbow，认不出是 "?"。
    `rewards` 是模板名（不带 .PNG），认不出的格子用 "?" 占位但不会进列表。
    """
    t0 = time.perf_counter()
    ctrl = src if is_ctrl(src) else None
    frame = grab(ctrl) if ctrl is not None else src
    frame = normalize(frame)
    if frame is None:
        return {"ok": False, "nodes": [], "geom": None, "ms": 0.0,
                "reason": "抓不到画面"}

    nodes = find_nodes(frame)
    if len(nodes) < MIN_NODES:
        return {"ok": False, "nodes": nodes, "geom": None,
                "ms": round((time.perf_counter() - t0) * 1000, 1),
                "reason": f"只找到 {len(nodes)} 个节点（< {MIN_NODES}），"
                          f"不像波动门选图界面"}

    for nd in nodes:
        nd["rewards"] = []
        nd["rewards_known"] = False

    geom = locate_reward_panel(frame)
    selected = next((i for i, nd in enumerate(nodes) if nd["selected"]), None)
    note_claim_context(color=(nodes[selected]["color"] if selected is not None else ""))

    if ctrl is not None and not dry_run:
        # 真扫：只点「需要读奖励」的节点 → 等右侧面板刷新 → 读奖励。
        # 不指定 only_idxs 时全都读（旧行为）。
        read_set = list(range(len(nodes))) if only_idxs is None else list(only_idxs)
        for i in read_set:
            if not (0 <= i < len(nodes)):
                continue
            nd = nodes[i]
            click_node(ctrl, nd, settle=0.6)
            frame2 = normalize(grab(ctrl))
            g2 = locate_reward_panel(frame2) if frame2 is not None else None
            g2 = g2 or geom
            names = _node_reward_names(frame2, g2, color=nd.get("color"))
            nd["rewards"] = names
            nd["rewards_known"] = True
            if verbose:
                print(f"  [gate] 节点 ({nd['x']},{nd['y']}) {nd['color']} "
                      f"奖励 {names}", flush=True)
        # 扫描完把选中态还原，交给决策层去点它要的那个
        if selected is not None and selected not in read_set:
            click_node(ctrl, nodes[selected], settle=0.4)
    elif read_reward_icons and selected is not None:
        # 干跑：只读当前面板那一份，归属给选中节点
        names = _node_reward_names(frame, geom)
        nodes[selected]["rewards"] = names
        nodes[selected]["rewards_known"] = True

    return {"ok": True, "nodes": nodes, "geom": geom,
            "selected": selected,
            "ms": round((time.perf_counter() - t0) * 1000, 1)}


# ================================================================ 模板重裁


def make_templates(frame_path) -> list[Path]:
    """从一张规范截图里重裁 gate_*.png 模板（界面改版时用）。"""
    frame = _imread(frame_path)
    frame = normalize(frame)
    if frame is None:
        raise SystemExit(f"读不到截图：{frame_path}")
    out = []
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, (x, y, w, h) in (
            (TITLE_TPL_NAME, (CANON_TITLE[0], CANON_TITLE[1], 54, 20)),
            (REFRESH_TPL_NAME, (CANON_REFRESH[0], CANON_REFRESH[1], 128, 34))):
        patch = frame[y:y + h, x:x + w]
        path = ASSETS / name
        if not write_image(path, patch):
            raise SystemExit(f"保存失败：{path}")
        out.append(path)
        print(f"  写好 {path}  ({w}×{h})", flush=True)
    return out


# ================================================================ 自测


def _synthetic_frame(icon_names, slots=(0, 1, 2, 3), jitter=0, seed=1234):
    """拼一张假画面：黑底 + 「通关奖励」标题 + 指定奖励图标贴在格子里。"""
    canvas = np.zeros((BASE_H, BASE_W, 3), np.uint8)
    title = _tpl(TITLE_TPL_NAME)
    if title is not None:
        th, tw = title.shape[:2]
        canvas[CANON_TITLE[1]:CANON_TITLE[1] + th,
               CANON_TITLE[0]:CANON_TITLE[0] + tw] = title
    rng = np.random.default_rng(seed)
    for slot, name in zip(slots, icon_names):
        img = _imread(REWARD_DIR / f"{name}.PNG")
        if img is None:
            continue
        w = SLOT_W - 2 * SLOT_INSET
        h = SLOT_H - 2 * SLOT_INSET
        icon = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
        x = int(round(CANON_SLOT0[0] + slot * SLOT_PITCH + SLOT_INSET))
        y = CANON_SLOT0[1] + SLOT_INSET
        if jitter:
            x += int(rng.integers(-jitter, jitter + 1))
            y += int(rng.integers(-jitter, jitter + 1))
        x = max(0, min(BASE_W - w, x))
        y = max(0, min(BASE_H - h, y))
        canvas[y:y + h, x:x + w] = icon
    return canvas


def benchmark(n: int = 4, rounds: int = 20, seed: int = 0,
              jitter: int = 0, verbose: bool = True) -> dict:
    """奖励识别基准：随机取 n 张模板贴到空白画面的格子里，再认回来。

    `jitter` 是贴图位置的随机抖动（像素）：0 = 完全对齐（验收用），
    2 = 模拟几何映射差 2px 的情况（鲁棒性用）。

    报告「冷启动（含读 779 张模板）」「热态单格 / 4 格」和准确率。
    """
    rng = np.random.default_rng(seed)
    pool = sorted(p.stem for p in REWARD_DIR.glob("*.PNG"))
    if len(pool) < n:
        raise SystemExit("模板不够")

    matcher = reward_matcher()
    t_cold = time.perf_counter()
    matcher._ensure()                       # 冷启动：读盘 + 建特征
    cold_ms = (time.perf_counter() - t_cold) * 1000.0

    ok = 0
    total = 0
    per_frame: list[float] = []
    per_slot: list[float] = []
    for _r in range(rounds):
        picks = [str(pool[i]) for i in rng.choice(len(pool), size=n, replace=False)]
        frame = _synthetic_frame(picks, slots=tuple(range(n)), jitter=jitter, seed=_r)
        matcher._cache.clear()              # 每轮都当新帧，别吃缓存
        t0 = time.perf_counter()
        res = read_rewards(frame, Geom(1.0, CANON_TITLE[0], CANON_TITLE[1], 1.0,
                                       CANON_TITLE))
        dt = (time.perf_counter() - t0) * 1000.0
        per_frame.append(dt)
        per_slot.append(dt / max(1, n))
        got = {it["slot"]: it["name"] for it in res["items"]}
        for slot, want in enumerate(picks):
            total += 1
            have = got.get(slot)
            if want == have:
                ok += 1
            elif verbose:
                print(f"    [x] 第{slot}格认错：{want} -> {have}", flush=True)
    per_frame.sort()
    per_slot.sort()
    out = {
        "n": n,
        "rounds": rounds,
        "jitter": jitter,
        "cold_ms": round(cold_ms, 1),
        "templates": len(matcher.names),
        "frame_median_ms": round(per_frame[len(per_frame) // 2], 3),
        "frame_max_ms": round(per_frame[-1], 3),
        "slot_median_ms": round(per_slot[len(per_slot) // 2], 3),
        "accuracy": round(ok / max(1, total), 4),
        "total": total,
    }
    if verbose:
        print(f"  冷启动（读 {out['templates']} 张模板 + 建特征）: {out['cold_ms']:.0f} ms",
              flush=True)
        print(f"  {n} 格/帧 中位 {out['frame_median_ms']:.2f} ms 最大 "
              f"{out['frame_max_ms']:.2f} ms（单格中位 {out['slot_median_ms']:.2f} ms，"
              f"抖动 ±{jitter}px）", flush=True)
        print(f"  准确率 {out['accuracy'] * 100:.1f}%（{ok}/{total}）", flush=True)
    return out


def _main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "--make-templates":
        make_templates(argv[2])
        return 0

    frame_path = (Path(argv[1]) if len(argv) > 1
                  else WORKSPACE / "poc" / "out" / "gate_now.png")
    frame = _imread(frame_path)
    if frame is None:
        print(f"读不到 {frame_path}")
        return 1

    t0 = time.perf_counter()
    res = scan(frame, dry_run=True)
    dt = (time.perf_counter() - t0) * 1000.0
    print(f"== 扫描 {frame_path.name}（{frame.shape[1]}×{frame.shape[0]}）==")
    print(f"ok={res['ok']}  节点 {len(res['nodes'])} 个  "
          f"首次 {dt:.1f} ms（含 779 张模板载入）")
    for nd in res["nodes"]:
        flag = "  ← 选中" if nd["selected"] else ""
        print(f"  ({nd['x']:4d},{nd['y']:4d}) {nd['color']:8s} "
              f"share={nd['share']:.2f} glow={nd['glow']:5.1f} "
              f"bbox={nd['w']}×{nd['h']} rewards={nd['rewards']}{flag}")

    m = reward_matcher()
    print(f"  奖励匹配器：{m.count} 张模板，建索引 {m.build_ms:.0f} ms（一次性）")
    t1 = time.perf_counter()
    find_nodes(frame)
    print(f"  find_nodes 单独 {(time.perf_counter() - t1) * 1000:.1f} ms")
    t1 = time.perf_counter()
    scan(frame, dry_run=True)
    print(f"  热态整帧 scan {(time.perf_counter() - t1) * 1000:.1f} ms")

    geom = res["geom"]
    print(f"  奖励区几何: {geom}")
    if geom is not None:
        detail = read_rewards(frame, geom, detail=True)
        print("  通关奖励明细:")
        for it in detail["items"]:
            top = it.get("top") or []
            print(f"    第{it['slot']}格 {it['name']}  score={it['score']:.3f}  "
                  f"top3={[(n, round(s, 3)) for n, s in top[:3]]}")

    print(f"  刷新按钮: {locate_refresh(frame)}")
    print()
    print("== 奖励匹配基准（贴图完全对齐）==")
    benchmark(jitter=0)
    print("== 奖励匹配基准（贴图位置抖 ±2px，模拟几何映射误差）==")
    benchmark(jitter=2)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(WORKSPACE / "poc"))
    raise SystemExit(_main(sys.argv))
