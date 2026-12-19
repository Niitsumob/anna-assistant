"""启动自检 EnvCheck。

挂在每个任务入口节点的动作上。失败时动作返回 False，由入口节点自己的
on_error 接手（指向 Fatal_Stop）。

检查项：
  1. 先截一次图，再读 controller.resolution（原始分辨率，不受缩放影响）。
     默认允许 >= base_width x base_height 且满足宽高比容差的分辨率（720p / 1080p / 1440p 等，
     由 MaaFW display_short_side=720 自动缩放）；设置 allow_scaling=false 时退回精确匹配。
  2. 截图不是全黑或纯色。
  3. 当前不是致命弹窗场景。
  4. 命中任一 Scene_* 节点（当前场景已知）。

不要用识别回调里拿到的图像尺寸判断分辨率——那是缩放后的图。
"""

from __future__ import annotations

import json

import numpy as np
from maa.context import Context
from maa.custom_action import CustomAction

SCENE_NODES = [
    "Scene_CleanTown",
    "Scene_Town",
    "Scene_Mail",
    "Scene_Notice",
    "Scene_DailyTask",
    "Scene_Gate",
    "Scene_EntrySystem",
    "Scene_Panel",
    "Scene_ResultMenu",
    "Scene_QuickMenu",
    "Scene_Loading",
    "Scene_Dead",
]

FATAL_NODES = [
    "Popup_Fatal_Disconnect",
    "Popup_Fatal_Maintenance",
    "Popup_Fatal_OtherLogin",
]


def _log(msg: str) -> None:
    print(f"[EnvCheck] {msg}", flush=True)


def _image_stats(img: np.ndarray) -> dict:
    gray = img[..., :3].astype(np.float32).mean(axis=2)
    return {
        "mean": float(gray.mean()),
        "std": float(gray.std()),
        "max": float(gray.max()),
        "nonblack": float((gray > 16).mean()),
    }


def _resolution_ok(w: int, h: int, base_w: int, base_h: int,
                   allow_scaling: bool, aspect_tol: float) -> bool:
    if w <= 0 or h <= 0:
        return False
    if not allow_scaling:
        return (w, h) == (base_w, base_h)
    if w < base_w or h < base_h:
        return False
    base_ratio = base_w / base_h
    actual_ratio = w / h
    return abs(actual_ratio - base_ratio) <= aspect_tol


class EnvCheck(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = (json.loads(argv.custom_action_param) if argv.custom_action_param else None) or {}
        base_w = int(param.get("base_width", 1280))
        base_h = int(param.get("base_height", 720))
        allow_scaling = bool(param.get("allow_scaling", True))
        aspect_tol = float(param.get("aspect_tolerance", 0.08))

        ctrl = context.tasker.controller

        # ---- 1. 先截一次图，再读分辨率
        try:
            img = ctrl.post_screencap().wait().get()
        except Exception as exc:  # noqa: BLE001
            _log(f"截图失败：{exc}")
            return False

        w, h = ctrl.resolution
        if not _resolution_ok(w, h, base_w, base_h, allow_scaling, aspect_tol):
            if allow_scaling:
                _log(f"分辨率不符：实际 {w}x{h}，要求至少 {base_w}x{base_h} 且宽高比接近 "
                     f"{base_w}:{base_h}（容差 {aspect_tol:.2f}）")
            else:
                _log(f"分辨率不符：实际 {w}x{h}，基准 {base_w}x{base_h}。"
                     f"请把游戏窗口客户区调成 {base_w}x{base_h}")
            return False

        # ---- 2. 不是黑图/纯色
        st = _image_stats(img)
        if st["std"] < 2.0 or st["nonblack"] < 0.005:
            _log(f"截图疑似失效（可能是黑图或纯色）：{st}")
            return False

        # ---- 3. 致命弹窗优先
        for node in FATAL_NODES:
            reco = context.run_recognition(node, img)
            if reco is not None and bool(getattr(reco, "hit", False)):
                _log(f"命中致命场景 {node}，停止")
                return False

        # ---- 4. 当前场景已知
        hit = []
        for n in SCENE_NODES:
            reco = context.run_recognition(n, img)
            if reco is not None and bool(getattr(reco, "hit", False)):
                hit.append(n)
                break
        if not hit:
            _log("当前场景无法识别（没有任何 Scene_* 命中）")
            return False

        _log(f"自检通过：{w}x{h}，场景 {hit[0]}")
        return True
