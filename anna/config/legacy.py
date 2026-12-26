"""从旧版（v2.0.9 及以前）的文件夹里把配置搬过来。只读旧版的文件，不改也不删。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from anna.combat.presets import strip_horizontal
from anna.config import files, settings, skills
from anna.config.files import Home
from anna.vision.roles import CLASS_BY_NAME

#: 旧版的任务名和选项名 → 现在的
RENAMED = {
    "farm": ("wavegate", {"characters": "characters", "per_role_limit": "per_role_limit", "fight_seconds": "fight_seconds",
                          "dry_run": "training", "skip": "skip"}),
    "farm_single": ("single", {"character": "role", "runs": "runs", "fight_seconds": "fight_seconds", "test": "fight_only",
                               "stuck_debug": "stuck_debug"}),
}


@dataclass
class Report:
    """搬了什么。`skipped` 是没搬的和原因。"""

    copied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def find(folder: Path) -> Path | None:
    """用户选的文件夹里，旧版的配置在哪。选了安装目录或者里面的 poc 都行。不是旧版返回 None。"""
    for place in (folder / "poc", folder):
        if (place / "skills").is_dir() or (place / "wavegate_filter.json").is_file():
            return place
    return None


def _settings(place: Path):
    """旧版的界面设置：打包版在 poc 里，源码版在 tools/ui 里。"""
    for path in (place / "ui_config.json", place.parent / "tools/ui/ui_config.json"):
        data = files.read(path)
        if isinstance(data, dict):
            return data
    return None


def _convert(old: dict, mine: dict) -> dict:
    result = {**mine, "options": dict(mine["options"])}
    saved = old.get("options") if isinstance(old.get("options"), dict) else {}
    for name, (task, names) in RENAMED.items():
        values = saved.get(name)
        if isinstance(values, dict):
            result["options"][task] = {new: values[key] for key, new in names.items() if key in values}
    if old.get("hotkey"):
        result["hotkey"] = old["hotkey"]
    return settings.normalize(result)


def bring(place: Path, home: Home, *, replace: bool = False) -> Report:
    """把 `find` 找到的旧版配置搬进来。已经有的不动；`replace` 为真时换成旧版的。"""
    report = Report()

    def copy(label: str, target: Path, read) -> None:
        try:
            data = read()
        except files.Broken as error:
            report.skipped.append(f"{label}：{error}")
            return
        if data is None:
            return
        if isinstance(data, str):
            report.skipped.append(f"{label}：{data}")
        elif target.exists() and not replace:
            report.skipped.append(f"{label}：这边已经有了，没有动")
        else:
            files.write(target, data)
            report.copied.append(label)

    def role(name: str):
        data = files.read(place / "skills" / f"{name}.json")
        if data is None:
            return None
        if not isinstance(data, dict) or not data.get("_skill_schema"):
            return "是 v1.3.0 以前的格式，不能用了"
        strip_horizontal(data)          # 左右方向由追怪决定，旧步骤里写着的去掉
        return data

    def layout():
        data = files.read(place / "skillbar.json")
        if data is None:
            return None
        found = settings.layout_of(data)
        return {"top": list(found.top), "bottom": list(found.bottom)} if found else "内容不对"

    def chosen():
        data = files.read(place / "wavegate_filter.json")
        return None if data is None else settings.filters.normalize(data)

    def options():
        old = _settings(place)
        return None if old is None else _convert(old, settings.load(home))

    for name in CLASS_BY_NAME:
        copy(f"{name} 的技能", home.role(name), lambda name=name: role(name))
    copy("技能栏键位", home.skillbar, layout)
    copy("波动门筛选", home.filter, chosen)
    copy("任务选项和热键", home.settings, options)
    # 旧版的药水是编在技能组里的，搬过来以后由开关管：用到过的先开着
    used = [kind for name in CLASS_BY_NAME if f"{name} 的技能" in report.copied for kind in skills.potions_used(place / "skills", (name,))]
    if used:
        chosen_now = settings.load(home)
        settings.turn_on(chosen_now, used)
        settings.save(home, chosen_now)
    return report
