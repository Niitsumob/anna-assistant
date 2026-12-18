"""任务注册表。

每个任务 = 一个可以在 UI 里勾选、带选项、可执行的东西。
真正的执行还是走 `poc/` 下那些已经跑通的脚本 —— UI 只负责拼参数、
起进程、把 stdout 接到日志区。这样 UI 出问题不会影响自动化本身。

新增任务：在 TASKS 里加一条 TaskSpec 即可。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .paths import app_root
from .characters import all_names

WORKSPACE = app_root()


@dataclass
class Opt:
    key: str
    label: str
    kind: str = "int"            # int | bool | choice | text
    default: Any = 0
    minimum: int = 0
    maximum: int = 9999
    step: int = 1
    suffix: str = ""
    choices: list[tuple[Any, str]] = field(default_factory=list)
    hint: str = ""


@dataclass
class TaskSpec:
    key: str
    label: str
    emoji: str
    script: str
    description: str = ""
    options: list[Opt] = field(default_factory=list)
    build_args: Callable[[dict], list[str]] | None = None
    build_summary: Callable[[dict], str] | None = None
    needs_admin: bool = True

    def args(self, values: dict) -> list[str]:
        return self.build_args(values) if self.build_args else []

    def summary(self, values: dict) -> str:
        if self.build_summary is None:
            return ""
        return self.build_summary(values)


def _muted(text: str) -> str:
    return f'<span style="color:#8A9099;">{text}</span>'


# ---------------------------------------------------------------- 具体任务


def _farm_args(v: dict) -> list[str]:
    args = ["--runs", str(v.get("runs", 1)),
            "--fight-seconds", str(v.get("fight_seconds", 200))]
    if v.get("character"):
        args.extend(["--character", v["character"]])
    if v.get("test"):
        args.append("--test")
    if v.get("stuck_debug"):
        args.append("--stuck-debug")
    return args


def _farm_summary(v: dict) -> str:
    if v.get("test"):
        return _muted("仅测战斗循环 · ") + _muted(f"{v.get('fight_seconds', 200)} 秒")
    return _muted(f"进本 {v.get('runs', 1)} 趟 · 战斗上限 {v.get('fight_seconds', 200)} 秒")


def _daily_only(only: str) -> Callable[[dict], list[str]]:
    return lambda _v: ["--only", only]


# ---------------------------------------------------------------- 多角色轮换


def _wavegate_args(v: dict) -> list[str]:
    """拼 farm_rotate.py 的命令行。

    用户 2026-12-11 明确：这里的唯一用户输入是**「哪些角色不进副本」**
    （`options["skip"]`，勾上的那些），其余全由脚本自己完成：
    读副本状态面板 → 认出当前角色 → 切到 `poc/skills/<角色名>.json` → 进波动门开打。
    所以命令行只需要把跳过名单递过去。
    """
    from . import characters as CH

    args = ["--characters", str(int(v.get("characters", 2) or 2)),
            "--per-role-limit", str(int(v.get("per_role_limit", 0) or 0)),
            "--fight-seconds", str(int(v.get("fight_seconds", 200) or 200))]
    skip = CH.skip_list(v.get("skip"))
    if skip:
        args += ["--skip", ",".join(skip)]
    if v.get("dry_run"):
        args.append("--dry-run")
    return args


def _wavegate_summary(v: dict) -> str:
    from . import characters as CH

    skip = len(CH.skip_list(v.get("skip")))
    if v.get("dry_run"):
        return _muted("训练场 · 仅测试当前编辑角色的技能循环")
    tail = f"跳过 {skip} 个角色" if skip else "全部角色可进入"
    limit = int(v.get("per_role_limit", 0) or 0)
    cap = f"同角色最多 {limit} 个 · " if limit else ""
    return _muted(f"{int(v.get('characters', 2) or 2)} 个角色轮换 · {cap}{tail}")


TASKS: dict[str, TaskSpec] = {}


def _add(spec: TaskSpec) -> TaskSpec:
    TASKS[spec.key] = spec
    return spec


_add(TaskSpec(
    key="daily_all",
    label="全套界面日常",
    emoji="🏠",
    script="poc/run_daily.py",
    description="邮件 → 签到 → 日常奖励，串成一条龙，每步独立，失败不影响后面的。",
    build_summary=lambda _v: _muted("邮件 → 签到 → 日常奖励"),
))

_add(TaskSpec(
    key="mail",
    label="邮件领取",
    emoji="✉️",
    script="poc/run_daily.py",
    description="打开邮件面板，一键领取全部附件，再关掉回城。",
    build_args=_daily_only("mail"),
    build_summary=lambda _v: _muted("一键领取全部附件"),
))

_add(TaskSpec(
    key="signin",
    label="每日签到",
    emoji="📅",
    script="poc/run_daily.py",
    description="EV 活动面板签到。",
    build_args=_daily_only("signin"),
    build_summary=lambda _v: _muted("EV 活动面板"),
))

_add(TaskSpec(
    key="reward",
    label="每日任务奖励",
    emoji="🎁",
    script="poc/run_daily.py",
    description="日常任务面板里把所有可领取的奖励一次领完。",
    build_args=_daily_only("reward"),
    build_summary=lambda _v: _muted("全部领取"),
))

_add(TaskSpec(
    key="farm",
    label="波动门",
    emoji="⚔️",
    script="poc/farm_rotate.py",
    description="自动识别并切换角色，仅勾选的角色参与副本。",
    options=[
        Opt("characters", "轮换角色数", "int", 2, 1, 30, 1, "个",
            hint="达到该数量后停止轮换"),
        Opt("per_role_limit", "同角色上限", "int", 0, 0, 30, 1, "个",
            hint="0 不限制。同名角色按面板顺序参与，当前角色也计入上限"),
        Opt("fight_seconds", "单局时长上限", "int", 200, 30, 900, 10, "秒",
            hint="超时则放弃本局"),
        Opt("dry_run", "训练场实测", "bool", False,
            hint="保存并实放当前编辑角色的技能，跳过药水、切号及其他任务"),
    ],
    build_args=_wavegate_args,
    build_summary=_wavegate_summary,
))

# 单角色版本：只在需要「只测战斗循环」这类调试时用，默认不出现在列表里
# （可通过「＋ 添加任务」加回来）
_add(TaskSpec(
    key="farm_single",
    label="波动门·单角色（调试）",
    emoji="🛠",
    script="poc/dungeon_farm.py",
    description="单角色刷图，保留「只测战斗循环」等调试开关。日常刷图请用「波动门」。",
    options=[
        Opt("character", "当前角色", "choice", "",
            choices=[("", "请选择当前角色")] + [(n, n) for n in all_names()]),
        Opt("runs", "刷图趟数", "int", 1, 1, 30, 1, "趟",
            hint="次数用尽后自动停止"),
        Opt("fight_seconds", "单局时长上限", "int", 200, 30, 900, 10, "秒",
            hint="超时则放弃本局"),
        Opt("test", "仅测试战斗循环", "bool", False,
            hint="不进入副本流程，需角色已在副本内"),
        Opt("stuck_debug", "输出卡墙读数", "bool", False,
            hint="每轮记录一次画面变化值，用于校准卡墙判据"),
    ],
    build_args=_farm_args,
    build_summary=_farm_summary,
))

_add(TaskSpec(
    key="health",
    label="环境自检",
    emoji="🔍",
    script="poc/health.py",
    description="确认窗口、画面是否在动、截图是否正常、场景能否识别。每次开工先跑一次。",
    build_summary=lambda _v: _muted("窗口 / 画面 / 截图 / 场景"),
    needs_admin=True,
))


# ---------------------------------------------------------------- 任务清单

# 一页放完，不再分标签页（用户 2026-12-09：刷图不单独列，全部放第一页）。
# 2026-12-12：原来的「波动门」+「波动门·多角色」两张卡合并成一张（刷波动门基本都多角色），
# 单角色版本改叫 farm_single，只在「＋ 添加任务」里出现。
#
# 2026-12-12 用户要求：这一版只放「波动门」给用户试用，其他模块还没做完，先别露出。
# 定义都还在（以后做完随时能放回来），只是暂时不进默认清单、也不进「＋ 添加任务」。
DEFAULT_TASKS = ["farm"]

#: 暂时不在界面上露出的任务（做完再从这里删掉即可）
HIDE_FROM_UI = {"daily_all", "mail", "signin", "reward", "health"}

DEFAULT_CHECKED = {"farm": True}

# 卡片展开后额外挂「角色 + 释放顺序 / 循环」的任务（涉及刷本的那些）
SKILL_EDITOR_TASKS = ("farm",)


def default_options(spec: TaskSpec) -> dict:
    opts = {opt.key: opt.default for opt in spec.options}
    if spec.key in SKILL_EDITOR_TASKS:
        # 角色勾选不是 Opt（界面是自定义区块），默认「一个都不跳过」
        opts["skip"] = []
    return opts


def python_exe() -> str:
    """跑子任务用的解释器。UI 和脚本必须同一个，否则 import 不到依赖。"""
    return sys.executable
