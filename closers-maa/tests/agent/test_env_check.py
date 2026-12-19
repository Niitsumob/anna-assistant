"""EnvCheck 的单元测试（用假 Context，不需要游戏）。

覆盖：
  - 720p / 1080p / 1440p（16:9 缩放）-> 通过
  - 过小分辨率 / 非 16:9 比例 / allow_scaling=False 严格模式 -> 失败
  - 黑图 / 纯色 -> 失败
  - 命中致命弹窗（优先于场景判定）-> 失败
  - 场景未知 -> 失败
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from custom.action.env_check import EnvCheck  # noqa: E402


class FakeJob:
    def __init__(self, value):
        self._value = value

    def wait(self):
        return self

    def get(self):
        return self._value


class FakeController:
    def __init__(self, image, resolution):
        self._image = image
        self._resolution = resolution

    def post_screencap(self):
        return FakeJob(self._image)

    @property
    def resolution(self):
        return self._resolution


class FakeContext:
    def __init__(self, image, resolution, hits):
        self.tasker = SimpleNamespace(controller=FakeController(image, resolution))
        self._hits = hits
        self.recognized = []

    def run_recognition(self, entry, image, pipeline_override=None):
        self.recognized.append(entry)
        return SimpleNamespace(hit=True) if self._hits.get(entry, False) else None


def make_argv(param=None):
    return SimpleNamespace(
        custom_action_param=json.dumps(param or {}),
        node_name="Env_Check",
        custom_action_name="EnvCheck",
        reco_detail=None,
        box=None,
        task_detail=None,
    )


def town_image(w=1280, h=720):
    rng = np.random.default_rng(1234)
    return rng.integers(20, 220, size=(h, w, 3), dtype=np.uint8)


def test_pass_when_everything_ok():
    ctx = FakeContext(town_image(), (1280, 720), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is True


def test_pass_on_scaled_1080p_and_1440p():
    for res in ((1920, 1080), (2560, 1440), (2560, 1400)):
        ctx = FakeContext(town_image(), res, {"Scene_Gate": True})
        assert EnvCheck().run(ctx, make_argv()) is True


def test_fail_on_too_small_resolution():
    ctx = FakeContext(town_image(), (800, 600), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fail_on_wrong_aspect_ratio():
    ctx = FakeContext(town_image(), (1600, 1200), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fail_on_wrong_resolution_when_strict():
    ctx = FakeContext(town_image(), (1920, 1080), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv({"allow_scaling": False})) is False


def test_fail_on_black_image():
    black = np.zeros((720, 1280, 3), dtype=np.uint8)
    ctx = FakeContext(black, (1280, 720), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fail_on_solid_color():
    solid = np.full((720, 1280, 3), 128, dtype=np.uint8)
    ctx = FakeContext(solid, (1280, 720), {"Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fail_on_fatal_popup():
    ctx = FakeContext(town_image(), (1280, 720),
                      {"Popup_Fatal_Disconnect": True, "Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fail_on_unknown_scene():
    ctx = FakeContext(town_image(), (1280, 720), {})
    assert EnvCheck().run(ctx, make_argv()) is False


def test_fatal_checked_before_scene():
    ctx = FakeContext(town_image(), (1280, 720),
                      {"Popup_Fatal_Maintenance": True, "Scene_Town": True})
    assert EnvCheck().run(ctx, make_argv()) is False
    assert "Popup_Fatal_Maintenance" in ctx.recognized


def test_custom_base_resolution():
    ctx = FakeContext(town_image(1920, 1080), (1920, 1080), {"Scene_Town": True})
    assert EnvCheck().run(
        ctx, make_argv({"base_width": 1920, "base_height": 1080})) is True
