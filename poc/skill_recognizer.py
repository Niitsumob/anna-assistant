"""技能栏识别：从一张 1280×720 游戏截图读出「每个技能格是什么技能」。

## 已验证（2026-12-14，塞特实机 1282×722 截图）

- 格子几何固定：上排 y=612..652、下排 y=659..699，格 40×40，x0=570，格距 45；
- 每格左上角有键位字母、底部有「Lv. N」文字，匹配前必须屏蔽；
- 用「屏蔽 UI → 灰度归一相关」对 `HQ_ICON_SKILL_<职业>_*.PNG` 匹配：
  高分（≥0.55）的格子肉眼核对全部正确（D=HYPER_SLASH 0.85、SPACE=QUAKE_EX 0.77…）；
- 1/2/3/4 四格（阿波菲斯的羁绊/伊西斯的行进/梅杰德的视线/巴斯特的慈悲）
  在解包图标里暂时没有对应素材，识别结果为 None —— 等重新解包补上。

## 用法

    from skill_recognizer import recognize_bar
    result = recognize_bar(frame)          # frame: BGR ndarray 1280×720
    result["top"]["Q"]        # {"name": "CLASS_2_ONE_INCH", "score": 0.76} 或 None
    result["bottom"]["D"]     # ...

识别只依赖模板目录，不需要游戏窗口；战斗循环里直接对截图调用即可。
"""

from __future__ import annotations

import glob
import os
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
ICON_DIR = WORKSPACE / "poc" / "assets" / "extracted" / "all_icons"
#: 从实机截图裁出的补充模板（客户端资源里缺失的技能图标）
EXTRA_DIR = WORKSPACE / "poc" / "assets" / "skillbar_extra"

#: 塞特（BEAST）第一版只做这个职业；其他职业等验证后再加
CLASS_CODE = "BEAST"

#: 格子几何（1280×720 基准）。上排 11 格 + 下排 12 格。
#: 2026-12-14 用模板反查校准：X0=568（之前写 570，2px 偏差就让分数从
#: 0.95 掉到 0.52 —— 格子边缘很敏感）。
SLOT = 40
PITCH = 45
X0 = 568
TOP_Y = 612
BOT_Y = 658

#: 键位 → 列号（列号即 x = X0 + PITCH * col）
TOP_KEYS = ["Q", "W", "E", "R", "T", "G", "1", "2", "3", "4", "TAB"]
BOT_KEYS = ["SPACE", "A", "S", "D", "F", "C", "V", "5", "6", "7", "NUMLOCK", "NUM/"]

#: 低于这个分数就当「认不出来」（宁缺毋滥：认错比认不出更糟）
MIN_SCORE = 0.50

_CACHE: dict = {"templates": None, "class_code": None}


def _imread(path: str) -> np.ndarray | None:
    data = np.fromfile(path, np.uint8)
    return None if data.size == 0 else cv2.imdecode(data, cv2.IMREAD_UNCHANGED)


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


def _load_templates(class_code: str):
    """加载某个职业的全部技能图标（带缓存）。

    除了解包全量图标，还加载 `poc/assets/skillbar_extra/` 里从实机截图
    裁出来的补充模板（阿波菲斯/伊西斯/梅杰德/巴斯特 4 个技能在客户端
    资源里不存在，2026-12-14 全量重扫 12.2 万个 CMF 确认——只能用截图当模板）。
    """
    if _CACHE["templates"] is not None and _CACHE["class_code"] == class_code:
        return _CACHE["templates"]
    out = []
    pattern = str(ICON_DIR / f"HQ_ICON_SKILL_SI_{class_code}_*.PNG")
    prefixes = (str(ICON_DIR), str(EXTRA_DIR))
    for base in prefixes:
        pat = os.path.join(base, f"HQ_ICON_SKILL_SI_{class_code}_*.PNG")
        for f in sorted(glob.glob(pat)):
            im = _to_bgr(_imread(f))
            if im is None:
                continue
            name = os.path.basename(f)[:-4].replace(
                f"HQ_ICON_SKILL_SI_{class_code}_", "")
            if any(n == name for n, _q, _m in out):
                continue          # 补充模板不覆盖解包模板
            q, m = _feat(im, mask_ui=True)
            out.append((name, q, m))
    _CACHE["templates"] = out
    _CACHE["class_code"] = class_code
    return out


def _match(tile: np.ndarray, templates) -> tuple[str, float] | None:
    """单格匹配，返回 (模板名, 分数)；低于阈值的返回 None。"""
    q, mq = _feat(tile, mask_ui=True)
    best = (0.0, "")
    for name, tq, mt in templates:
        both = mq & mt
        if both.sum() < 150:
            continue
        a = q[both]
        b = tq[both]
        a = (a - a.mean()) / (a.std() + 1e-6)
        b = (b - b.mean()) / (b.std() + 1e-6)
        s = float((a * b).mean())
        if s > best[0]:
            best = (s, name)
    if best[0] < MIN_SCORE:
        return None
    return best[1], round(best[0], 3)


def crop_slot(frame: np.ndarray, col: int, top: bool) -> np.ndarray:
    y = TOP_Y if top else BOT_Y
    x = X0 + PITCH * col
    return frame[y:y + SLOT, x:x + SLOT]


def recognize_bar(frame: np.ndarray, class_code: str = CLASS_CODE) -> dict:
    """识别整条技能栏。返回**按格子列号**的结果：

        {
          "top":    [{col, key, name, score}, ...],   # 11 格，按从左到右
          "bottom": [{col, key, name, score}, ...],   # 12 格
        }

    - `col` 是格子列号（0 起）—— 用户可以把任意技能拖到任意格，**不要用键位当身份**；
    - `key` 只是该位置的默认键位标签，仅供参考（用户可能重绑）；
    - `name` 是识别出的技能模板名，`score` 是匹配分；认不出为 None。

    技能栏内容与位置随角色/用户自定义变化，战斗逻辑应当按 `name` 找目标技能，
    而不是假设「某键 = 某技能」。
    """
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    templates = _load_templates(class_code)
    out: dict = {"top": [], "bottom": []}
    for top, keys in ((True, TOP_KEYS), (False, BOT_KEYS)):
        row = "top" if top else "bottom"
        for col, key in enumerate(keys):
            tile = crop_slot(frame, col, top)
            item = {"col": col, "key": key, "name": None, "score": 0.0}
            if tile.size != 0 and tile.shape[:2] == (SLOT, SLOT):
                r = _match(tile, templates)
                if r:
                    item["name"], item["score"] = r[0], r[1]
            out[row].append(item)
    return out


def find_skill(bar: dict, name: str) -> dict | None:
    """在识别结果里按技能名找格子（先上排后下排）。找不到返回 None。"""
    for row in ("top", "bottom"):
        for item in bar.get(row, []):
            if item.get("name") == name:
                return item
    return None


def slot_brightness(frame: np.ndarray, col: int, top: bool) -> float:
    """格子内容区平均亮度（V 通道）。CD 中的格子会明显变暗，后续可用它判可用性。"""
    tile = crop_slot(frame, col, top)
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


def measure_baseline(frame: np.ndarray) -> dict:
    """记录「技能全部可用」时每格的亮度基准（进图前调用一次）。

    返回 {"top": [按列序的亮度], "bottom": [...]}。之后每个格子用
    `available(frame, col, top, baseline=base["top"][col])` 判可用性。
    """
    return {
        "top": [round(slot_brightness(frame, i, True), 1)
                for i in range(len(TOP_KEYS))],
        "bottom": [round(slot_brightness(frame, i, False), 1)
                   for i in range(len(BOT_KEYS))],
    }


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

    frame = cv2.imread(str(WORKSPACE / "poc" / "out" / "full_town_skillbar.png"))
    if frame is None:
        print("  (没有回归截图 poc/out/full_town_skillbar.png，只测几何)")
    else:
        res = recognize_bar(frame)
        known = {  # 2026-12-14 肉眼确认过的：按列号查
            ("top", 1): "CLASS_2_ONE_INCH",
            ("top", 2): "CLASS_2_SWING",
            ("top", 5): "CLASS_4_HYPER_SLASH",
            ("bottom", 3): "CLASS_1_HYPER_SLASH",
            ("bottom", 0): "CLASS_4_QUAKE_EX",
        }
        by_col = {(row, item["col"]): item
                  for row in ("top", "bottom") for item in res[row]}
        for (row, col), want in known.items():
            got = by_col.get((row, col))
            expect(f"{row}[{col}] = {want}",
                   got is not None and got["name"] == want,
                   str(got))
        # 按技能名反查（用户自定义栏位时战斗逻辑的用法）
        found = find_skill(res, "CLASS_4_HYPER_SLASH")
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
