"""Agent 版界面状态机与导航的单元测试（不需要游戏）。

用假控制器（只提供 post_screencap / post_click_key / post_touch_*）
驱动 ui_state 与 ui_actions，验证：
  - 状态识别对 4 种界面截图给出正确结果
  - to_clean_town 在「ESC 是开关」的语义下能收敛
  - open_entry_system 成功/失败分支
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from common.image_io import read_image
from common import ui_actions, ui_state  # noqa: E402

SCREENS = ROOT / "tests" / "screens" / "UI"


def load(name: str) -> np.ndarray:
    p = SCREENS / name
    if not p.exists():
        pytest.skip(f"missing screen {p}")
    return read_image(str(p), cv2.IMREAD_COLOR)


class FakeJob:
    def __init__(self, v=True):
        self._v = v

    def wait(self):
        return self

    def get(self):
        return self._v


class FakeCtrl:
    """按脚本切换画面的假控制器。"""

    def __init__(self, frames: list[np.ndarray], toggles: list[str] | None = None):
        self.frames = frames
        self.i = 0
        self.toggles = toggles or []
        self.toggle_i = 0
        self.calls: list[str] = []

    def post_screencap(self):
        f = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return FakeJob(f)

    def post_click_key(self, key):
        self.calls.append(f"key:{hex(key)}")
        if self.toggle_i < len(self.toggles):
            target = self.toggles[self.toggle_i]
            self.toggle_i += 1
            if target == "town":
                self.frames = [load("town.png")]
            elif target == "quickmenu":
                self.frames = [load("quickmenu.png")]
        return FakeJob()

    def post_touch_down(self, x, y, contact=0, pressure=1):
        self.calls.append(f"down:{x},{y}")
        return FakeJob()

    def post_touch_up(self, contact=0):
        self.calls.append("up")
        return FakeJob()


# ---------------------------------------------------------------- 状态识别


@pytest.mark.parametrize("name,expected", [
    ("town.png", "town"),
    ("town_after.png", "town"),
    ("bag.png", "bag"),
    ("entry_system.png", "entry"),
    ("quickmenu.png", "quickmenu"),
])
def test_detect_screens(name, expected):
    img = load(name)
    state, sc = ui_state.detect(img)
    assert state == expected, f"{name} -> {state}, scores={sc}"


def test_panel_mass_ranges():
    town = load("town.png")
    menu = load("quickmenu.png")
    assert ui_state.panel_mass(town) < 0.18
    assert ui_state.panel_mass(menu) > 0.35


# ---------------------------------------------------------------- 收敛


def test_to_clean_town_converges_when_esc_toggles():
    """ESC 是开关：假控制器模拟「按一次开、再按一次关」。"""
    # 起始是面板打开，按一次变城镇
    ctrl = FakeCtrl([load("quickmenu.png")], toggles=["town"])
    rep = ui_actions.to_clean_town(ctrl, max_steps=4)
    assert rep.reached
    assert rep.final_state == "town"
    assert len(ctrl.calls) >= 1


def test_to_clean_town_immediate_when_already_town():
    ctrl = FakeCtrl([load("town.png")])
    rep = ui_actions.to_clean_town(ctrl, max_steps=3)
    assert rep.reached
    assert ctrl.calls == []          # 已经在城镇，不该按任何键


def test_to_clean_town_gives_up():
    """一直给面板画面、ESC 也不起作用 -> 达到上限后返回 False。"""
    ctrl = FakeCtrl([load("quickmenu.png")])     # 永远同一帧
    rep = ui_actions.to_clean_town(ctrl, max_steps=3, esc_wait=0.01)
    assert not rep.reached
    assert len(rep.path) <= 3


# ---------------------------------------------------------------- 导航


def test_open_entry_system_ok():
    # 起始城镇，点击后变成 entry
    class NavCtrl(FakeCtrl):
        def post_touch_up(self, contact=0):
            super().post_touch_up(contact)
            self.frames = [load("entry_system.png")]
            return FakeJob()

    ctrl = NavCtrl([load("town.png")])
    r = ui_actions.open_entry_system(ctrl)
    assert r.ok, str(r)
    assert r.state == "entry"


def test_open_entry_system_fail_when_click_does_nothing():
    ctrl = FakeCtrl([load("town.png")])          # 点击不改变画面
    r = ui_actions.open_entry_system(ctrl)
    assert not r.ok
    assert r.state == "town"


def test_open_bag_ok():
    class BagCtrl(FakeCtrl):
        def post_touch_up(self, contact=0):
            super().post_touch_up(contact)
            self.frames = [load("bag.png")]
            return FakeJob()

    # 起始城镇，按一次 ESC 变菜单，再点背包
    ctrl = BagCtrl([load("town.png")], toggles=["quickmenu"])
    r = ui_actions.open_bag(ctrl)
    assert r.ok, str(r)
    assert r.state == "bag"


def test_open_bag_fail_when_menu_never_opens():
    ctrl = FakeCtrl([load("town.png")])          # ESC 无效
    r = ui_actions.open_bag(ctrl)
    assert not r.ok


# ---------------------------------------------------------------- 坐标换算


def test_scale_maps_base_to_frame():
    assert ui_actions._scale((1280, 720), (720, 1280, 3)) == (1280, 720)
    assert ui_actions._scale((640, 360), (720, 1280, 3)) == (640, 360)
    # 半分辨率
    assert ui_actions._scale((640, 360), (360, 640, 3)) == (320, 180)
