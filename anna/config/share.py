"""分享角色的技能预设：导出成一个文件，别人导进自己的配置。

预设里有技能组、释放速度、波动门的释放策略，单独编过的副本也带上；不带键位和任务设置。导入的文件是别人给的，
里面每一项都要检查过才用，认不出的一律拒绝，不猜。旧版导出的三种格式都能导入。
"""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path

from anna.combat import strong
from anna.combat.groups import steps_of
from anna.combat.presets import MAX_CASTS, strip_potions
from anna.config import files
from anna.config.skills import DIRECTIONS, group_names
from anna.dungeon import DUNGEONS
from anna.platform.keys import VK
from anna.vision.hud import TRIGGER_KINDS
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import POTIONS, icons, usable_icons

FORMAT = "role-skill-preset/3"
#: 旧的两种格式没有波动门的释放策略
OLDER = ("role-skill-preset/2", "role-skill-preset/1")
MAX_BYTES = 1024 * 1024


class Refused(ValueError):
    """预设不能用。内容是给用户看的原因。"""


def _require(condition, message: str) -> None:
    if not condition:
        raise Refused(message)


def _number(value, low, high):
    _require(type(value) in (int, float) and low <= value <= high and math.isfinite(value), f"数值应在 {low} 与 {high} 之间")
    return value


def _strategy(raw, groups) -> dict:
    """检查一套释放策略：输出循环、最优先的组、开局、条件触发。"""
    _require(isinstance(raw, dict), "释放策略无效")

    def reference(name, optional=False) -> str:
        _require(isinstance(name, str) and (name in groups or (optional and not name)), f"释放策略引用了未知技能组 {name}")
        return name

    def selection(value, required=False) -> dict:
        _require(isinstance(value, dict), "技能组选择无效")
        enabled = value.get("enabled", True)
        _require(type(enabled) is bool, "开关必须为布尔值")
        return {"enabled": enabled, "group": reference(value.get("group", ""), not required and not enabled)}

    cycle, rules, priority = raw.get("attack_cycle"), raw.get("triggers"), raw.get("priority")
    _require(isinstance(cycle, list) and len(cycle) <= 2048, "释放顺序无效")
    _require(isinstance(rules, list) and len(rules) <= 256, "触发条件无效")
    chosen = selection(priority)
    mode = priority.get("mode", "timer")
    _require(mode in ("ready", "timer"), "优先级模式无效")
    chosen.update(mode=mode, interval=_number(priority.get("interval", 2), 0.2, 120))
    triggers = []
    for rule in rules:
        entry = selection(rule, required=True)
        _require(rule.get("when") in tuple(TRIGGER_KINDS), "触发条件无效")
        entry.update(when=rule["when"], threshold=_number(rule.get("threshold"), 0, 1))
        triggers.append(entry)
    return {"attack_cycle": [reference(name) for name in cycle], "priority": chosen, "opening": selection(raw.get("opening")),
            "triggers": triggers}


def export(cfg: dict, role: str) -> dict:
    """编辑中的配置 → 预设文件的内容。"""
    groups = {}
    for name in group_names(cfg):
        source = cfg[name]
        groups[name] = {"hold_dir": True, "repeat": 1, "cooldown": 0,
                        **{key: source[key] for key in ("cooldown", "repeat", "hold_dir", "note") if key in source},
                        "steps": deepcopy(steps_of(source))}
    loop, opening = cfg.get("loop", {}), cfg.get("open_buff", {})
    target = opening.get("group") or next((name for name in ("open_buff", "form") if name in groups), "")
    strategy = _strategy({
        "attack_cycle": loop.get("attack_cycle", []),
        "priority": loop.get("priority") or {"enabled": False, "mode": "ready"},
        "opening": {"enabled": opening.get("enabled", bool(target) and cfg.get(target, {}).get("enabled", True)), "group": target},
        "triggers": cfg.get("triggers", []),
    }, groups)
    others = {}
    for key, plan in cfg.get("_profiles", {}).items():
        if key in DUNGEONS and key != "wavegate":
            loop = plan.get("loop") or {}
            others[key] = _strategy({"attack_cycle": loop.get("attack_cycle", []), "priority": loop.get("priority") or {"enabled": False, "mode": "ready"},
                                     "opening": plan.get("opening") or {"enabled": False}, "triggers": plan.get("triggers", [])}, groups)
    return {"format": FORMAT, "character": role, "groups": groups, "seconds": cfg["_seconds"], "speeds": cfg.get("_speeds", {}),
            "custom": cfg.get("_custom_delays", {}), "wavegate": strategy, **({"plans": others} if others else {}),
            **({"ultimate": cfg["_ultimate"]} if cfg.get("_ultimate") else {}), **({"auto_strong": True} if cfg.get("_auto_strong") else {}),
            **({"strong_after": dict(zip(("on", "seconds"), strong.after(cfg)))} if cfg.get(strong.AFTER) else {})}


def read_file(path: Path):
    _require(path.stat().st_size <= MAX_BYTES, "预设文件不能超过 1 MB")
    try:
        return without_potions(files.read(path))
    except files.Broken as error:
        raise Refused(str(error)) from error


def without_potions(data):
    """以前导出的预设里可能编了药水。喝药改由设置里的开关管，导入时去掉，免得整份被当成认不出的拒绝。不改 `data`。"""
    if not isinstance(data, dict) or not isinstance(data.get("groups"), dict):
        return data
    data = deepcopy(data)
    groups = data["groups"]
    own = {name: {"steps": group["steps"]} for name, group in groups.items() if isinstance(group, dict) and isinstance(group.get("steps"), list)}
    left = {f"组{name}": value for name, value in own.items()}          # 前面加字：别和预设里的保留名混在一起
    strip_potions(left)
    for name in own:
        if f"组{name}" in left:
            groups[name]["steps"] = left[f"组{name}"]["steps"]
        elif name == "open_buff":
            groups[name]["steps"] = []
        else:
            del groups[name]
    gone = {name for name in own if name not in groups}
    plans = data.get("plans")
    for plan in (data.get("wavegate"), *(plans.values() if isinstance(plans, dict) else ())):
        if gone and isinstance(plan, dict):
            if isinstance(plan.get("attack_cycle"), list):
                plan["attack_cycle"] = [name for name in plan["attack_cycle"] if name not in gone]
            if isinstance(plan.get("triggers"), list):
                plan["triggers"] = [rule for rule in plan["triggers"] if not (isinstance(rule, dict) and rule.get("group") in gone)]
            for field in ("priority", "opening"):
                if isinstance(plan.get(field), dict) and plan[field].get("group") in gone:
                    plan[field].update(enabled=False, group="")
    for field in ("speeds", "casts", "custom"):
        if isinstance(data.get(field), dict):
            data[field] = {key: value for key, value in data[field].items() if key not in POTIONS}
    return data


def _step(raw, group: str, keys, shared: dict) -> dict:
    _require(isinstance(raw, dict) and isinstance(raw.get("key"), str) and raw["key"] in keys, f"{group} 含未识别的技能或按键")
    step = {"key": raw["key"]}
    count = raw.get("casts", shared.get(raw["key"], 1))
    _require(type(count) is int and 1 <= count <= MAX_CASTS, "步骤连按次数无效")
    if count > 1:
        step["casts"] = count
    if "hold_seconds" in raw:
        step["hold_seconds"] = _number(raw["hold_seconds"], 0.1, 10)
    if "dir" in raw and raw["dir"] not in ("LEFT", "RIGHT"):        # 旧预设里的左右不再使用，直接去掉
        _require(raw["dir"] in DIRECTIONS, "技能方向无效")
        step["dir"] = raw["dir"]
    if "_legacy_delay" in raw:
        step["_legacy_delay"] = _number(raw["_legacy_delay"], 0.03, 30)
    return step


def _group(name, raw, keys, shared: dict, mine: dict) -> dict:
    _require(0 < len(name.strip()) <= 80 and not name.startswith("_") and name not in ("loop", "triggers") and name.isprintable(),
             "技能组名称无效")
    _require(isinstance(raw, dict), f"{name} 格式不正确")
    steps = raw.get("steps")
    _require(isinstance(steps, list) and len(steps) <= 256 and (steps or name == "open_buff"), f"{name} 步骤为空或过多")
    _require(type(raw.get("hold_dir", True)) is bool, "方向设置无效")
    repeat = raw.get("repeat", 1)
    _require(type(repeat) is int and 1 <= repeat <= 20, "组重复次数无效")
    group = {"steps": [_step(step, name, keys, shared) for step in steps], "hold_dir": raw.get("hold_dir", True),
             "cooldown": _number(raw.get("cooldown", 0), 0, 3600), "repeat": repeat}
    if isinstance(raw.get("note"), str):
        group["note"] = raw["note"][:1024]
    # 开局开不开、放哪一组是我自己的设置，不跟着组一起换
    if name == "open_buff":
        group.update({key: mine[key] for key in ("enabled", "group") if key in mine})
        group.setdefault("enabled", bool(mine))
    if name == "form" and "enabled" in mine:
        group["enabled"] = mine["enabled"]
    return group


def merge(cfg: dict, role: str, data) -> dict:
    """把预设合进编辑中的配置，返回新的一份，原来的不动。预设不能用时抛 `Refused`。

    同名的组换成预设里的，自己多出来的组留着。
    """
    data = without_potions(data)
    _require(isinstance(data, dict) and data.get("format") in (FORMAT, *OLDER), "无法识别此预设版本")
    _require(data.get("character") == role, f"请先切换到预设对应的角色「{data.get('character')}」")
    groups, seconds = data.get("groups"), data.get("seconds")
    _require(isinstance(groups, dict) and 1 <= len(groups) <= 256, "需要 1 到 256 个技能组")
    _require(isinstance(seconds, list) and len(seconds) == 5, "需要五档释放速度")
    keys = {*VK, *usable_icons(CLASS_BY_NAME.get(role, ""))}
    result = deepcopy(cfg)
    result["_seconds"] = [_number(value, 0.03, 10) for value in seconds]
    for field, target, low, high in (("speeds", "_speeds", 0, 4), ("casts", "_casts", 1, MAX_CASTS), ("custom", "_custom_delays", 0.03, 30)):
        values = data.get(field, {})
        _require(isinstance(values, dict), "技能参数格式不正确")
        for key, value in values.items():
            _require(key in keys, f"当前角色没有技能 {key}")
            _require(field == "custom" or type(value) is int, "连按次数和档位必须为整数")
            _number(value, low, high)
        result[target] = dict(values)
    shared = result.pop("_casts")               # 最早的格式把连按次数写在外面，摊到每一步上
    for name, raw in groups.items():
        result[name] = _group(name, raw, keys, shared, result.get(name, {}))
    if data.get("ultimate") in icons(CLASS_BY_NAME.get(role, "")):
        result["_ultimate"] = data["ultimate"]
    if data.get("auto_strong") is True:
        result["_auto_strong"] = True
    if isinstance(data.get("strong_after"), dict):
        result[strong.AFTER] = dict(zip(("on", "seconds"), strong.after({strong.AFTER: data["strong_after"]})))
    if data["format"] == FORMAT:
        strategy = _strategy(data.get("wavegate"), groups)
        result.setdefault("loop", {}).update(attack_cycle=strategy["attack_cycle"], priority=strategy["priority"])
        result.setdefault("open_buff", {}).update(strategy["opening"])
        result["triggers"] = strategy["triggers"]
        plans = data.get("plans", {})
        _require(isinstance(plans, dict), "释放策略无效")
        for key, raw in plans.items():
            if key in DUNGEONS and key != "wavegate":           # 不认识的副本是更新的版本才有的，不管它
                strategy = _strategy(raw, groups)
                result.setdefault("_profiles", {})[key] = {"loop": {"attack_cycle": strategy["attack_cycle"], "priority": strategy["priority"]},
                                                           "triggers": strategy["triggers"], "opening": strategy["opening"]}
    return result
