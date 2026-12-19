"""波动门与副本状态面板相关的 CustomRecognition 占位实现。

本阶段仅完成 Pipeline 结构收束，以下识别逻辑留空，待下一阶段按需填入：
  - WaveGateFilterReco: 波动门节点颜色识别、奖励图标识别、优先级筛选
  - CombatHudReady: 副本内 HUD / 血条可见性确认（排除城镇满血 HUD）
  - PanelRoleManager: 副本状态面板头像识别、次数/受限状态、同名昵称核验
"""

from __future__ import annotations

from maa.context import Context
from maa.custom_recognition import CustomRecognition


class WaveGateFilterReco(CustomRecognition):
    def analyze(
        self, context: Context, argv: CustomRecognition.AnalyzeArg
    ) -> CustomRecognition.AnalyzeResult:
        print("[WaveGateFilterReco] TODO: 待实现波动门节点与奖励筛选（当前留空）", flush=True)
        return CustomRecognition.AnalyzeResult(box=None, detail={"todo": True})


class CombatHudReady(CustomRecognition):
    def analyze(
        self, context: Context, argv: CustomRecognition.AnalyzeArg
    ) -> CustomRecognition.AnalyzeResult:
        print("[CombatHudReady] TODO: 待实现战斗 HUD / 血条确认（当前留空）", flush=True)
        return CustomRecognition.AnalyzeResult(box=None, detail={"todo": True})


class PanelRoleManager(CustomRecognition):
    def analyze(
        self, context: Context, argv: CustomRecognition.AnalyzeArg
    ) -> CustomRecognition.AnalyzeResult:
        print("[PanelRoleManager] TODO: 待实现角色面板读取与下一角色选择（当前留空）", flush=True)
        return CustomRecognition.AnalyzeResult(box=None, detail={"todo": True})
