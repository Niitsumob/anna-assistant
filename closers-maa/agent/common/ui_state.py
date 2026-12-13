"""界面状态机（Agent 版）。

从 `poc/ui_state.py` 移植过来，改动：
- 模板路径改成相对 agent 目录之外的 `assets/resource/image/Common`
- 不依赖 poc 目录里的任何东西
- 增加了 `panel_mass` 兜底判断

为什么需要它：封印者的功能窗口有几十个，不可能每个都做模板。
但所有面板都是同一套深蓝配色，所以「深蓝像素占比」是一个可靠的
「有没有东西挡着」的信号。实测：

    干净城镇 0.14 / 背包 0.13 / 技能窗 0.22 / 入场系统 0.35 / 快捷菜单 0.51
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# agent/common/ui_state.py -> agent/common -> agent -> closers-maa
PROJECT = Path(__file__).resolve().parents[2]
TEMPLATES = PROJECT / "assets" / "resource" / "image" / "Common"

# (状态名, 模板文件, roi(x,y,w,h) 以 1280x720 为基准, 阈值)
RULES = [
    ("bag", "bag_tabbar.png", (860, 110, 320, 80), 0.90),
    ("mail", "mail_title.png", (0, 0, 200, 90), 0.90),
    ("entry", "entry_system_title.png", (40, 40, 260, 90), 0.90),
    ("quickmenu", "quickmenu_settings.png", (100, 380, 1080, 340), 0.90),
    ("town", "town_hud_photo.png", (1205, 590, 70, 70), 0.62),
]
PRIORITY = ["bag", "entry", "mail", "quickmenu", "town"]

PANEL_MASS_THRESHOLD = 0.20
TOWN_MASS_MAX = 0.18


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
            self._cache[name] = (cv2.imread(str(p), cv2.IMREAD_COLOR)
                                 if p.exists() else None)
        return self._cache[name]


_TEMPLATES = _Templates()


def panel_mass(frame_bgr: np.ndarray) -> float:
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

    if mass >= PANEL_MASS_THRESHOLD:
        return "panel", sc
    if mass <= TOWN_MASS_MAX:
        return "town", sc
    return "unknown", sc


@dataclass
class RecoveryReport:
    reached: bool
    path: list[str]
    final_state: str

    def __str__(self) -> str:
        return (f"reached={self.reached} final={self.final_state} "
                f"path={' -> '.join(self.path)}")
