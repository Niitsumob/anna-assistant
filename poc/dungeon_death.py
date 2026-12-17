"""副本内的「角色死亡」检测与复活。

踩过的坑（2026-12-08）：
  角色在副本里被打死了，屏幕弹出「特工在战斗过程中倒下了！
  是否消耗1个复活胶囊，回到战斗中去？」的对话框。
  但 `ui_state.detect()` 仍然把它判成 `world`（因为面板占比不高），
  于是刷图循环一直以为一切正常，实际上角色躺在地上不动，
  所有技能都是原地放 —— 表现就是「怎么跑都跑不动」。

判据：
  用「立即复活」按钮的模板匹配（score 1.000）。
  这个按钮只在死亡对话框里出现，不会误报。
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
import keys as KB
import gate_scan
import ui_state
from hud_probe import hp_ratio, hud_present

PROJECT = Path(__file__).resolve().parent.parent
TPL_DIR = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Dungeon"

THRESHOLD = 0.90
VK_F5 = 0x74          # 立即复活
VK_F6 = 0x75          # 放弃复活

_cache: dict[str, np.ndarray | None] = {}


def _tpl(name: str):
    if name not in _cache:
        p = TPL_DIR / name
        _cache[name] = gate_scan._imread(p)
    return _cache[name]


def find(img_bgr: np.ndarray, name: str):
    t = _tpl(name)
    if t is None:
        return None
    frame = gate_scan.normalize(img_bgr)
    if frame is None:
        return None
    if frame.shape[0] < t.shape[0] or frame.shape[1] < t.shape[1]:
        return None
    res = cv2.matchTemplate(frame, t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < THRESHOLD:
        return None
    return (mxl[0] + t.shape[1] // 2, mxl[1] + t.shape[0] // 2)


def is_dead(img_bgr: np.ndarray) -> bool:
    return find(img_bgr, "dead_revive_btn.png") is not None


def revive(ctrl, settle: float = 5.0, verbose: bool = True) -> bool:
    """调用方已看到死亡弹窗。发键前复查，兼容玩家抢先按 F5。"""
    frame = ctrl.post_screencap().wait().get()
    if is_dead(frame):
        sent = KB.tap("F5")
        if verbose:
            print(f"  [revive] F5 发键={sent}，等待血条恢复", flush=True)
    elif verbose:
        print("  [revive] 弹窗已消失，不重复按 F5，等待血条恢复", flush=True)
    deadline = time.monotonic() + settle
    while time.monotonic() < deadline:
        time.sleep(0.15)
        frame = ctrl.post_screencap().wait().get()
        if is_dead(frame) or hud_present(frame) < 0.15 or hp_ratio(frame) <= 0:
            continue
        # 城镇也有满血技能栏，不能只凭血量恢复就继续输出。
        if ui_state.scores(frame).get("town", 0) < 0.35 and not gate_scan.is_gate(frame):
            if verbose:
                print("  [revive] 血条已恢复", flush=True)
            return True
    if verbose:
        print("  [revive] 未确认复活，停止操作", flush=True)
    return False


def give_up(ctrl, settle: float = 3.0) -> bool:
    """按 F6 放弃复活（会退出副本）。谨慎使用。"""
    KB.tap("F6")
    time.sleep(settle)
    return True
