"""技能栏识别：从一张 1280×720 游戏截图读出「每个技能格是什么技能」。

技能图标在当前职业与通用宠物、药水中匹配，结果的 name 是步骤标识，可以是资源代号或中文名。
匹配时屏蔽键位文字和等级标记，位置按 1280×720 基准计算。

    from skill_recognizer import recognize_bar
    result = recognize_bar(frame, class_code="GATEKEEPER")
    first = result["top"][0]  # col、key、name、score

识别只依赖模板目录，不需要游戏窗口；战斗循环里直接对截图调用即可。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from image_io import read_image
from keys import normalize_key
import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
# 离线演示的默认职业。战斗时由当前角色配置显式传入。
CLASS_CODE = "BEAST"

#: 格子几何（1280×720 基准）。**两排各自独立起点**。
#: 2026-12-14 直接从实机截图打标尺读出：
#:   上排 Q 左 ≈610，W≈655 … G≈835；然后组间隙 25px，1≈905 … TAB≈1085
#:   下排 SPACE 左 ≈565，A≈610 … V≈835；组间隙 25px，5≈905 … NUM/≈1085
#:   （每格 45，格内图标 40）
#: 上排比下排右移一格（45px），因为上排左侧有 SHIFT 快捷图标。
#: 之前只用单一 X0=568，在真实 720p 帧上整体偏 ~48px（整整一格），
#: 「按 D 查的却是别的格」，下排 CD 遮罩一直检测不到 —— 这是本次的关键 bug。
SLOT = 40
PITCH = 45
#: 组间额外间隙（像素）。实机标尺 + 逐 px 扫描实测：左右两半之间有一条
#: 「杠」，间距比常规 45 多 **10px**（不是之前猜的 25）。验证：上排
#: 565+45*6+10 = 845，下排 520+45*7+10 = 845 —— 两排右组起点重合，且
#: 845 处逐格匹配分数最高（主图标 0.9+）。
GROUP_GAP = 10
#: 左组每排的格数（之后加 GROUP_GAP 再继续）
TOP_GROUP1 = 6      # Q W E R T G
BOT_GROUP1 = 7      # SPACE A S D F C V
X0_TOP = 565
X0_BOT = 520
TOP_Y = 612
BOT_Y = 658

# 旧名保留（有旧脚本引用），默认按下排列处理
X0 = X0_BOT


def slot_x(col: int, top: bool) -> int:
    """列号 → 格子左边缘 x（考虑左组/右组之间的间隙）。"""
    g1 = TOP_GROUP1 if top else BOT_GROUP1
    x0 = X0_TOP if top else X0_BOT
    if col < g1:
        return x0 + PITCH * col
    return x0 + PITCH * col + GROUP_GAP

#: 键位 → 列号（列号即 x = X0 + PITCH * col）。
#: **这是默认布局**（2026-12-14 实机核对过：「Q..G + 1..4 + TAB」/「SPACE..V + 5..7 +
#: NUMLOCK + NUM/」）。只是**兜底默认**：用户可以在软件「技能栏」页重新标定，
#: 标定结果存到 `poc/skillbar.json`，加载时覆盖这里（见 `_apply_binding`）。
TOP_KEYS = ["Q", "W", "E", "R", "T", "G", "1", "2", "3", "4", "TAB"]
BOT_KEYS = ["SPACE", "A", "S", "D", "F", "C", "V", "5", "6", "`", "NUMLOCK", "NUMPAD_DIV"]

#: 用户标定文件。**全局一份，不按角色分**（用户 2026-12-14 说明）：按键是
#: 通用的，不会出现这个角色用 QWE、别的角色用 ZXC 的情况；每个角色不同的
#: 只是技能图标（模板名）和释放顺序/CD。缺失时用上面的默认布局。
BINDING_PATH = WORKSPACE / "poc" / "skillbar.json"

#: 低于这个分数就当「认不出来」（宁缺毋滥：认错比认不出更糟）
MIN_SCORE = 0.50
#: 空格子（没有绑技能）的检测：格子中心带的最小亮度和最小饱和。
#: 2026-12-14 训练场实测：空槽（只剩底图 UI 文字、没图标）中心带 V≈65~95、
#: S 很低；有技能的格子 V 大多 ≥100 且 S 高（红热/蓝白图标）。没图标时
#: 灰度相关仍可能匹配到某个模板（"A"字水印 vs 图标纹理），必须先挡掉。
EMPTY_V_MAX = 96
EMPTY_S_MAX = 55

_CACHE: dict = {"templates": None, "class_code": None}

#: 当前生效的格子偏移 (dx, dy)。
#: 2026-12-14 训练场实测：**同一套 UI 在不同场景/分辨率下会整体偏 1~3px**，
#: 写死 X0/TOP_Y 时城镇帧能到 0.92，训练场实机帧掉到 0.50（几乎全认不出）。
#: 所以进图后先 `calibrate_offset()` 扫一次，之后所有 crop 都带上它。
_OFFSET = [0, 0]


def get_offset() -> tuple[int, int]:
    return _OFFSET[0], _OFFSET[1]


def set_offset(dx: int, dy: int) -> None:
    _OFFSET[0], _OFFSET[1] = int(dx), int(dy)


def load_binding(path: Path | str | None = None) -> dict | None:
    """读取用户标定的技能栏按键绑定，并覆盖 TOP_KEYS / BOT_KEYS。

    文件格式（软件「技能栏」页写）：
        {"top": ["Q", "W", ..., ""], "bottom": ["SPACE", ...]}
    空字符串表示该格没有绑定。文件不存在 / 格式不对时返回 None，保持默认布局。
    """
    global TOP_KEYS, BOT_KEYS
    p = Path(path) if path else BINDING_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        top = [str(k or "") for k in data["top"]]
        bot = [str(k or "") for k in data["bottom"]]
    except Exception:  # noqa: BLE001
        return None
    TOP_KEYS = top[:len(TOP_KEYS)] or TOP_KEYS
    BOT_KEYS = bot[:len(BOT_KEYS)] or BOT_KEYS
    return {"top": list(TOP_KEYS), "bottom": list(BOT_KEYS)}


def save_binding(top: list[str], bottom: list[str],
                 path: Path | str | None = None) -> Path:
    """把用户标定写盘（软件「技能栏」页用），同时立即生效。"""
    p = Path(path) if path else BINDING_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"top": top, "bottom": bottom},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    load_binding(p)
    return p


_load_binding_error: str | None = None
try:
    load_binding()
except Exception as _exc:  # noqa: BLE001
    _load_binding_error = str(_exc)


def slot_key(col: int, top: bool) -> str:
    """某格绑定的按键名（用户标定优先，空字符串 = 没绑定）。"""
    keys = TOP_KEYS if top else BOT_KEYS
    # 界面保留 NUM0 等短标签，执行器检查 VK 之前统一转换为规范键名。
    return (normalize_key(keys[col]) or "") if 0 <= col < len(keys) else ""


# ---------------------------------------------------------------- 键位


def _imread(path: str) -> np.ndarray | None:
    return read_image(path, cv2.IMREAD_UNCHANGED)


def _to_bgr(img: np.ndarray | None) -> np.ndarray | None:
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        alpha = img[..., 3:4].astype(np.float32) / 255.0
        return (img[..., :3] * alpha + 24 * (1 - alpha)).astype(np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img


def _feat(img: np.ndarray, size: int = 64, mask_ui: bool = False):
    """灰度归一化特征（屏蔽格子上的键位字母和 Lv 文字）。"""
    t = cv2.resize(img, (size, size), interpolation=cv2.INTER_CUBIC)
    if mask_ui:
        t = t.copy()
        t[0:15, 0:15] = 0                      # 左上键位字母
        t[int(size * 0.72):size, :] = 0        # 底部 Lv 文字
    g = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    m = g > 2
    gm = g[m]
    return (g - gm.mean()) / (gm.std() + 1e-6), m


def _features(items):
    out = []
    for name, path in items:
        im = _to_bgr(_imread(str(path)))
        if im is None:
            continue
        q, m = _feat(im, mask_ui=True)
        out.append((name, q, m, _hist(im), _gray(im)))
    return out


_STANCE_DIR = WORKSPACE / "poc/assets/skillbar_classes/NONAME/stances"


def _load_templates(class_code: str):
    """每次只匹配当前职业的图标，切号时替换缓存。"""
    from role_skills import icons
    if _CACHE["templates"] is not None and _CACHE["class_code"] == class_code:
        return _CACHE["templates"]
    active = icons(class_code)
    out = _features(active.items())
    if class_code == "NONAME":
        # ↑ + 杀戮姿态后的紫色图标沿用原技能标识、键位和冷却记录。
        out.extend(_features((base, path) for path in _STANCE_DIR.glob("NONAME_*_POWER.PNG")
                             if (base := path.stem.removesuffix("_POWER")) in active))
    _CACHE["templates"] = out
    _CACHE["class_code"] = class_code
    return out


@lru_cache(maxsize=3)
def _excluded_templates(class_code):
    from role_skills import excluded_icons
    return _features(("", path) for path in excluded_icons(class_code))


#: 命名模板相对资源模板的加分。用户人工核对过的名字比资源代号可信：
#: 2026-12-14 实测 SPACE 格「紧急闪避」0.686 vs CLASS_1_QUAKE 0.700 ——
#: 纯灰度相关分不开，但 CLASS_1_QUAKE 肉眼完全不像。给命名模板加一点点分
#: 就能让正确结果胜出，同时不会把真正不匹配的格子误认成命名技能。
NAMED_BONUS = 0.03


def _shift_tile(tile: np.ndarray, sdx: int, sdy: int) -> np.ndarray | None:
    """把 40×40 的格子向四周补边后平移 sdx/sdy，返回新的 40×40。"""
    if sdx == 0 and sdy == 0:
        return tile
    pad = 4
    big = cv2.copyMakeBorder(tile, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    y = pad + sdy
    x = pad + sdx
    out = big[y:y + tile.shape[0], x:x + tile.shape[1]]
    return out if out.shape == tile.shape else None


#: 匹配前在格内做的小范围对齐搜索（像素）。实机图标相对模板常有 1~3px 的整体偏移
#: （技能格左侧被键位字挤占），不补这个偏移分数会从 0.88 掉到 0.32。
#: 2026-12-14 实测「伊西斯的行进」：dx=+2 时 0.879，不补偏移只有 0.32。
MATCH_SHIFT = 3


def _score_one(tile: np.ndarray, templates) -> tuple[str, float]:
    """单个对齐位置下的最佳模板与分数（不做偏移搜索）。"""
    q, mq = _feat(tile, mask_ui=True)
    best = (0.0, "")
    for name, tq, mt, _th, _tg in templates:
        both = mq & mt
        if both.sum() < 150:
            continue
        a = q[both]
        b = tq[both]
        a = (a - a.mean()) / (a.std() + 1e-6)
        b = (b - b.mean()) / (b.std() + 1e-6)
        s = float((a * b).mean())
        if not name.isascii():
            s += NAMED_BONUS       # 中文名 = 用户命名模板，优先
        if s > best[0]:
            best = (s, name)
    return best


@lru_cache(maxsize=1)
def _common_templates():
    """只取中央图案，避开宠物绿框、上方键名、右下 P 标记和药水数量。"""
    from role_skills import PETS, POTIONS
    templates = []
    for name, path in {**PETS, **POTIONS}.items():
        if not path.is_file():
            continue
        source = _to_bgr(_imread(str(path)))
        if source is None:
            continue
        pet = name in PETS
        for size in ((34, 36, 38, 40) if pet else (38, 40, 42)):
            center = size // 2
            icon = cv2.resize(source, (size, size), interpolation=cv2.INTER_AREA)
            patch = icon[center-9:center+11, center-13:center+13]
            templates.append((name, pet, np.ascontiguousarray(patch)))
    return templates


def match_common(tile):
    """相似药瓶必须同时匹配瓶身形状、液体颜色和星光，分差太小就放弃。"""
    # 格子中心允许水平偏移 4 像素、竖直偏移 3 像素。
    area = tile[8:34, 3:37]
    scores = {}
    for name, pet, patch in _common_templates():
        _, corr, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED))
        if corr < (0.66 if pet else 0.74):
            continue
        crop = area[y:y+20, x:x+26]
        diff = cv2.absdiff(crop, patch)
        if diff.mean() > 38:
            continue
        # 药水下半部的颜色能区分外形完全相同的金色与绿色瓶。
        if not pet and diff[10:19, 3:16].mean() > 36:
            continue
        score = corr - float(diff.mean()) / 500
        scores[name] = max(scores.get(name, 0), score)
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    name, score = ranked[0]
    if len(ranked) > 1 and score - ranked[1][1] < 0.04:
        return None
    return name, round(score, 3)


ECHO = "KNIVES_COMMON_KNIVES_MODE"


_COLOR_CLASSES = {"DEVILISH", "KNIVES", "CASTER", "RANGER", "GATEKEEPER"}


@lru_cache(maxsize=len(_COLOR_CLASSES))
def _color_patches(code):
    """艾莉强化原技能，银河红图属于特殊技，李瑟钰和尤莉的旧图只用于排除。"""
    from role_skills import icons, excluded_icons
    patches = []
    sources = list(icons(code).items())
    sources.extend(("", path) for path in excluded_icons(code))
    for name, path in sources:
        variants = [path]
        if code == "KNIVES":
            variants.append(path.parent / "echo" / f"{name}_STACK.PNG")
        elif code == "DEVILISH":
            variants.append(path.parent / "empowered" / f"{name}_P.PNG")
        for source in variants:
            if not source.is_file():
                continue
            icon = _to_bgr(_imread(str(source)))
            if icon is not None:
                resized = cv2.resize(icon, (SLOT, SLOT), interpolation=cv2.INTER_AREA)
                echo = code == "KNIVES" and source != path
                patches.append((ECHO if echo else name, resized[9:28, 6:34].copy(), echo))
    return patches


def _match_color(tile, code):
    # 灰度相关会把雨滴、浅水、河流的发光中心视为同一技能。
    area = tile[5:32, 2:38]
    scores = {}
    for name, patch, echo in _color_patches(code):
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED))
        if code == "KNIVES" and score > 0.60:
            # 原技能与红图的轮廓接近，用实际色差区分。灰色回响只定位，不判就绪。
            crop = area[y:y+patch.shape[0], x:x+patch.shape[1]]
            if echo and crop[:, :, 2].mean() < patch[:, :, 2].mean() * 0.70:
                continue
            if echo or name != ECHO:
                score -= float(cv2.absdiff(crop, patch).mean()) / 400
        key = (name, echo)
        scores[key] = max(score, scores.get(key, 0))
    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    if not ranked or ranked[0][1] < 0.66:
        return None
    (name, echo), score = ranked[0]
    if not name:
        return None
    if len(ranked) > 1 and score - ranked[1][1] < (0.02 if code == "KNIVES" else 0.04):
        return None
    if name != ECHO and not _has_icon_crop(tile):
        return None
    return name, round(score, 3), echo


def echo_ready(tile):
    if tile.shape[:2] != (SLOT, SLOT) or not _has_icon_crop(tile):
        return False
    match = _match_color(tile, "KNIVES")
    return bool(match and match[2])


def _match(tile: np.ndarray, templates, search_shift: int = MATCH_SHIFT
           ) -> tuple[str, float] | None:
    """单格匹配，返回 (模板名, 分数)；低于阈值的返回 None。

    两级策略（性能 vs 准确度）：
      1. 先搜 3 个点（0 / ±shift 水平）——覆盖绝大多数格子，整栏约 0.24s；
      2. 分数不够高（< 0.8）才做 ±1 的细扫，补上需要精确偏移的少数格子。
    5×5 全扫会让整栏从 0.24s 变成 2s，而每次按键都要等这个识别。
    """
    def best_of(shifts):
        b = (0.0, "")
        for sdx, sdy in shifts:
            t = _shift_tile(tile, sdx, sdy)
            if t is None:
                continue
            r = _score_one(t, templates)
            if r[0] > b[0]:
                b = r
        return b

    coarse = [(0, 0)]
    if search_shift > 0:
        coarse += [(search_shift, 0), (-search_shift, 0)]
    best = best_of(coarse)
    if best[0] < 0.7 and search_shift > 0:
        # 只在粗扫分数偏低时补扫 4 个邻点（上下左右），不是 8 点全扫。
        # 阈值 0.8 时 11 格都会触发细扫，整栏 0.5s；0.7 只漏真正难认的几格。
        fine = [(search_shift + dx, dy) for dx, dy in
                ((1, 0), (-1, 0), (0, 1), (0, -1))]
        r = best_of(fine)
        if r[0] > best[0]:
            best = r
    if not best[1] or best[0] < MIN_SCORE:
        return None
    return best[1], round(best[0], 3)


def crop_slot(frame: np.ndarray, col: int, top: bool,
              dx: int | None = None, dy: int | None = None) -> np.ndarray:
    """按列号裁一格。默认带上 `calibrate_offset()` 测出的偏移。"""
    ox, oy = _OFFSET
    x = slot_x(col, top) + (ox if dx is None else dx)
    y = (TOP_Y if top else BOT_Y) + (oy if dy is None else dy)
    return frame[y:y + SLOT, x:x + SLOT]


def _hist(img: np.ndarray) -> np.ndarray:
    """HSV 色相直方图（只看格子中心的 20×20，避开键位字/Lv 字）。"""
    t = cv2.resize(img, (SLOT, SLOT), interpolation=cv2.INTER_AREA)
    c = t[10:30, 10:30]
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0].astype(np.int32)          # 0..179
    hist = np.bincount(h.ravel(), minlength=180).astype(np.float32)
    return hist / max(hist.sum(), 1)


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum())) or 1e-6
    return float((a * b).sum() / d)


def _gray(tile: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY).astype(np.float32)


def score_at(frame: np.ndarray, templates, cols, dx: int, dy: int) -> tuple[float, int]:
    """一个偏移下的「整条技能栏匹配质量」，用于校准。

    返回 (均分, 命中数)。均分只在**有图标的格子**上统计，否则空格子
    会把均分稀释掉：训练场整条栏都能放技能时 14 格有图标、9 格是空的，
    把空的也算进去，均分就被拉平到 (0,+2) 这种错位也会赢 —— 实测就是
    这样把 14 格识别压成 4 格的。

    单项分数取两路最大：
      1. 灰度相关（原来的方法）；
      2. 色相直方图相关 —— 任意两个技能图标都偏红热色调时灰度相关
         分不开，色相对「红热 vs 蓝白」敏感，偏移错位时也会明显掉分。
    """
    total = 0.0
    n_icons = 0
    for col, top in cols:
        tile = crop_slot(frame, col, top, dx=dx, dy=dy)
        if tile.shape[:2] != (SLOT, SLOT):
            continue
        if not _has_icon_crop(tile):
            continue
        q, mq = _feat(tile, mask_ui=True)
        best = 0.0
        for _name, tq, mt, _th, _tg in templates:
            both = mq & mt
            if both.sum() < 150:
                continue
            a = q[both]
            b = tq[both]
            a = (a - a.mean()) / (a.std() + 1e-6)
            b = (b - b.mean()) / (b.std() + 1e-6)
            s = float((a * b).mean())
            if s > best:
                best = s
        # 命中感不强的不计分：偏移错了时每个格子给个 0.3，加起来反而更高
        if best >= 0.62:
            total += best
            n_icons += 1
    if n_icons == 0:
        return 0.0, 0
    return total / n_icons, n_icons


#: 校准扫描范围。实测偏移不超过 3px，留 6px 余量。
CAL_MAX_SHIFT = 6
#: 校准的有效命中门槛：至少这么多格 ≥ MIN_SCORE 才算「这个偏移像样」。
#: 2026-12-14 实测：偏移 (+3,+2) 只有 3 格碰巧高分（avg 0.84），却因为
#: 「先比均分」压过了 (0,+1) 的 14 格命中（avg 0.87）。必须**命中数优先**，
#: 且达不到门槛的偏移直接不参与比较。
CAL_MIN_HITS = 8


def calibrate_offset(frame: np.ndarray, class_code: str = CLASS_CODE,
                     verbose: bool = False) -> tuple[int, int]:
    """扫一遍格子偏移，选「有图标格子的平均匹配分最高」的那个，并设为全局偏移。

    只识别一次的静态 UI（两排、固定间距）一旦有 2~3px 偏差分数就崩
    （0.92 → 0.50），所以每次进新场景先校准一次，比写死坐标稳得多。

    评分规则（2026-12-14 调了两轮才定）：
      - 只在「有图标」的格子上算平均分（`slot_has_icon`），空格子不参与；
      - 均分优先、命中数其次 —— 用总分会让「错位但误报到很多格」赢。

    两阶段：±6px 步长 2 粗扫，再在最优附近 ±1 细扫。约 1~2 秒。

    返回 (dx, dy)；都扫不出高分时返回原偏移。
    """
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    templates = _load_templates(class_code)
    cols = ([(i, True) for i in range(len(TOP_KEYS))]
            + [(i, False) for i in range(len(BOT_KEYS))])

    def rank(avg: float, hits: int) -> tuple:
        # 命中数先过门槛，再多者胜、均分高者胜；平手时离 0 越近越好
        return (1 if hits >= CAL_MIN_HITS else 0, hits, round(avg, 3))

    best = (0.0, 0, 0, 0)          # (avg, hits, dx, dy)
    for dy in range(-CAL_MAX_SHIFT, CAL_MAX_SHIFT + 1, 2):
        for dx in range(-CAL_MAX_SHIFT, CAL_MAX_SHIFT + 1, 2):
            avg, hits = score_at(frame, templates, cols, dx, dy)
            if rank(avg, hits) > rank(best[0], best[1]):
                best = (avg, hits, dx, dy)
    cx, cy = best[2], best[3]
    for dy in range(cy - 1, cy + 2):
        for dx in range(cx - 1, cx + 2):
            avg, hits = score_at(frame, templates, cols, dx, dy)
            if rank(avg, hits) > rank(best[0], best[1]):
                best = (avg, hits, dx, dy)
    if verbose:
        print(f"  [calib] offset=({best[2]:+d},{best[3]:+d}) 均分={best[0]:.3f}"
              f" 命中={best[1]}格", flush=True)
    set_offset(best[2], best[3])
    return best[2], best[3]


def _has_icon_crop(tile: np.ndarray) -> bool:
    """格子裁图里有没有图标。规则见 `slot_has_icon`。"""
    if tile.shape[:2] != (SLOT, SLOT):
        return False
    inner = tile[6:30, 6:38]      # 比识别框稍宽，避开四角的水印板
    hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
    v = float(hsv[:, :, 2].mean())
    s = float(hsv[:, :, 1].mean())
    return not (v < EMPTY_V_MAX and s < EMPTY_S_MAX - 10)


def slot_has_icon(frame: np.ndarray, col: int, top: bool,
                  dx: int | None = None, dy: int | None = None) -> bool:
    """格子里到底有没有图标（区分「真技能」和「空槽只剩背景」）。

    2026-12-14 训练场「角色没形态」的截图里技能栏是空的，只剩底图上
    半透明的「A」字水印 —— 灰度相关照样能匹配到某个图标（0.56~0.63），
    整条栏被误识别成 5 个 CLASS_6_ULTIMATE。用中心带的亮度+饱和度挡掉：
    图标区域亮且配色浓，背景水印暗且发灰。
    """
    return _has_icon_crop(crop_slot(frame, col, top, dx=dx, dy=dy))


def recognize_bar(frame: np.ndarray, class_code: str = CLASS_CODE,
                  use_offset: bool = True) -> dict:
    """识别整条技能栏。返回**按格子列号**的结果：

        {
          "top":    [{col, key, name, score}, ...],   # 11 格，按从左到右
          "bottom": [{col, key, name, score}, ...],   # 12 格
        }

    - `col` 是格子列号（0 起）—— 用户可以把任意技能拖到任意格，**不要用键位当身份**；
    - `key` 只是该位置的默认键位标签，仅供参考（用户可能重绑）；
    - `name` 是识别出的技能模板名，`score` 是匹配分；认不出为 None。
    - **空槽（没有图标）一律 None** —— 见 `slot_has_icon`。

    技能栏内容与位置随角色/用户自定义变化，战斗逻辑应当按 `name` 找目标技能，
    而不是假设「某键 = 某技能」。

    `use_offset`：是否带 `calibrate_offset()` 测出的全局偏移（默认带）。
    """
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    # 单纯删掉状态图会让它退而匹配相似的闪避或打断。空标识胜出时留空。
    color = class_code in _COLOR_CLASSES
    templates = _color_patches(class_code) if color else _load_templates(class_code) + _excluded_templates(class_code)
    ox, oy = _OFFSET if use_offset else (0, 0)
    out: dict = {"top": [], "bottom": []}
    for top, keys in ((True, TOP_KEYS), (False, BOT_KEYS)):
        row = "top" if top else "bottom"
        for col, key in enumerate(keys):
            item = {"col": col, "key": key, "name": None, "score": 0.0}
            tile = crop_slot(frame, col, top, dx=ox, dy=oy)
            if templates and tile.shape[:2] == (SLOT, SLOT):
                # 低饱和的白发宠物会被普通技能的空格判定滤掉，先做通用图案匹配。
                r = match_common(tile)
                if not r and color:
                    match = _match_color(tile, class_code)
                    if match:
                        r = match[:2]
                        if match[0] == ECHO:
                            item["ready"] = match[2] and _has_icon_crop(tile)
                elif not r and _has_icon_crop(tile):
                    r = _match(tile, templates)
                if r:
                    item["name"], item["score"] = r
            out[row].append(item)
    if class_code == "NONAME":
        # 无关图案偶尔会匹配到另一个格子已有的技能，和战斗缓存一样取最高分。
        best = {}
        for item in out["top"] + out["bottom"]:
            name = item["name"]
            if not name or not name.startswith("NONAME_"):
                continue
            other = best.get(name)
            if other is None or item["score"] > other["score"]:
                best[name] = item
            else:
                other = item
            if other is not None:
                other.update(name=None, score=0.0)
    return out


def find_skill(bar: dict, name: str) -> dict | None:
    """在识别结果里按技能名找格子（先上排后下排）。找不到返回 None。"""
    for row in ("top", "bottom"):
        for item in bar.get(row, []):
            if item.get("name") == name:
                return item
    return None


def slot_brightness(frame: np.ndarray, col: int, top: bool,
                    dx: int | None = None, dy: int | None = None) -> float:
    """格子内容区平均亮度（V 通道）。CD 中的格子会明显变暗，后续可用它判可用性。"""
    tile = crop_slot(frame, col, top, dx=dx, dy=dy)
    if tile.size == 0:
        return 0.0
    inner = tile[4:SLOT - 8, 4:SLOT - 4]      # 去掉边框和底部 Lv 区
    hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
    return float(hsv[:, :, 2].mean())


def slot_cooldown_text(frame: np.ndarray, col: int, top: bool) -> bool:
    """格子中心是否有 CD 倒计时的**白色数字**。

    2026-12-14 实测：CD 中的格子上会盖一层暗色遮罩，中心显示白色/亮色数字
    （如 0/4、48、68），可用格没有。判据：中心 24×16 区域里
    「接近纯白且高饱和对比」的像素占比。
    """
    tile = crop_slot(frame, col, top)
    if tile.size == 0:
        return False
    cy, cx = SLOT // 2, SLOT // 2
    patch = tile[cy - 9:cy + 9, cx - 13:cx + 13]
    if patch.size == 0:
        return False
    g = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    white = float((g > 200).mean())
    return white > 0.08


def available(frame: np.ndarray, col: int, top: bool,
              baseline: float | None = None) -> bool:
    """技能格是否可用（不在 CD 中）。

    **2026-12-14 用同场景同角色的全可用/全 CD 对照帧实测**：
    CD 遮罩让格子亮度降到可用时的 0.23~0.67 倍（绝大多数 <0.4），
    所以「当前亮度 / 该格可用基准亮度 < 0.7」就是 CD。
    （3 格、NUMLOCK、NUM/ 是特殊技能/固定 UI，遮罩不明显，不在普通技能判定范围。）

    `baseline`：该格「可用时」的参考亮度，强烈建议传入（用 `measure_baseline`
    在进图前/城镇记录）。不传则只退化为「绝对亮度 < 45 视为 CD」的粗判。
    """
    b = slot_brightness(frame, col, top)
    if baseline is not None and baseline > 1:
        return b / baseline >= 0.7
    return b >= 45.0


def slot_center(col: int, top: bool) -> tuple[int, int]:
    """格子中心点（1280×720 基准，已带校准偏移）——点格子放技能用。"""
    ox, oy = _OFFSET
    return (slot_x(col, top) + SLOT // 2 + ox,
            (TOP_Y if top else BOT_Y) + SLOT // 2 + oy)


def measure_baseline(frame: np.ndarray) -> dict:
    """记录「技能全部可用」时每格的亮度基准（进图前/进图时调用一次）。

    返回 {"top": [按列序的亮度], "bottom": [...]}。之后每个格子用
    `available(frame, col, top, baseline=base["top"][col])` 判可用性。
    """
    return {
        "top": [round(slot_brightness(frame, i, True), 1)
                for i in range(len(TOP_KEYS))],
        "bottom": [round(slot_brightness(frame, i, False), 1)
                   for i in range(len(BOT_KEYS))],
    }


def refine_baseline(baseline: dict, frame: np.ndarray, ratio_floor: float = 0.9) -> int:
    """把基准亮度抬到「当前帧里最亮的读数」——用于释放后立即更新基准。

    进图瞬间技能可能还在 CD，基准如果取低了，之后 `available` 会把
    所有格子都判成可用（亮度/基准 永远 ≥0.7）。这里只升不降：
    某一格当前读数比原基准还高，说明它现在才是真正的「可用」亮度。

    返回更新了几格。
    """
    n = 0
    for row, top in (("top", True), ("bottom", False)):
        vals = baseline.get(row)
        if not vals:
            continue
        for col in range(len(vals)):
            b = slot_brightness(frame, col, top)
            if b > vals[col] * ratio_floor:
                n += 1
            vals[col] = max(vals[col], round(b, 1))
    return n


def _selftest() -> int:
    """用已确认的实机截图做回归（没有截图时跳过，只测几何）。"""
    fails = 0

    def expect(name, cond, extra=""):
        nonlocal fails
        if cond:
            print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    # 2026-12-14 换成**真实 720p 实机帧**做回归（之前用 1282×722 的城镇图，
    # 几何按那张调的，换到实机 720p 就整体错一格 —— 就是这次修 X0 的原因）。
    frame = read_image(str(WORKSPACE / "poc" / "assets" / "skillbar_samples"
                                / "live_720p.png"))
    if frame is None:
        print("  (没有回归截图 poc/assets/skillbar_samples/live_720p.png，只测几何)")
    else:
        calibrate_offset(frame)
        res = recognize_bar(frame)
        # 2026-12-14 用**键位标签**逐格核对过（不是靠猜技能名）：
        #   下排 SPACE A S D F C V ／ 上排 Q W E R T G
        # 技能名以模板匹配为准，这里只验证高置信技能。
        known = {  # 肉眼核对过的（用户命名模板生效后）：按列号查
            ("top", 1): "托特的徽收",
            ("top", 2): "涅伊特的裁决",
            ("top", 5): "必杀：九柱神的安慰",
            ("bottom", 5): "强制打断",
            ("bottom", 6): "释放野性",
        }
        by_col = {(row, item["col"]): item
                  for row in ("top", "bottom") for item in res[row]}
        for (row, col), want in known.items():
            got = by_col.get((row, col))
            expect(f"{row}[{col}] = {want}",
                   got is not None and got["name"] == want, str(got))
        # 按技能名反查（用户自定义栏位时战斗逻辑的用法）
        found = find_skill(res, "必杀：九柱神的安慰")
        expect("find_skill 按名找到格子",
               found is not None and found["col"] == 5, str(found))
    # 几何自检（不依赖截图）
    fl = np.zeros((720, 1280, 3), np.uint8)
    expect("格子坐标在画面内", crop_slot(fl, 10, True).shape == (40, 40, 3))
    expect("下排坐标在画面内", crop_slot(fl, 11, False).shape == (40, 40, 3))
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


if __name__ == "__main__":
    raise SystemExit(_selftest())
