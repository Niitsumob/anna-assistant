"""波动门战斗与状态相关的 CustomAction 占位实现。

本阶段仅完成 Pipeline 结构收束，以下动作逻辑留空，待下一阶段按需填入：
  - CombatLoop: 开局 BUFF、技能循环、卡墙换向、前进标识跟随
  - TrainingCombatLoop: 训练场技能循环实测
  - WaveGateRefreshGuard: 刷新弹窗次数 OCR 核对与上限保护
  - PanelSwitchAction: 副本状态面板翻页并点击目标角色行
"""

from __future__ import annotations

from maa.context import Context
from maa.custom_action import CustomAction


class CombatLoop(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        print("[CombatLoop] TODO: 待实现战斗主循环（当前留空）", flush=True)
        return False


class TrainingCombatLoop(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        print("[TrainingCombatLoop] TODO: 待实现训练场技能实测循环（当前留空）", flush=True)
        return False


class WaveGateRefreshGuard(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        print("[WaveGateRefreshGuard] TODO: 待实现刷新次数核对与上限保护（当前留空）", flush=True)
        return False


class PanelSwitchAction(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        print("[PanelSwitchAction] TODO: 待实现面板翻页与目标行点击（当前留空）", flush=True)
        return False
