"""角色的技能配置：读写，以及保存前的检查。

文件格式和旧版一样（`presets.pack` / `presets.unpack`），一个角色一个文件。编辑时用摊开的样子：最外层是
技能组，`loop` 是输出循环和最优先的组，`triggers` 是条件触发，`open_buff` 是开局。
"""

from __future__ import annotations

from anna.combat import groups, presets
from anna.combat.groups import is_group, steps_of
from anna.config import files
from anna.config.files import Home
from anna.dungeon import DUNGEONS
from anna.platform.keys import VK
from anna.vision.hud import TRIGGER_KINDS
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import POTION_KINDS, excluded_icons, usable_icons

#: 步骤能带的方向。左右由追怪决定，不给选
DIRECTIONS = ("UP", "DOWN")


def for_task(home: Home, role: str | None, dungeon: str = "wavegate") -> dict:
    """任务用的配置。认不出的角色、没配置过的角色都是空的，不借用别人的。

    技能组各个副本共用，释放策略可以各有一份（文件里的 `_profiles`）。这个副本没有单独编过就用波动门的。
    """
    if role not in CLASS_BY_NAME:
        return {}
    path = home.role(role)
    data = files.read(path) if dungeon != "wavegate" else None
    own = isinstance(data, dict) and dungeon in data.get("_profiles", {})
    return groups.load(path, dungeon if own else "wavegate")


def group_names(cfg: dict) -> list[str]:
    """配置里的技能组。关掉了、又没有步骤的「开局」不算一个组。"""
    return [name for name, value in cfg.items() if is_group(name, value)
            and not (name == "open_buff" and not value.get("enabled", True) and not steps_of(value))]


def load(home: Home, role: str) -> dict:
    """编辑器用的配置。没有文件返回空的；文件坏了抛 `files.Broken`。"""
    data = files.read(home.role(role))
    if data is None:
        cfg = {"loop": {"attack_cycle": []}}
    elif isinstance(data, dict):
        cfg = presets.unpack(data)
    else:
        raise files.Broken(f"{home.role(role).name} 的内容不对")
    cfg.setdefault("loop", {})
    presets.migrate(cfg, group_names(cfg))
    return cfg


def drop_retired(cfg: dict, role: str) -> list[str]:
    """去掉步骤里游戏已经没有了的旧图标，返回去掉了哪些。它们没有图，也永远放不出来，留着只像是坏了。"""
    old = {path.stem for path in excluded_icons(CLASS_BY_NAME.get(role, ""))}
    gone: list[str] = []
    for name in group_names(cfg) if old else ():
        steps = steps_of(cfg[name])
        left = [step for step in steps if step["key"] not in old]
        if len(left) < len(steps):
            gone += [step["key"] for step in steps if step["key"] in old]
            cfg[name]["steps"] = left
            cfg[name].pop("keys", None)
    return list(dict.fromkeys(gone))


def potions_used(folder, roles=tuple(CLASS_BY_NAME)) -> list[str]:
    """这个文件夹里的技能预设用到过哪几种药（`POTION_KINDS` 的键）。药水改成开关以前，喝什么是编在预设里的。"""
    found: set[str] = set()
    for role in roles:
        try:
            found.update(presets.potions_in(files.read(folder / f"{role}.json")))
        except files.Broken:
            continue
    return [kind for kind, potion in POTION_KINDS.items() if found & set(potion.icons)]


def save(home: Home, role: str, cfg: dict) -> None:
    files.write(home.role(role), presets.pack(cfg))


def problems(cfg: dict, role: str) -> list[str]:
    """有哪些地方会让任务跑不好，一条一句。空的表示没有问题。"""
    found: list[str] = []
    names = group_names(cfg)
    skills = usable_icons(CLASS_BY_NAME.get(role, ""))
    for name in names:
        steps = steps_of(cfg[name])
        for step in steps:
            if step["key"] not in VK and step["key"] not in skills:
                found.append(f"「{name}」里有认不出的技能：{step['key']}")
            if step.get("dir") and step["dir"] not in DIRECTIONS:
                found.append(f"「{name}」里有不能用的方向：{step['dir']}")
        if not steps and name != "open_buff":           # 开局可以故意留空：进图不放
            found.append(f"「{name}」一个步骤都没有")
    found += _plan_problems(cfg, cfg.get("open_buff"), names)
    for key, plan in (cfg.get("_profiles") or {}).items():
        if key in DUNGEONS and isinstance(plan, dict):
            found += [f"{DUNGEONS[key].name}的{text}" for text in _plan_problems(plan, plan.get("opening"), names)]
            if not (plan.get("loop") or {}).get("attack_cycle"):
                found.append(f"{DUNGEONS[key].name}的输出循环是空的，打不了")
    return found


def _plan_problems(cfg: dict, opening, names: list[str]) -> list[str]:
    """一套释放策略里的问题。"""
    found: list[str] = []
    loop = cfg.get("loop") or {}
    for name in dict.fromkeys(loop.get("attack_cycle") or []):
        if name not in names:
            found.append(f"输出循环用了不存在的组「{name}」")
    for number, rule in enumerate(cfg.get("triggers") or [], 1):
        if not isinstance(rule, dict):
            found.append(f"第 {number} 条条件触发的格式不对")
            continue
        if rule.get("group") not in names:
            found.append(f"第 {number} 条条件触发用了不存在的组「{rule.get('group')}」")
        if rule.get("when") not in tuple(TRIGGER_KINDS):
            found.append(f"第 {number} 条条件触发的条件认不出：{rule.get('when')}")
    for section, title in ((loop.get("priority"), "最优先的组"), (opening, "开局")):
        if isinstance(section, dict) and section.get("enabled") and section.get("group") and section["group"] not in names:
            found.append(f"{title}用了不存在的组「{section['group']}」")
    return found


def ready(cfg: dict, role: str) -> str | None:
    """这个角色的配置能不能开打。不能的话返回原因，任务一开始就说清楚，不等进了图再报错。"""
    cycle = (cfg.get("loop") or {}).get("attack_cycle")
    if not cycle:
        return f"{role} 没有配置输出循环，请先在技能页设置"
    missing = [name for name in dict.fromkeys(cycle) if name not in cfg or not is_group(name, cfg[name])]
    if missing:
        return f"{role} 的输出循环用了不存在的组：{'、'.join(missing)}"
    return None
