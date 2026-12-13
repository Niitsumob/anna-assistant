"""窗口检测：判断「有没有别的窗口挡着城镇」。

ui_state.detect() 只认得出 4 个有模板的界面。封印者的功能窗口有几十个
（技能、任务、成就、宠物……），不可能每个都做模板。但它们有个共同特征：

  **右上角那块「VIP / PASS / 地图」图标条会被挡住或变暗。**

所以这里用两个正交的信号来判断「干净城镇」：

  1. 右上角图标条的模板匹配分（town_topbar）：干净城镇 ≈ 1.0，被挡会掉
  2. 右上角区域的平均亮度：被深色面板盖住会显著下降

两者都在 1280x720 基准下量，实测：
  干净城镇     score≈0.99  brightness≈118
  快捷菜单     score≈0.94  brightness≈108
  技能窗       score≈0.90  brightness≈?
  背包         score≈0.98  brightness≈?

注意：帐篷效应——背包不盖右上角，所以 score 仍然很高。
因此「干净城镇」的判定必须**同时**满足：没有 Scene_* 命中 + 右上角 score 高。
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

import ui_state

TOPBAR_ROI = (980, 0, 300, 140)


def _roi(frame_bgr: np.ndarray, box) -> np.ndarray:
    f = ui_state.to_bgr(frame_bgr)
    h, w = f.shape[:2]
    sx, sy = w / 1280.0, h / 720.0
    x0, y0, rw, rh = box
    return f[int(y0 * sy):int((y0 + rh) * sy), int(x0 * sx):int((x0 + rw) * sx)]


def topbar_score(frame_bgr: np.ndarray) -> float:
    tpl = ui_state._TEMPLATES.get("town_topbar.png")
    if tpl is None:
        return 0.0
    roi = _roi(frame_bgr, TOPBAR_ROI)
    th, tw = tpl.shape[:2]
    if roi.shape[0] < th or roi.shape[1] < tw:
        return 0.0
    return float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED).max())


def topbar_brightness(frame_bgr: np.ndarray) -> float:
    roi = _roi(frame_bgr, TOPBAR_ROI)
    return float(roi.astype(np.float32).mean())


@dataclass
class TownCheck:
    clean: bool
    state: str
    topbar_score: float
    topbar_brightness: float

    def __str__(self) -> str:
        return (f"clean={self.clean} state={self.state} "
                f"score={self.topbar_score:.3f} bright={self.topbar_brightness:.1f}")


# 实测阈值
SCORE_MIN = 0.95
BRIGHT_MIN = 100.0


def is_clean_town(frame_bgr: np.ndarray) -> TownCheck:
    """城镇且没有别的窗口挡着。"""
    state, _ = ui_state.detect(frame_bgr)
    sc = topbar_score(frame_bgr)
    br = topbar_brightness(frame_bgr)
    clean = (state == "town") and sc >= SCORE_MIN and br >= BRIGHT_MIN
    return TownCheck(clean, state, sc, br)
