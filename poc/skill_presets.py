"""角色共享技能组、速度，副本只保存调度规则。"""
from copy import deepcopy
import json
from role_skills import COMMON

SCHEMA = 1
MAX_CASTS = 99


def strip_horizontal(data):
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


def migrate_directions(root, characters):
    import shutil
    for path in [root / "skill_groups.json", *(root / "skills" / f"{n}.json" for n in characters)]:
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, RecursionError):
            continue
        if not isinstance(data, dict) or not strip_horizontal(data):
            continue
        backup = path.with_suffix(".json.before-directions.bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        tmp = path.with_suffix(".json.direction.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
        tmp.replace(path)


def reset_old_skills(poc_dir, characters):
    """v1.3.0 起仅保留新版角色文件。不遍历分享文件或其他配置。"""
    folder = poc_dir / "skills"
    if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
        raise OSError("技能配置目录为链接，无法自动重置")
    removed = []
    for path in [poc_dir / "skill_groups.json", *(folder / f"{n}.json" for n in characters)]:
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, RecursionError):
            data = None
        if isinstance(data, dict) and (data.get("_skill_schema") or data.get("format")):
            continue
        path.unlink()
        removed.append(path.name)
    return removed


SPEEDS = (0.2, 0.3, 0.5, 0.8, 1.2)
DEFAULT = 1


def unpack(data, dungeon="wavegate"):
    """将磁盘上的副本规则展开给编辑器或执行器，兼容旧波动门配置。"""
    if dungeon != "wavegate" and "_profiles" not in data:
        # 在旧文件上新增其他副本时，先把原有规则归入波动门。
        data = pack(data)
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
    # 旧版共享次数只展开到当时已有的步骤，新步骤默认单按。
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
    return cfg


def pack(cfg, dungeon="wavegate"):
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


def speed_index(cfg, key):
    if key in COMMON:
        return 0
    return cfg.get("_speeds", {}).get(key, DEFAULT)


def delay(cfg, step):
    if step["key"] in COMMON:
        return cfg.get("_seconds", SPEEDS)[0]
    if "_legacy_delay" in step:
        return step["_legacy_delay"]
    key = step["key"]
    if key in cfg.get("_custom_delays", {}):
        return cfg["_custom_delays"][key]
    return cfg.get("_seconds", SPEEDS)[speed_index(cfg, key)]


def migrate(cfg, groups):
    """只在内存中转换旧步骤。非标准秒数与同技能不同等待保留到用户手动分档。"""
    if "_seconds" in cfg:
        return
    cfg["_seconds"] = list(SPEEDS)
    cfg["_speeds"] = {}
    by_key = {}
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
        values = {d for _, d in entries}
        if len(values) == 1 and entries[0][1] in SPEEDS:
            cfg["_speeds"][key] = SPEEDS.index(entries[0][1])
        elif len(values) == 1:
            cfg.setdefault("_custom_delays", {})[key] = entries[0][1]
        else:
            for step, duration in entries:
                step["_legacy_delay"] = duration


def assign(cfg, groups, keys, index):
    for key in keys:
        cfg["_speeds"][key] = index
        cfg.get("_custom_delays", {}).pop(key, None)
    for name in groups:
        for step in cfg[name].get("steps", []):
            if isinstance(step, dict) and step.get("key") in keys:
                step.pop("_legacy_delay", None)


def forget_group(profile, name):
    loop = profile.get("loop", {})
    for field in ("attack_cycle", "move_cycle"):
        if field in loop:
            loop[field] = [n for n in loop[field] if n != name]
    if (loop.get("priority") or {}).get("group") == name:
        loop.pop("priority")
    if "triggers" in profile:
        profile["triggers"] = [r for r in profile["triggers"] if r.get("group") != name]
    if profile.get("opening", {}).get("group") == name:
        profile["opening"] = {"enabled": False}

def casts(step):
    value = step.get("casts", 1)
    return value if type(value) is int and 1 <= value <= MAX_CASTS else 1


def hold_seconds(step):
    seconds = step.get("hold_seconds", 0)
    return seconds if type(seconds) in (int, float) and 0.1 <= seconds <= 10 else 0
