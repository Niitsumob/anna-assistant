"""角色技能库负责技能组和共享速度，副本视图负责释放顺序与条件。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from . import widgets as W, preset_io
from .group_strip import GroupStrip, GroupChooser
from .theme import C, FONT, FS_BASE, FS_SMALL, FS_TITLE

from .paths import app_root, user_root

WORKSPACE = app_root()
sys.path.insert(0, str(WORKSPACE / "poc"))
import skill_presets as presets
from .skill_tiles import Tiles, SpeedBoard, tile
from PySide6.QtWidgets import QTabWidget, QButtonGroup
from .skill_tiles import LABELS, CAST_LABELS, CHOICE_STYLE
from role_skills import CLASS_BY_NAME, icons, usable_icons, COMMON, PETS, POTIONS  # noqa: E402

SKILLS_DIR = user_root() / "poc" / "skills"


def skill_icon_pixmap(path: Path | None, size: int = 22):
    from PySide6.QtGui import QPixmap
    if path:
        pm = QPixmap(str(path))
        if not pm.isNull():
            return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return None


def per_char_path(name: str) -> Path:
    return SKILLS_DIR / f"{name}.json"

# 复用运行时的键表 / 方向表 / 配置解析，保证两边不会说两套话

try:
    import skill_groups as SG  # noqa: E402

    VK = SG.VK
    DIR_KEYS = SG.DIR_KEYS
    OPEN_BUFF_ALIASES = SG.OPEN_BUFF_ALIASES
    _is_group = SG._is_group
    _steps = SG._steps
except Exception:  # noqa: BLE001  编辑器单独打开时兜底
    VK = {}
    DIR_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")
    OPEN_BUFF_ALIASES = ("open_buff", "form")

    def _is_group(name, v):  # noqa: ANN001
        return not name.startswith("_") and isinstance(v, dict) \
            and isinstance(v.get("steps"), list)

    def _steps(g):  # noqa: ANN001
        return [{"key": s} if isinstance(s, str) else dict(s)
                for s in g.get("steps", []) if isinstance(s, (str, dict))
                and (isinstance(s, str) or isinstance(s.get("key"), str))]

try:
    import hud_probe as HUD  # noqa: E402
except Exception:  # noqa: BLE001
    HUD = None

try:
    import stuck_detect as STUCK  # noqa: E402

    STUCK_DEFAULTS = STUCK.DEFAULTS
except Exception:  # noqa: BLE001
    STUCK_DEFAULTS = {
        "enabled": True, "floor": 5.0, "ratio": 0.5, "window_s": 2.5,
        "hold_s": 2.0, "cooldown_s": 3.0,
        "region": [0.25, 0.08, 0.92, 0.80], "grid": [64, 36],
    }

if HUD is not None:
    TRIGGER_KINDS = list(getattr(HUD, "TRIGGER_KINDS", {}).items())
else:
    TRIGGER_KINDS = [
        ("mana_below", "蓝量低于阈值"),
        ("hp_below", "血量低于阈值"),
        ("mana_or_hp_below", "蓝量或血量低于阈值"),
    ]
TRIGGER_LABEL = dict(TRIGGER_KINDS)


# 组名 -> (排序, 中文角色)
ROLE = {
    "damage": "伤害",
    "aoe": "全屏",
    "escape": "打断",
    "dodge": "闪避",
    "mana": "回蓝",
}
ROLE_ORDER = {"damage": 2, "aoe": 3, "escape": 4, "dodge": 5, "mana": 6}

# 键选择框的顺序：常用的排前面
KEY_ORDER = (["A", "S", "D", "F", "G", "Q", "W", "E", "R", "T", "V", "C", "Z", "X",
              "1", "2", "3", "4", "5", "6", "SPACE", "TAB", "ENTER", "ESC"]
             + list(DIR_KEYS))


def key_choices() -> list[str]:
    ordered = [k for k in KEY_ORDER if k in VK]
    rest = sorted(k for k in VK if k not in KEY_ORDER)
    return ordered + rest


def is_open_buff(name: str) -> bool:
    return name in OPEN_BUFF_ALIASES


def role_of(name: str) -> str:
    if is_open_buff(name):
        return "开局 BUFF"
    if name in ROLE:
        return ROLE[name]
    if name.startswith("move"):
        return "位移"
    return "自定义"


def sort_key(name: str):
    if is_open_buff(name):
        return (0, name)
    if name.startswith("move"):
        return (1, name)
    return (ROLE_ORDER.get(name, 9), name)


# ---------------------------------------------------------------- 纯函数
#
# 这两个函数以前是 SkillGroupEditor 的方法，会把「顺手把缺的字段写回 cfg」
# 混在读取里。拆分后两个视图都要读，所以拿出来做成纯函数，谁都不改配置。


def group_names(cfg: dict) -> list[str]:
    """配置里真正需要编辑/释放的组。

    禁用且没有步骤的开局 BUFF 不显示为可编辑组。
    """
    out = []
    for k, v in cfg.items():
        if not _is_group(k, v):
            continue
        if k == "open_buff" and not v.get("enabled", True) and not _steps(v):
            continue
        out.append(k)
    return out


def triggers_of(cfg: dict) -> list[dict]:
    rules = cfg.get("triggers")
    return rules if isinstance(rules, list) else []


def problems_of(cfg: dict, character: str) -> list[str]:
    """保存前的校验。返回给人看的条目列表，空表示没问题。

    未配置的角色允许保存空配置。
    """
    problems: list[str] = []
    names = group_names(cfg)
    valid_names = usable_icons(CLASS_BY_NAME.get(character, ""))
    for name in names:
        if name == "open_buff" and not _steps(cfg[name]):
            continue        # 开局 BUFF 可以故意留空（进图不放）
        # 只作「条件触发」用的组（例如 mana）不需要进输出循环，判「组为空」就行
        for st in _steps(cfg[name]):
            k = st.get("key")
            # 技能名（用户命名模板）和普通按键都合法；名称在运行时才会解析成当前格子
            if k not in VK and k not in valid_names:
                problems.append(f"{name}：未知技能 {k}")
            if st.get("dir") and st["dir"] not in DIR_KEYS:
                problems.append(f"{name}：未知方向 {st['dir']}")
        if not _steps(cfg[name]):
            problems.append(f"{name}：一个按键都没有")
    loop = cfg.get("loop", {})
    for field, title in (("attack_cycle", "输出循环"), ("move_cycle", "位移组")):
        for n in loop.get(field, []) or []:
            if n not in names:
                problems.append(f"{title}引用了不存在的组 {n}")
    for i, rule in enumerate(triggers_of(cfg), 1):
        if not isinstance(rule, dict):
            problems.append(f"条件触发第 {i} 条格式不对")
            continue
        if rule.get("group") not in names:
            problems.append(f"条件触发第 {i} 条引用了不存在的组 {rule.get('group')}")
        if rule.get("when") not in dict(TRIGGER_KINDS):
            problems.append(f"条件触发第 {i} 条的条件类型不认识：{rule.get('when')}")
    prio = loop.get("priority")
    if isinstance(prio, dict) and prio.get("enabled"):
        if prio.get("group") not in names:
            problems.append(f"最高优先级引用了不存在的组 {prio.get('group')}")
    return problems


# ---------------------------------------------------------------- 共享 model


class SkillModel(QObject):
    """`poc/skills/<角色名>.json` 的唯一事实来源。

    两个视图（组 / 释放顺序）拿到的是同一个对象，所以：
      - 哪边改都写进同一份 cfg
      - dirty 是同一个，两边同时显示「● 有未保存的修改」
      - 保存一次两份改动一起落盘
    """

    groupIconChanged = Signal(str, QIcon)
    groupRequested = Signal(str)
    dirtyChanged = Signal(bool)
    reloaded = Signal()          # 载入 / 组增删 / 开局 BUFF 开关这类结构性变化
    saved = Signal()
    pathChanged = Signal(str)    # 换编辑对象（切换角色）

    def __init__(self, path: Path | str, parent: QObject | None = None, *, dungeon="wavegate"):
        super().__init__(parent)
        self.dungeon = dungeon
        self.path = Path(path)
        self.cfg: dict = {"loop": {}}
        self.dirty = False
        self.seeded = False          # True = 这份配置是新建的，还没落过盘
        self.load_error = ""
        self._commit_hooks: list = []
        self.load(silent=True)

    # ---- 载入 / 保存

    def load(self, silent: bool = False) -> None:
        try:
            cfg = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise ValueError("顶层不是对象")
            self.cfg = presets.unpack(cfg, self.dungeon)
            presets.migrate(self.cfg, group_names(self.cfg))
            self.load_error = ""
        except FileNotFoundError:
            self.cfg = {"loop": {"attack_cycle": [], "move_cycle": []}}
            self.load_error = ""
        except Exception as exc:  # noqa: BLE001
            self.cfg = {"loop": {}}
            self.load_error = str(exc)
            if not silent:
                QMessageBox.warning(None, "读取失败", f"{self.path.name}：{exc}")
        self.cfg.setdefault("loop", {})
        presets.migrate(self.cfg, self.group_names())
        self.dirty = False
        self.seeded = not self.path.exists()
        self.dirtyChanged.emit(False)
        self.reloaded.emit()

    def switch_to(self, path: Path | str, ask: bool = True,
                  parent: QWidget | None = None) -> bool:
        """切换角色，首次编辑使用空配置，保存时才创建文件。"""
        path = Path(path)
        if path.resolve() == self.path.resolve():
            return True
        if self.dirty:
            if not ask:
                return False
            ret = QMessageBox.question(
                parent, "还没保存",
                f"「{self.path.name}」有未保存的修改。\n\n"
                "先保存再切换吗？（选「否」= 丢弃这些改动）",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save)
            if ret == QMessageBox.Cancel:
                return False
            if ret == QMessageBox.Save and not self.save(parent):
                return False

        self.path = path
        self.load(silent=True)
        self.pathChanged.emit(str(self.path))
        return True

    def save(self, parent: QWidget | None = None) -> bool:
        # 先把两个视图里还没回写的控件值提交进 cfg，再整体落盘
        self.commit()
        problems = self._problems()
        if problems:
            text = "\n".join(f"· {p}" for p in problems[:12])
            ret = QMessageBox.question(
                parent, "配置看起来有问题",
                f"发现这些问题：\n\n{text}\n\n仍然保存吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return False
        try:
            # 每角色配置放在 poc/skills/ 下，第一次保存时这个目录还不存在
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(presets.pack(self.cfg, self.dungeon), ensure_ascii=False, indent=4) + "\n",
                encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(parent, "保存失败", str(exc))
            return False
        self.dirty = False
        self.seeded = False
        self.dirtyChanged.emit(False)
        self.saved.emit()
        return True

    # ---- 提交 / 脏标记

    def add_commit_hook(self, hook) -> None:
        """视图注册一个「把控件值写回 cfg」的回调，保存前统一跑一遍。"""
        self._commit_hooks.append(hook)

    def commit(self) -> None:
        for hook in list(self._commit_hooks):
            try:
                hook()
            except Exception:  # noqa: BLE001  单个视图出问题不要拦住保存
                pass

    def mark_dirty(self) -> None:
        if not self.dirty:
            self.dirty = True
            self.dirtyChanged.emit(True)

    def notify_structure(self) -> None:
        """组增删、开局 BUFF 开关这类改动，要让另一个视图也重新渲染。"""
        self.reloaded.emit()

    # ---- 查询

    def is_dirty(self) -> bool:
        return self.dirty

    def group_icon(self, name, images=None):
        if images is None:
            images = usable_icons(CLASS_BY_NAME.get(self.path.stem, ""))
        steps = _steps(self.cfg.get(name, {}))
        if steps:
            key = steps[0]["key"]
            return tile(key, images.get(key), None, size=24).icon()
        return QIcon()

    def group_names(self) -> list[str]:
        return group_names(self.cfg)

    def triggers(self) -> list[dict]:
        return triggers_of(self.cfg)

    def _problems(self) -> list[str]:
        return problems_of(self.cfg, self.path.stem)

    def save_if_dirty(self) -> bool:
        if not self.dirty:
            return True
        return self.save()


# ---------------------------------------------------------------- 技能选择网格


class SkillPicker(QWidget):
    """技能图标网格：点一个格子选中该技能（图标 + 名字）。"""

    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None, columns: int = 6, *, character: str):
        super().__init__(parent)
        self.current: str = ""
        self._buttons: dict[str, QPushButton] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        templates = icons(CLASS_BY_NAME.get(character, ""))
        for i, (name, path) in enumerate(templates.items()):
            pm = skill_icon_pixmap(path, 34)
            btn = QPushButton()
            btn.setCheckable(True)
            btn.setFixedSize(74, 74)
            btn.setToolTip(name)
            if pm is not None:
                btn.setIcon(QIcon(pm))
                btn.setIconSize(pm.size())
            else:
                btn.setText(name[:4])
            btn.clicked.connect(lambda _c=False, n=name: self.select(n))
            grid.addWidget(btn, i // columns, i % columns)
            self._buttons[name] = btn
        rows_used = (len(self._buttons) + columns - 1) // columns
        self.lbl_sel = W.label("点图标选择技能", FS_SMALL, C["text_muted"])
        # 标签单独占一整行（跨满列数），不能和图标挤在同一格
        grid.addWidget(self.lbl_sel, rows_used, 0, 1, columns)

    def select(self, name: str) -> None:
        self.current = name
        for nm, b in self._buttons.items():
            b.setChecked(nm == name)
        self.lbl_sel.setText(f"已选：{name}")
        self.picked.emit(name)


# ---------------------------------------------------------------- 步骤对话框


class StepDialog(QDialog):
    """次数和方向只作用于当前步骤，速度按角色共享。"""

    def __init__(self, parent, step, *, character, cfg):
        super().__init__(parent)
        self.setWindowTitle("技能属性")
        self.setMinimumWidth(344)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)
        key = step["key"]
        header = QHBoxLayout()
        pic = QLabel()
        path = usable_icons(CLASS_BY_NAME.get(character, "")).get(key)
        pic.setPixmap(tile(key, path, None).icon().pixmap(38, 43))
        header.addWidget(pic)
        header.addWidget(W.label(key, FS_BASE, C["text"], bold=True), 1)
        layout.addLayout(header)

        def choices(title, labels, current):
            layout.addWidget(W.label(title, FS_SMALL, C["text_2"], bold=True))
            group = QButtonGroup(self)
            row = QHBoxLayout()
            row.setSpacing(5)
            for index, label in enumerate(labels):
                button = QPushButton(label)
                button.setAutoDefault(False)
                button.setCheckable(True)
                button.setStyleSheet(CHOICE_STYLE)
                group.addButton(button, index)
                button.setChecked(index == current)
                row.addWidget(button, 1)
            layout.addLayout(row)
            return group

        count = presets.casts(step)
        self.casts = choices("连按次数 · 仅本步骤", CAST_LABELS, min(count, 3) - 1)
        self.custom_count = W.SpinBox()
        self.custom_count.setRange(3, presets.MAX_CASTS)
        self.custom_count.setSuffix(" 次")
        self.custom_count.setAccessibleName("自定义连按次数")
        self.custom_count.setValue(max(3, count))
        self.custom_count.setVisible(count >= 3)
        self.casts.button(2).toggled.connect(self.custom_count.setVisible)
        self.casts.button(2).clicked.connect(lambda: self.custom_count.setFocus(Qt.MouseFocusReason))
        self.casts.button(2).clicked.connect(self.custom_count.selectAll)
        layout.addWidget(self.custom_count)
        self.speed = None
        if key in COMMON:
            layout.addWidget(W.label("释放速度 · 固定快速档", FS_SMALL, C["text_muted"]))
        else:
            custom = "_legacy_delay" in step or key in cfg.get("_custom_delays", {})
            self.speed = choices("释放速度 · 该角色所有组共享", LABELS if custom else LABELS[:-1],
                                 5 if custom else presets.speed_index(cfg, key))
            for i, seconds in enumerate(cfg.get("_seconds", presets.SPEEDS)):
                self.speed.button(i).setToolTip(f"{seconds:g} 秒")
        self.directions = ("", "UP", "DOWN", "LEFT", "RIGHT")
        direction = step.get("dir", "")
        self.direction = choices("按住方向 · 仅本步骤", ("无", "↑", "↓", "←", "→"),
                                 self.directions.index(direction) if direction in self.directions else 0)
        layout.addSpacing(4)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self, model, step):
        key = step["key"]
        count = self.custom_count.value() if self.casts.checkedId() == 2 else self.casts.checkedId() + 1
        if count == 1:
            step.pop("casts", None)
        else:
            step["casts"] = count
        speed = self.speed.checkedId() if self.speed else -1
        if 0 <= speed < len(presets.SPEEDS):
            presets.assign(model.cfg, model.group_names(), [key], speed)
        direction = self.directions[self.direction.checkedId()]
        if direction:
            step["dir"] = direction
        else:
            step.pop("dir", None)


class TriggerDialog(QDialog):
    """新建 / 修改一条条件触发规则。"""

    def __init__(self, parent, rule: dict | None, groups: list[str],
                 frame_provider=None):
        super().__init__(parent)
        self.setWindowTitle("条件触发")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.result_rule: dict | None = None
        self._frame_provider = frame_provider
        rule = dict(rule or {})

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(9)

        self.cb_group = W.ComboBox()
        for g in groups:
            # 只显示组名；userData 仍然是组名本身（_build_rule 靠它读回配置）
            self.cb_group.addItem(g, g)
        idx = self.cb_group.findData(rule.get("group"))
        self.cb_group.setCurrentIndex(max(0, idx))
        form.addRow("技能组", self.cb_group)

        self.cb_kind = W.ComboBox()
        for key, text in TRIGGER_KINDS:
            self.cb_kind.addItem(text, key)
        kidx = self.cb_kind.findData(rule.get("when", "mana_below"))
        self.cb_kind.setCurrentIndex(max(0, kidx))
        self.cb_kind.currentIndexChanged.connect(self._on_kind_changed)
        form.addRow("条件", self.cb_kind)

        self.sp_threshold = W.DoubleSpinBox()
        self.sp_threshold.setRange(0.0, 1.0)
        self.sp_threshold.setSingleStep(0.05)
        self.sp_threshold.setDecimals(2)
        self.sp_threshold.setValue(float(rule.get("threshold", 0.5)))
        form.addRow("阈值", self.sp_threshold)

        self.sp_cooldown = W.DoubleSpinBox()
        self.sp_cooldown.setRange(0.0, 300.0)
        self.sp_cooldown.setSingleStep(0.5)
        self.sp_cooldown.setDecimals(1)
        self.sp_cooldown.setSuffix(" 秒")
        self.sp_cooldown.setValue(float(rule.get("cooldown", 12.0) or 0.0))
        form.addRow("最短间隔", self.sp_cooldown)
        lay.addLayout(form)

        row = QHBoxLayout()
        row.setSpacing(6)
        btn_probe = QPushButton("测一下")
        btn_probe.setFixedHeight(28)
        btn_probe.setToolTip("抓一帧看当前蓝量（只读，不碰键鼠）")
        btn_probe.clicked.connect(self._probe)
        row.addWidget(btn_probe)
        self.lbl_probe = W.label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.lbl_probe, 1)
        lay.addLayout(row)

        self.chk_enabled = QCheckBox("启用这条规则")
        self.chk_enabled.setChecked(bool(rule.get("enabled", True)))
        lay.addWidget(self.chk_enabled)

        hint = W.label("蓝量掉到阈值以下就放这一组。阈值 0.50 = 掉到一半。"
                       "「最短间隔」是这条规则自己两次触发之间至少隔多久。",
                       FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        lay.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.sp_threshold.setToolTip("蓝量比例：0.50 = 掉到一半以下")

    # ---- 内部

    def _kind(self) -> str:
        return self.cb_kind.currentData()

    def _on_kind_changed(self, *_a) -> None:
        """切换条件类型时只更新提示语。

        注意：这个方法被删过一次，导致 `connect` 在构造时抛 AttributeError，
        Qt 把异常吞掉 —— 表现就是「＋ 按钮点了没反应」。改对话框时别忘了它。
        """
        kind = self._kind()
        tips = {
            "mana_below": "蓝量比例低于这个值就触发，0.50 = 掉到一半",
            "hp_below": "血量比例低于这个值就触发，0.50 = 掉到一半",
            "mana_or_hp_below": "血、蓝任意一个低于这个值就触发",
        }
        self.sp_threshold.setToolTip(tips.get(kind, ""))

    def _grab_frame(self):
        if self._frame_provider is None:
            QMessageBox.information(self, "没有画面",
                                    "现在拿不到游戏画面。先把主界面连上游戏再试。")
            return None
        try:
            return self._frame_provider()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "取画面失败", str(exc))
            return None

    def _probe(self) -> None:
        frame = self._grab_frame()
        if frame is None or HUD is None:
            return
        rule = self._build_rule()
        value = HUD.probe(rule, frame)
        vals = HUD.probe_all(frame) if hasattr(HUD, "probe_all") else {}
        thr = float(self.sp_threshold.value())
        which = {"mana_below": "蓝", "hp_below": "血",
                 "mana_or_hp_below": "血/蓝"}.get(rule.get("when"), "")
        head = ""
        if vals:
            head = f"当前 血 {vals['hp'] * 100:.0f}% / 蓝 {vals['mana'] * 100:.0f}%  →  "
        self.lbl_probe.setText(
            f"{head}{which} {value * 100:.0f}%（阈值 {thr * 100:.0f}%，"
            f"{'会触发' if value < thr else '不触发'}）")

    def _build_rule(self) -> dict:
        return {
            "group": self.cb_group.currentData(),
            "when": self._kind(),
            "threshold": round(float(self.sp_threshold.value()), 2),
            "cooldown": round(float(self.sp_cooldown.value()), 1),
            "enabled": bool(self.chk_enabled.isChecked()),
        }

    def _accept(self) -> None:
        if self._kind() == "skill_ready" and not getattr(self, "_template", None):
            ret = QMessageBox.question(
                self, "还没取图标",
                "「技能图标就绪」没取基准图的话，只能靠亮度粗略判断，很不准。\n"
                "现在让技能处于可用状态、点「取图标」截一张最好。\n\n仍然保存吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self.result_rule = self._build_rule()
        self.accept()


# ---------------------------------------------------------------- 视图底座


class _ModelView(QWidget):
    """两个视图共用的底座：同一个 model、同一套状态标签。"""

    def __init__(self, model: SkillModel, parent: QWidget | None = None):
        super().__init__(parent)
        self.model = model
        self._suspend = False
        # app 注入：无参函数，返回当前游戏画面（numpy BGR）。「测一下」要用
        self.frame_provider = None
        self.lbl_status: QLabel | None = None

        model.dirtyChanged.connect(self._on_dirty_changed)
        model.saved.connect(self._on_saved)
        model.reloaded.connect(self._on_model_reloaded)

    # ---- 兼容旧调用（app / 自检以前直接用 self.cfg 这些）
    @property
    def cfg(self) -> dict:  # noqa: D401
        return self.model.cfg

    def is_dirty(self) -> bool:
        return self.model.is_dirty()

    def save(self) -> bool:
        return self.model.save(self)

    def load(self) -> None:
        self.model.load()

    def _group_names(self) -> list[str]:
        return self.model.group_names()

    def _triggers(self) -> list[dict]:
        return self.model.triggers()

    def _problems(self) -> list[str]:
        return self.model._problems()

    # ---- 状态

    def _on_dirty_changed(self, _dirty: bool) -> None:
        self._update_status()

    def _on_saved(self) -> None:
        self._update_status(f"已保存到 {self.model.path.name}")

    def _on_model_reloaded(self) -> None:  # 子类覆盖
        pass

    def _update_status(self, message: str = "") -> None:
        if self.lbl_status is None:
            return
        if self.model.is_dirty():
            self.lbl_status.setText("● 有未保存的修改")
            color = C["warn"]
        else:
            default = "还没保存过（新配置）" if self.model.seeded else "已是最新"
            self.lbl_status.setText(message or default)
            color = C["text_muted"]
        self.lbl_status.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')


# ---------------------------------------------------------------- 组视图


class SkillGroupEditor(_ModelView):
    """角色技能库的编排和速度两个标签页。"""

    def __init__(self, model: SkillModel | None = None,
                 parent: QWidget | None = None):
        super().__init__(model or SkillModel(per_char_path(next(iter(CLASS_BY_NAME)))), parent)
        self.current: str | None = None
        self._build()
        self.model.add_commit_hook(self._commit_current)
        self._reload_all()

    # ------------------------------------------------------------ 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
          QTabWidget::pane {border:0;}
          QTabBar::tab {padding:9px 28px; background:#f3f6fa; color:#607088; border-radius:6px;}
          QTabBar::tab:selected {background:#dff7ee; color:#007d53; font-weight:bold;}
        """)
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(self._build_group_card())
        lay.addWidget(self._build_detail_card())
        self.speed = SpeedBoard(self.model)
        self.speed.changed.connect(self._refresh_steps)
        self.tabs.currentChanged.connect(lambda _: self.speed.refresh())
        self.tabs.addTab(page, "技能编排")
        self.tabs.addTab(self.speed, "释放设置")
        root.addWidget(self.tabs)

        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self.lbl_status = W.label("", FS_SMALL, C["text_muted"])
        save_row.addWidget(self.lbl_status)
        save_row.addStretch(1)
        for title, hint, slot in (
            ("↓ 导入", "从 JSON 合并当前角色的技能预设", self._import_preset),
            ("↑ 导出", "分享当前角色的技能组和释放设置", self._export_preset),
        ):
            btn = QPushButton(title)
            btn.setProperty("class", "ghost")
            btn.setToolTip(hint)
            btn.clicked.connect(slot)
            save_row.addWidget(btn)
        btn_reload = QPushButton("↻")
        btn_reload.setToolTip("重新载入")
        btn_reload.setProperty("class", "ghost")
        btn_reload.clicked.connect(self._confirm_reload)
        save_row.addWidget(btn_reload)
        self.btn_save = QPushButton("保存")
        self.btn_save.setProperty("class", "primary")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setToolTip("保存角色技能库及副本释放规则")
        self.btn_save.clicked.connect(self.save)
        save_row.addWidget(self.btn_save)
        root.insertLayout(0, save_row)
        self._update_status()

    def _candidate(self, data):
        keys = set(usable_icons(CLASS_BY_NAME.get(self.model.path.stem, ""))) | set(VK)
        return preset_io.merge(self.model, data, keys, DIR_KEYS)

    def _export_preset(self):
        try:
            data = preset_io.export_data(self.model)
            self._candidate(data)
            text = json.dumps(data, ensure_ascii=False, indent=2)
            if len(text.encode("utf-8")) > preset_io.LIMIT:
                raise ValueError("预设过大，请减少技能组数量")
            output, _ = QFileDialog.getSaveFileName(
                self, "导出技能预设", f"{self.model.path.stem}.preset.json", "技能预设 (*.json)")
            if not output:
                return
            path = Path(output)
            if path.resolve().parent == self.model.path.parent.resolve():
                raise ValueError("请将分享文件保存到角色配置目录以外")
            path.write_text(text, encoding="utf-8")
            self._update_status("预设已导出")
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(self, "无法导出", str(exc))

    def _import_preset(self):
        source, _ = QFileDialog.getOpenFileName(self, "导入技能预设", "", "技能预设 (*.json)")
        if not source:
            return
        try:
            data = preset_io.read_file(Path(source))
            candidate = self._candidate(data)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            QMessageBox.warning(self, "无法导入", str(exc))
            return
        groups = data["groups"]
        overlap = sorted(set(groups).intersection(self.model.group_names()))
        raw = sorted({step["key"] for name in groups for step in candidate[name]["steps"]
                      if step["key"] in VK})
        msg = QMessageBox(self)
        msg.setWindowTitle("导入技能预设")
        msg.setTextFormat(Qt.PlainText)
        msg.setText(f"{self.model.path.stem} · 导入 {len(groups)} 组，替换 {len(overlap)} 个同名组")
        msg.setInformativeText(
            "将替换该角色的速度及同名组的步骤设置。其他组和副本规则保留。点击保存后才写入文件。"
            + ("\n同名组 " + "、".join(overlap[:8]) if overlap else "")
            + ("\n含直接按键 " + "、".join(raw) if raw else ""))
        msg.setDetailedText("、".join(groups))
        msg.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        msg.setDefaultButton(QMessageBox.Cancel)
        if msg.exec() == QMessageBox.Ok:
            self.model.cfg = candidate
            self.model.mark_dirty()
            self.model.notify_structure()

    def _build_group_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("SideCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(W.label("技能组", FS_BASE, bold=True))
        head.addWidget(W.label("拖入左侧或双击追加", FS_SMALL, C["text_muted"]))
        head.addStretch(1)
        self.lbl_count = W.label("", FS_SMALL, C["text_muted"])
        head.addWidget(self.lbl_count)
        lay.addLayout(head)

        self.group_list = GroupStrip(self.model, library=True)
        self.group_list.itemDoubleClicked.connect(
            lambda item: self.model.groupRequested.emit(item.data(Qt.UserRole)))
        self.group_list.setFlow(QListWidget.LeftToRight)
        self.group_list.setWrapping(True)
        self.group_list.setResizeMode(QListWidget.Adjust)
        self.group_list.setFixedHeight(114)
        self.group_list.currentItemChanged.connect(self._on_group_changed)
        lay.addWidget(self.group_list)
        for symbol, tip, slot in [("＋", "新建技能组", self._new_group), ("−", "删除技能组", self._del_group)]:
            btn = QPushButton(symbol)
            btn.setToolTip(tip)
            btn.setFixedSize(32, 28)
            btn.clicked.connect(slot)
            head.addWidget(btn)
        return card

    def _build_detail_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("SideCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(9)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.lbl_name = W.label("（未选择）", FS_TITLE, bold=True)
        head.addWidget(self.lbl_name)
        # 用户 2026-12-12：标题右边不再显示中文角色标签，组名旁边只留组名本身。
        # 对象保留（只隐藏）方便以后恢复；它在水平行里、行高由左边的标题决定，
        # 隐藏后布局高度不变。
        self.lbl_role = W.label("", FS_SMALL, C["accent_text"])
        self.lbl_role.setVisible(False)
        head.addWidget(self.lbl_role)
        head.addStretch(1)
        lay.addLayout(head)

        head.addWidget(W.label("双击设置 · 拖动排序 · 右键更多", FS_SMALL, C["text_muted"]))
        self.step_list = Tiles("steps")
        self.step_list.setFixedHeight(121)
        self.step_list.moved.connect(self._reorder)
        self.step_list.itemDoubleClicked.connect(lambda _i: self._edit_step())
        self.step_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.step_list.customContextMenuRequested.connect(self._step_menu)
        lay.addWidget(self.step_list)
        self.catalog = QTabWidget()
        self.catalog.setFixedHeight(248)
        self.catalog.setStyleSheet("""
            QTabWidget::pane {border:0; padding-top:4px;}
            QTabBar::tab {padding:5px 14px; color:#677d98; border-bottom:2px solid transparent;}
            QTabBar::tab:selected {color:#007d53; border-bottom:2px solid #00ad7e; font-weight:bold;}
        """)
        self.library = Tiles("library")
        self.catalog.addTab(self.library, "角色技能")
        common = QWidget()
        rows = QVBoxLayout(common)
        rows.setContentsMargins(0, 4, 0, 0)
        rows.setSpacing(4)
        self.pets = Tiles("library", 48)
        self.potions = Tiles("library", 48)
        for label, grid in (("宠物技能", self.pets), ("药水", self.potions)):
            rows.addWidget(W.label(label, FS_SMALL, C["text_2"], bold=True))
            grid.setFixedHeight(74)
            rows.addWidget(grid)
        rows.addWidget(W.label("固定快速档 · 按游戏技能栏中的键位释放", FS_SMALL, C["text_muted"]))
        rows.addStretch()
        self.catalog.addTab(common, "宠物与药水")
        self.step_list.sources = (self.library, self.pets, self.potions)
        self.step_list.placed.connect(self._place_skill)
        for grid in self.step_list.sources:
            grid.itemClicked.connect(lambda item: self._append(item.data(Qt.UserRole)))
        lay.addWidget(self.catalog)
        lay.addWidget(W.label("点击追加 · 拖到中央替换、边缘插入", FS_SMALL, C["text_muted"]))
        return card

    # ------------------------------------------------------------ 读

    def _reload_all(self, keep: str | None = None) -> None:
        """从 model.cfg 重新铺一遍界面（载入配置 / 外部改动后调用）。"""
        prev = self._suspend
        self._suspend = True
        try:
            self._refresh_groups(keep=keep)
        finally:
            self._suspend = prev
        self.speed.refresh()
        self._refresh_steps()
        self._update_status()

    def _refresh_groups(self, keep: str | None = None) -> None:
        prev_suspend = self._suspend
        self._suspend = True
        self.current = None
        self.step_list.clear()
        self.lbl_name.setText("点 ＋ 新建或导入预设")
        self.lbl_name.setToolTip("")
        self.group_list.clear()
        names = sorted(self.model.group_names(), key=sort_key)
        images = usable_icons(CLASS_BY_NAME.get(self.model.path.stem, ""))
        for name in names:
            g = self.cfg[name]
            # 用户 2026-12-12：列表里统一只显示组名本身（不再拼「位移 · move1」），
            # 中文角色名降级成悬停提示，和备注一起显示。
            # 也**不再加「（已关）」**——开局 BUFF 现在可以选别的组，
            # 这个标记挂在 open_buff 上会误导（用户明确说容易引起歧义）。
            item = QListWidgetItem(self.model.group_icon(name, images), name)
            item.setData(Qt.UserRole, name)
            note = (g.get("note") or "").strip()
            role = role_of(name)
            item.setToolTip(f"{role}\n{note}" if note else role)
            self.group_list.addItem(item)
        self.lbl_count.setText(f"{len(names)} 组")
        self._suspend = prev_suspend

        target = keep if keep in names else (names[0] if names else None)
        if target:
            self._select(target)

    def _select(self, name: str) -> None:
        for i in range(self.group_list.count()):
            item = self.group_list.item(i)
            if item.data(Qt.UserRole) == name:
                self.group_list.setCurrentRow(i)
                break

    def _current_name(self) -> str | None:
        item = self.group_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _on_group_changed(self, *_args) -> None:
        name = self._current_name()
        if not name or name == self.current or name not in self.cfg:
            return
        self._commit_current()
        self.current = name
        self._load_group(name)

    def _load_group(self, name: str) -> None:
        g = self.cfg[name]
        prev_suspend = self._suspend
        self._suspend = True
        self.lbl_name.setText(name)
        # 中文角色名只作为悬停提示（self.lbl_role 已隐藏，见 _build_detail_card）
        self.lbl_name.setToolTip(role_of(name))
        # 固定的运行参数（不暴露给界面）：组内间隔 0.3（实机测过）、整组按住前进方向。
        # 技能名步骤由运行时按名字解析成当前格子的键。
        g.setdefault("gap", 0.3)
        g.setdefault("hold_dir", True)
        self._refresh_steps()
        self._suspend = prev_suspend

    def _commit_current(self) -> None:
        # 重新载入 / 刷新列表的过程中不能回写，否则会拿控件里的旧值
        # 把刚读进来的配置覆盖掉（组间间隔就踩过这个坑）。
        if self._suspend:
            return
        if not self.current or self.current not in self.cfg:
            return
        # 界面不再编辑这些字段（固定值），这里只保证默认存在。

    def _refresh_steps(self) -> None:
        self.step_list.clear()
        for grid in self.step_list.sources:
            grid.clear()
        images = usable_icons(CLASS_BY_NAME.get(self.model.path.stem, ""))
        self.catalog.setEnabled(bool(self.current))
        for key, path in images.items():
            i = presets.speed_index(self.cfg, key)
            if key in self.cfg.get("_custom_delays", {}):
                i = 5
            seconds = presets.delay(self.cfg, {"key": key})
            grid = self.pets if key in PETS else self.potions if key in POTIONS else self.library
            grid.addItem(tile(key, path, i, f"{seconds:g}s", size=grid.iconSize().width()))
        if not self.current:
            return
        group_icon = self.model.group_icon(self.current, images)
        if self.group_list.currentItem():
            self.group_list.currentItem().setIcon(group_icon)
        self.model.groupIconChanged.emit(self.current, group_icon)
        for step in _steps(self.cfg[self.current]):
            key = step["key"]
            i = (5 if "_legacy_delay" in step or key in self.cfg.get("_custom_delays", {})
                 else presets.speed_index(self.cfg, key))
            item = tile(key, images.get(key), i, f"{presets.delay(self.cfg, step):g}s", direction=step.get("dir"),
                        casts=presets.casts(step))
            item.setData(Qt.UserRole, step)
            self.step_list.addItem(item)

    def _append(self, key):
        if not self.current:
            return
        self._place_skill(key, self.step_list.count(), False)

    def _place_skill(self, key, row, replace):
        if not self.current:
            return
        group = self.cfg[self.current]
        steps = _steps(group)
        if not 0 <= row <= len(steps) - int(replace):
            return
        if replace:
            if steps[row]["key"] == key:
                return
            steps[row] = {**steps[row], "key": key}
            steps[row].pop("_legacy_delay", None)
            steps[row].pop("casts", None)
        else:
            steps.insert(row, {"key": key})
        group["steps"] = steps
        group.pop("keys", None)
        self.model.mark_dirty()
        self._refresh_steps()
        self.step_list.setCurrentRow(row)
        self.step_list.scrollToItem(self.step_list.item(row))

    def _reorder(self, _, dest):
        row = self.step_list.currentRow()
        if row >= 0:
            self._move_step(dest - row - int(dest > row))

    def _step_menu(self, pos):
        item = self.step_list.itemAt(pos)
        if not item:
            return
        self.step_list.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("技能属性", self._edit_step)
        menu.addSeparator()
        for key, title in [("", "默认方向"), ("UP","↑"), ("DOWN","↓"), ("LEFT","←"), ("RIGHT","→")]:
            if not key or key in DIR_KEYS:
                menu.addAction(title).triggered.connect(lambda checked=False, k=key: self._direction(k))
        menu.addSeparator()
        menu.addAction("删除", self._del_step)
        menu.exec(self.step_list.viewport().mapToGlobal(pos))

    def _direction(self, key):
        steps = _steps(self.cfg[self.current])
        step = steps[self.step_list.currentRow()]
        step.pop("dir", None)
        if key:
            step["dir"] = key
        self.cfg[self.current]["steps"] = steps
        self.model.mark_dirty()
        self._refresh_steps()

    def _on_model_reloaded(self) -> None:
        keep = self.current
        self._reload_all(keep=keep)

    # ------------------------------------------------------------ 组的增删

    def _new_group(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "新建技能组", "组名")
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        if name in ("loop", "triggers") or name.startswith("_"):
            QMessageBox.warning(self, "名字不合法", "请避开保留名 loop、triggers 和下划线开头的名称")
            return
        if name in self.cfg:
            QMessageBox.warning(self, "名字重复", f"已经有一个叫「{name}」的组了")
            return
        self.cfg[name] = {"steps": [], "gap": 0.3, "cooldown": 0.0}
        self.model.mark_dirty()
        self._reload_all(keep=name)
        self.model.notify_structure()      # 让「释放顺序」那边的下拉框也认到新组
        self._update_status(f"已新建 {name}，记得加按键再保存")

    def _del_group(self) -> None:
        name = self.current
        if not name:
            return
        if QMessageBox.question(self, "删除技能组", f"删除「{name}」并移除所有副本对它的引用？") != QMessageBox.Yes:
            return
        self.cfg.pop(name, None)
        presets.forget_group(self.cfg, name)
        for profile in self.cfg.get("_profiles", {}).values():
            presets.forget_group(profile, name)
        buff = self.cfg.get("open_buff", {})
        if buff.get("group") == name:
            buff.pop("group")
            buff["enabled"] = False
        self.current = None
        self.model.mark_dirty()
        self._reload_all()
        self.model.notify_structure()
        self._update_status(f"已删除 {name}")

    # ------------------------------------------------------------ 步骤

    def _edit_step(self) -> None:
        if not self.current:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        steps = _steps(self.cfg[self.current])
        dlg = StepDialog(self, steps[row], character=self.model.path.stem, cfg=self.cfg)
        if dlg.exec() != QDialog.Accepted:
            return
        self.cfg[self.current]["steps"] = steps
        dlg.apply(self.model, steps[row])
        self.speed.refresh()
        self.model.mark_dirty()
        self._refresh_steps()
        self.step_list.setCurrentRow(row)

    def _del_step(self) -> None:
        if not self.current:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        steps = _steps(self.cfg[self.current])
        steps.pop(row)
        self.cfg[self.current]["steps"] = steps
        self.model.mark_dirty()
        self._refresh_steps()
        self.step_list.setCurrentRow(min(row, len(steps) - 1))

    def _move_step(self, delta: int) -> None:
        if not self.current:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        steps = _steps(self.cfg[self.current])
        j = row + delta
        if not (0 <= j < len(steps)):
            return
        steps.insert(j, steps.pop(row))
        self.cfg[self.current]["steps"] = steps
        self.model.mark_dirty()
        self._refresh_steps()
        self.step_list.setCurrentRow(j)

    # ------------------------------------------------------------ 杂项

    def _touch(self, *_args) -> None:
        if self._suspend:
            return
        self.model.mark_dirty()
        self._commit_current()
        self._update_status()

    def _confirm_reload(self) -> None:
        """技能组列的「重新载入」：有未保存修改先确认。"""
        if self.model.is_dirty() and QMessageBox.question(
                self, "重新载入", "有未保存的修改，确定丢弃并重新载入？") != QMessageBox.Yes:
            return
        self.model.load()


# ---------------------------------------------------------------- 释放顺序视图


class SkillOrderEditor(_ModelView):
    """当前副本的释放顺序，条件按需展开。"""

    def __init__(self, model: SkillModel | None = None,
                 parent: QWidget | None = None):
        super().__init__(model or SkillModel(per_char_path(next(iter(CLASS_BY_NAME)))), parent)
        self._build()
        self._refresh_all()

    # ------------------------------------------------------------ 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.attack_list = self._build_order_row(root)
        self.model.groupIconChanged.connect(self._update_icon)
        self.model.groupRequested.connect(self._append_group)
        self.chooser = GroupChooser()
        self.chooser.picked.connect(self._append_group)
        self.chooser.close_btn.clicked.connect(lambda: self.add_button.setChecked(False))
        self.add_button.toggled.connect(self._show_chooser)
        root.addWidget(self.chooser)
        self.rules = QFrame()
        self.rules.setObjectName("combatRules")
        self.rules.setStyleSheet("""
            QFrame#combatRules {background:#f6f9fc; border:1px solid #dce5ef; border-radius:10px;}
            QFrame#combatRules QListWidget {background:white; border:1px solid #dce5ef; border-radius:6px;}
            QFrame#combatRules QListWidget::item {padding:5px; color:#243c58;}
            QFrame#combatRules QListWidget::item:selected {background:#d8f6ea; color:#00634c;}
        """)
        rules = QVBoxLayout(self.rules)
        rules.setContentsMargins(12, 10, 12, 10)
        rules.setSpacing(8)
        self._build_buff_row(rules)
        self._build_priority_rows(rules)
        self._build_trigger_row(rules)
        root.insertWidget(0, self.rules)

    def _build_priority_rows(self, parent_lay) -> None:
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("最高优先级", FS_SMALL, C["text_muted"])
        name.setFixedWidth(76)
        row.addWidget(name)

        self.cb_priority = W.ComboBox()
        self.cb_priority.setFixedHeight(28)
        self.cb_priority.setMinimumWidth(130)
        self.cb_priority.currentIndexChanged.connect(self._on_priority_changed)
        row.addWidget(self.cb_priority, 1)
        self.priority_mode = W.ComboBox()
        self.priority_mode.addItem("技能就绪", "ready")
        self.priority_mode.addItem("固定间隔", "timer")
        self.priority_mode.setFixedSize(105, 28)
        self.priority_mode.currentIndexChanged.connect(self._on_priority_changed)
        row.addWidget(self.priority_mode)
        self.sp_priority = W.DoubleSpinBox()
        self.sp_priority.setRange(0.2, 120.0)
        self.sp_priority.setSingleStep(0.1)
        self.sp_priority.setDecimals(1)
        self.sp_priority.setSuffix(" 秒")
        self.sp_priority.setFixedWidth(92)
        self.sp_priority.setToolTip("上次发键结束后，至少间隔这么久再检查")
        self.sp_priority.valueChanged.connect(self._on_priority_changed)
        row.addWidget(self.sp_priority)

        self.chk_priority = QCheckBox("启用")
        self.chk_priority.setToolTip("组间优先检查，跳过冷却中的技能")
        self.chk_priority.toggled.connect(self._on_priority_changed)
        row.addWidget(self.chk_priority)
        parent_lay.addLayout(row)

    def _build_buff_row(self, parent_lay) -> None:
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("开局 BUFF", FS_SMALL, C["text_muted"])
        name.setFixedWidth(76)
        row.addWidget(name)

        self.chk_buff = QCheckBox("启用")
        self.chk_buff.setToolTip("取消勾选后进副本不会自动放这个组")
        self.chk_buff.toggled.connect(self._on_buff_toggled)

        # 2026-12-12 用户要求：进图后放哪个组要能自己挑，不再写死 open_buff。
        # 「万一有用户进图不想释放这个 buff、想放别的技能呢」——
        # 复选框管「开不开」，这个下拉管「放哪个组」。
        self.cb_buff = W.ComboBox()
        self.cb_buff.setFixedHeight(28)
        self.cb_buff.setMinimumWidth(120)
        self.cb_buff.setToolTip("可提前选组，勾选后才会在进图时释放")
        self.cb_buff.currentIndexChanged.connect(self._on_buff_group_changed)
        row.addWidget(self.cb_buff, 1)
        row.addWidget(W.label("进图释放一次", FS_SMALL, C["text_muted"]))
        row.addWidget(self.chk_buff)

        self.lbl_buff_group = W.label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.lbl_buff_group)
        parent_lay.addLayout(row)

    def _build_order_row(self, parent_lay):
        row = QHBoxLayout()
        row.setSpacing(6)
        self.role_label = W.label("", FS_SMALL, C["accent_text"], bold=True)
        row.addWidget(self.role_label)
        lst = GroupStrip(self.model)
        lst.inserted.connect(self._insert_group)
        lst.removeRequested.connect(lambda: self._order_remove(lst))
        lst.reordered.connect(lambda: self._order_sync(lst))
        row.addWidget(lst, 1)
        remove = QPushButton("×")
        remove.setToolTip("从循环移除选中组")
        remove.setFixedSize(34, 32)
        remove.clicked.connect(lambda: self._order_remove(lst))
        row.addWidget(remove)
        self.add_button = QPushButton("＋")
        self.add_button.setCheckable(True)
        self.add_button.setToolTip("选择技能组")
        self.add_button.setFixedSize(36, 32)
        self.add_button.setStyleSheet("""
            QPushButton {color:#00845e;background:#e1f8ee;border:1px solid #98dfc3;
                         border-radius:7px;font-weight:bold;font-size:17px;padding:0;}
            QPushButton:hover, QPushButton:checked {color:white;background:#00a875;}
        """)
        lst.addRequested.connect(lambda: self.add_button.setChecked(True))
        row.addWidget(self.add_button)
        parent_lay.addLayout(row)
        return lst

    def _build_trigger_row(self, parent_lay):
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("条件触发", FS_SMALL, C["text_muted"])
        name.setFixedWidth(76)
        row.addWidget(name)

        self.trigger_list = QListWidget()
        self.trigger_list.itemDoubleClicked.connect(lambda _i: self._edit_trigger())
        self.trigger_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.trigger_list.customContextMenuRequested.connect(self._trigger_menu)
        self.trigger_list.setToolTip("双击编辑 · 右键添加或删除")
        row.addWidget(self.trigger_list, 1)
        self.empty_rule = QPushButton("＋  添加血量或蓝量条件")
        self.empty_rule.setProperty("class", "mini")
        self.empty_rule.clicked.connect(self._add_trigger)
        row.addWidget(self.empty_rule, 1)
        self.add_rule = QPushButton("＋")
        self.add_rule.setFixedSize(32, 28)
        self.add_rule.setToolTip("新增条件")
        self.add_rule.clicked.connect(self._add_trigger)
        row.addWidget(self.add_rule)
        parent_lay.addLayout(row)

    def _trigger_menu(self, pos):
        menu = QMenu(self)
        item = self.trigger_list.itemAt(pos)
        if item:
            self.trigger_list.setCurrentItem(item)
            menu.addAction("编辑条件", self._edit_trigger)
            menu.addAction("删除条件", self._del_trigger)
            menu.addSeparator()
        menu.addAction("添加条件", self._add_trigger)
        menu.exec(self.trigger_list.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ 读

    def _refresh_all(self) -> None:
        prev = self._suspend
        self._suspend = True
        try:
            self._refresh_orders()
        finally:
            self._suspend = prev
        self._update_status()

    def _on_model_reloaded(self) -> None:
        self._refresh_all()

    def _refresh_orders(self) -> None:
        loop = self.cfg.setdefault("loop", {})
        self.role_label.setText(self.model.path.stem)
        self.attack_list.setToolTip(f"{self.model.path.stem} · 拖动调整顺序，可重复添加同一个组")
        self._fill_order(self.attack_list, loop.get("attack_cycle", []) or [])
        if self.add_button.isChecked():
            self.chooser.search.clear()
            self._populate_chooser()
        self._refresh_triggers()
        self._refresh_priority()
        self._refresh_buff()
        self._refresh_stuck()

    # ---- 最高优先级

    def _refresh_priority(self) -> None:
        loop = self.cfg.get("loop") or {}
        prio = loop.get("priority") if isinstance(loop.get("priority"), dict) else {}
        prev_suspend = self._suspend
        self._suspend = True
        self.cb_priority.clear()
        self.cb_priority.addItem("（不设）", "")
        for g in sorted(self.model.group_names(), key=sort_key):
            # 只显示组名；userData 保留组名，_on_priority_changed 靠 currentData() 取值
            self.cb_priority.addItem(self.model.group_icon(g), g, g)
        idx = self.cb_priority.findData(prio.get("group", "") or "")
        self.cb_priority.setCurrentIndex(max(0, idx))
        try:
            interval = float(prio.get("interval", 2.0) or 2.0)
        except (TypeError, ValueError):
            interval = 2.0
        timer = bool(prio) and prio.get("mode") != "ready"
        self.priority_mode.setCurrentIndex(int(timer))
        self.sp_priority.setVisible(timer)
        self.sp_priority.setValue(max(0.2, interval))
        self.chk_priority.setChecked(bool(prio.get("enabled", False)))
        self._suspend = prev_suspend

    def _on_priority_changed(self, *_a) -> None:
        if self._suspend:
            return
        loop = self.cfg.setdefault("loop", {})
        self.sp_priority.setVisible(self.priority_mode.currentData() == "timer")
        loop["priority"] = {
            "mode": self.priority_mode.currentData(),
            "group": self.cb_priority.currentData() or "",
            "interval": round(float(self.sp_priority.value()), 2),
            "enabled": bool(self.chk_priority.isChecked()),
        }
        self.model.mark_dirty()
        self._update_status()

    # ---- 开局 BUFF
    #
    # 配置结构（2026-12-12 起）：cfg["open_buff"] = {"enabled": bool, "group": "组名"}。
    # 老配置里 `open_buff` 那一项**本身就是那个技能组**（带 steps/gap/note），
    # 只有 enabled 没有 group —— 所以这一整段只能原地改字段，
    # 绝不能整个替换掉（否则按键序列就没了），缺 group 时按 open_buff 处理。

    def _open_buff_name(self) -> str | None:
        """老语义：配置里现存的 open_buff / form 组名（下拉兜底用）。"""
        for n in OPEN_BUFF_ALIASES:
            if isinstance(self.cfg.get(n), dict):
                return n
        return None

    def _buff_section(self) -> dict:
        """拿 `cfg["open_buff"]` 这一段来写；没有就建一个空段（不带 steps，不是组）。"""
        raw = self.cfg.get("open_buff")
        if not isinstance(raw, dict):
            raw = {}
            self.cfg["open_buff"] = raw
        return raw

    def _buff_enabled(self) -> bool:
        """进图后要不要自动释放。缺字段一律按「要」处理（老配置不会因为这个不放了）。"""
        sec = self.cfg.get("open_buff")
        if isinstance(sec, dict):
            return bool(sec.get("enabled", True)) and bool(sec.get("group") or self._open_buff_name() in self.model.group_names())
        name = self._open_buff_name()      # 连 open_buff 段都没有的老配置
        return bool(self.cfg[name].get("enabled", True)) if name else False

    def _buff_target(self) -> str | None:
        """下拉当前该选哪个组。

        配置里的 `group` 真的存在 → 用它；没写 / 组被删了或改名了 →
        退回 `open_buff`，再退回别名 `form`，最后退回列表里的第一个组。
        """
        names = sorted(self.model.group_names(), key=sort_key)
        sec = self.cfg.get("open_buff")
        chosen = sec.get("group") if isinstance(sec, dict) else None
        if isinstance(chosen, str) and chosen in names:
            return chosen
        name = self._open_buff_name()
        if name in names:
            return name
        return names[0] if names else None

    def _refresh_buff(self) -> None:
        names = sorted(self.model.group_names(), key=sort_key)
        target = self._buff_target()
        on = bool(names) and self._buff_enabled()
        prev_suspend = self._suspend
        self._suspend = True
        try:
            self.cb_buff.clear()
            for n in names:
                self.cb_buff.addItem(self.model.group_icon(n), n, n)
            if target:
                self.cb_buff.setCurrentIndex(max(0, self.cb_buff.findData(target)))
            self.chk_buff.setEnabled(bool(names))
            self.chk_buff.setChecked(on)
            self.cb_buff.setEnabled(bool(names))
            self.lbl_buff_group.setText("" if names else "（没有技能组）")
        finally:
            self._suspend = prev_suspend

    def _on_buff_toggled(self, value: bool) -> None:
        if self._suspend:
            return
        self._buff_section()["enabled"] = bool(value)
        if value and self.cb_buff.currentData():
            self._buff_section()["group"] = self.cb_buff.currentData()
        self.model.mark_dirty()
        self.model.notify_structure()      # 组列表里那个「（已关）」要跟着变
        self._update_status()

    def _on_buff_group_changed(self, *_args) -> None:
        """下拉换组：只写 group，enabled 和那个组本身的内容都别碰。"""
        if self._suspend:
            return
        name = self.cb_buff.currentData()
        if not isinstance(name, str) or not name:
            return
        section = self._buff_section()
        section["enabled"] = self.chk_buff.isChecked()
        section["group"] = name
        self.model.mark_dirty()
        self._update_status()

    # ---- 撞墙

    def _refresh_stuck(self) -> None:
        """撞墙检测在界面上是只读的（常开）。这里确保配置里也是启用状态。"""
        loop = self.cfg.setdefault("loop", {})
        raw = loop.get("stuck") if isinstance(loop.get("stuck"), dict) else {}
        if raw.get("enabled") is not True:
            cur = dict(raw)
            cur["enabled"] = True
            loop["stuck"] = cur

    def _on_stuck_changed(self, *_a) -> None:
        """（保留占位）开关已移除，撞墙检测恒开。"""
        return

    # ---- 输出循环

    def _update_icon(self, name, icon):
        for combo in (self.cb_buff, self.cb_priority):
            index = combo.findData(name)
            if index >= 0:
                combo.setItemIcon(index, icon)
        if self.add_button.isChecked():
            self._populate_chooser()
        for row in range(self.attack_list.count()):
            item = self.attack_list.item(row)
            if item.data(Qt.UserRole) == name:
                item.setIcon(icon)

    def _fill_order(self, lst: QListWidget, names) -> None:
        lst.clear()
        for n in names:
            item = QListWidgetItem(self.model.group_icon(n), n)
            item.setData(Qt.UserRole, n)
            lst.addItem(item)

    def _order_sync(self, lst: QListWidget) -> None:
        names = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]
        self.cfg.setdefault("loop", {})["attack_cycle"] = names
        self.model.mark_dirty()
        self._update_status()

    def _populate_chooser(self):
        images = usable_icons(CLASS_BY_NAME.get(self.model.path.stem, ""))
        entries = []
        for name in sorted(self.model.group_names(), key=sort_key):
            preview = []
            for step in _steps(self.cfg[name]):
                key = step["key"]
                preview.append(tile(key, images.get(key), None, size=28,
                                    direction=step.get("dir"), casts=presets.casts(step)).icon())
            entries.append((name, preview))
        self.chooser.populate(entries)

    def _show_chooser(self, show):
        if show:
            self.chooser.search.clear()
            self._populate_chooser()
        self.chooser.setVisible(show)

    def _insert_group(self, name, index):
        if name not in self.model.group_names() or not _steps(self.cfg[name]):
            return
        item = QListWidgetItem(self.model.group_icon(name), name)
        item.setData(Qt.UserRole, name)
        self.attack_list.insertItem(index, item)
        self.attack_list.setCurrentItem(item)
        self.attack_list.scrollToItem(item)
        self._order_sync(self.attack_list)

    def _append_group(self, name):
        self._insert_group(name, self.attack_list.count())

    def _order_append(self, lst: QListWidget, name: str) -> None:
        self._insert_group(name, lst.count())

    def _order_remove(self, lst: QListWidget) -> None:
        row = lst.currentRow()
        if row < 0:
            return
        lst.takeItem(row)
        self._order_sync(lst)

    # ------------------------------------------------------------ 条件触发

    @staticmethod
    def _trigger_line(index: int, rule: dict) -> str:
        group = rule.get("group", "?")
        kind = rule.get("when", "")
        on = rule.get("enabled", True)
        mark = "" if on else "（已停用）"
        if kind in TRIGGER_LABEL:
            body = f"{TRIGGER_LABEL[kind]} {float(rule.get('threshold', 0.5)) * 100:.0f}% → {group}"
        else:
            body = f"{kind} → {group}"
        cd = float(rule.get("cooldown", 0))
        return f"{body}    ·    间隔 {cd:g} 秒{mark}"

    def _refresh_triggers(self) -> None:
        if not hasattr(self, "trigger_list"):
            return
        prev = self._suspend
        self._suspend = True
        count = len(self.model.triggers())
        self.trigger_list.setFixedHeight(6 + 32 * min(3, count))
        self.trigger_list.setVisible(bool(count))
        self.empty_rule.setVisible(not count)
        self.add_rule.setVisible(bool(count))
        self.trigger_list.clear()
        for i, rule in enumerate(self.model.triggers(), 1):
            item = QListWidgetItem(self._trigger_line(i, rule))
            item.setData(Qt.UserRole, i - 1)
            if not rule.get("enabled", True):
                item.setForeground(Qt.gray)
            self.trigger_list.addItem(item)
        self._suspend = prev

    def _add_trigger(self) -> None:
        groups = sorted(self.model.group_names(), key=sort_key)
        if not groups:
            QMessageBox.information(self, "没有技能组", "先建一个技能组再来配触发。")
            return
        dlg = TriggerDialog(self, None, groups, self.frame_provider)
        if dlg.exec() != QDialog.Accepted or dlg.result_rule is None:
            return
        self.cfg.setdefault("triggers", []).append(dlg.result_rule)
        self.model.mark_dirty()
        self._refresh_triggers()
        self._update_status()

    def _edit_trigger(self) -> None:
        row = self.trigger_list.currentRow()
        rules = self.model.triggers()
        if row < 0 or row >= len(rules):
            return
        groups = sorted(self.model.group_names(), key=sort_key)
        dlg = TriggerDialog(self, rules[row], groups, self.frame_provider)
        if dlg.exec() != QDialog.Accepted or dlg.result_rule is None:
            return
        rules[row] = dlg.result_rule
        self.model.mark_dirty()
        self._refresh_triggers()
        self.trigger_list.setCurrentRow(row)
        self._update_status()

    def _del_trigger(self) -> None:
        row = self.trigger_list.currentRow()
        rules = self.model.triggers()
        if row < 0 or row >= len(rules):
            return
        rules.pop(row)
        self.model.mark_dirty()
        self._refresh_triggers()
        self._update_status()

    # ------------------------------------------------------------ 杂项

    def _confirm_reload(self) -> None:
        if self.model.is_dirty() and QMessageBox.question(
                self, "重新载入", "有未保存的修改，确定丢弃并重新载入？") != QMessageBox.Yes:
            return
        self.model.load()
