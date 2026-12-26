"""技能页编辑的那一份配置。页面上的几块都从这里读、往这里改，改了就发信号，保存一次全部落盘。"""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QObject, Signal

from anna.combat import presets, strong
from anna.combat.groups import steps_of
from anna.config import files, skills
from anna.config.files import Home
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import icons, ultimate, usable_icons

#: 技能文件最外层摊开的是它的释放策略，别的副本没单独编过时也照它的放
MAIN = "wavegate"


class SkillModel(QObject):
    #: 换了角色、重新载入、导入：全部重画
    reloaded = Signal()
    #: 改了内容。参数是技能组有没有增减改名
    changed = Signal(bool)
    #: 有没有没保存的改动
    dirty_changed = Signal(bool)

    def __init__(self, home: Home, role: str):
        super().__init__()
        self.home = home
        self.role = role
        self.cfg: dict = {}
        #: 正在编哪个副本的释放策略。技能组和速度各副本共用，不分
        self.dungeon = MAIN
        #: 这个副本还没有自己的一套时，照波动门抄出来给页面显示的；改了才真正存成它自己的
        self._draft: dict | None = None
        self.dirty = False
        #: 文件坏了：原因。这时不让保存，免得把坏文件盖掉
        self.broken = ""
        #: 载入时去掉的旧图标。下次保存才写回文件
        self.retired: list[str] = []
        #: 文件里编着的药水，载入时去掉了，由设置里的开关管。下次保存才写回文件
        self.potions: list[str] = []
        self.load()

    # ------------------------------------------------------------ 载入和保存
    def load(self) -> None:
        try:
            self.cfg = skills.load(self.home, self.role)
            self.retired = skills.drop_retired(self.cfg, self.role)
            self.potions = skills.potions_used(self.home.skills, (self.role,))
            self.broken = ""
        except files.Broken as error:
            self.cfg = {"loop": {"attack_cycle": []}, "_seconds": list(presets.SPEEDS), "_speeds": {}}
            self.broken = str(error)
            self.potions = []
        self._draft = None
        self._stamp = self._file_stamp()
        self._set_dirty(False)
        self.reloaded.emit()

    def switch(self, role: str) -> None:
        self.role = role
        self.load()

    def save(self) -> None:
        if self.broken:
            files.set_aside(self.home.role(self.role))
            self.broken = ""
        skills.save(self.home, self.role, self.cfg)
        self.retired, self.potions = [], []
        self._stamp = self._file_stamp()
        self._set_dirty(False)

    def replace(self, cfg: dict) -> None:
        """换成另一份（导入的预设）。还要保存才写进文件。"""
        self.cfg = cfg
        self.retired = skills.drop_retired(cfg, self.role)
        self._draft = None
        self._set_dirty(True)
        self.reloaded.emit()

    def _file_stamp(self):
        try:
            return self.home.role(self.role).stat().st_mtime_ns
        except OSError:
            return None

    def changed_outside(self) -> bool:
        """文件被别的程序改过没有。每次改动只报一次。"""
        stamp = self._file_stamp()
        if stamp == self._stamp:
            return False
        self._stamp = stamp
        return True

    # ------------------------------------------------------------ 改
    def _set_dirty(self, dirty: bool) -> None:
        if dirty != self.dirty:
            self.dirty = dirty
            self.dirty_changed.emit(dirty)

    def touch(self, structure: bool = False) -> None:
        """改完以后调一次。"""
        self._set_dirty(True)
        self.changed.emit(structure)

    # ------------------------------------------------------------ 读
    @property
    def configured(self) -> bool:
        return self.home.role(self.role).is_file()

    @property
    def icons(self) -> dict:
        return usable_icons(CLASS_BY_NAME[self.role])

    def groups(self) -> list[str]:
        return skills.group_names(self.cfg)

    def steps(self, group: str) -> list[dict]:
        return steps_of(self.cfg.get(group, {}))

    def set_steps(self, group: str, steps: list[dict]) -> None:
        self.cfg[group]["steps"] = steps
        self.cfg[group].pop("keys", None)
        self.touch()

    def first_skill(self, group: str) -> str | None:
        steps = self.steps(group)
        return steps[0]["key"] if steps else None

    def ultimate(self) -> str:
        """「开局五大」里的终结技。没选过就是这个职业默认的。"""
        code = CLASS_BY_NAME[self.role]
        mine = self.cfg.get("_ultimate")
        return mine if mine in icons(code) else ultimate(code)

    def set_ultimate(self, name: str | None) -> None:
        """换终结技。给 None 是用回默认的。"""
        if name is None or name == ultimate(CLASS_BY_NAME[self.role]):
            self.cfg.pop("_ultimate", None)
        else:
            self.cfg["_ultimate"] = name
        self.touch()

    @property
    def auto_strong(self) -> bool | None:
        """自动强普开没开。这个职业没有这个机制是 None。"""
        return bool(self.cfg.get(strong.SWITCH)) if CLASS_BY_NAME[self.role] == strong.CODE else None

    def set_auto_strong(self, on: bool) -> None:
        if on:
            self.cfg[strong.SWITCH] = True
        else:
            self.cfg.pop(strong.SWITCH, None)
        self.touch()

    @property
    def strong_after(self) -> tuple[bool, float]:
        """打完强普等不等、等几秒再放技能。"""
        return strong.after(self.cfg)

    def set_strong_after(self, on: bool, seconds: float) -> None:
        self.cfg[strong.AFTER] = {"on": on, "seconds": seconds}
        self.touch()

    # ------------------------------------------------------------ 释放策略：每个副本可以有自己的一套
    def edit_plan(self, dungeon: str) -> None:
        """换成编这个副本的。"""
        self.dungeon = dungeon
        self._draft = None

    @property
    def own_plan(self) -> bool:
        """现在编的这个副本有没有自己的一套。没有就是照波动门的放。"""
        return self.dungeon == MAIN or self.dungeon in self.cfg.get("_profiles", {})

    def _plan(self) -> dict:
        if self.dungeon == MAIN:
            return self.cfg
        if self.own_plan:
            return self.cfg["_profiles"][self.dungeon]
        if self._draft is None:
            on, group = self._main_opening()
            self._draft = {"loop": deepcopy(self.cfg.get("loop") or {}), "triggers": deepcopy(self.cfg.get("triggers") or []),
                           "opening": {"enabled": on, "group": group}}
        return self._draft

    def touch_plan(self) -> None:
        """改了释放策略以后调一次。副本第一次改，就从这里起有了自己的一套。"""
        plan = self._plan()
        if not self.own_plan:
            self.cfg.setdefault("_profiles", {})[self.dungeon] = plan
            self._draft = None
        self.touch()

    def forget_plan(self) -> None:
        """不要自己的一套了，改回照波动门的放。"""
        if self.dungeon != MAIN and self.cfg.get("_profiles", {}).pop(self.dungeon, None) is not None:
            self._draft = None
            self.touch()

    @property
    def loop(self) -> dict:
        return self._plan().setdefault("loop", {})

    @property
    def triggers(self) -> list:
        plan = self._plan()
        rules = plan.get("triggers")
        if not isinstance(rules, list):
            rules = plan["triggers"] = []
        return rules

    def problems(self) -> list[str]:
        return skills.problems(self.cfg, self.role)

    # ------------------------------------------------------------ 技能组
    def add_group(self, name: str) -> None:
        name = name.strip()
        if not name or len(name) > 80 or not name.isprintable():
            raise ValueError("请输入 1 到 80 个可显示的字符")
        if name.startswith("_") or name in presets.RESERVED:
            raise ValueError("这个名字是保留的，换一个")
        if name in self.cfg:
            raise ValueError(f"已经有一个叫「{name}」的组了")
        self.cfg[name] = {"steps": [], "hold_dir": True, "cooldown": 0}
        self.touch(structure=True)

    def rename_group(self, old: str, new: str) -> None:
        if new.strip() != old:
            presets.rename_group(self.cfg, old, new)
            self.touch(structure=True)

    def delete_group(self, name: str) -> None:
        """删掉一个组，以及所有用到它的地方。"""
        self.cfg.pop(name, None)
        for profile in (self.cfg, *self.cfg.get("_profiles", {}).values()):
            presets.forget_group(profile, name)
        opening = self.cfg.get("open_buff", {})
        if opening.get("group") == name:
            opening.pop("group")
            opening["enabled"] = False
        self.touch(structure=True)

    def copy_group(self, name: str) -> str:
        """复制一个组，返回新的名字。"""
        number = 2
        while f"{name} {number}" in self.cfg:
            number += 1
        self.cfg[f"{name} {number}"] = {key: deepcopy(value) for key, value in self.cfg[name].items() if key not in ("enabled", "group")}
        self.touch(structure=True)
        return f"{name} {number}"

    # ------------------------------------------------------------ 开局
    def opening(self) -> tuple[bool, str]:
        """进图后自动放一次的组：(开没开, 哪一组)。"""
        if self.dungeon == MAIN:
            return self._main_opening()
        section = self._plan().get("opening") or {}
        group = section.get("group") if section.get("group") in self.groups() else ""
        return bool(group) and bool(section.get("enabled", True)), group

    def _main_opening(self) -> tuple[bool, str]:
        """波动门的。旧配置没写哪一组时是叫 open_buff 或 form 的那组。"""
        section = self.cfg.get("open_buff")
        section = section if isinstance(section, dict) else {}
        names = self.groups()
        chosen = section.get("group")
        if chosen in names:
            return bool(section.get("enabled", True)), chosen
        usual = next((name for name in ("open_buff", "form") if name in names), "")
        return bool(usual) and bool(section.get("enabled", self.cfg.get(usual, {}).get("enabled", True))), usual

    def set_opening(self, on: bool, group: str) -> None:
        if self.dungeon != MAIN:
            self._plan()["opening"] = {"enabled": on and bool(group), "group": group}
            self.touch_plan()
            return
        section = self.cfg.get("open_buff")
        if not isinstance(section, dict):
            section = self.cfg["open_buff"] = {}
        section["enabled"] = on and bool(group)
        if group:
            section["group"] = group
        self.touch()
