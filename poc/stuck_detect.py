"""卡墙（撞墙）检测的判据。

运行时（dungeon_farm）和校准脚本（wall_test）共用这一份，
免得「测的时候一套、跑的时候另一套」。

## 2026-12-09 两次修正

**第一版**：全屏逐像素比（`|a-b|>55` 的像素占比），阈值 0.045。
训练场很好用（站着 0.006 / 撞墙 0.031 / 移动 0.067+），但真副本里
聊天栏一直刷伤害数字、任务提示在闪、技能栏有 CD 转圈、怪在动、特效在飞，
「站着没动」也能有几万像素变化 —— 阈值根本压不住。

**第二版**：只比世界区域 + 缩成小格子，用「变化格子占比」。
但它还有个坑：**特效只要盖住 3% 的格子就判成在动**，
而且界面上的「灵敏度」标反了（阈值越小反而越难触发）。

**现在**：同样只比世界区域的小格子，但取**中位数**，不看「占比」。
    角色移动 → 整个世界画面整体平移 → 大多数格子都变 → 中位数大
    放技能   → 只有角色附近几格变     → 中位数小
中位数天生免疫「少数格子剧烈变化」，这正是特效/怪物的形态。

实测（真实副本已保存的帧，1280x720）：
    角色在跑的相邻帧   中位差 16~44
    同一帧和自己比     0
    训练场撞墙站着     0

**标度**：中位亮度差 0~255。**数值越大越容易判为撞墙**（这是直觉方向）。
"""

from __future__ import annotations

import time

import cv2
import numpy as np

# 默认参数，兼容角色配置中的 loop.stuck
DEFAULTS = {
    "enabled": True,
    "metric": "median",   # 数值标度标记；不带这个字段的老配置直接忽略重来
    "floor": 5.0,         # 绝对下限：中位差低于它，无论如何都算没动
    "ratio": 0.5,         # 相对判据：低于「最近平时值」的这个比例就算没动
    "window_s": 0.8,      # 和多少秒前的帧比
    "hold_s": 0.6,        # 连续「没动」这么久就回头
    "cooldown_s": 2.5,    # 撞墙和前进箭头共用换向冷却
    "count": 2,           # 还要连续几次读数都低才算数
    "region": [0.25, 0.08, 0.92, 0.80],   # 世界区域（相对坐标 x0,y0,x1,y1）
    "grid": [64, 36],     # 把世界区域缩成多少格
    "base_n": 8,          # 算「平时值」用最近多少次读数
}

METRIC = "median"


def config(raw: dict | None) -> dict:
    """把配置里的 loop.stuck 补齐成完整参数。

    只认新标度（metric == "median"）；老配置的 eps 是 0..1 的占比，
    语义完全不同，直接丢掉用默认值，免得拿着 0.005 当「8.0」用。
    """
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict) and raw.get("metric") == METRIC:
        for k in DEFAULTS:
            if k in raw and raw[k] is not None:
                cfg[k] = raw[k]
    for k in ("floor", "ratio", "window_s", "hold_s", "cooldown_s"):
        try:
            cfg[k] = float(cfg[k])
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    for k in ("count", "base_n"):
        try:
            cfg[k] = max(1, int(cfg[k]))
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    r = cfg.get("region")
    if not (isinstance(r, (list, tuple)) and len(r) == 4):
        cfg["region"] = list(DEFAULTS["region"])
    g = cfg.get("grid")
    if not (isinstance(g, (list, tuple)) and len(g) == 2):
        cfg["grid"] = list(DEFAULTS["grid"])
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["metric"] = METRIC
    return cfg


def _world_grid(frame, region, grid):
    if frame is None or not getattr(frame, "size", 0):
        return None
    region = tuple(region or DEFAULTS["region"])
    grid = tuple(int(v) for v in (grid or DEFAULTS["grid"]))

    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region
    ys, ye = int(y0 * h), int(y1 * h)
    xs, xe = int(x0 * w), int(x1 * w)
    if ye - ys < 8 or xe - xs < 8:
        return None
    small = cv2.resize(frame[ys:ye, xs:xe, :3], grid, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def world_score(a, b, region=None, grid=None) -> float:
    """世界区域「典型格子」的亮度差（0~255 的中位数）。越小说明越没动。"""
    ga, gb = (_world_grid(f, region, grid) for f in (a, b))
    return 0.0 if ga is None or gb is None else float(np.median(cv2.absdiff(ga, gb)))


class WallTurn:
    """同一场战斗只保留一个前进方向。组内和组间共用采样时钟和历史。"""
    period = 0.30
    turn_window = 8.0
    protection = 5.0

    def __init__(self, settings, verbose=False):
        self.cfg = config(settings)
        self.direction = "RIGHT"
        self.verbose = verbose
        self.start = time.monotonic()
        self.last_turn = float("-inf")
        self.blocked_until = float("-inf")
        self.paused_at = None
        self.turns = 0
        self.scores = []
        self.observer = None
        self.reset()

    def reset(self):
        self.history = []
        self.recent = []
        self.since = None
        self.hits = 0
        self.next_sample = 0.0
        self.base = None

    def pause(self):
        if self.paused_at is None:
            self.paused_at = time.monotonic()

    def resume(self):
        """短暂松键只冻结采样历史，换向保护仍按真实时间计算。"""
        if self.paused_at is None:
            return
        gap = time.monotonic() - self.paused_at
        self.paused_at = None
        if gap > self.cfg["window_s"] + self.period:
            self.reset()
        elif self.history:
            self.history = [(t + gap, grid, probe) for t, grid, probe in self.history]
            self.next_sample += gap
            if self.since is not None:
                self.since += gap

    def advance(self, direction):
        if direction not in ("LEFT", "RIGHT") or direction == self.direction:
            return False
        now = time.monotonic()
        if now < self.blocked_until or now - self.last_turn < self.cfg["cooldown_s"]:
            return False
        if now - self.last_turn < self.turn_window:
            # 第二次以后至少保护 5 秒，同时保证滚动 8 秒内不出现第三次。
            self.blocked_until = max(now + self.protection, self.last_turn + self.turn_window)
            if self.verbose:
                print(f"  [turn] 连续换向，保持 {direction} "
                      f"{self.blocked_until-now:.1f}s", flush=True)
        self.last_turn = now
        self.direction = direction
        self.reset()
        return True

    def observe(self, frame):
        now = time.monotonic()
        cfg = self.cfg
        if self.paused_at is not None or not cfg["enabled"] or now < self.next_sample:
            return False
        grid = _world_grid(frame, cfg["region"], cfg["grid"])
        if grid is None:
            return False
        window = max(0.6, cfg["window_s"])
        if self.history and now - self.history[-1][0] > window + self.period:
            self.reset()  # 长按、过场、掉帧期间不累计静止时间
        self.next_sample = now + self.period
        self.history = [row for row in self.history if now - row[0] <= window + self.period]
        probe = None
        if self.observer is not None:
            try:
                probe = self.observer.sample(frame)
            except Exception as exc:
                self.observer = None
                print(f"  [位移对照] 采样已关闭 {type(exc).__name__}", flush=True)
        self.history.append((now, grid, probe))
        if len(self.history) < 2:
            return False
        stamp, ref, previous = min(self.history[:-1], key=lambda item: abs(now - item[0] - window))
        if now - stamp < min(window, max(self.period, cfg["hold_s"])):
            return False
        diff = float(np.median(cv2.absdiff(ref, grid)))
        if previous is not None and probe is not None:
            try:
                state, dx, bg = self.observer.compare(previous, probe)
                print(f"  [位移对照] {now-self.start:.2f}s {self.direction} 旧差值={diff:.1f} "
                      f"角色dx={dx} 背景dx={bg} {state}", flush=True)
            except Exception as exc:
                self.observer = None
                print(f"  [位移对照] 比较已关闭 {type(exc).__name__}", flush=True)
        self.scores.append(diff)
        self.base = sorted(self.recent)[len(self.recent)//2] if len(self.recent) >= 3 else None
        self.recent.append(diff)
        self.recent = self.recent[-max(3, cfg["base_n"]):]
        if diff < cfg["floor"]:
            self.hits = cfg["count"]
        # 大招的亮度变化会抬高基线，避免将正常移动（实测差值 16+）算成静止。
        elif self.base is not None and diff < min(self.base * cfg["ratio"], 2 * cfg["floor"]):
            self.hits += 1
        else:
            self.hits = 0
            self.since = None
            return False
        if self.since is None:
            self.since = stamp
        if self.hits < cfg["count"] or now - self.since < cfg["hold_s"]:
            return False
        if not self.advance("LEFT" if self.direction == "RIGHT" else "RIGHT"):
            return False
        self.turns += 1
        if self.verbose:
            print(f"  [stuck] {now-self.start:.2f}s 画面变化={diff:.1f}，"
                  f"窗口={now-stamp:.2f}s，换方向 -> {self.direction}", flush=True)
        return True


def scene_diff(a, b, tol: int = 55) -> float:
    """老判据：全屏逐像素差异占比。保留给别的流程用（例如判断加载是否结束）。"""
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    ra, rb = a[:h, :w], b[:h, :w]
    d = (np.abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > tol)
    return float(d.mean())
