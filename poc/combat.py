"""战斗引擎核心循环（M3）。

在训练场实测确认的结论：

  1. 轮转 **A → S → D → F → G → H → V → E → 5 → 6** 每一键都真的触发技能，
     技能栏对应格子会进入冷却。
  2. 26 秒可以打出 5.14e11 伤害（训练场木桩），输出能力完全够。
  3. `SPACE` 是闪避/紧急回避。
  4. 上下左右是移动。

设计原则（针对封印者这种动作游戏）：

  - **不要等技能冷却**。封印者的技能冷却很短，无脑连按的 DPS 比「等冷却」高得多，
    而且连按能自动接出连招。所以核心策略就是「按顺序快速轮完一遍，再轮一遍」。
  - **闪避穿插在轮转之间**，不要打断轮转太久。
  - **移动独立于输出**。走路和放技能不冲突（技能期间角色会自己朝面向方向冲）。
  - 循环本身不做「目标识别」——那需要目标检测模型，先不做。
    刷图靠「边走边打」把路上的怪全清掉。

对外接口：
    CombatLoop.run(ctrl, max_seconds=..., stop_check=...) -> CombatReport
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

# ---------------------------------------------------------------- 键位

VK = {
    "A": 0x41, "S": 0x53, "D": 0x44, "F": 0x46, "G": 0x47,
    "H": 0x48, "V": 0x56, "E": 0x45, "5": 0x35, "6": 0x36,
    "SPACE": 0x20,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
}

# 实测确认会触发技能的键（顺序就是轮转顺序）
DEFAULT_ROTATION = ["A", "S", "D", "F", "G", "H", "V", "E", "5", "6"]

# 每个技能键之后的间隔。太小会被游戏吞掉输入，太大会掉 DPS。
# 实测 0.18~0.22 比较稳（技能栏确实亮起且伤害在涨）。
DEFAULT_KEY_GAP = 0.20

# 每轮之间额外停顿
DEFAULT_ROUND_GAP = 0.04

# 每隔几轮闪避一次
DODGE_EVERY = 3


@dataclass
class CombatReport:
    rounds: int = 0
    keys_sent: int = 0
    dodges: int = 0
    move_bursts: int = 0
    duration_s: float = 0.0
    stop_reason: str = ""
    notes: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (f"rounds={self.rounds} keys={self.keys_sent} dodges={self.dodges} "
                f"move={self.move_bursts} {self.duration_s:.1f}s "
                f"stop={self.stop_reason}")


class CombatLoop:
    """战斗循环。不依赖任何模板，纯按键 + 时间控制。

    参数：
        rotation      技能键顺序
        key_gap       每个键之后的间隔（秒）
        round_gap     每轮结束后的间隔
        dodge_every   每几轮闪避一次（0 = 不闪避）
        move_axis     移动方向，None = 不走；"UP"/"DOWN"/"LEFT"/"RIGHT"
        move_burst    每隔几轮走一次（0 = 不走）
        move_hold     每次走多久（秒）
    """

    def __init__(self, rotation=None, key_gap=DEFAULT_KEY_GAP,
                 round_gap=DEFAULT_ROUND_GAP, dodge_every=DODGE_EVERY,
                 move_axis=None, move_burst=2, move_hold=0.35):
        self.rotation = list(rotation or DEFAULT_ROTATION)
        self.key_gap = key_gap
        self.round_gap = round_gap
        self.dodge_every = dodge_every
        self.move_axis = move_axis
        self.move_burst = move_burst
        self.move_hold = move_hold

    # ------------------------------------------------------------ 基本动作

    def _tap(self, ctrl, name: str) -> bool:
        vk = VK.get(name)
        if vk is None:
            return False
        ctrl.post_click_key(vk).wait()
        return True

    def _hold(self, ctrl, name: str, seconds: float):
        vk = VK.get(name)
        if vk is None:
            return
        ctrl.post_key_down(vk).wait()
        time.sleep(seconds)
        ctrl.post_key_up(vk).wait()

    # ------------------------------------------------------------ 主循环

    def run(self, ctrl, max_seconds: float = 120.0,
            stop_check: Callable[[], bool] | None = None,
            check_every_rounds: int = 2,
            verbose: bool = True) -> CombatReport:
        """跑战斗循环。

        stop_check 每 check_every_rounds 轮调用一次；返回 True 就停。
        用来接「副本结算出现」「角色死亡」「任务被停止」这些外部条件。
        """
        rep = CombatReport()
        t0 = time.time()
        rnd = 0

        while True:
            elapsed = time.time() - t0
            if elapsed >= max_seconds:
                rep.stop_reason = "timeout"
                break

            rnd += 1
            rep.rounds = rnd

            for name in self.rotation:
                if self._tap(ctrl, name):
                    rep.keys_sent += 1
                time.sleep(self.key_gap)

            # 闪避
            if self.dodge_every and rnd % self.dodge_every == 0:
                if self._tap(ctrl, "SPACE"):
                    rep.dodges += 1
                time.sleep(0.12)

            # 移动
            if self.move_axis and self.move_burst and rnd % self.move_burst == 0:
                self._hold(ctrl, self.move_axis, self.move_hold)
                rep.move_bursts += 1

            time.sleep(self.round_gap)

            if stop_check and (rnd % max(1, check_every_rounds) == 0):
                if stop_check():
                    rep.stop_reason = "stop_check"
                    break

            if verbose and rnd % 5 == 0:
                print(f"  [combat] 第 {rnd} 轮  {elapsed:.1f}s", flush=True)

        rep.duration_s = round(time.time() - t0, 1)
        if not rep.stop_reason:
            rep.stop_reason = "done"
        return rep


def dps_probe(ctrl, seconds: float = 6.0, verbose: bool = False) -> CombatReport:
    """快速输出探针：跑一小段循环，用于确认战斗键位还有效。"""
    return CombatLoop(move_axis=None).run(ctrl, max_seconds=seconds,
                                          verbose=verbose)
