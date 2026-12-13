"""前台守卫与画面健康检查的测试（不需要游戏）。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from common.foreground import HealthResult, _diff_ratio, check_rendering  # noqa: E402


class FakeJob:
    def __init__(self, v):
        self._v = v

    def wait(self):
        return self

    def get(self):
        return self._v


class SequenceController:
    """按顺序循环返回给定的帧。"""

    def __init__(self, frames):
        self._frames = frames
        self._i = 0

    def post_screencap(self):
        f = self._frames[self._i % len(self._frames)]
        self._i += 1
        return FakeJob(f)


def rnd(seed, h=40, w=60):
    return np.random.default_rng(seed).integers(0, 255, (h, w, 3), dtype=np.uint8)


def test_diff_ratio_identical_is_zero():
    a = rnd(1)
    assert _diff_ratio(a, a) == 0.0


def test_diff_ratio_shape_mismatch():
    assert _diff_ratio(rnd(1), rnd(2, 10, 10)) == 1.0


def test_rendering_alive_when_frames_differ():
    ctrl = SequenceController([rnd(1), rnd(2)])
    res = check_rendering(ctrl, samples=2, interval_s=0.01)
    assert isinstance(res, HealthResult)
    assert res.alive is True


def test_rendering_frozen_when_frames_identical():
    a = rnd(3)
    ctrl = SequenceController([a, a, a])
    res = check_rendering(ctrl, samples=3, interval_s=0.01)
    assert res.alive is False
    assert res.identical_frames >= 2
    assert "冻结" in res.reason


def test_rendering_reports_screencap_failure():
    class Broken:
        def post_screencap(self):
            class J:
                def wait(self):
                    raise RuntimeError("boom")
            return J()

    res = check_rendering(Broken(), samples=2, interval_s=0.01)
    assert res.alive is False
    assert "截图失败" in res.reason
