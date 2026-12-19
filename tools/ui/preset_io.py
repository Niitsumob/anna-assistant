"""分享角色技能库和波动门释放策略，保留本机键位、任务与其他副本配置。"""
from copy import deepcopy
import json
import math

FORMAT = "role-skill-preset/3"
PREVIOUS_FORMAT = "role-skill-preset/2"
LEGACY_FORMAT = "role-skill-preset/1"
LIMIT = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, low, high):
    require(type(value) in (int, float) and low <= value <= high and math.isfinite(value),
            f"数值应在 {low} 与 {high} 之间")
    return value


def wavegate(raw, groups):
    require(isinstance(raw, dict), "波动门配置无效")

    def ref(name, optional=False):
        require(isinstance(name, str) and (name in groups or (optional and not name)),
                f"波动门引用了未知技能组 {name}")
        return name

    def selection(value, required=False):
        require(isinstance(value, dict), "技能组选择无效")
        on = value.get("enabled", True)
        require(type(on) is bool, "开关必须为布尔值")
        return {"enabled": on, "group": ref(value.get("group", ""), not required and not on)}

    cycle = raw.get("attack_cycle")
    rules = raw.get("triggers")
    require(isinstance(cycle, list) and len(cycle) <= 2048, "释放顺序无效")
    require(isinstance(rules, list) and len(rules) <= 256, "触发条件无效")
    priority = raw.get("priority")
    pr = selection(priority)
    mode = priority.get("mode", "timer")
    require(mode in ("ready", "timer"), "优先级模式无效")
    pr.update(mode=mode, interval=number(priority.get("interval", 2), 0.2, 120))
    triggers = []
    for rule in rules:
        entry = selection(rule, required=True)
        kind = rule.get("when")
        require(kind in ("mana_below", "hp_below", "mana_or_hp_below"), "触发条件无效")
        entry.update(when=kind, threshold=number(rule.get("threshold"), 0, 1))
        triggers.append(entry)
    return {"attack_cycle": [ref(g) for g in cycle], "priority": pr,
            "opening": selection(raw.get("opening")), "triggers": triggers}


def export_data(model):
    cfg = model.cfg
    groups = {}
    for name in model.group_names():
        g = cfg[name]
        groups[name] = {k: deepcopy(g[k]) for k in
                        ("steps", "cooldown", "repeat", "hold_dir", "note") if k in g}
        groups[name].setdefault("hold_dir", True)
        groups[name].setdefault("repeat", 1)
        groups[name].setdefault("cooldown", 0)
    loop = cfg.get("loop", {})
    opening = cfg.get("open_buff", {})
    fallback = next((g for g in ("open_buff", "form") if g in groups), "")
    target = opening.get("group") or fallback
    profile = wavegate({
        "attack_cycle": loop.get("attack_cycle", []),
        "priority": loop.get("priority") or {"enabled": False, "mode": "ready"},
        "opening": {"enabled": opening.get("enabled", bool(target) and cfg.get(target, {}).get("enabled", True)),
                    "group": target},
        "triggers": cfg.get("triggers", []),
    }, groups)
    return {"wavegate": profile, "format": FORMAT, "character": model.path.stem, "groups": groups,
            "seconds": cfg["_seconds"], "speeds": cfg.get("_speeds", {}),
            "custom": cfg.get("_custom_delays", {})}


def read_file(path):
    require(path.stat().st_size <= LIMIT, "预设文件不能超过 1 MB")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def merge(model, data, keys, directions):
    """构造独立候选配置，只有用户确认后才替换编辑中的配置。"""
    from skill_presets import MAX_CASTS

    require(isinstance(data, dict) and data.get("format") in (FORMAT, PREVIOUS_FORMAT, LEGACY_FORMAT), "无法识别此预设版本")
    role = data.get("character")
    require(role == model.path.stem, f"请先切换到预设对应的角色「{role}」")
    groups = data.get("groups")
    require(isinstance(groups, dict) and 1 <= len(groups) <= 256, "需要 1 到 256 个技能组")
    cfg = deepcopy(model.cfg)
    seconds = data.get("seconds")
    require(isinstance(seconds, list) and len(seconds) == 5, "需要五档释放速度")
    cfg["_seconds"] = [number(v, 0.03, 10) for v in seconds]
    for field, target, low, high in (("speeds", "_speeds", 0, 4),
                                     ("casts", "_casts", 1, MAX_CASTS),
                                     ("custom", "_custom_delays", 0.03, 30)):
        settings = data.get(field, {})
        require(isinstance(settings, dict), "技能参数格式不正确")
        for k, v in settings.items():
            require(k in keys, f"当前角色没有技能 {k}")
            require(field == "custom" or type(v) is int, "连按次数和档位必须为整数")
            number(v, low, high)
        cfg[target] = dict(settings)
    shared = cfg.pop("_casts", {})
    for name, g in groups.items():
        require(0 < len(name.strip()) <= 80 and not name.startswith("_")
                and name not in ("loop", "triggers") and name.isprintable(), "技能组名称无效")
        require(isinstance(g, dict), f"{name} 格式不正确")
        steps = g.get("steps")
        require(isinstance(steps, list) and len(steps) <= 256 and (steps or name == "open_buff"),
                f"{name} 步骤为空或过多")
        clean = {"steps": []}
        for step in steps:
            require(isinstance(step, dict) and isinstance(step.get("key"), str)
                    and step["key"] in keys, f"{name} 含未识别的技能或按键")
            entry = {"key": step["key"]}
            count = step.get("casts", shared.get(step["key"], 1))
            require(type(count) is int and 1 <= count <= MAX_CASTS, "步骤连按次数无效")
            if count > 1:
                entry["casts"] = count
            if "hold_seconds" in step:
                entry["hold_seconds"] = number(step["hold_seconds"], 0.1, 10)
            if "dir" in step and step["dir"] not in ("LEFT", "RIGHT"):
                require(step["dir"] in directions, "技能方向无效")
                entry["dir"] = step["dir"]
            if "_legacy_delay" in step:
                entry["_legacy_delay"] = number(step["_legacy_delay"], 0.03, 30)
            clean["steps"].append(entry)
        require(type(g.get("hold_dir", True)) is bool, "方向设置无效")
        clean["hold_dir"] = g.get("hold_dir", True)
        clean["cooldown"] = number(g.get("cooldown", 0), 0, 3600)
        repeat = g.get("repeat", 1)
        require(type(repeat) is int and 1 <= repeat <= 20, "组重复次数无效")
        clean["repeat"] = repeat
        if isinstance(g.get("note"), str):
            clean["note"] = g["note"][:1024]
        if name == "open_buff":
            old = cfg.get(name, {})
            clean.update({k: old[k] for k in ("enabled", "group") if k in old})
            clean.setdefault("enabled", bool(old))
        if name == "form" and "enabled" in cfg.get(name, {}):
            clean["enabled"] = cfg[name]["enabled"]
        cfg[name] = clean
    if data["format"] == FORMAT:
        profile = wavegate(data.get("wavegate"), groups)
        cfg.setdefault("loop", {}).update(attack_cycle=profile["attack_cycle"],
                                          priority=profile["priority"])
        cfg.setdefault("open_buff", {}).update(profile["opening"])
        cfg["triggers"] = profile["triggers"]
    return cfg
