"""技能组编辑器：一列「技能组」+ 波动门卡片里的「释放顺序 / 循环」。

2026-12-11 拆成两个视图（用户要求「技能组单独开一列」）：

    SkillGroupEditor   「技能组」列（整列独立滚动）
                       组列表 / 新建 / 删除 / 组内键间隔 / 冷却 /
                       整组按住前进方向 / 备注 / 按键序列的增删改排序
    SkillOrderEditor   「波动门」卡片的展开区
                       组间间隔 / 最高优先级 / 开局 BUFF / 输出循环 /
                       条件触发 / 撞墙检测 / 重新载入 / 保存技能组

两边共用**同一个 SkillModel**（同一份 cfg、同一个 dirty、同一个 save）。
绝对不要做成两个各自 load/save 的实例 —— 那样一边保存会把另一边
未保存的改动覆盖掉，这是明确不要的。

改完点「保存技能组」写回 poc/skill_groups.json，下次跑图就生效。
读取和执行仍然在 poc/skill_groups.py 里，这里只是配置的编辑层。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from . import widgets as W
from .theme import C, FONT, FS_BASE, FS_SMALL, FS_TITLE

from .paths import app_root, user_root

WORKSPACE = app_root()
#: 用户命名过的技能图标（文件名 = 技能中文名）。技能组编辑器用它显示图标 + 名字。
SKILL_ICON_DIR = app_root() / "poc" / "assets" / "skillbar_named"


def skill_names() -> list[str]:
    """能识别出来的技能中文名（按文件名，去后缀）。"""
    if not SKILL_ICON_DIR.exists():
        return []
    # Windows 上 *.PNG 和 *.png 会命中同一批文件。只遍历一次，每个技能一个按钮。
    return sorted({p.stem for p in SKILL_ICON_DIR.iterdir()
                   if p.suffix.lower() == ".png" and p.is_file()})


def skill_icon_pixmap(name: str, size: int = 22):
    """按技能名取图标（QPixmap）；没有就返回 None。"""
    from PySide6.QtGui import QPixmap
    for ext in (".PNG", ".png"):
        f = SKILL_ICON_DIR / f"{name}{ext}"
        if f.exists():
            pm = QPixmap(str(f))
            if not pm.isNull():
                return pm.scaled(size, size, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
    return None
CONFIG = user_root() / "poc" / "skill_groups.json"
#: 每个角色一份配置：`poc/skills/<角色名>.json`。运行时 farm_rotate.py 用的就是它，
#: 没有这个文件就退回 CONFIG（通用那份）。
SKILLS_DIR = user_root() / "poc" / "skills"

#: 游戏按键识别的**物理下限**（秒）。封印者用 DirectInput + 扫描码，
#: 按下时长低于 ~30ms 会被直接吃掉（`poc/poc.md` 3.3 实测：0ms/10ms 无效，30ms 起有效）。
#: 所以界面上所有「间隔/等待」都不许低于这个值；这个数**不让用户改**。
MIN_KEY_GAP = 0.03


def per_char_path(name: str) -> Path:
    return SKILLS_DIR / f"{name}.json"

# 复用运行时的键表 / 方向表 / 配置解析，保证两边不会说两套话
sys.path.insert(0, str(WORKSPACE / "poc"))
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


def step_line(index: int, step: dict) -> str:
    key = step.get("key", "?")
    d = step.get("dir")
    head = f"{index + 1:02d}.   [{'↓' if d == 'DOWN' else d}] + {key}" if d \
        else f"{index + 1:02d}.   {key}"
    extras = []
    if step.get("after"):
        extras.append(f"按完后等 {step['after']:g}s")
    return head + ("    · " + "，".join(extras) if extras else "")


# ---------------------------------------------------------------- 纯函数
#
# 这两个函数以前是 SkillGroupEditor 的方法，会把「顺手把缺的字段写回 cfg」
# 混在读取里。拆分后两个视图都要读，所以拿出来做成纯函数，谁都不改配置。


def group_names(cfg: dict) -> list[str]:
    """配置里真正需要编辑/释放的组。

    2026-12-13：用户把通用配置清空、每角色单独配，通用那份里只留一个
    `open_buff: {enabled: false, steps: []}`。这种「禁用且没步骤」的 open_buff
    不算组，否则界面会显示一个空组、保存校验也会报「输出循环是空的」。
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


def problems_of(cfg: dict) -> list[str]:
    """保存前的校验。返回给人看的条目列表，空表示没问题。

    **允许整体为空**：用户 2026-12-13 明确「通用技能组清空，每个角色单独配」。
    所以只有「有内容但写错了」才报错；整个配置一个组都没有时直接放行。
    """
    problems: list[str] = []
    names = group_names(cfg)
    for name in names:
        if name == "open_buff" and not _steps(cfg[name]):
            continue        # 开局 BUFF 可以故意留空（进图不放）
        # 只作「条件触发」用的组（例如 mana）不需要进输出循环，判「组为空」就行
        valid_names = set(skill_names())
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
    # 只有「真正要进输出循环的组」才要求输出循环非空。
    # mana / escape / dodge 这类只作条件触发或保命用的组不算（用户 2026-12-13：
    # 通用配置只留 open_buff + mana，输出循环留空等每角色单独配）。
    _NON_CYCLE = {"open_buff", "form", "mana", "escape", "dodge"}
    cycle_groups = [n for n in names if n not in _NON_CYCLE]
    if cycle_groups and not loop.get("attack_cycle"):
        problems.append("输出循环是空的，刷图时不会放技能")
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
    """`poc/skill_groups.json` 的唯一事实来源。

    两个视图（组 / 释放顺序）拿到的是同一个对象，所以：
      - 哪边改都写进同一份 cfg
      - dirty 是同一个，两边同时显示「● 有未保存的修改」
      - 保存一次两份改动一起落盘
    """

    dirtyChanged = Signal(bool)
    reloaded = Signal()          # 载入 / 组增删 / 开局 BUFF 开关这类结构性变化
    saved = Signal()
    pathChanged = Signal(str)    # 换编辑对象（通用 <-> 某个角色）

    def __init__(self, path: Path | str = CONFIG, parent: QObject | None = None):
        super().__init__(parent)
        self.path = Path(path)
        self.cfg: dict = {"loop": {}}
        self.dirty = False
        self.seeded = False          # True = 这份配置是从通用那份复制来的，还没落过盘
        self.load_error = ""
        self._commit_hooks: list = []
        self.load(silent=True)

    # ---- 载入 / 保存

    def load(self, silent: bool = False) -> None:
        try:
            cfg = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise ValueError("顶层不是对象")
            self.cfg = cfg
            self.load_error = ""
        except Exception as exc:  # noqa: BLE001
            self.cfg = {"loop": {}}
            self.load_error = str(exc)
            if not silent:
                QMessageBox.warning(None, "读取失败", f"{self.path.name}：{exc}")
        self.cfg.setdefault("loop", {})
        self.dirty = False
        self.seeded = False
        self.dirtyChanged.emit(False)
        self.reloaded.emit()

    def switch_to(self, path: Path | str, ask: bool = True,
                  seed_from: Path | str | None = None,
                  parent: QWidget | None = None) -> bool:
        """换编辑对象：通用配置 <-> `poc/skills/<角色名>.json`。

        - 有未保存改动时先问（保存 / 丢弃 / 取消），取消就什么都不换
        - 目标文件还不存在 → 从 `seed_from`（一般是通用那份）复制一份到内存，
          标成 dirty，**保存时才真正建文件**。这样切过去看一眼不会凭空多出文件。
        - 返回 False 表示没换成（用户取消或保存失败）
        """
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
        seed = Path(seed_from) if seed_from else None
        if not path.exists() and seed is not None and seed.exists():
            try:
                cfg = json.loads(seed.read_text(encoding="utf-8"))
                if not isinstance(cfg, dict):
                    raise ValueError("顶层不是对象")
                self.cfg = cfg
                self.cfg.setdefault("loop", {})
                self.load_error = ""
                self.seeded = True
                # 只是切过去看一眼，**不算未保存改动** —— 否则用户光浏览下拉，
                # 关窗口时也会被问「要不要保存」，很烦（截图/无人值守还会卡住）。
                # 真正改了什么才会标脏，保存时才把文件建出来。
                self.dirty = False
                self.dirtyChanged.emit(False)
                self.reloaded.emit()
                self.pathChanged.emit(str(self.path))
                return True
            except Exception:  # noqa: BLE001  复制失败就退回普通载入
                pass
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
                json.dumps(self.cfg, ensure_ascii=False, indent=4) + "\n",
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

    def group_names(self) -> list[str]:
        return group_names(self.cfg)

    def triggers(self) -> list[dict]:
        return triggers_of(self.cfg)

    def _problems(self) -> list[str]:
        return problems_of(self.cfg)

    def save_if_dirty(self) -> bool:
        if not self.dirty:
            return True
        return self.save()


# ---------------------------------------------------------------- 技能选择网格


class SkillPicker(QWidget):
    """技能图标网格：点一个格子选中该技能（图标 + 名字）。"""

    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None, columns: int = 6):
        super().__init__(parent)
        self.current: str = ""
        self._buttons: dict[str, QPushButton] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for i, name in enumerate(skill_names()):
            pm = skill_icon_pixmap(name, 34)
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
    """添加 / 修改一个按键步骤。"""

    def __init__(self, parent: QWidget | None, step: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("按键步骤")
        self.setModal(True)
        self.setMinimumWidth(340)
        self.result_step: dict | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        # ---- 技能图标网格（主用法）
        lay.addWidget(W.label("选技能（按图标 + 名字，位置/按键变了也能找到）",
                              FS_SMALL, C["text_muted"]))
        self.picker = SkillPicker()
        lay.addWidget(self.picker)

        # 回填：选中已有步骤的技能图标（老配置里的纯按键步骤也能显示出来）
        if step and step.get("key"):
            k = str(step["key"])
            if k in skill_names():
                self.picker.select(k)
            else:
                self._legacy_key = k

        form = QFormLayout()
        form.setSpacing(9)

        self.cb_dir = W.ComboBox()
        self.cb_dir.addItem("不按方向", "")
        for d in DIR_KEYS:
            self.cb_dir.addItem(f"按住 {d}", d)
        if step and step.get("dir"):
            idx = self.cb_dir.findData(step["dir"])
            self.cb_dir.setCurrentIndex(max(0, idx))
        form.addRow("按住方向", self.cb_dir)

        self.sp_after = W.DoubleSpinBox()
        self.sp_after.setRange(MIN_KEY_GAP, 5.0)  # 低于 30ms 游戏会吃掉
        self.sp_after.setSingleStep(0.05)
        self.sp_after.setDecimals(2)
        self.sp_after.setSuffix(" 秒")
        self.sp_after.setValue(float(step.get("after", 0) or 0) if step else 0.0)
        form.addRow("按完后等待", self.sp_after)

        lay.addLayout(form)

        hint = W.label("有形态差异的技能才需要按住方向，例如 ↓G 就选 DOWN + G。",
                       FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        lay.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _accept(self) -> None:
        key = self.picker.current or getattr(self, "_legacy_key", "")
        if not key:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "还没选技能",
                "请先在图标网格里点选一个技能。")
            return
        step = {"key": key}
        d = self.cb_dir.currentData()
        if d:
            step["dir"] = d
        after = round(float(self.sp_after.value()), 3)
        if after > 0:
            step["after"] = after
        self.result_step = step
        self.accept()


# ---------------------------------------------------------------- 条件触发对话框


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
        self.sp_threshold.setValue(float(rule.get("threshold", 0.5) or 0.5))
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
            # seeded = 从通用那份复制来的新配置，文件还没建出来
            default = "还没保存过（新配置）" if self.model.seeded else "已是最新"
            self.lbl_status.setText(message or default)
            color = C["text_muted"]
        self.lbl_status.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')


# ---------------------------------------------------------------- 组视图


class SkillGroupEditor(_ModelView):
    """「技能组」列：只放「组」相关的部分。

    组列表 / 新建 / 删除；选中组的组内间隔、冷却、整组按住前进方向、
    备注、按键序列的增删改排序。释放顺序 / 循环在 SkillOrderEditor 里。
    """

    def __init__(self, model: SkillModel | None = None,
                 parent: QWidget | None = None):
        super().__init__(model or SkillModel(), parent)
        self.current: str | None = None
        self._build()
        self.model.add_commit_hook(self._commit_current)
        self._reload_all()

    # ------------------------------------------------------------ 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        root.addWidget(self._build_group_card(), 0)
        root.addWidget(self._build_detail_card(), 1)

        hint = W.label("释放顺序 / 条件触发 / 撞墙检测在「波动门」卡片里改。",
                       FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        root.addWidget(hint)

        # 技能组列**自己的**保存按钮：改完组和技能序列直接在这里保存，
        # 不用跑到「波动门」卡片底下去点（2026-12-14 用户反馈）。
        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self.lbl_status = W.label("", FS_SMALL, C["text_muted"])
        save_row.addWidget(self.lbl_status)
        save_row.addStretch(1)
        btn_reload = QPushButton("重新载入")
        btn_reload.setProperty("class", "ghost")
        btn_reload.clicked.connect(self._confirm_reload)
        save_row.addWidget(btn_reload)
        self.btn_save = QPushButton("保存技能组")
        self.btn_save.setProperty("class", "primary")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setMinimumWidth(110)
        self.btn_save.clicked.connect(self.save)
        save_row.addWidget(self.btn_save)
        root.addLayout(save_row)
        self._update_status()

    def _build_group_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("SideCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(W.label("技能组", FS_BASE, bold=True))
        head.addStretch(1)
        self.lbl_count = W.label("", FS_SMALL, C["text_muted"])
        head.addWidget(self.lbl_count)
        lay.addLayout(head)

        self.group_list = QListWidget()
        self.group_list.setFixedHeight(282)     # 8 个组一屏放完，不用滚
        self.group_list.currentItemChanged.connect(self._on_group_changed)
        lay.addWidget(self.group_list)

        row = QHBoxLayout()
        row.setSpacing(6)
        btn_new = QPushButton("＋ 新建")
        btn_new.setFixedHeight(28)
        btn_new.clicked.connect(self._new_group)
        row.addWidget(btn_new, 1)
        self.btn_del = QPushButton("删除")
        self.btn_del.setFixedHeight(28)
        self.btn_del.clicked.connect(self._del_group)
        row.addWidget(self.btn_del, 1)
        lay.addLayout(row)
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

        # 用户 2026-12-14：组内间隔/冷却/按住方向/备注全部去掉，固定用
        # 「间隙走配置默认值、自动按住前进方向」—— 别再让用户调这些。
        lay.addWidget(W.label("技能序列（从上到下依次释放）", FS_SMALL, C["text_muted"]))

        self.step_list = QListWidget()
        self.step_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.step_list.setMinimumHeight(160)
        self.step_list.itemDoubleClicked.connect(lambda _i: self._edit_step())
        lay.addWidget(self.step_list, 1)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        for text, slot in (("＋ 添加按键", self._add_step),
                           ("编辑", self._edit_step),
                           ("删除", self._del_step),
                           ("↑ 上移", lambda: self._move_step(-1)),
                           ("↓ 下移", lambda: self._move_step(1))):
            btn = QPushButton(text)
            btn.setFixedHeight(28)
            btn.clicked.connect(slot)
            btns.addWidget(btn)
        btns.addStretch(1)
        lay.addLayout(btns)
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
        self._update_status()

    def _refresh_groups(self, keep: str | None = None) -> None:
        prev_suspend = self._suspend
        self._suspend = True
        self.group_list.clear()
        names = sorted(self.model.group_names(), key=sort_key)
        for name in names:
            g = self.cfg[name]
            # 用户 2026-12-12：列表里统一只显示组名本身（不再拼「位移 · move1」），
            # 中文角色名降级成悬停提示，和备注一起显示。
            # 也**不再加「（已关）」**——开局 BUFF 现在可以选别的组，
            # 这个标记挂在 open_buff 上会误导（用户明确说容易引起歧义）。
            text = name
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, name)
            note = (g.get("note") or "").strip()
            role = role_of(name)
            item.setToolTip(f"{role}\n{note}" if note else role)
            self.group_list.addItem(item)
        self.lbl_count.setText(f"{len(names)} 组")
        self._suspend = prev_suspend

        target = keep or (names[0] if names else None)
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
        if not self.current:
            return
        for i, st in enumerate(_steps(self.cfg[self.current])):
            text = step_line(i, st)
            item = QListWidgetItem(text)
            # 技能名步骤（中文）带图标：让用户一眼看出是哪个技能。
            key = str(st.get("key") or "")
            pm = skill_icon_pixmap(key, 22) if key else None
            if pm is not None:
                from PySide6.QtGui import QIcon
                item.setIcon(QIcon(pm))
            item.setData(Qt.UserRole, dict(st))
            self.step_list.addItem(item)

    def _on_model_reloaded(self) -> None:
        # 外部改了文件 / 组增删后要连「选中组」的详情一起重铺；
        # 先把 current 清掉，否则 _on_group_changed 会因为同名直接返回，
        # 详情面板就一直是旧值。
        keep = self.current
        self.current = None
        self._reload_all(keep=keep)

    # ------------------------------------------------------------ 组的增删

    def _new_group(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "新建技能组", "组名（英文，例如 burst）：")
        if not ok:
            return
        name = name.strip()
        if not name:
            return
        if name.startswith("_"):
            QMessageBox.warning(self, "名字不合法", "组名不能以下划线开头（那是说明字段）")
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
        if is_open_buff(name):
            QMessageBox.information(self, "不能删", "开局 BUFF 组是进图流程的一部分，不能删。\n"
                                                   "不想用的话把「进图后自动释放」关掉就行。")
            return
        if QMessageBox.question(self, "删除技能组", f"确定删除「{name}」？") != QMessageBox.Yes:
            return
        self.cfg.pop(name, None)
        loop = self.cfg.setdefault("loop", {})
        for field in ("attack_cycle", "move_cycle"):
            if isinstance(loop.get(field), list):
                loop[field] = [x for x in loop[field] if x != name]
        # 引用这个组的触发规则一起清掉，免得留下死规则
        rules = self.cfg.get("triggers")
        if isinstance(rules, list):
            self.cfg["triggers"] = [r for r in rules
                                    if not isinstance(r, dict) or r.get("group") != name]
        self.current = None
        self.model.mark_dirty()
        self._reload_all()
        self.model.notify_structure()
        self._update_status(f"已删除 {name}")

    # ------------------------------------------------------------ 步骤

    def _add_step(self) -> None:
        if not self.current:
            return
        dlg = StepDialog(self)
        if dlg.exec() != QDialog.Accepted or dlg.result_step is None:
            return
        steps = _steps(self.cfg[self.current])
        steps.append(dlg.result_step)
        self.cfg[self.current]["steps"] = steps
        self.cfg[self.current].pop("keys", None)
        self.model.mark_dirty()
        self._refresh_steps()
        self._update_status()

    def _edit_step(self) -> None:
        if not self.current:
            return
        row = self.step_list.currentRow()
        if row < 0:
            return
        steps = _steps(self.cfg[self.current])
        dlg = StepDialog(self, steps[row])
        if dlg.exec() != QDialog.Accepted or dlg.result_step is None:
            return
        steps[row] = dlg.result_step
        self.cfg[self.current]["steps"] = steps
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
        steps[row], steps[j] = steps[j], steps[row]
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
    """「波动门」卡片里的「释放顺序 / 循环」部分。

    组与组之间的间隔、最高优先级、开局 BUFF 开关 + 放哪个组、输出循环列表、
    条件触发、撞墙检测，以及底部的「重新载入 / 保存技能组」。

    它和 SkillGroupEditor 共用同一个 SkillModel，所以保存一次两边一起落盘。
    """

    def __init__(self, model: SkillModel | None = None,
                 parent: QWidget | None = None):
        super().__init__(model or SkillModel(), parent)
        self._build()
        self.model.add_commit_hook(self._commit_order)
        self._refresh_all()

    # ------------------------------------------------------------ 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        # 标题由外层的折叠头负责（2026-12-12 用户要求「释放顺序也加折叠头」），
        # 这里只留右上的「组与组之间停」，避免标题重复。
        head.addStretch(1)
        head.addWidget(W.label("组与组之间停", FS_SMALL, C["text_muted"]))
        self.sp_group_gap = W.DoubleSpinBox()
        # 游戏按键识别有下限（30ms），间隔再小会被吃掉，所以下限写死
        self.sp_group_gap.setRange(MIN_KEY_GAP, 5.0)
        self.sp_group_gap.setSingleStep(0.05)
        self.sp_group_gap.setDecimals(2)
        self.sp_group_gap.setSuffix(" 秒")
        self.sp_group_gap.setFixedWidth(92)
        self.sp_group_gap.setToolTip(f"最小 {MIN_KEY_GAP * 1000:.0f} 毫秒"
                                     f"（游戏识别下限，再小会被吃掉）")
        self.sp_group_gap.valueChanged.connect(self._on_group_gap)
        head.addWidget(self.sp_group_gap)
        root.addLayout(head)

        self._build_priority_rows(root)
        self.attack_list = self._build_order_row(root, "输出循环")
        self._build_trigger_row(root)
        self._build_buff_row(root)

        hint = W.label("优先级：最高优先级 → 条件触发 → 输出循环。"
                       "输出循环可以拖动排序；最高优先级适合放位移技能，按间隔放，不用看 CD。",
                       FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        root.addWidget(hint)

        root.addWidget(self._build_stuck_card(), 0)
        root.addLayout(self._build_bottom())

    def _build_priority_rows(self, parent_lay) -> None:
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("最高优先级", FS_SMALL, C["text_muted"])
        name.setFixedWidth(64)
        row.addWidget(name)

        self.cb_priority = W.ComboBox()
        self.cb_priority.setFixedHeight(28)
        self.cb_priority.setMinimumWidth(130)
        self.cb_priority.currentIndexChanged.connect(self._on_priority_changed)
        row.addWidget(self.cb_priority, 1)
        parent_lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        spacer = W.label("", FS_SMALL, C["text_muted"])
        spacer.setFixedWidth(64)
        row2.addWidget(spacer)
        row2.addWidget(W.label("每", FS_SMALL, C["text_muted"]))
        self.sp_priority = W.DoubleSpinBox()
        self.sp_priority.setRange(0.2, 120.0)
        self.sp_priority.setSingleStep(0.1)
        self.sp_priority.setDecimals(1)
        self.sp_priority.setSuffix(" 秒")
        self.sp_priority.setFixedWidth(92)
        self.sp_priority.setToolTip("按位移技能的 CD 来设，到点就放")
        self.sp_priority.valueChanged.connect(self._on_priority_changed)
        row2.addWidget(self.sp_priority)

        self.chk_priority = QCheckBox("启用")
        self.chk_priority.setToolTip("勾上后这一组会抢在一切之前，按上面的间隔释放")
        self.chk_priority.toggled.connect(self._on_priority_changed)
        row2.addWidget(self.chk_priority)
        row2.addStretch(1)
        parent_lay.addLayout(row2)

    def _build_buff_row(self, parent_lay) -> None:
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("开局 BUFF", FS_SMALL, C["text_muted"])
        name.setFixedWidth(64)
        row.addWidget(name)

        self.chk_buff = QCheckBox("进图后自动释放一次")
        self.chk_buff.setToolTip("取消勾选后进副本不会自动放这个组")
        self.chk_buff.toggled.connect(self._on_buff_toggled)
        row.addWidget(self.chk_buff)

        # 2026-12-12 用户要求：进图后放哪个组要能自己挑，不再写死 open_buff。
        # 「万一有用户进图不想释放这个 buff、想放别的技能呢」——
        # 复选框管「开不开」，这个下拉管「放哪个组」。
        self.cb_buff = W.ComboBox()
        self.cb_buff.setFixedHeight(28)
        self.cb_buff.setMinimumWidth(120)
        self.cb_buff.setToolTip("进图后自动释放这一组（开关关掉时不能选）")
        self.cb_buff.currentIndexChanged.connect(self._on_buff_group_changed)
        row.addWidget(self.cb_buff, 1)

        self.lbl_buff_group = W.label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.lbl_buff_group)
        parent_lay.addLayout(row)

    def _build_order_row(self, parent_lay, title: str):
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label(title, FS_SMALL, C["text_muted"])
        name.setFixedWidth(64)
        row.addWidget(name)

        lst = QListWidget()
        lst.setFixedHeight(46)
        lst.setSelectionMode(QAbstractItemView.SingleSelection)
        lst.setFlow(QListWidget.LeftToRight)
        lst.setWrapping(False)
        lst.setResizeMode(QListWidget.Fixed)
        lst.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 直接拖着改顺序（用户 2026-12-09 要的）
        lst.setDragDropMode(QAbstractItemView.InternalMove)
        lst.setDefaultDropAction(Qt.MoveAction)
        lst.model().rowsMoved.connect(lambda *a, l=lst: self._order_sync(l))
        row.addWidget(lst, 1)

        for text, slot in (("↑", lambda _c=False, l=lst: self._order_move(l, -1)),
                           ("↓", lambda _c=False, l=lst: self._order_move(l, 1)),
                           ("×", lambda _c=False, l=lst: self._order_remove(l)),
                           ("＋", lambda _c=False, l=lst: self._order_add(l))):
            btn = QPushButton(text)
            btn.setProperty("class", "mini")
            btn.setFixedSize(28, 26)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            row.addWidget(btn)

        parent_lay.addLayout(row)
        return lst

    def _build_trigger_row(self, parent_lay):
        row = QHBoxLayout()
        row.setSpacing(6)
        name = W.label("条件触发", FS_SMALL, C["text_muted"])
        name.setFixedWidth(64)
        row.addWidget(name)

        self.trigger_list = QListWidget()
        self.trigger_list.setFixedHeight(72)
        self.trigger_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.trigger_list.itemDoubleClicked.connect(lambda _i: self._edit_trigger())
        row.addWidget(self.trigger_list, 1)

        for text, slot, tip in (
                ("＋", self._add_trigger, "新建一条触发规则"),
                ("改", self._edit_trigger, "编辑选中的规则"),
                ("×", self._del_trigger, "删除选中的规则")):
            btn = QPushButton(text)
            btn.setProperty("class", "mini")
            btn.setFixedSize(28, 26)
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            row.addWidget(btn)

        parent_lay.addLayout(row)

    def _build_stuck_card(self) -> QWidget:
        """撞墙检测：**写死常开**，不给开关。

        2026-12-11 用户：阈值/窗口/确认次数全收进代码默认值（`poc/stuck_detect.py`）。
        2026-12-12 用户：**「不开不开不行」** —— 卡墙了不换向就会一直怼墙，
        所以开关也去掉，运行时永远启用。想看实际读数就勾波动门里的「打印卡墙读数」。
        """
        card = QFrame()
        card.setObjectName("SideCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(W.label("撞墙检测", FS_BASE, bold=True))
        head.addStretch(1)
        head.addWidget(W.label("始终启用", FS_SMALL, C["text_muted"]))
        lay.addLayout(head)

        hint = W.label(
            "卡住了会自动换个方向继续跑。判断方式是「画面变化是不是明显比最近几轮慢」——"
            "会自动适应当前的画质和场景，不用调参数。想看实际数值就在波动门里勾"
            "「打印卡墙读数」。",
            FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        lay.addWidget(hint)
        return card

    def _build_bottom(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.lbl_status = W.label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.lbl_status)
        row.addStretch(1)

        btn_reload = QPushButton("重新载入")
        btn_reload.setProperty("class", "ghost")
        btn_reload.clicked.connect(self._confirm_reload)
        row.addWidget(btn_reload)

        self.btn_save = QPushButton("保存技能组")
        self.btn_save.setProperty("class", "primary")
        self.btn_save.setFixedHeight(36)
        self.btn_save.setMinimumWidth(120)
        self.btn_save.clicked.connect(self.save)
        row.addWidget(self.btn_save)
        self._update_status()
        return row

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
        self._fill_order(self.attack_list, loop.get("attack_cycle", []) or [])
        self.sp_group_gap.setValue(float(loop.get("group_gap", 0.0) or 0.0))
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
            self.cb_priority.addItem(g, g)
        idx = self.cb_priority.findData(prio.get("group", "") or "")
        self.cb_priority.setCurrentIndex(max(0, idx))
        try:
            interval = float(prio.get("interval", 2.0) or 2.0)
        except (TypeError, ValueError):
            interval = 2.0
        self.sp_priority.setValue(max(0.2, interval))
        self.chk_priority.setChecked(bool(prio.get("enabled", False)))
        self._suspend = prev_suspend

    def _on_priority_changed(self, *_a) -> None:
        if self._suspend:
            return
        loop = self.cfg.setdefault("loop", {})
        loop["priority"] = {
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
            return bool(sec.get("enabled", True))
        name = self._open_buff_name()      # 连 open_buff 段都没有的老配置
        return bool(self.cfg[name].get("enabled", True)) if name else True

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
                self.cb_buff.addItem(n, n)
            if target:
                self.cb_buff.setCurrentIndex(max(0, self.cb_buff.findData(target)))
            self.chk_buff.setEnabled(bool(names))
            self.chk_buff.setChecked(on)
            # 开关关着就别让人改「放哪个组」了（用户明确要求的联动）
            self.cb_buff.setEnabled(on)
            self.lbl_buff_group.setText("" if names else "（没有技能组）")
        finally:
            self._suspend = prev_suspend

    def _on_buff_toggled(self, value: bool) -> None:
        if self._suspend:
            return
        self._buff_section()["enabled"] = bool(value)
        self.cb_buff.setEnabled(bool(value) and self.cb_buff.count() > 0)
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
        self._buff_section()["group"] = name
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

    # ---- 组间间隔

    def _on_group_gap(self, value) -> None:
        if self._suspend:
            return
        loop = self.cfg.setdefault("loop", {})
        loop["group_gap"] = round(float(value), 3)
        self.model.mark_dirty()
        self._update_status()

    def _commit_order(self) -> None:
        if self._suspend:
            return
        loop = self.cfg.setdefault("loop", {})
        loop["group_gap"] = round(float(self.sp_group_gap.value()), 3)

    # ---- 输出循环

    def _fill_order(self, lst: QListWidget, names) -> None:
        lst.clear()
        for n in names:
            item = QListWidgetItem(n)
            item.setData(Qt.UserRole, n)
            lst.addItem(item)

    def _order_sync(self, lst: QListWidget) -> None:
        names = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]
        self.cfg.setdefault("loop", {})["attack_cycle"] = names
        self.model.mark_dirty()
        self._update_status()

    def _order_add(self, lst: QListWidget) -> None:
        used = {lst.item(i).data(Qt.UserRole) for i in range(lst.count())}
        menu = QMenu(self)
        added = False
        for name in sorted(self.model.group_names(), key=sort_key):
            if name in used:
                continue
            act = menu.addAction(name)
            act.setToolTip(role_of(name))
            act.triggered.connect(lambda _c=False, n=name: self._order_append(lst, n))
            added = True
        if not added:
            menu.addAction("所有组都已经在列表里了").setEnabled(False)
        menu.exec(self.mapToGlobal(self.rect().center()))

    def _order_append(self, lst: QListWidget, name: str) -> None:
        item = QListWidgetItem(name)
        item.setData(Qt.UserRole, name)
        lst.addItem(item)
        self._order_sync(lst)

    def _order_remove(self, lst: QListWidget) -> None:
        row = lst.currentRow()
        if row < 0:
            return
        lst.takeItem(row)
        self._order_sync(lst)

    def _order_move(self, lst: QListWidget, delta: int) -> None:
        row = lst.currentRow()
        j = row + delta
        if row < 0 or not (0 <= j < lst.count()):
            return
        item = lst.takeItem(row)
        lst.insertItem(j, item)
        lst.setCurrentRow(j)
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
        return f"{index:02d}.  {body}{mark}"

    def _refresh_triggers(self) -> None:
        if not hasattr(self, "trigger_list"):
            return
        prev = self._suspend
        self._suspend = True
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
