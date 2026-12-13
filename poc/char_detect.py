"""角色识别 + 副本状态面板读取。

## 为什么用「副本状态面板」里的头像

用户 2026-12-11 指出：城镇/副本 HUD 里的头像是**当前皮肤**，每人不一样、还会换；
状态面板里画的才是**原皮**，同一角色永远一样。而且面板本来就要打开（用来切角色
和看剩余次数），一次就能同时拿到三件事：

    1. 当前是哪一行（高亮行 = 正在操控的角色）
    2. 每一行对应哪个游戏角色（行头像 ↔ 模板）
    3. 每一行这个副本还剩几次（逆战波动那列，**0 次显示红字**）

## 面板几何（1280x720 实测）

    表头 y≈105，第一行头像 y=175，行距 39，一页 12 行
    行头像 x=24..60（宽 36，高 33）
    「逆战波动（1人）」列的值在 x≈950..1010

    **注意：这组数字会随窗口状态浮动。** 2026-12-11 另一批截图实测
    头像 x=28（不是 24）、行距 38.5（不是 39），到第 12 行累积偏 4px。
    现在靠 row_portrait 的 pad=4 搜索吸收，刚好卡在容差边缘；
    如果哪天认不出，先查这个（把 pad 调大或重新量首行/行距）。

## 角色名

用**游戏角色名**（塞特、维多莉卡…），不是玩家 ID（埋骨於弘川）。
模板放 `poc/assets/characters/<角色名>.png`，由界面「取头像」生成。
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
CHAR_DIR = WORKSPACE / "poc" / "assets" / "characters"
REGISTRY = WORKSPACE / "poc" / "characters.json"

# ---- 面板几何
PANEL_TITLE_ROI = (30, 8, 260, 40)      # 「副本状态面板」标题
PORTRAIT_X, PORTRAIT_W = 24, 36
PORTRAIT_H = 33
FIRST_ROW_Y = 175
ROW_PITCH = 39
ROWS_PER_PAGE = 12

ATTEMPTS_X0, ATTEMPTS_X1 = 945, 1015     # 逆战波动 列的值区域

#: 头像模板匹配阈值。
#: 2026-12-12 换成「彩色 + 立绘模板」之后重新校准过：正确项最低 0.832、
#: 错误项最高 0.79，所以取 0.80 有 0.04 的安全间隙（原来是 0.85，会把
#: 三个边缘正确项误判成「认不出」）。
MATCH_THRESHOLD = 0.80

#: 匹配前的预处理：转 3 通道 + 轻微高斯模糊（和模板生成时一致）。
#: 模糊是为了抹平「128×128 立绘 → 36×33」的重采样差异，实测必须加。
MATCH_BLUR = 9


def _prep_for_match(img) -> np.ndarray:
    """统一成 BGR 3 通道 + 模糊，模板和待匹配图都要过这一道。"""
    if img.ndim == 3 and img.shape[2] == 4:
        img = img[..., :3]
    elif img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    img = np.ascontiguousarray(img, dtype=np.uint8)
    return cv2.GaussianBlur(img, (MATCH_BLUR, MATCH_BLUR), 0)


def _prep_sharp(img) -> np.ndarray:
    """只要 3 通道、不模糊（给截图裁的模板用）。"""
    if img.ndim == 3 and img.shape[2] == 4:
        img = img[..., :3]
    elif img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return np.ascontiguousarray(img, dtype=np.uint8)


_STYLE_CACHE: dict | None = None


def hd_templates() -> set[str]:
    """哪些模板是从高清立绘生成的（需要模糊匹配）。

    莫娅没有立绘，模板是从面板截图裁的、本来就很锐利 —— 强行模糊会让她
    跟「未来/VR/露西」这些白发角色糊成一团（实测会抢对 4 行）。
    所以两套模板各用各的预处理，见 `_style.json`。
    """
    global _STYLE_CACHE
    if _STYLE_CACHE is None:
        try:
            data = json.loads((CHAR_DIR / "_style.json").read_text(encoding="utf-8"))
            _STYLE_CACHE = {"hd": set(data.get("hd") or [])}
        except Exception:  # noqa: BLE001
            _STYLE_CACHE = {"hd": set()}
    return _STYLE_CACHE["hd"]


# ---------------------------------------------------------------- 面板读取


BASE_W, BASE_H = 1280, 720


def normalize(frame):
    """把任意分辨率的帧缩到 1280x720 基准。

    游戏可能跑在 1280x720 窗口，也可能全屏 2560x1400；
    FramePool 抓到的尺寸还会再变一次（实测 1317x720）。
    所有面板几何都按 1280x720 写死，所以先归一化再裁。
    """
    if frame is None:
        return None
    h, w = frame.shape[:2]
    if (w, h) == (BASE_W, BASE_H):
        return frame
    return cv2.resize(frame, (BASE_W, BASE_H), interpolation=cv2.INTER_AREA)


def _scale(frame) -> tuple[float, float]:
    return 1.0, 1.0


def is_panel(frame) -> bool:
    """标题区是不是「副本状态面板」——用亮度+文字密度粗判，够用。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return False
    frame = normalize(frame)
    sx, sy = _scale(frame)
    x, y, w, h = PANEL_TITLE_ROI
    roi = frame[int(y * sy):int((y + h) * sy), int(x * sx):int((x + w) * sx), :3]
    if roi.size == 0:
        return False
    gray = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2GRAY)
    # 标题是白字压深蓝底：亮像素占比
    return float((gray > 170).mean()) > 0.04


def row_portrait(frame, row: int, pad: int = 0) -> np.ndarray | None:
    """裁一行头像。pad>0 时外扩，用于带偏移容差的匹配。

    为什么要外扩：游戏窗口只要挪动几个像素（甚至截图的裁剪取整不一样），
    固定 ROI 就会整体偏移，模板分从 1.00 掉到 0.3 —— 实测踩过。
    """
    if frame is None:
        return None
    frame = normalize(frame)
    sx, sy = _scale(frame)
    y = FIRST_ROW_Y + ROW_PITCH * row
    x0, y0 = int((PORTRAIT_X - pad) * sx), int((y - pad) * sy)
    x1 = int((PORTRAIT_X + PORTRAIT_W + pad) * sx)
    y1 = int((y + PORTRAIT_H + pad) * sy)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(frame.shape[1], x1), min(frame.shape[0], y1)
    patch = frame[y0:y1, x0:x1, :3]
    return patch.copy() if patch.size else None


def row_center(row: int) -> tuple[int, int]:
    """点这一行该点哪里（1280x720）。"""
    return (90, FIRST_ROW_Y + ROW_PITCH * row + PORTRAIT_H // 2)


def row_has_attempts(frame, row: int) -> bool:
    """逆战波动那列不是红字 = 还有次数。

    实测：0 次时数值是**红色**（参考同一张表里 憎恨之植物 的 `0 / 1`），
    正常是浅灰蓝。
    """
    if frame is None:
        return False
    frame = normalize(frame)
    sx, sy = _scale(frame)
    y = FIRST_ROW_Y + ROW_PITCH * row
    x0, x1 = int(ATTEMPTS_X0 * sx), int(ATTEMPTS_X1 * sx)
    y0, y1 = int((y + 4) * sy), int((y + PORTRAIT_H - 4) * sy)
    roi = frame[y0:y1, x0:x1, :3]
    if roi.size == 0:
        return False
    b, g, r = roi[..., 0].astype(int), roi[..., 1].astype(int), roi[..., 2].astype(int)
    red = (r > 135) & (g < 105) & (b < 105)
    return int(red.sum()) < 6


def row_blocked(frame, row: int) -> str:
    """这一行是不是「进不了副本」的状态（用户 2026-12-11 说明，忽略即可）。

    面板里有些角色名字右边会显示状态字，这种角色**进不了副本**：
        勘探中      —— 橙黄色（实测 RGB≈224,180,0）
        露西申请中  —— 红色
        解雇审核中  —— 红色
    检测范围是「每日/每周」那两列的位置（x≈195..345），用颜色判，不认字，
    所以以后出现同色的其它状态也能兜住。

    返回 "" / "red" / "amber"；调用方只要判非空即可。
    """
    if frame is None:
        return ""
    frame = normalize(frame)
    sx, sy = _scale(frame)
    y = FIRST_ROW_Y + ROW_PITCH * row
    x0, x1 = int(195 * sx), int(345 * sx)
    y0, y1 = int((y + 2) * sy), int((y + 34) * sy)
    roi = frame[y0:y1, x0:x1, :3]
    if roi.size == 0:
        return ""
    b, g, r = roi[..., 0].astype(int), roi[..., 1].astype(int), roi[..., 2].astype(int)
    red = int(((r > 150) & (g < 100) & (b < 100)).sum())
    amber = int(((r > 170) & (g > 110) & (g < 215) & (b < 90)).sum())
    if red > 20:
        return "red"
    if amber > 20:
        return "amber"
    return ""


def current_row(frame) -> int | None:
    """高亮（黄底）的那一行就是正在操控的角色。"""
    if frame is None:
        return None
    frame = normalize(frame)
    sx, sy = _scale(frame)
    best_row, best_score = None, 0.0
    for row in range(ROWS_PER_PAGE):
        y = FIRST_ROW_Y + ROW_PITCH * row
        # 取角色名右侧的空白区域（黄底 vs 深蓝底）
        x0, x1 = int(200 * sx), int(320 * sx)
        y0, y1 = int((y + 6) * sy), int((y + 26) * sy)
        roi = frame[y0:y1, x0:x1, :3]
        if roi.size == 0:
            continue
        hsv = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2HSV)
        # 黄/橄榄色：H 15~40，S 高
        yellow = ((hsv[..., 0] > 12) & (hsv[..., 0] < 45)
                  & (hsv[..., 1] > 90) & (hsv[..., 2] > 70))
        score = float(yellow.mean())
        if score > best_score:
            best_row, best_score = row, score
    return best_row if best_score > 0.5 else None


# ---------------------------------------------------------------- 角色识别


def _imread(path) -> "np.ndarray | None":
    """读图。**不能用 cv2.imread**：Windows 上它不支持中文路径（角色名都是中文）。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def _imwrite(path, img) -> bool:
    try:
        ok, buf = cv2.imencode(Path(path).suffix or ".png", img)
        if not ok:
            return False
        buf.tofile(str(path))
        return True
    except Exception:  # noqa: BLE001
        return False


def template_path(name: str) -> Path:
    return CHAR_DIR / f"{name}.png"


def list_templates() -> list[str]:
    if not CHAR_DIR.exists():
        return []
    return sorted(p.stem for p in CHAR_DIR.glob("*.png"))


def load_registry() -> dict:
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"list": []}
    if not isinstance(data, dict):
        return {"list": []}
    data.setdefault("list", [])
    return data


def save_registry(data: dict) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(data, ensure_ascii=False, indent=4) + "\n",
                        encoding="utf-8")


def identify_patch(patch: np.ndarray, names: list[str] | None = None,
                   threshold: float | None = None) -> tuple[str | None, float]:
    if patch is None or patch.size == 0:
        return None, 0.0
    # **彩色匹配**（2026-12-12 实测）：模板大多来自客户端高清立绘缩到 36×33，
    # 灰度会丢掉发色/瞳色，四页截图 36 行只对 19 个；彩色 + 轻微模糊后 36/36。
    # 没有立绘的角色（莫娅）模板是截图裁的锐利版，用锐利版去比。
    hd = hd_templates()
    probe_blur = _prep_for_match(patch)
    probe_sharp = None
    best_name, best = None, -1.0
    for name in (names if names is not None else list_templates()):
        path = template_path(name)
        if not path.exists():
            continue
        raw = _imread(path)
        if raw is None:
            continue
        is_hd = name in hd
        if is_hd:
            tpl = _prep_for_match(raw)
            probe = probe_blur
        else:
            if probe_sharp is None:
                probe_sharp = _prep_sharp(patch)
            tpl = _prep_sharp(raw)
            probe = probe_sharp
        # 只有当模板比搜索区还大（分辨率变过）才缩放；
        # 搜索区比模板大是**故意的**——那正是给平移留的容差，
        # 无脑缩放会把平移搜索毁掉（实测分从 1.00 掉到 0.33）。
        if tpl.shape[0] > probe.shape[0] or tpl.shape[1] > probe.shape[1]:
            tpl = cv2.resize(tpl, (min(probe.shape[1], tpl.shape[1]),
                                   min(probe.shape[0], tpl.shape[0])),
                             interpolation=cv2.INTER_AREA)
        score = float(cv2.matchTemplate(probe, tpl, cv2.TM_CCOEFF_NORMED).max())
        if score > best:
            best_name, best = name, score
    thr = MATCH_THRESHOLD if threshold is None else threshold
    return (best_name if best >= thr else None), best


def identify_row(frame, row: int, names: list[str] | None = None,
                 pad: int = 8):
    """认一行。pad 像素的偏移容差由 cv2.matchTemplate 自己搜。

    pad 从 4 提到 8 的原因（2026-12-11 实测）：面板几何会随窗口浮动，
    某次截图头像整体右移 4px、行距 38.5，pad=4 时最佳匹配点正好落在
    搜索窗的**最右/最上一个像素**，再偏 1px 就认不出。pad=8 后同样
    40/40 全对、分数不变，但上下左右各留 4px 余量。
    """
    return identify_patch(row_portrait(frame, row, pad=pad), names)


def save_template(name: str, patch: np.ndarray) -> Path | None:
    if patch is None or patch.size == 0:
        return None
    CHAR_DIR.mkdir(parents=True, exist_ok=True)
    path = template_path(name)
    return path if _imwrite(path, patch) else None
