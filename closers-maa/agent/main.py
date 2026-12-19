"""Agent 入口。

顺序很重要：
  1. 版本校验要在 start_up 之前做。Agent 与框架版本不匹配时根本连不上。
  2. 注册所有 Custom Action 与 Custom Recognition（留空占位待下阶段实现）。
  3. start_up(sys.argv[-1])。
"""

from __future__ import annotations

import os
import sys


def is_admin() -> bool:
    """检查当前进程是否以管理员权限运行（非 Windows 返回 True）。"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def ensure_admin(has_socket: bool) -> bool:
    """确保启动时申请管理员权限。

    - 通过 PI V2 客户端启动时（带 socket_id），宿主 UI 依据 interface.json 的
      `permission_required: true` 负责提权；这里若仍非管理员，打印明确告警并拒绝静默脱离 socket。
    - 独立启动 agent/main.py 时，若非管理员则通过 UAC（ShellExecuteW runas）重启自身。
    """
    if is_admin():
        return True
    if has_socket:
        print("[agent] ERROR: 当前未以管理员权限运行。请在宿主 UI 以管理员身份启动（已配置 permission_required: true）。", flush=True)
        return False
    try:
        import ctypes
        params = " ".join(f'"{a}"' if " " in a else a for a in [os.path.abspath(__file__), *sys.argv[1:]])
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
        if rc > 32:
            print("[agent] 已通过 UAC 申请管理员权限重启", flush=True)
            raise SystemExit(0)
        print(f"[agent] UAC 提权被取消或失败（rc={rc}）", flush=True)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[agent] UAC 提权失败：{exc}", flush=True)
    return False


def check_version() -> bool:
    """比较本机 maafw 与通用 UI 传来的框架版本。"""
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


def register_custom() -> None:
    """注册所有 Custom Action 与 Custom Recognition（传入实例，不是类）。"""
    from maa.agent.agent_server import AgentServer

    from custom.action.combat_runner import CombatRunner
    from custom.action.env_check import EnvCheck
    from custom.action.fatal_stop import FatalStop
    from custom.action.rotation_runner import RotationRunner
    from custom.action.wavegate_stubs import (
        CombatLoop,
        PanelSwitchAction,
        TrainingCombatLoop,
        WaveGateRefreshGuard,
    )
    from custom.recognition.wavegate_stubs import (
        CombatHudReady,
        PanelRoleManager,
        WaveGateFilterReco,
    )

    actions = {
        "EnvCheck": EnvCheck(),
        "FatalStop": FatalStop(),
        "CombatRunner": CombatRunner(),
        "RotationRunner": RotationRunner(),
        "CombatLoop": CombatLoop(),
        "TrainingCombatLoop": TrainingCombatLoop(),
        "WaveGateRefreshGuard": WaveGateRefreshGuard(),
        "PanelSwitchAction": PanelSwitchAction(),
    }
    for name, inst in actions.items():
        if not AgentServer.register_custom_action(name, inst):
            raise RuntimeError(f"注册 Custom Action 失败：{name}")

    recognitions = {
        "WaveGateFilterReco": WaveGateFilterReco(),
        "CombatHudReady": CombatHudReady(),
        "PanelRoleManager": PanelRoleManager(),
    }
    for name, inst in recognitions.items():
        if not AgentServer.register_custom_recognition(name, inst):
            raise RuntimeError(f"注册 Custom Recognition 失败：{name}")

    print(f"[agent] Custom Action 注册完成：{', '.join(actions)}")
    print(f"[agent] Custom Recognition 注册完成：{', '.join(recognitions)}")


def main() -> int:
    has_socket = len(sys.argv) > 1 and not sys.argv[-1].startswith("-")
    if not ensure_admin(has_socket=has_socket):
        return 1
    if not check_version():
        return 1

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
