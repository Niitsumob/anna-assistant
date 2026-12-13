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

import cv2
import numpy as np

# 默认参数（界面里都能改，存在 skill_groups.json 的 loop.stuck）
DEFAULTS = {
    "enabled": True,
    "metric": "median",   # 数值标度标记；不带这个字段的老配置直接忽略重来
    "floor": 5.0,         # 绝对下限：中位差低于它，无论如何都算没动
    "ratio": 0.5,         # 相对判据：低于「最近平时值」的这个比例就算没动
    "window_s": 1.5,      # 和多少秒前的帧比（轮内采样后 1.5 秒就够）
    "hold_s": 1.0,        # 连续「没动」这么久就回头
    "cooldown_s": 3.0,    # 换完方向至少隔这么久再判，免得来回抖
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


def world_score(a, b, region=None, grid=None) -> float:
    """世界区域「典型格子」的亮度差（0~255 的中位数）。越小说明越没动。"""
    if a is None or b is None or getattr(a, "size", 0) == 0 or getattr(b, "size", 0) == 0:
        return 0.0
    region = tuple(region or DEFAULTS["region"])
    grid = tuple(int(v) for v in (grid or DEFAULTS["grid"]))

    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    x0, y0, x1, y1 = region
    ys, ye = int(y0 * h), int(y1 * h)
    xs, xe = int(x0 * w), int(x1 * w)
    if ye - ys < 8 or xe - xs < 8:
        return 0.0

    ra = cv2.resize(np.ascontiguousarray(a[ys:ye, xs:xe, :3]), grid,
                    interpolation=cv2.INTER_AREA)
    rb = cv2.resize(np.ascontiguousarray(b[ys:ye, xs:xe, :3]), grid,
                    interpolation=cv2.INTER_AREA)
    ga = cv2.cvtColor(ra, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gb = cv2.cvtColor(rb, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return float(np.median(np.abs(ga - gb)))


def scene_diff(a, b, tol: int = 55) -> float:
    """老判据：全屏逐像素差异占比。保留给别的流程用（例如判断加载是否结束）。"""
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    ra, rb = a[:h, :w], b[:h, :w]
    d = (np.abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > tol)
    return float(d.mean())
