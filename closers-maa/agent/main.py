"""Agent 入口。

顺序很重要：
  1. 版本校验要在 start_up 之前做。Agent 与框架版本不匹配时根本连不上，
     等到连不上再报错，错误信息没用。
  2. 注册所有 Custom Action / Recognition。
  3. start_up(sys.argv[-1])。
"""

from __future__ import annotations

import os
import sys

# ---------------------------------------------------------------- 版本校验


def check_version() -> bool:
    """比较本机 maafw 与通用 UI 传来的框架版本。

    PI_CLIENT_MAAFW_VERSION 由 PI v2.11.0 约定，带 `v` 前缀，例如 "v5.16.1"。
    取不到就跳过（开发期直接跑 main.py 时没有这个变量）。
    """
    client_version = os.environ.get("PI_CLIENT_MAAFW_VERSION", "").strip()
    if not client_version:
        print("[agent] PI_CLIENT_MAAFW_VERSION 未设置，跳过版本校验")
        return True

    try:
        from importlib.metadata import version
        local = version("maafw")
    except Exception as exc:  # noqa: BLE001
        print(f"[agent] 读不到 maafw 版本：{exc}")
        return False

    norm_client = client_version.lstrip("vV")
    norm_local = local.lstrip("vV")
    if norm_client != norm_local:
        print("=" * 70)
        print("[agent] 版本不匹配，拒绝启动")
        print(f"  通用 UI 捆绑的 MaaFramework：{client_version}")
        print(f"  本机 Python 的 maafw：      {local}")
        print("  两端的 MaaFramework 大版本必须一致，否则 Agent 连不上或行为不一致。")
        print("=" * 70)
        return False

    print(f"[agent] 版本校验通过：{client_version}")
    return True


# ---------------------------------------------------------------- 注册


def register_custom() -> None:
    """注册所有 Custom Action。

    注意：register_custom_action 收的是**实例**而不是类。
    """
    from maa.agent.agent_server import AgentServer

    from custom.action.combat_runner import CombatRunner
    from custom.action.daily.ui_tasks import MailTask, RewardTask, SignInTask
    from custom.action.env_check import EnvCheck
    from custom.action.fatal_stop import FatalStop
    from custom.action.hold_until import HoldUntil
    from custom.action.rotation_runner import RotationRunner

    registry = {
        "EnvCheck": EnvCheck(),
        "FatalStop": FatalStop(),
        "HoldUntil": HoldUntil(),
        "CombatRunner": CombatRunner(),
        "RotationRunner": RotationRunner(),
        "MailTask": MailTask(),
        "SignInTask": SignInTask(),
        "RewardTask": RewardTask(),
    }
    for name, inst in registry.items():
        if not AgentServer.register_custom_action(name, inst):
            raise RuntimeError(f"注册 Custom Action 失败：{name}")
    print(f"[agent] Custom Action 注册完成：{', '.join(registry)}")


def main() -> int:
    if not check_version():
        return 1

    # 让 `python ..\agent\main.py` 也能 import 到同目录下的包
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

    from maa.agent.agent_server import AgentServer

    register_custom()

    socket_id = sys.argv[-1] if len(sys.argv) > 1 else ""
    print(f"[agent] 连接 socket：{socket_id}")
    AgentServer.start_up(socket_id)
    AgentServer.join()
    AgentServer.shut_down()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
