"""角色的技能配置文件里的规矩：技能组和出手速度是角色共用的，每个副本只存自己的调度。

文件长这样（旧项目 v1.3.0 起的格式，原样沿用，旧文件不用转换）：

    {
      "_skill_schema": 1,
      "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2],      五档出手速度各是多少秒
      "_speeds": {"技能名": 2},                   每个技能用第几档，没写的用第 1 档
      "组名": {"steps": [{"key": "技能名", "dir": "DOWN", "casts": 3, "hold_seconds": 1.5}],
               "cooldown": 8, "hold_dir": true},
      "open_buff": {...},                         开局放的组（也可能本身就是一个组）
      "_profiles": {"wavegate": {"loop": {...}, "triggers": [...], "opening": {"enabled": true, "group": "组名"}}}
    }

- 每一步按完以后等多久，由这个技能的速度档决定；宠物、装备技能这些通用的固定用最快的一档。
- 步骤里没有药水：喝药由设置里的开关管，以前编进去的读的时候就去掉。
- 步骤里不存左右方向：朝哪边是战斗时决定的。`dir` 只能是 UP 或 DOWN，读写时都会把左右去掉。
- 更老的文件没有 `_seconds`，每个组有自己的 `gap`、每一步有 `after`。执行器遇到这种文件按老办法
  等；编辑时用 `migrate` 在内存里换成速度档，换不了的（秒数不在五档里、同一个技能在不同地方
  等的时间不一样）先原样留着，等用户自己分档。
"""

from __future__ import annotations

from copy import deepcopy

from anna.vision.skills import COMMON, POTIONS

SCHEMA = 1
#: 一步最多连按多少次
MAX_CASTS = 99
#: 五档出手速度（秒）
SPEEDS = (0.2, 0.3, 0.5, 0.8, 1.2)
#: 没指定时用第几档
DEFAULT = 1
#: 组名不能用这些
RESERVED = {"loop", "triggers", "open_buff", "form"}


def strip_horizontal(data: dict) -> bool:
    """去掉所有步骤里的左右方向。有改动返回真。"""
    changed = False
    for group in data.values():
        if not isinstance(group, dict):
            continue
        for field in ("steps", "keys"):
            steps = group.get(field)
            if isinstance(steps, list):
                for step in steps:
                    if isinstance(step, dict) and step.get("dir") in ("LEFT", "RIGHT"):
                        del step["dir"]
                        changed = True
    return changed


def _step_key(step):
    return step.get("key") if isinstance(step, dict) else step


def potions_in(data) -> list[str]:
    """文件里的技能组用到了哪些药水。`data` 是没整理过的内容，写坏了的地方跳过。"""
    found: dict[str, None] = {}
    for name, group in data.items() if isinstance(data, dict) else ():
        if not name.startswith("_") and isinstance(group, dict):
            for field in ("steps", "keys"):
                if isinstance(group.get(field), list):
                    found.update((key, None) for step in group[field] if isinstance(key := _step_key(step), str) and key in POTIONS)
    return list(found)


def strip_potions(cfg: dict) -> None:
    """去掉步骤里的药水：喝药改由设置里的开关管（2026-12-24）。直接改 `cfg`。

    只剩药水的组整个去掉，输出循环、条件触发、开局、最优先里用到它的地方也去掉；和技能放在一起的，技能照放。
    """
    for name in [name for name in cfg if not name.startswith("_")]:
        group = cfg[name]
        for field in ("steps", "keys") if isinstance(group, dict) else ():
            steps = group.get(field)
            left = [step for step in steps if not (isinstance(_step_key(step), str) and _step_key(step) in POTIONS)] if isinstance(steps, list) else steps
            if left == steps:
                continue
            group[field] = left
            if left or name == "open_buff":         # 开局那一段还记着放哪一组，留着
                continue
            del cfg[name]
            for profile in (cfg, *(plan for plan in cfg.get("_profiles", {}).values() if isinstance(plan, dict))):
                forget_group(profile, name)
            opening = cfg.get("open_buff")
            if isinstance(opening, dict) and opening.get("group") == name:
                del opening["group"]
                opening["enabled"] = False
            break
    for field in ("_speeds", "_custom_delays", "_casts"):
        if isinstance(cfg.get(field), dict):
            cfg[field] = {key: value for key, value in cfg[field].items() if key not in POTIONS}


def unpack(data: dict, dungeon: str = "wavegate") -> dict:
    """文件里的内容 → 给编辑器和执行器用的样子：把这个副本的调度摊到最外层。不改 `data`。"""
    if dungeon != "wavegate" and "_profiles" not in data:
        data = pack(data)               # 在老文件上加别的副本：先把原有的调度归到波动门名下
    cfg = deepcopy(data)
    strip_horizontal(cfg)
    profiles = cfg.setdefault("_profiles", {})
    if dungeon != "wavegate" or dungeon in profiles:
        profile = profiles.pop(dungeon, {})
        cfg["loop"] = profile.get("loop", {})
        cfg["triggers"] = profile.get("triggers", [])
        buff = cfg.get("open_buff", {})
        for field in ("enabled", "group"):
            buff.pop(field, None)
        buff.update(profile.get("opening", {"enabled": False}))
        if buff:
            cfg["open_buff"] = buff
    # 老文件里连按次数是按技能统一记的。只摊到当时就有的步骤上，新加的步骤默认按一次。
    shared = cfg.pop("_casts", {})
    if shared:
        for name, group in cfg.items():
            if name.startswith("_") or not isinstance(group, dict):
                continue
            steps = group.get("steps", group.get("keys"))
            if not isinstance(steps, list):
                continue
            expanded = []
            for raw in steps:
                step = {"key": raw} if isinstance(raw, str) else raw
                if isinstance(step, dict) and step.get("key") in shared:
                    step.setdefault("casts", shared[step["key"]])
                expanded.append(step)
            group["steps"] = expanded
            group.pop("keys", None)
    strip_potions(cfg)
    return cfg


def pack(cfg: dict, dungeon: str = "wavegate") -> dict:
    """`unpack` 的反过程：把最外层的调度收进这个副本名下。不改 `cfg`。"""
    data = deepcopy(cfg)
    strip_horizontal(data)
    data["_skill_schema"] = SCHEMA
    data.pop("_class_code", None)
    buff = data.get("open_buff", {})
    opening = {key: buff.pop(key) for key in ("enabled", "group") if key in buff}
    if not buff:
        data.pop("open_buff", None)
    data.setdefault("_profiles", {})[dungeon] = {
        "loop": data.pop("loop", {}),
        "triggers": data.pop("triggers", []),
        "opening": opening,
    }
    return data


def speed_index(cfg: dict, key: str) -> int:
    """这个技能用第几档速度。"""
    if key in COMMON:
        return 0
    return cfg.get("_speeds", {}).get(key, DEFAULT)


def delay(cfg: dict, step: dict) -> float:
    """这一步按完以后等多少秒。"""
    key = step["key"]
    if key in COMMON:
        return cfg.get("_seconds", SPEEDS)[0]
    if "_legacy_delay" in step:
        return step["_legacy_delay"]
    if key in cfg.get("_custom_delays", {}):
        return cfg["_custom_delays"][key]
    return cfg.get("_seconds", SPEEDS)[speed_index(cfg, key)]


def migrate(cfg: dict, groups) -> None:
    """把老式的 `gap` 和 `after` 换成速度档，直接改 `cfg`。已经是新格式的不动。

    一个技能在所有地方等的时间都一样、并且正好是五档里的一档，就记成那一档；一样但不在五档里，
    记到 `_custom_delays`；各处不一样，每一步各自记在 `_legacy_delay` 里。
    """
    if "_seconds" in cfg:
        return
    cfg["_seconds"] = list(SPEEDS)
    cfg["_speeds"] = {}
    by_key: dict[str, list[tuple[dict, float]]] = {}
    for name in groups:
        group = cfg[name]
        steps = group.get("steps", group.get("keys", []))
        if not isinstance(steps, list):
            continue
        gap = max(0.03, float(group.get("gap", 0.16)))
        group["steps"] = []
        group.pop("keys", None)
        for raw in steps:
            step = {"key": raw} if isinstance(raw, str) else dict(raw)
            extra = float(step.pop("after", 0) or 0)
            duration = round(gap + (max(0.03, extra) if extra > 0 else 0), 6)
            by_key.setdefault(step["key"], []).append((step, duration))
            group["steps"].append(step)
    for key, entries in by_key.items():
        durations = {duration for _step, duration in entries}
        if len(durations) == 1 and entries[0][1] in SPEEDS:
            cfg["_speeds"][key] = SPEEDS.index(entries[0][1])
        elif len(durations) == 1:
            cfg.setdefault("_custom_delays", {})[key] = entries[0][1]
        else:
            for step, duration in entries:
                step["_legacy_delay"] = duration


def assign(cfg: dict, groups, keys, index: int) -> None:
    """把这些技能分到第 `index` 档，它们原来留着的老式等待时间作废。"""
    for key in keys:
        cfg["_speeds"][key] = index
        cfg.get("_custom_delays", {}).pop(key, None)
    for name in groups:
        for step in cfg[name].get("steps", []):
            if isinstance(step, dict) and step.get("key") in keys:
                step.pop("_legacy_delay", None)


def rename_group(cfg: dict, old: str, new: str) -> None:
    """给一个组改名，位置不变，所有副本里引用它的地方跟着改。名字不合适时抛 ValueError。"""
    new = new.strip()
    if not new or len(new) > 80 or not new.isprintable():
        raise ValueError("请输入 1 到 80 个可显示的字符")
    if new.startswith("_") or new in RESERVED:
        raise ValueError("组名不能为空、使用保留名或以下划线开头")
    if new in cfg:
        raise ValueError(f"已经有一个叫「{new}」的组了")
    group = cfg[old]
    ordered = [(new if key == old else key, value) for key, value in cfg.items()]
    cfg.clear()
    cfg.update(ordered)
    if old == "open_buff":
        cfg["open_buff"] = {key: group.pop(key) for key in ("enabled", "group") if key in group}
    for profile in [cfg, *cfg.get("_profiles", {}).values()]:
        loop = profile.get("loop", {})
        for field in ("attack_cycle", "move_cycle"):
            if field in loop:
                loop[field] = [new if name == old else name for name in loop[field]]
        field = "open_buff" if profile is cfg else "opening"
        opening = profile.get(field, {})
        # 老配置的开局组就叫 open_buff 或 form，没有另外写组名。改了名要把新名字记下来
        fallback = old == "open_buff" or (
            old == "form" and not any(key in cfg.get("open_buff", {}) for key in ("steps", "keys")))
        if fallback and not opening.get("group"):
            opening["group"] = new
            opening.setdefault("enabled", group.get("enabled", True))
            profile[field] = opening
        for reference in [opening, loop.get("priority") or {}, *profile.get("triggers", [])]:
            if reference.get("group") == old:
                reference["group"] = new


def forget_group(profile: dict, name: str) -> None:
    """一个组删掉以后，把一个副本的调度里引用它的地方清掉。"""
    loop = profile.get("loop", {})
    for field in ("attack_cycle", "move_cycle"):
        if field in loop:
            loop[field] = [group for group in loop[field] if group != name]
    if (loop.get("priority") or {}).get("group") == name:
        loop.pop("priority")
    if "triggers" in profile:
        profile["triggers"] = [rule for rule in profile["triggers"] if not isinstance(rule, dict) or rule.get("group") != name]
    if profile.get("opening", {}).get("group") == name:
        profile["opening"] = {"enabled": False}


def casts(step: dict) -> int:
    """这一步连按几次。写得不对的当 1 次。"""
    value = step.get("casts", 1)
    return value if type(value) is int and 1 <= value <= MAX_CASTS else 1


def hold_seconds(step: dict) -> float:
    """这一步长按多少秒，0 是不长按。只认 0.1 到 10 秒。"""
    seconds = step.get("hold_seconds", 0)
    return seconds if type(seconds) in (int, float) and 0.1 <= seconds <= 10 else 0
