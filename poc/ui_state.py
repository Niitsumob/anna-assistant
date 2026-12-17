"""界面状态机（v2，用「面板面积」兜底未知窗口）。

v1 只认 4 个有模板的界面，遇到没模板的窗口（技能、任务、成就……）就返回
unknown，导致 `to_town` 卡住。更糟的是「未知」和「城镇」都是低分，无法区分。

v2 增加一个正交信号：**深蓝面板在整幅画面里的占比**。
实测（1280x720）：

    干净城镇      0.144
    背包          0.134
    快捷菜单      0.508
    快捷菜单(滚动) 0.278
    整合入场系统   0.349
    技能窗        0.217

城镇和背包都低，其他窗口都 >= 0.2。所以：
  - panel_mass < 0.18 且 town 模板命中  -> town
  - panel_mass < 0.18 但 town 模板不命中 -> 有窗口（背包之类，靠模板判不出就按未知处理）
  - panel_mass >= 0.25                  -> 一定有面板打开

状态名：town / quickmenu / bag / entry / panel / loading / unknown
其中 `panel` 表示「有面板打开但认不出是哪个」，这种情况按一次 ESC 就好。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
TEMPLATES = WORKSPACE / "closers-maa" / "assets" / "resource" / "image" / "Common"

# 场景模板。(状态名, 模板文件名, roi(x,y,w,h) 基准 1280x720, 阈值)
#
# 关于 town 的模板选择 —— 踩过的坑：
#   原来用「右上角 VIP/PASS 图标条」，但那条是**半透明**的，
#   底色随场景光照变化，跨会话匹配分从 0.99 掉到 0.73~0.83，完全不可靠。
#   改用**右下角 HUD 的「拍照」图标**：不透明、高饱和、位置固定。
#   实测跨会话（12 天、不同角色）匹配分 0.92~1.00，被面板盖住时掉到 0.28。
#
# 2026-12-13 用户反馈「一直在城镇触发 ESC ESC」：别的电脑上拍照图标在
# (1216, 658) 附近，而老 ROI (1205,590,70,70) 只到 y=660 —— 刚好只压住
# 图标最上面 2 像素，分数 0.03，城镇永远判不出来 → back_to_town 无限按 ESC。
# 不同场景（比如 ULTRA 剧场）右下 HUD 会多一列按钮、整排上移或下移，
# 所以 ROI 放宽到 (1140, 540, 140, 180)，把整块右下角都包含进来。
#
# 关于 quickmenu 的模板 ——
#   原来用「快捷菜单」标题，但菜单可以被拖到屏幕任意位置，标题随之乱跑。
#   改用**底排「设置」图标**：无论第 1 页还是第 2 页、无论拖到哪里都在。
#   实测菜单打开时 0.999~1.000，其他界面 0.52~0.58。
#
# roi 给得比较宽，因为这两个图标都会随面板位置移动，交给人眼判断不如交给匹配。
RULES = [
    ("bag", "bag_tabbar.png", (860, 110, 320, 80), 0.90),
    ("entry", "entry_system_title.png", (40, 40, 260, 90), 0.90),
    ("mail", "mail_title.png", (0, 0, 200, 90), 0.90),
    ("quickmenu", "quickmenu_settings.png", (100, 380, 1080, 340), 0.90),
    # 城镇阈值 0.62（不是 0.86）：
    # 「拍照」图标带有明暗动画，有些帧只到 0.71，用 0.86 会漏判成 world。
    # 实测城镇 0.71~0.99，副本 0.05~0.15，0.62 能干净分开。
    ("town", "town_hud_photo.png", (1140, 540, 140, 180), 0.62),
]
PRIORITY = ["bag", "entry", "mail", "quickmenu", "town"]

PANEL_MASS_TEMPLATE_THRESHOLD = 0.20     # 高于这个值就当"有面板"
TOWN_MASS_MAX = 0.18                     # 低于这个值才可能是干净城镇


def to_bgr(frame: np.ndarray) -> np.ndarray:
    a = frame
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = cv2.cvtColor(a, cv2.COLOR_GRAY2BGR)
    elif a.shape[2] == 4:
        a = a[..., :3]
    return np.ascontiguousarray(a[..., :3])


class _Templates:
    def __init__(self):
        self._cache: dict[str, np.ndarray | None] = {}

    def get(self, name: str):
        if name not in self._cache:
            p = TEMPLATES / name
            self._cache[name] = (cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
                                 if p.is_file() and p.stat().st_size else None)
        return self._cache[name]


_TEMPLATES = _Templates()


def panel_mass(frame_bgr: np.ndarray) -> float:
    """深蓝面板在整幅画面中的占比。"""
    hsv = cv2.cvtColor(to_bgr(frame_bgr), cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (95, 90, 25), (135, 255, 145))
    return float((m > 0).mean())


def scores(frame_bgr: np.ndarray) -> dict[str, float]:
    frame = to_bgr(frame_bgr)
    h, w = frame.shape[:2]
    sx, sy = w / 1280.0, h / 720.0
    out: dict[str, float] = {}
    for state, tpl_name, (x, y, rw, rh), _t in RULES:
        tpl = _TEMPLATES.get(tpl_name)
        if tpl is None:
            out[state] = 0.0
            continue
        x0, y0 = max(0, int(x * sx)), max(0, int(y * sy))
        x1, y1 = min(w, int((x + rw) * sx)), min(h, int((y + rh) * sy))
        roi = frame[y0:y1, x0:x1]
        th, tw = tpl.shape[:2]
        if roi.shape[0] < th or roi.shape[1] < tw:
            out[state] = 0.0
            continue
        out[state] = float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())
    return out


def detect(frame_bgr: np.ndarray) -> tuple[str, dict[str, float]]:
    """返回 (状态, 所有模板分)。面板面积作为额外信号参与判定。

    状态含义：
        town       城镇且没有任何面板（**必须**能看到右下角 HUD 的拍照图标）
        bag/entry/mail/quickmenu  对应面板打开
        panel      有面板打开但认不出是哪个
        world      面板面积低，但看不到城镇 HUD —— 副本 / 野外 / 加载中
        unknown    介于两者之间，无法判断

    为什么 `world` 必须和 `town` 分开（2026-12-08 副本实测）：
        副本里的面板面积也很低（0.096），如果只按「面板面积低 = 城镇」回退，
        就会把副本误判成城镇。城镇的正面判据是右下角 HUD 的拍照图标，
        副本里那个位置是别的东西，匹配分只有 0.17。
    """
    sc = scores(frame_bgr)
    mass = panel_mass(frame_bgr)
    sc["_mass"] = mass

    for state in PRIORITY:
        thr = next(t for n, _f, _r, t in RULES if n == state)
        if sc.get(state, 0.0) < thr:
            continue
        if state == "town" and mass > TOWN_MASS_MAX:
            # HUD 在，但有东西盖着 -> 不是干净城镇，继续往下判
            continue
        return state, sc

    if mass >= PANEL_MASS_TEMPLATE_THRESHOLD:
        return "panel", sc
    # 面板面积低但没看到城镇 HUD -> 不在城镇（副本/野外/加载）
    return "world", sc


@dataclass
class RecoveryReport:
    reached: bool
    path: list[str]
    final_state: str

    def __str__(self) -> str:
        return (f"reached={self.reached} final={self.final_state} "
                f"path={' -> '.join(self.path)}")


def to_clean_town(fg, max_steps: int = 14, verbose: bool = True) -> RecoveryReport:
    """回到「城镇且没有任何窗口」的干净状态。

    判定只看两条：
      1. 状态是 town（模板命中，或者面板面积足够低）
      2. 面板面积 <= TOWN_MASS_MAX

    **不要**再额外要求 town 模板分 >= 0.90。踩过的坑：快捷菜单被翻页后
    会缩成一条贴在屏幕顶部的窄条，正好盖住右上角图标条 ROI 的左半边，
    使 town 模板分掉到 0.80 左右。这时如果还要求 0.90，循环会一直
    「按 ESC 关掉 -> 再按 ESC 又打开」，永远出不来。
    """
    path: list[str] = []
    for _ in range(max_steps):
        frame = fg.shot()
        state, sc = detect(frame)
        mass = sc.get("_mass", panel_mass(frame))
        path.append(state)
        if verbose:
            print(f"  [clean] {state:10} mass={mass:.3f} "
                  f"town={sc.get('town', 0):.3f}", flush=True)
        if state == "town" and mass <= TOWN_MASS_MAX:
            return RecoveryReport(True, path, state)
        fg.esc(1.0)
    state, _ = detect(fg.shot())
    return RecoveryReport(False, path, state)


def to_town(fg, max_steps: int = 12, verbose: bool = True) -> RecoveryReport:
    """回到城镇（不要求完全没有面板）。保留给不需要严格干净的场合。"""
    return to_clean_town(fg, max_steps, verbose)


def to_menu_open(fg, max_steps: int = 8, verbose: bool = True) -> RecoveryReport:
    path: list[str] = []
    for _ in range(max_steps):
        frame = fg.shot()
        state, sc = detect(frame)
        path.append(state)
        if verbose:
            print(f"  [menu] {state}", flush=True)
        if state == "quickmenu":
            return RecoveryReport(True, path, state)
        fg.esc(0.95)
    state, _ = detect(fg.shot())
    return RecoveryReport(state == "quickmenu", path, state)
