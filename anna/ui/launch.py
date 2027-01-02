"""开始之前的事：勾了哪些任务、每个任务怎么启动、上次有没有没做完的、现在能不能开始。不含界面。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass

from anna.config import files, settings, skills
from anna.config.files import Home
from anna.dungeon import DUNGEONS
from anna.progress import progress_mark
from anna.platform.window import GameWindow, judge
from anna.runner import Job
from anna.vision.roles import CLASS_BY_NAME

#: 实验版的，说明后面加的一句
TRIAL = "。实验版：还没在真的游戏里跑熟，请看着它跑。先在「设置」打开「诊断记录」，停下或打得不对时把反馈包发过来"
#: 任务 → (名字, 一句话说明)
LABELS = {
    "mail": ("邮件领取", "打开邮件，把附件全部领掉，绝不点删除"),
    "sign_in": ("每日签到", "打开活动面板里的签到页"),
    "reward": ("任务奖励", "领取当前角色的每日、每周任务奖励"),
    **{key: (entry.name + "（实验版）" * entry.trial, entry.note + TRIAL * entry.trial) for key, entry in DUNGEONS.items()},
    "boxes": ("开箱筛选", "打开机械王触发器箱，词条合要求的存进个人仓库，别的分解掉"),
    "single": ("波动门 · 单角色调试", "只用现在这个角色，不挑门；也可以只测战斗循环"),
    "check": ("环境自检", "看窗口、权限、截图、界面识别是不是都正常，不动游戏"),
}


def task_command(name: str, home: Home, *extra: str) -> list[str]:
    """启动一个任务进程的命令。打包后用同一个 exe，靠参数分辨是界面还是任务。"""
    program = [sys.executable, "--task"] if getattr(sys, "frozen", False) else [sys.executable, "-u", "-X", "utf8", "-m", "anna.tasks"]
    return [*program, name, "--home", str(home.root), *extra]


#: 几个会换角色的任务合着打：在一个进程里，断点也只有一份
TOGETHER = "together"


FIVE_AT = {"clones": "分身时放五大", "meteor": "陨石时放五大", "off": "不留着五大"}


#: 几种药的短名字，放在按钮和摘要里
POTIONS = {"pna": "PNA", "exp": "经验", "drop": "掉落", "heal": "回血"}


#: 密室的掉落药从第几个首领出来才喝：按钮上的字
DROP_FROM = {"first": "进图就喝", "second": "第二个 Boss", "third": "第三个 Boss"}


def summary(name: str, options: dict) -> str:
    """任务那一行右边的摘要：现在的设置是什么。"""
    later = {"drop": f"掉落（{DROP_FROM[options['drop_from']]} 起）"} if options.get("drop_from", "first") != "first" else {}
    drinks = "、".join(later.get(kind, short) for kind, short in POTIONS.items() if options.get("potions", {}).get(kind))
    return _summary(name, options) + (f"，喝{drinks}药" if drinks and not options.get("training") else "")


def _summary(name: str, options: dict) -> str:
    if name == "banquet":
        member = options["team"] == "member"
        runs = f"打 {options['runs']} 趟" if options["runs"] else "一直打" if member else "打到门票用完"
        return f"{'队员' if member else '队长/单刷'}，{runs}，{FIVE_AT[options['five_at']]}"
    if name == "chamber":
        return f"打 {options['runs']} 把" if options["runs"] else "打到入场券用完"
    if name == "ball" and options["mode"] == "same":
        return (f"单角色，打 {options['runs']} 把" if options["runs"] else "单角色，打到疲劳药用完") + "，开局五大" * options["big_five"]
    if name in DUNGEONS:
        if options.get("training"):
            return "训练场实测"
        playing = len(CLASS_BY_NAME) - len(options["skip"])
        if name == "ball":
            left = f"剩 {options['keep']} 疲劳就换人" if options["keep"] else "疲劳刷空才换人"
            return f"多角色清疲劳，{options['characters']} 个角色，{left}，{playing} 种职业参加，不用疲劳药" + "，开局五大" * options["big_five"]
        limit = f"，同名最多 {options['per_role_limit']} 个" if options["per_role_limit"] else ""
        more = f"，战力不到 {options['min_power']} 万的跳过" if options.get("check_power") else ""
        more += "，查 PNA" if options.get("check_pna") else ""
        more += "，不看次数" if options.get("ignore_counts") else ""
        return f"打 {options['characters']} 个角色{limit}，{playing} 种职业参加{more}"
    if name == "boxes":
        least = " 或 ".join(f"{word} ≥ {options[key]}" for key, word in (("damage", "伤害量"), ("drop", "掉落率")) if options[key])
        return f"{f'留 {least}' if least else '还没填要留什么'}，{f'开 {options['count']} 箱' if options['count'] else '开完为止'}"
    if name == "single":
        role = options["role"] or "还没选角色"
        return f"{role}，只测战斗循环" if options["fight_only"] else f"{role}，{options['runs']} 趟"
    return LABELS[name][1]


def options_of(chosen: dict, name: str) -> dict | None:
    """这个任务这一次用的选项。打完要不要领每日、每周奖励，照设置里的开关填进副本的选项。"""
    options = chosen["options"].get(name)
    if name not in DUNGEONS:
        return options
    return {**options, "rewards": chosen["claim"] and chosen["options"]["rewards"][name]}


def jobs(home: Home, chosen: dict, editing: str) -> list[Job]:
    """勾上的任务，按列表的次序。勾了训练场实测时只做这一件事：它只在训练场里能做，和别的任务排不到一起。

    `editing` 是技能页现在选着的角色，训练场实测用它。

    选项跟着命令走，不让任务进程自己去读设置：跑到一半用户改了设置，之后续跑、重试还得用开始时的那一份，不然和断点对不上。
    训练场实测和自检是给人看结果的，失败了不重试；开箱筛选停下时都要人看一眼背包，也不重试。
    """
    def command(name: str, *extra: str) -> list[str]:
        options = options_of(chosen, name)
        return task_command(name, home, *extra, *(("--options", json.dumps(options, ensure_ascii=False)) if options else ()))
    names = [name for name in chosen["tasks"] if name in chosen["checked"]]
    for name in names:
        if name in DUNGEONS and chosen["options"][name].get("training"):
            return [Job(name, f"训练场实测 · {editing}", command(name, "--train", editing))]
    joined = grouped(chosen, names)
    queue = []
    for name in names:
        if name in joined:
            if name == joined[0]:           # 排在第一个的位置上，别的任务还按清单的次序
                parts = [{"task": one, "options": options_of(chosen, one)} for one in joined]
                job = _rotation(TOGETHER, home, task_command(TOGETHER, home, "--options", json.dumps({"parts": parts}, ensure_ascii=False)), chosen["retries"], True,
                                "、".join(DUNGEONS[one].brief for one in joined) + " 一起打")
                job.members = joined
                queue.append(job)
        elif name in DUNGEONS:
            queue.append(_rotation(name, home, command(name), chosen["retries"], swaps(name, chosen["options"][name]), LABELS[name][0]))
        else:
            queue.append(Job(name, LABELS[name][0], command(name), retries=0 if name in ("check", "boxes") else chosen["retries"]))
    return queue


def grouped(chosen: dict, names: list[str]) -> tuple[str, ...]:
    """这几个任务里哪些合着打：开关开着、会换角色的有两个以上。清疲劳的舞会放最后，先做的话别的就没有疲劳度了。"""
    if not chosen.get("together"):
        return ()
    joined = [name for name in names if name in DUNGEONS and swaps(name, chosen["options"][name])]
    joined.sort(key=lambda name: settings.goes_last(name, chosen["options"]))
    return tuple(joined) if len(joined) > 1 else ()


def members(queue: list[Job]) -> list[tuple[str, str]]:
    """这一队里实际要做哪些任务：(任务, 名字)。合着打的拆开来算。"""
    return [(one, LABELS[one][0]) for job in queue for one in job.members] + [(job.key, job.label) for job in queue if not job.members]


def swaps(name: str, options: dict) -> bool:
    """这个副本会不会换角色。"""
    return "characters" in options and options.get("mode") != "same"


def _rotation(name: str, home: Home, argv: list[str], retries: int, swaps: bool, label: str) -> Job:
    path = home.progress(name)
    skip = ["--skip-current"] if swaps else []       # 只打现在这个角色的，没有别人可换
    return Job(name, label, argv, pausable=True, resume_argv=["--resume"], has_progress=path.is_file, retries=retries, skip_argv=skip,
               mark=lambda: progress_mark(path), stuck=lambda: stuck_role(home, name))


def stuck_role(home: Home, name: str) -> str:
    """断点停在哪个角色上：正要切过去的，不然是当前的。读不出来是空的。"""
    try:
        state = files.read(home.progress(name))
        part = f"的{state['label']}" if state.get("label") and not state["pending"] else ""        # 合着打的，只跳过他的这一种
        return (state["pending"] or state["current"])[2] + part
    except (files.Broken, KeyError, TypeError, IndexError, AttributeError):
        return ""


def planned(chosen: dict, plan: dict) -> dict:
    """定时开始用的设置：只勾这个定时选的任务，次序照「运行」页的清单，不在清单里的排在后面。

    训练场实测不算：那是要人先站到训练场里才能做的。
    """
    order = [name for name in dict.fromkeys([*chosen["tasks"], *LABELS]) if name in plan["tasks"]]
    settings.settle(order, chosen["options"])
    options = {name: {**values, "training": False} if name in DUNGEONS else values for name, values in chosen["options"].items()}
    return {**chosen, "tasks": order, "checked": order, "options": options}


def used_settings(home: Home, chosen: dict, queue: list[Job]) -> tuple[dict, dict]:
    """这次运行用到的选项和技能配置，记进反馈包：(任务 → 选项, 角色 → 技能配置)。"""
    names = [name for name, _label in members(queue)]
    options = {name: options_of(chosen, name) for name in names if name in chosen["options"]}
    roles: list[tuple[str, str]] = []
    for job in queue:
        if is_training(job):
            roles.append((job.argv[job.argv.index("--train") + 1], job.key))
        elif job.key == "single":
            roles.append((options["single"]["role"], "wavegate"))
        else:
            roles += [(role, settings.plan_of(name, options[name])) for name in job.members or (job.key,) if name in DUNGEONS
                      for role in CLASS_BY_NAME if role not in options[name].get("skip", ())]
    return options, {role: cfg for role, name in roles if (cfg := skills.for_task(home, role, name))}


def is_training(job: Job) -> bool:
    return "--train" in job.argv


@dataclass(frozen=True)
class Obstacle:
    """不能直接开始的原因。`can_go_on` 为真时用户看过以后可以坚持开始；`page` 是该去哪一页改。"""

    text: str
    can_go_on: bool = False
    page: str = ""


def obstacle(home: Home, chosen: dict, queue: list[Job], window: GameWindow | None, admin: bool) -> Obstacle | None:
    """现在能不能开始。可以返回 None。"""
    if not queue:
        return Obstacle("还没有勾选任务")
    names = {name for name, _label in members(queue)}
    if names == {"check"}:
        return None                     # 自检就是用来查这些的，什么情况都能跑
    if window is None:
        return Obstacle("没有找到游戏窗口。先启动游戏并登录到城镇")
    if not admin:
        return Obstacle("需要管理员权限才能操作游戏。关掉助手，右键选「以管理员身份运行」")
    for job in queue:
        if is_training(job):
            role = job.argv[job.argv.index("--train") + 1]
            problem = skills.ready(skills.for_task(home, role, job.key), role)
            if problem:
                return Obstacle(problem, page="skills")
        elif job.key == "boxes":
            if not chosen["options"]["boxes"]["damage"] and not chosen["options"]["boxes"]["drop"]:
                return Obstacle("开箱筛选的伤害量和掉落率都是 0，至少填一个")
        elif job.key == "single":
            role = chosen["options"]["single"]["role"]
            if not role:
                return Obstacle("单角色调试还没选角色")
            problem = skills.ready(skills.for_task(home, role), role)
            if problem:
                return Obstacle(problem, page="skills")
    for name, label in members(queue):
        if name in DUNGEONS and not any(is_training(job) for job in queue):
            skip = chosen["options"][name].get("skip", ()) if swaps(name, chosen["options"][name]) else ()
            if len(skip) >= len(CLASS_BY_NAME):
                return Obstacle(f"{label}没有参加的角色，至少留一个")
            if not any(home.role(role).is_file() for role in CLASS_BY_NAME if role not in skip):
                return Obstacle("参加的角色都还没有配置技能", page="skills")
    verdict = judge(window.client, window.minimized, window.fullscreen, window.brightness)
    if not verdict.ok and verdict.kind != "minimized":      # 最小化的窗口任务开始时会自己还原
        return Obstacle(verdict.message, can_go_on=verdict.can_override)
    return None


@dataclass(frozen=True)
class Unfinished:
    """上次没做完的轮换。`readable` 为假时断点文件坏了，只能重新开始。"""

    text: str
    readable: bool


def unfinished(home: Home, name: str) -> Unfinished | None:
    path = home.progress(name)
    if not path.is_file():
        return None
    try:
        state = files.read(path)
        refreshed = f"，刷新过 {state['refreshed']} 次" if state.get("refreshed") else ""
        failed = "、".join(item["role"] for item in state.get("failed") or [])
        return Unfinished(f"已经打完 {state['completed']} / {state['plan']['characters']} 个角色，成功 {state['done']} 趟。"
                          f"当前角色 {state['current'][2]}{refreshed}。{f'做不下去跳过了 {failed}。' if failed else ''}\n{state['reason'] or '上次中途停下了'}", True)
    except (files.Broken, KeyError, TypeError, IndexError, AttributeError):
        return Unfinished("上次的断点读不出来，只能重新开始", False)


def drop_progress(home: Home, name: str) -> None:
    """重新开始：上次的断点留一份备份。"""
    home.progress(name).replace(home.progress(name).with_suffix(".上次.json"))
