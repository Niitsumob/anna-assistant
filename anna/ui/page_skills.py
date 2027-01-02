"""「技能」页：左边选角色；右边编这个角色的技能组、什么时候放哪一组、每个技能放得多快。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from anna.combat import presets
from anna.combat.strong import AFTER_HIGH, AFTER_LOW
from anna.config import settings, share
from anna.config.files import Home
from anna.platform.keys import VK
from anna.dungeon import DUNGEONS, own_plans
from anna.catalog import FIRST
from anna.ui import skill_names, tiles
from anna.ui.model import MAIN, SkillModel
from anna.ui.page_run import portrait
from anna.ui.widgets import Button, Card, Choice, Column, Decimal, Field, Flow, Number, Segments, Switch, label, rule, set_tone
from anna.vision.hud import TRIGGER_KINDS
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import COMMON, CURRENT_PET, PETS, icons, ultimate

ARROWS = {"UP": "↑", "DOWN": "↓"}
SPEED_NAMES = ("最快", "快", "中", "慢", "最慢")


def step_marks(cfg: dict, step: dict) -> dict:
    """一个步骤的图块上写什么：下面是出手后等多久，右上角是次数和方向，左上角是长按多久。"""
    count, hold = presets.casts(step), presets.hold_seconds(step)
    return {"note": f"{presets.delay(cfg, step):g} 秒", "badge": (f"×{count}" if count > 1 else "") + ARROWS.get(step.get("dir", ""), ""),
            "hold": f"按 {hold:g}" if hold else ""}


class RoleList(QListWidget):
    """左边的角色清单。没配置过的颜色淡一些。"""

    def __init__(self, home: Home):
        super().__init__()
        self._home = home
        self.setIconSize(QSize(32, 32))
        self.setFixedWidth(168)
        self.setAccessibleName("角色")
        for name in CLASS_BY_NAME:
            picture = QIcon(portrait(name, 32))
            picture.addPixmap(portrait(name, 32), QIcon.Mode.Selected)      # 选中时头像不变色
            item = QListWidgetItem(picture, name)
            item.setSizeHint(QSize(150, 42))
            self.addItem(item)
        self.refresh()

    def refresh(self) -> None:
        for row in range(self.count()):
            item = self.item(row)
            done = self._home.role(item.text()).is_file()
            item.setForeground(self.palette().text() if done else self.palette().placeholderText())
            item.setToolTip(f"{item.text()}，{'已配置' if done else '还没配置'}")

    def theme_changed(self) -> None:
        self.refresh()

    def choose(self, name: str) -> None:
        self.blockSignals(True)
        self.setCurrentRow(list(CLASS_BY_NAME).index(name))
        self.blockSignals(False)


class StepPanel(QWidget):
    """选中的那一步的设置。改了马上生效，不用确定。"""

    changed = Signal()
    removed = Signal()

    def __init__(self, model: SkillModel):
        super().__init__()
        self._model = model
        self._step: dict | None = None
        self._loading = False
        self.setFixedWidth(250)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(9)
        self._name = label("", 14, bold=True, wrap=True)
        column.addWidget(self._name)
        self._casts = Number(1, presets.MAX_CASTS, "次")
        self._casts.valueChanged.connect(self._save)
        column.addWidget(Field("连着按", self._casts))
        self._long = Switch(tip="长按")
        self._long.toggled.connect(self._save)
        column.addWidget(Field("长按", self._long))
        self._hold = Decimal(0.1, 10, 0.1, 2)
        self._hold.valueChanged.connect(self._save)
        self._hold_row = Field("按住多久", self._hold)
        column.addWidget(self._hold_row)
        self._dir = Segments([("", "不按"), ("UP", "↑"), ("DOWN", "↓")])
        self._dir.chosen.connect(lambda _value: self._save())
        column.addWidget(Field("按住方向", self._dir))
        column.addWidget(label("左右由追怪决定。只有要靠上下改变形态的技能才要设。", 12, tone="muted", wrap=True))
        column.addStretch(1)
        self._delete = Button("去掉这一步", self.removed.emit, kind="quiet", picture="trash")
        column.addWidget(self._delete)
        self.show_step(None)

    def show_step(self, step: dict | None) -> None:
        self._loading = True
        self._step = step
        for child in self.findChildren(QWidget):
            child.setEnabled(step is not None)
        if step is None:
            self._name.setText("点上面的一步来设置它")
        else:
            self._name.setText(skill_names.name(step["key"]))
            self._casts.setValue(presets.casts(step))
            hold = presets.hold_seconds(step)
            self._long.setChecked(bool(hold))
            self._hold.setValue(hold or 0.5)
            self._dir.set_value(step.get("dir", ""))
        self._hold_row.setVisible(self._long.isChecked())
        self._loading = False

    def _save(self, *_args) -> None:
        if self._loading or self._step is None:
            return
        self._hold_row.setVisible(self._long.isChecked())
        for key, value in (("casts", self._casts.value() if self._casts.value() > 1 else None),
                           ("hold_seconds", round(self._hold.value(), 2) if self._long.isChecked() else None), ("dir", self._dir.value() or None)):
            if value is None:
                self._step.pop(key, None)
            else:
                self._step[key] = value
        self.changed.emit()


class GroupsTab(QWidget):
    """编技能组：选一个组，把技能按次序排进去。"""

    def __init__(self, model: SkillModel):
        super().__init__()
        self.model = model
        self.group = ""
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)

        groups = Card("技能组", note="一组里的技能按次序连着放")
        for picture, tip, slot in (("plus", "新建一组", self.new), ("edit", "改名", self.rename), ("trash", "删掉这一组", self.delete)):
            groups.head.addWidget(Button(clicked=slot, kind="quiet", picture=picture, tip=tip))
        self._strip = QWidget()
        self._chips = Flow(6)
        self._strip.setLayout(self._chips)
        groups.body.addWidget(self._strip)
        column.addWidget(groups)

        steps = Card()
        row = QHBoxLayout()
        row.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(6)
        self._title = label("", 14, bold=True)
        left.addWidget(self._title)
        left.addWidget(label("拖动换次序，从下面拖进来插到中间，右键能删", 12, tone="muted"))
        self._steps = tiles.Tiles(take=True)
        self._steps.setMinimumHeight(156)
        self._steps.setAccessibleName("这一组的步骤")
        self._steps.moved.connect(self._move)
        self._steps.inserted.connect(self.insert)
        self._steps.currentRowChanged.connect(self._select)
        self._steps.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._steps.customContextMenuRequested.connect(self._menu)
        left.addWidget(self._steps, 1)
        row.addLayout(left, 1)
        self._panel = StepPanel(model)
        self._panel.changed.connect(self._step_changed)
        self._panel.removed.connect(self.remove)
        row.addWidget(self._panel)
        steps.body.addLayout(row)
        steps.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)      # 窗口矮的时候压缩下面的图标库，不压这里
        column.addWidget(steps)

        catalog = Card()
        self._kind = Segments([("skills", "角色技能"), ("common", "宠物和装备")])
        self._kind.chosen.connect(lambda _kind: self._fill_catalog())
        self._hint = label("点一下加到最后，或者拖到上面", 12, tone="muted")
        catalog.head.addWidget(self._kind)
        catalog.head.addWidget(self._hint, 1)
        catalog.body.addLayout(catalog.head)
        self._catalog = tiles.Tiles(note=False)
        self._catalog.setAccessibleName("能用的技能")
        self._catalog.itemClicked.connect(lambda item: self.insert(item.data(tiles.KEY), len(self.model.steps(self.group))))
        self._catalog.setMinimumHeight(62)
        catalog.body.addWidget(self._catalog, 1)
        column.addWidget(catalog, 1)
        model.reloaded.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------ 重画
    def refresh(self) -> None:
        names = self.model.groups()
        if self.group not in names:
            self.group = names[0] if names else ""
        self._chips.clear()
        for name in names:
            chip = Button(name, lambda name=name: self.show_group(name), checkable=True)
            chip.setAutoExclusive(True)
            chip.setChecked(name == self.group)
            key = self.model.first_skill(name)
            if key in self.model.icons:
                chip.setIcon(tiles.picture(str(self.model.icons[key]), 22))
                chip.setIconSize(QSize(22, 22))
            chip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            chip.customContextMenuRequested.connect(lambda at, name=name, chip=chip: self._group_menu(name, chip.mapToGlobal(at)))
            self._chips.addWidget(chip)
        if not names:
            self._chips.addWidget(label("还没有技能组。点右边的加号新建一组，或者导入别人的预设。", tone="muted"))
        self._strip.updateGeometry()
        self._fill_steps()
        self._fill_catalog()

    def show_group(self, name: str) -> None:
        self.group = name
        self._fill_steps()

    def _fill_steps(self, select: int = -1) -> None:
        self._title.setText(self.group or "先新建或选一组")
        self._steps.blockSignals(True)
        self._steps.clear()
        icons = self.model.icons
        for step in self.model.steps(self.group) if self.group else []:
            self._steps.add(step["key"], icons.get(step["key"]), name=skill_names.name(step["key"]), **step_marks(self.model.cfg, step))
        self._steps.setCurrentRow(select)
        self._steps.blockSignals(False)
        self._select(select)

    def _fill_catalog(self) -> None:
        self._catalog.clear()
        common = self._kind.value() == "common"
        for key, path in self.model.icons.items():
            # 宠物只给「当前宠物」一个：进图时自动认带的是哪一只
            if (key in COMMON) == common and (key not in PETS or key == CURRENT_PET):
                self._catalog.add(key, path, name=skill_names.name(key))
        self._hint.setText("当前宠物只要加一次，进图时自动认出带的是哪一只" if common else "点一下加到最后，或者拖到上面")

    # ------------------------------------------------------------ 步骤
    def _select(self, row: int) -> None:
        steps = self.model.steps(self.group) if self.group else []
        self._panel.show_step(steps[row] if 0 <= row < len(steps) else None)
        self._editing = steps

    def _step_changed(self) -> None:
        row = self._steps.currentRow()
        self.model.set_steps(self.group, self._editing)
        marks = step_marks(self.model.cfg, self._editing[row])
        for role, name in ((tiles.NOTE, "note"), (tiles.BADGE, "badge"), (tiles.HOLD, "hold")):
            self._steps.item(row).setData(role, marks[name])

    def _change(self, steps: list[dict], select: int) -> None:
        first = self.model.first_skill(self.group)
        self.model.set_steps(self.group, steps)
        if self.model.first_skill(self.group) != first:
            self.refresh()                  # 组的图标是它的第一个技能
        self._fill_steps(select)

    def insert(self, key: str, row: int) -> None:
        if self.group and key in self.model.icons:
            steps = self.model.steps(self.group)
            steps.insert(row, {"key": key})
            self._change(steps, row)

    def _move(self, old: int, new: int) -> None:
        steps = self.model.steps(self.group)
        steps.insert(new, steps.pop(old))
        self._change(steps, new)

    def remove(self) -> None:
        row, steps = self._steps.currentRow(), self.model.steps(self.group)
        if 0 <= row < len(steps):
            steps.pop(row)
            self._change(steps, min(row, len(steps) - 1))

    def _menu(self, at) -> None:
        item = self._steps.itemAt(at)
        if item is None:
            return
        row = self._steps.row(item)
        self._steps.setCurrentRow(row)
        menu = QMenu(self)
        if row > 0:
            menu.addAction("往前挪", lambda: self._move(row, row - 1))
        if row < self._steps.count() - 1:
            menu.addAction("往后挪", lambda: self._move(row, row + 1))
        menu.addAction("再加一个一样的", lambda: self._copy(row))
        menu.addSeparator()
        menu.addAction("去掉这一步", self.remove)
        menu.exec(self._steps.viewport().mapToGlobal(at))

    def _copy(self, row: int) -> None:
        steps = self.model.steps(self.group)
        steps.insert(row + 1, dict(steps[row]))
        self._change(steps, row + 1)

    # ------------------------------------------------------------ 组
    def _ask(self, title: str, text: str = "") -> str | None:
        name, accepted = QInputDialog.getText(self, title, "组名", text=text)
        return name if accepted else None

    def _try(self, change) -> bool:
        try:
            change()
            return True
        except ValueError as error:
            QMessageBox.warning(self, "名字不能用", str(error))
            return False

    def new(self) -> None:
        name = self._ask("新建技能组")
        if name is not None and self._try(lambda: self.model.add_group(name)):
            self.group = name.strip()
            self.refresh()

    def rename(self) -> None:
        name = self._ask("改名", self.group) if self.group else None
        if name is not None and self._try(lambda: self.model.rename_group(self.group, name)):
            self.group = name.strip()
            self.refresh()

    def delete(self) -> None:
        if self.group and QMessageBox.question(self, "删掉技能组", f"删掉「{self.group}」？输出循环、条件触发里用到它的地方也会一起去掉。") \
                == QMessageBox.StandardButton.Yes:
            self.model.delete_group(self.group)
            self.refresh()

    def _group_menu(self, name: str, at) -> None:
        menu = QMenu(self)
        menu.addAction("复制一份", lambda: self._copy_group(name))
        menu.addAction("改名", lambda: (self.show_group(name), self.rename()))
        menu.addSeparator()
        menu.addAction("删掉", lambda: (self.show_group(name), self.delete()))
        menu.exec(at)

    def _copy_group(self, name: str) -> None:
        self.group = self.model.copy_group(name)
        self.refresh()


class RuleRow(QWidget):
    """一条条件触发：血或蓝低于多少时放哪一组。"""

    changed = Signal()
    removed = Signal()

    def __init__(self, rule_: dict, fill_groups):
        super().__init__()
        self._rule = rule_
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._on = Switch(rule_.get("enabled", True), tip="用不用这一条")
        row.addWidget(self._on)
        self._kind = Choice()
        for kind, text in TRIGGER_KINDS.items():
            self._kind.addItem(text.removesuffix("阈值"), kind)
        self._kind.setCurrentIndex(max(0, self._kind.findData(rule_.get("when"))))
        row.addWidget(self._kind)
        self._percent = Number(0, 100, "%")
        self._percent.setValue(round(float(rule_.get("threshold", 0.5)) * 100))
        row.addWidget(self._percent)
        row.addWidget(label("时放", tone="2"))
        self._group = Choice()
        fill_groups(self._group, rule_.get("group"))
        row.addWidget(self._group, 1)
        row.addWidget(Button(clicked=self.removed.emit, kind="quiet", picture="close", tip="去掉这一条"))
        self._on.toggled.connect(self._save)
        self._kind.currentIndexChanged.connect(self._save)
        self._percent.valueChanged.connect(self._save)
        self._group.currentIndexChanged.connect(self._save)

    def _save(self, *_args) -> None:
        self._rule.update(enabled=self._on.isChecked(), when=self._kind.currentData(), threshold=self._percent.value() / 100,
                          group=self._group.currentData() or "")
        self.changed.emit()


class PlanTab(QWidget):
    """什么时候放哪一组：开局、最优先、输出循环、条件触发。每个副本可以有自己的一套，在最上面切换。

    密室、储物舱这些没有自己的一套，切过去是选沿用哪个副本的（用户 2026-12-31：以前放在任务卡片里，太挤）。那是任务的选项，不跟角色走，
    选了马上存。`options` 是所有任务的选项，直接改。
    """

    borrowed = Signal()             # 换了沿用哪个副本的

    def __init__(self, model: SkillModel, options: dict):
        super().__init__()
        self.model, self.options = model, options
        self.showing = model.dungeon            # 上面选着哪个副本
        self._loading = False
        self._before: list[QWidget] = []        # 五大里终结技前面的那几个，巴力不放
        self._fixed: list[tuple] = []           # 五大里固定的几个：(图, 名字, 图标文件或 None)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label("哪个副本", tone="2"))
        self.dungeons = Segments([(key, entry.brief) for key, entry in DUNGEONS.items()], model.dungeon)
        self.dungeons.chosen.connect(self.show_dungeon)
        top.addWidget(self.dungeons)
        self._whose = label("", 12, tone="muted", wrap=True)
        top.addWidget(self._whose, 1)
        self._forget = Button("改回和波动门一样", self._forget_plan, kind="quiet", picture="refresh")
        top.addWidget(self._forget)
        page.addLayout(top)
        self._borrow = Card("释放策略", note="所有角色通用，选了马上生效")
        self.source = Segments([(key, DUNGEONS[key].brief) for key in own_plans()])
        self.source.chosen.connect(self._borrow_from)
        self._borrow.body.addWidget(Field("沿用哪个副本的", self.source, "用那个副本编好的释放策略。那边没有单独编过的，就照波动门的"))
        self._borrow.body.addWidget(Field("怎么放", Button("去看那一套", lambda: self.show_dungeon(self.source.value()), picture="skills"), "要改输出循环、开局这些，到上面选中的那个副本里改"))
        page.addWidget(self._borrow)
        self._blank = QWidget()                 # 下面空着的时候把上面那张卡片顶住
        page.addWidget(self._blank, 1)
        scroll = self._scroll = Column(12, (0, 0, 6, 0))
        page.addWidget(scroll, 1)

        strike = self._strike = Card("自动强普", note="银河专用，所有副本都管用")
        self._strong = Switch(tip="自动强普")
        self._strong.setAccessibleName("自动强普")
        self._strong.toggled.connect(self._save_strong)
        strike.body.addWidget(Field("两颗星亮了就打强普", self._strong,
                                    "认画面上的月亮和星星，两颗星都亮了就按方向键加普通攻击，把星星清掉。指示器拖到哪都行，别拖到会被挡住的地方。"
                                    "要先在「设置」页填好普通攻击键"))
        self._after_on, self._after = Switch(tip="打完等一会儿"), Decimal(AFTER_LOW, AFTER_HIGH, 0.1, 1)
        self._after.setAccessibleName("打完等几秒")
        self._after_on.toggled.connect(self._save_after)
        self._after.valueChanged.connect(self._save_after)
        both = QWidget()
        row = QHBoxLayout(both)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self._after)
        row.addWidget(self._after_on)
        self._after_row = Field("打完等一会儿再放技能", both, "给强普留出后摇，免得被后面的技能打断。还是会断就调大，觉得停太久就调小")
        self._after_on.setAccessibleName("打完等一会儿再放技能")
        strike.body.addWidget(self._after_row)
        scroll.body.addWidget(strike)

        five = self._five = Card("开局五大", note="姐妹本一开场放，狐狸本等最终 boss 出来再放，巴力只放终结技，在「运行」页选好的阶段放。终结技在另一栏也会自己翻过去放")
        row = QHBoxLayout()
        row.setSpacing(6)
        for name, path in ((FIRST[0], None), (FIRST[1], None), ("宠物技能", COMMON[CURRENT_PET])):
            picture = label("")
            picture.setFixedSize(32, 32)
            picture.setToolTip(f"{name}，固定的，不能换")
            arrow = label("→", tone="muted")
            row.addWidget(picture)
            row.addWidget(arrow)
            self._fixed.append((picture, name, path))
            self._before += [picture, arrow]
        self._ultimate = Button("", self._choose_ultimate)
        self._ultimate.setIconSize(QSize(28, 28))
        self._ultimate.setAccessibleName("终结技用哪个图标")
        self._ultimate.setToolTip("点一下换终结技的图标")
        row.addWidget(self._ultimate)
        row.addWidget(Button("换一个", self._choose_ultimate, kind="quiet", tip="终结技的图标不对时，换成这个职业别的技能"))
        row.addStretch(1)
        five.body.addLayout(row)
        self._five_note = label("", 12, tone="muted", wrap=True)
        five.body.addWidget(self._five_note)
        scroll.body.addWidget(five)

        cycle = Card("输出循环", note="从头到尾一组一组放，放完再从头来；在冷却的跳过")
        self._cycle = QListWidget()
        self._cycle.setFlow(QListWidget.Flow.LeftToRight)
        self._cycle.setWrapping(True)
        self._cycle.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._cycle.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self._cycle.setSpacing(3)
        self._cycle.setIconSize(QSize(24, 24))
        self._cycle.setObjectName("chips")
        self._cycle.setAccessibleName("输出循环")
        self._cycle.model().rowsMoved.connect(lambda *_args: QTimer.singleShot(0, self._save_cycle))
        self._cycle.itemDoubleClicked.connect(lambda item: self._drop(self._cycle.row(item)))
        cycle.body.addWidget(self._cycle)
        self._remove = Button("去掉选中的", lambda: self._drop(self._cycle.currentRow()), kind="quiet", picture="trash")
        cycle.head.addWidget(self._remove)
        self._add_strip = QWidget()
        self._add = Flow(6)
        self._add_strip.setLayout(self._add)
        cycle.body.addWidget(label("点一组加到循环里，同一组可以加好几次。拖动换次序，双击去掉。", 12, tone="muted"))
        cycle.body.addWidget(self._add_strip)
        scroll.body.addWidget(cycle)

        first = Card("插队", note="每放完一组检查一次，条件到了就先放这些")
        self._opening_on, self._opening = Switch(tip="开局放一次"), Choice()
        first.body.addLayout(self._line("开局放一次", self._opening_on, self._opening))
        self._priority_on, self._priority = Switch(tip="最优先"), Choice()
        self._mode = Choice()
        self._mode.addItem("冷却好了就放", "ready")
        self._mode.addItem("固定隔一段时间", "timer")
        self._interval = Decimal(0.2, 120, 0.5, 1)
        first.body.addLayout(self._line("最优先", self._priority_on, self._priority, self._mode, self._interval))
        self._opening_on.toggled.connect(self._save_opening)
        self._opening.currentIndexChanged.connect(self._save_opening)
        self._priority_on.toggled.connect(self._save_priority)
        for box in (self._priority, self._mode):
            box.currentIndexChanged.connect(self._save_priority)
        self._interval.valueChanged.connect(self._save_priority)
        first.body.addWidget(rule())
        rules_head = QHBoxLayout()
        rules_head.addWidget(label("血或蓝不够时", bold=True), 1)
        rules_head.addWidget(Button("加一条", self._add_rule, kind="quiet", picture="plus"))
        first.body.addLayout(rules_head)
        self._rules = QVBoxLayout()
        self._rules.setSpacing(6)
        first.body.addLayout(self._rules)
        scroll.body.addWidget(first)

        walk = Card("走位", note="左右追怪、上下对位、撞墙掉头都一直开着，不用设置")
        walk.body.addWidget(label("建议在游戏里关掉技能特效和屏幕震动，走位的判断会更准。", 12, tone="muted"))
        scroll.body.addWidget(walk)
        scroll.body.addStretch(1)
        model.reloaded.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _line(name: str, *controls: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        for index, control in enumerate(controls):
            row.addWidget(control, 1 if index == 1 else 0)
            if index == 0:
                text = label(name)
                text.setFixedWidth(78)
                row.addWidget(text)
            else:
                control.setAccessibleName(f"{name}的设置")
        return row

    def _icon(self, group: str) -> QIcon:
        path = self.model.icons.get(self.model.first_skill(group))
        return QIcon(tiles.picture(str(path), 24)) if path else QIcon()

    def fill_groups(self, box: QComboBox, chosen: str | None) -> None:
        box.blockSignals(True)
        box.clear()
        box.setIconSize(QSize(20, 20))
        names = self.model.groups()
        if chosen not in names:
            box.addItem("选一组", "")
        for name in names:
            box.addItem(self._icon(name), name, name)
        box.setCurrentIndex(max(0, box.findData(chosen)))
        box.blockSignals(False)

    # ------------------------------------------------------------ 哪个副本
    def show_dungeon(self, dungeon: str) -> None:
        self.dungeons.set_value(dungeon)
        self.showing = dungeon
        if dungeon in own_plans():
            self.model.edit_plan(dungeon)
        self.refresh()

    def _borrow_from(self, source: str) -> None:
        self.options[self.showing]["plan"] = source
        self.borrowed.emit()

    def _show_whose(self) -> None:
        own = self.showing in own_plans()
        for part, on in ((self._borrow, not own), (self._blank, not own), (self._scroll, own)):
            part.setVisible(on)
        if not own:
            self.source.set_value(self.options[self.showing]["plan"])
            self._whose.setText("")
            self._forget.hide()
            return
        name, main = DUNGEONS[self.model.dungeon].name, self.model.dungeon == MAIN
        self._whose.setText("" if main else f"{name}用自己的一套，和波动门互不影响" if self.model.own_plan
                            else f"现在照波动门的放。在这里一改，{name}就用自己的一套，波动门不变")
        self._forget.setVisible(not main and self.model.own_plan)
        self._five.setVisible(self.model.dungeon in ("trio", "banquet"))
        for part in self._before:
            part.setVisible(self.model.dungeon != "banquet")
        self._five_note.setText("巴力把终结技留到选好的阶段放，分身一出来先按强制打断（有两秒无敌），边往他身边跑，到了就放。编在组里的强制打断在巴力里整场都不放，不用自己删；宠物、超能爆发照编的放。终结技默认用这个职业五转的那个。" if self.model.dungeon == "banquet"
                                else "前三个是固定的。终结技默认用这个职业五转的那个。整套要不要放，在「运行」页剪刀狐狸、舞会的选项里开关；舞会用的也是这里选的终结技。")

    def _forget_plan(self) -> None:
        name = DUNGEONS[self.model.dungeon].name
        if QMessageBox.question(self, "改回和波动门一样", f"{name}自己的这一套会丢掉，以后照波动门的放。继续吗？") == QMessageBox.StandardButton.Yes:
            self.model.forget_plan()
            self.refresh()

    def _touch(self) -> None:
        self.model.touch_plan()
        self._show_whose()

    # ------------------------------------------------------------ 重画
    def refresh(self) -> None:
        self._loading = True
        self.model.edit_plan(self.model.dungeon)        # 技能组和波动门可能刚改过，重新照着抄
        self._show_whose()
        loop = self.model.loop
        self._fill_cycle()
        self._add.clear()
        for name in self.model.groups():
            button = Button(name, lambda name=name: self._append(name))
            button.setIcon(self._icon(name))
            button.setIconSize(QSize(20, 20))
            self._add.addWidget(button)
        self._add_strip.updateGeometry()
        on, group = self.model.opening()
        self._opening_on.setChecked(on)
        self.fill_groups(self._opening, group)
        priority = loop.get("priority") if isinstance(loop.get("priority"), dict) else {}
        self._priority_on.setChecked(bool(priority.get("enabled")))
        self.fill_groups(self._priority, priority.get("group"))
        self._mode.setCurrentIndex(self._mode.findData("ready" if not priority or priority.get("mode") == "ready" else "timer"))
        try:
            self._interval.setValue(float(priority.get("interval", 2)))
        except (TypeError, ValueError):
            self._interval.setValue(2)
        self._interval.setVisible(self._mode.currentData() == "timer")
        self._fill_rules()
        self._show_five()
        self._show_strong()
        self._loading = False

    def _show_strong(self) -> None:
        on = self.model.auto_strong
        self._strike.setVisible(on is not None)
        self._strong.setChecked(bool(on))
        wait, seconds = self.model.strong_after
        self._after_on.setChecked(wait)
        self._after.setValue(seconds)
        self._after.setEnabled(wait)
        self._after_row.setEnabled(bool(on))

    def _save_strong(self, on: bool) -> None:
        if not self._loading:
            self.model.set_auto_strong(on)
            self._after_row.setEnabled(on)

    def _save_after(self) -> None:
        if not self._loading:
            self._after.setEnabled(self._after_on.isChecked())
            self.model.set_strong_after(self._after_on.isChecked(), round(self._after.value(), 1))

    def _show_five(self) -> None:
        for picture, name, path in self._fixed:
            path = path or self.model.icons.get(name)
            if path:
                picture.setPixmap(tiles.picture(str(path), 32))
        name = self.model.ultimate()
        self._ultimate.setText(skill_names.name(name) if name != ultimate(CLASS_BY_NAME[self.model.role]) else "终结技（默认）")
        path = self.model.icons.get(name)
        self._ultimate.setIcon(QIcon(tiles.picture(str(path), 28)) if path else QIcon())

    def _ultimate_menu(self) -> QMenu:
        """本职业的全部技能，点哪个就用哪个。"""
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { icon-size: 30px; }")       # 很多职业的技能还没有中文名，要靠图标认
        code = CLASS_BY_NAME[self.model.role]
        usual, now = ultimate(code), self.model.ultimate()
        known = icons(code)
        for name in (usual, *(name for name in known if name != usual and name not in FIRST)):
            text = "默认的终结技" if name == usual else skill_names.name(name)
            action = menu.addAction(QIcon(tiles.picture(str(known[name]), 28)), text + ("　✓" if name == now else ""))
            action.triggered.connect(lambda _checked=False, name=name: self._set_ultimate(name))
        return menu

    def _choose_ultimate(self) -> None:
        self._ultimate_menu().exec(self._ultimate.mapToGlobal(self._ultimate.rect().bottomLeft()))

    def _set_ultimate(self, name: str) -> None:
        self.model.set_ultimate(name)
        self._show_five()

    def _fill_cycle(self, select: int = -1) -> None:
        self._cycle.clear()
        known = self.model.groups()
        for name in self.model.loop.get("attack_cycle") or []:
            item = QListWidgetItem(self._icon(name), name if name in known else f"{name}（没有这个组）")
            item.setData(tiles.KEY, name)
            item.setSizeHint(QSize(self._cycle.fontMetrics().horizontalAdvance(item.text()) + 64, 36))
            self._cycle.addItem(item)
        self._cycle.setCurrentRow(select)
        self._fit()

    def _fit(self) -> None:
        """循环有几行就多高，至少两行，留出拖放的地方。"""
        bottom = max((self._cycle.visualItemRect(self._cycle.item(row)).bottom() for row in range(self._cycle.count())), default=0)
        self._cycle.setFixedHeight(min(240, max(88, bottom + 14)))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit)

    def _fill_rules(self) -> None:
        while self._rules.count():
            widget = self._rules.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for index, rule_ in enumerate(self.model.triggers):
            if not isinstance(rule_, dict):
                continue
            row = RuleRow(rule_, self.fill_groups)
            row.changed.connect(self._touch)
            row.removed.connect(lambda index=index: self._drop_rule(index))
            self._rules.addWidget(row)
        if not self._rules.count():
            self._rules.addWidget(label("还没有。比如：蓝量低于 50% 时放回蓝的那一组。", 12, tone="muted"))

    # ------------------------------------------------------------ 改
    def _append(self, name: str) -> None:
        cycle = self.model.loop.setdefault("attack_cycle", [])
        cycle.append(name)
        self._touch()
        self._fill_cycle(len(cycle) - 1)

    def _drop(self, row: int) -> None:
        cycle = self.model.loop.get("attack_cycle") or []
        if 0 <= row < len(cycle):
            cycle.pop(row)
            self._touch()
            self._fill_cycle(min(row, len(cycle) - 1))

    def _save_cycle(self) -> None:
        self.model.loop["attack_cycle"] = [self._cycle.item(row).data(tiles.KEY) for row in range(self._cycle.count())]
        self._touch()

    def _save_opening(self, *_args) -> None:
        if not self._loading:
            self.model.set_opening(self._opening_on.isChecked(), self._opening.currentData() or "")
            self._show_whose()

    def _save_priority(self, *_args) -> None:
        if self._loading:
            return
        self._interval.setVisible(self._mode.currentData() == "timer")
        self.model.loop["priority"] = {"enabled": self._priority_on.isChecked() and bool(self._priority.currentData()), "group": self._priority.currentData() or "",
                                       "mode": self._mode.currentData(), "interval": round(self._interval.value(), 1)}
        self._touch()

    def _add_rule(self) -> None:
        names = self.model.groups()
        self.model.triggers.append({"enabled": True, "when": "mana_below", "threshold": 0.5, "group": names[0] if names else ""})
        self._touch()
        self._fill_rules()

    def _drop_rule(self, index: int) -> None:
        self.model.triggers.pop(index)
        self._touch()
        self._fill_rules()


class SpeedTab(QWidget):
    """每个技能出手以后等多久再放下一个：分五档，把技能拖到合适的一档。"""

    def __init__(self, model: SkillModel):
        super().__init__()
        self.model = model
        self._loading = False
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        scroll = Column(10, (0, 0, 6, 0))
        page.addWidget(scroll)
        scroll.body.addWidget(label("放完一个技能以后，等这么久再放下一个。动作长的技能放到慢的档，免得后一个被吃掉。拖动图标换档，右键也可以。",
                                    tone="2", wrap=True))
        self._boxes: list[Decimal] = []
        self._lists: list[tiles.Tiles] = []
        for index, name in enumerate(SPEED_NAMES):
            card = Card(margin=12)
            row = QHBoxLayout()
            row.setSpacing(14)
            words = QVBoxLayout()
            words.addWidget(label(name, 14, bold=True))
            box = Decimal(0.03, 10, 0.05, 2)
            box.setFixedWidth(88)
            box.setAccessibleName(f"{name}档等多久")
            box.valueChanged.connect(lambda value, index=index: self._seconds(index, value))
            words.addWidget(box)
            words.addStretch(1)
            row.addLayout(words)
            grid = tiles.Tiles(32, note=False, take=True, ordered=False)
            grid.setMinimumHeight(56)
            grid.setAccessibleName(f"{name}档的技能")
            grid.inserted.connect(lambda key, _row, index=index: self.assign(key, index))
            grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            grid.customContextMenuRequested.connect(lambda at, grid=grid: self._menu(grid, at))
            row.addWidget(grid, 1)
            card.body.addLayout(row)
            scroll.body.addWidget(card)
            self._boxes.append(box)
            self._lists.append(grid)
        self._own = label("", 12, tone="muted", wrap=True)
        scroll.body.addWidget(self._own)
        scroll.body.addWidget(label("宠物和装备固定用最快的一档。", 12, tone="muted"))
        scroll.body.addStretch(1)
        model.reloaded.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self._loading = True
        cfg = self.model.cfg
        for box, seconds in zip(self._boxes, cfg.get("_seconds", presets.SPEEDS)):
            box.setValue(seconds)
        for grid in self._lists:
            grid.clear()
        own = cfg.get("_custom_delays", {})
        for key, path in self.model.icons.items():
            if key not in COMMON:
                self._lists[presets.speed_index(cfg, key)].add(key, path, name=skill_names.name(key), badge=f"{own[key]:g}" if key in own else "")
        for grid in self._lists:
            rows = max(1, -(-grid.count() * 50 // max(300, grid.viewport().width())))
            grid.setFixedHeight(rows * 50 + 8)
        self._own.setText("图标右上角有数字的，是从旧配置带来的单独时间；拖到某一档以后就用那一档的。" if own else "")
        self._own.setVisible(bool(own))
        self._loading = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self.refresh)

    def _seconds(self, index: int, value: float) -> None:
        if not self._loading:
            self.model.cfg.setdefault("_seconds", list(presets.SPEEDS))[index] = round(value, 2)
            self.model.touch()

    def assign(self, key: str, index: int) -> None:
        if key in self.model.icons and key not in COMMON:
            presets.assign(self.model.cfg, self.model.groups(), [key], index)
            self.model.touch()
            QTimer.singleShot(0, self.refresh)

    def _menu(self, grid: tiles.Tiles, at) -> None:
        item = grid.itemAt(at)
        if item is None:
            return
        menu = QMenu(self)
        for index, name in enumerate(SPEED_NAMES):
            menu.addAction(f"放到「{name}」", lambda index=index: self.assign(item.data(tiles.KEY), index)).setEnabled(self._lists[index] is not grid)
        menu.exec(grid.viewport().mapToGlobal(at))


class SkillsPage(QWidget):
    say = Signal(str, bool)
    role_changed = Signal(str)
    saved = Signal()

    def __init__(self, home: Home, role: str, options: dict | None = None):
        super().__init__()
        self.model = SkillModel(home, role)
        page = QHBoxLayout(self)
        page.setContentsMargins(18, 16, 18, 16)
        page.setSpacing(16)
        side = QVBoxLayout()
        side.setSpacing(10)
        side.addWidget(label("技能", 18, bold=True))
        self.roles = RoleList(home)
        self.roles.currentTextChanged.connect(self.choose)
        side.addWidget(self.roles, 1)
        page.addLayout(side)

        main = QVBoxLayout()
        main.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.tabs = Segments([("groups", "技能组"), ("plan", "释放策略"), ("speed", "释放速度")])
        head.addWidget(self.tabs)
        self._state = label("", 12)
        head.addWidget(self._state, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(Button("导入", self.import_preset, kind="quiet", picture="import", tip="导入别人分享的预设"))
        head.addWidget(Button("导出", self.export_preset, kind="quiet", picture="export", tip="把这个角色的技能组、释放策略（波动门和单独编过的剪刀狐狸）、释放速度、终结技存成文件，发给别人"))
        head.addWidget(Button(clicked=self.reload, kind="quiet", picture="refresh", tip="丢掉没保存的改动，重新载入"))
        self._save = Button("保存", self.save, kind="primary", picture="check")
        head.addWidget(self._save)
        main.addLayout(head)
        self._warning = label("", wrap=True)
        self._warning.setObjectName("banner")
        main.addWidget(self._warning)
        self.groups, self.plan, self.speed = GroupsTab(self.model), PlanTab(self.model, options if options is not None else {task: settings.options(task) for task in settings.OPTIONS}), SpeedTab(self.model)
        self._stack = QStackedWidget()
        for tab in (self.groups, self.plan, self.speed):
            self._stack.addWidget(tab)
        main.addWidget(self._stack, 1)
        page.addLayout(main, 1)
        self.tabs.chosen.connect(self._show_tab)
        self.model.dirty_changed.connect(lambda _dirty: self._refresh_state())
        self.model.changed.connect(lambda _structure: self._refresh_state())
        self.model.reloaded.connect(self._refresh_state)
        self.roles.choose(role)
        self._refresh_state()
        self._watch = QTimer(self)
        self._watch.setInterval(2000)
        self._watch.timeout.connect(self._look_outside)
        self._watch.start()

    def show_plan(self, dungeon: str) -> None:
        """直接打开这个副本的释放策略。"""
        self.tabs.set_value("plan")
        self.plan.show_dungeon(dungeon)
        self._show_tab("plan")

    def _show_tab(self, name: str) -> None:
        tab = {"groups": self.groups, "plan": self.plan, "speed": self.speed}[name]
        tab.refresh()                       # 组可能刚在别的页签里增减过
        self._stack.setCurrentWidget(tab)

    def _refresh_state(self) -> None:
        model = self.model
        self._state.setText("有没保存的改动" if model.dirty else "已保存" if model.configured else "还没配置过")
        set_tone(self._state, "warn" if model.dirty else "muted")
        self._save.setEnabled(model.dirty)
        problems = [f"{model.broken}。现在显示的是空白配置，保存会把坏掉的文件改名留底"] if model.broken else model.problems()
        if model.retired:
            problems.append(f"这里原来有 {len(model.retired)} 个游戏里已经没有的旧技能图标，已经去掉了，保存以后生效")
        if model.potions:
            problems.append("这里原来编着的药水不用了，改在「运行」页每个副本的选项里开关，那一行叫「喝药」")
        self._warning.setVisible(bool(problems))
        self._warning.setText("\n".join(problems[:4]) + (f"\n还有 {len(problems) - 4} 处" if len(problems) > 4 else ""))

    # ------------------------------------------------------------ 换角色、存取
    def leave(self) -> bool:
        """离开现在的内容之前问一声。返回能不能离开。"""
        if not self.model.dirty:
            return True
        answer = QMessageBox.question(self, "还没保存", f"「{self.model.role}」有没保存的改动，要保存吗？",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def choose(self, role: str) -> None:
        if role and role != self.model.role:
            if self.leave():
                self.model.switch(role)
                self.role_changed.emit(role)
            else:
                QTimer.singleShot(0, self, lambda: self.roles.choose(self.model.role))

    def save(self) -> bool:
        try:
            self.model.save()
        except OSError as error:
            self.say.emit(f"没保存上：{error}", True)
            return False
        self.roles.refresh()
        self._refresh_state()
        self.say.emit(f"{self.model.role} 的技能已保存", False)
        self.saved.emit()
        return True

    def reload(self) -> None:
        if not self.model.dirty or QMessageBox.question(self, "重新载入", "没保存的改动会丢掉，继续吗？") == QMessageBox.StandardButton.Yes:
            self.model.load()

    def _look_outside(self) -> None:
        if self.model.changed_outside():
            if self.model.dirty:
                self.say.emit("这个角色的配置文件被别的程序改过。保存会用这里的内容盖掉它", True)
            else:
                self.model.load()
                self.roles.refresh()
                self.say.emit("配置文件被别的程序改过，已重新载入", False)

    # ------------------------------------------------------------ 预设
    def export_preset(self) -> None:
        try:
            data = share.export(self.model.cfg, self.model.role)
            share.merge(self.model.cfg, self.model.role, data)          # 自己导不回来的不要发给别人
        except share.Refused as error:
            QMessageBox.warning(self, "现在还不能导出", str(error))
            return
        name, _filter = QFileDialog.getSaveFileName(self, "导出预设", f"{self.model.role}.预设.json", "技能预设 (*.json)")
        if name:
            try:
                Path(name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                self.say.emit(f"已导出到 {Path(name).name}", False)
            except OSError as error:
                QMessageBox.warning(self, "没导出成", str(error))

    def import_preset(self) -> None:
        name, _filter = QFileDialog.getOpenFileName(self, "导入预设", "", "技能预设 (*.json)")
        if not name:
            return
        try:
            data = share.read_file(Path(name))
            merged = share.merge(self.model.cfg, self.model.role, data)
        except (share.Refused, OSError) as error:
            QMessageBox.warning(self, "这个预设不能用", str(error))
            return
        if QMessageBox.question(self, "导入预设", self.describe_import(data, merged)) == QMessageBox.StandardButton.Yes:
            self.model.replace(merged)

    @staticmethod
    def _other_plans(data: dict) -> str:
        names = [DUNGEONS[key].name for key in data.get("plans", {}) if key in DUNGEONS]
        return f"{'、'.join(names)}单独的释放策略也会换掉。" if names else ""

    def describe_import(self, data: dict, merged: dict) -> str:
        """导入之前说清楚会改什么。"""
        groups = list(data["groups"])
        same = [name for name in groups if name in self.model.groups()]
        keys = sorted({step["key"] for name in groups for step in merged[name]["steps"] if step["key"] in VK})
        lines = [f"「{self.model.role}」导入 {len(groups)} 个技能组：{'、'.join(groups[:8])}{'…' if len(groups) > 8 else ''}"]
        if same:
            lines.append(f"其中 {len(same)} 个会换掉同名的组：{'、'.join(same[:8])}")
        lines.append("释放速度会换成预设里的。" + ("输出循环、开局、最优先、条件触发也会换掉。" + self._other_plans(data) if data["format"] == share.FORMAT else "释放策略不变（这是旧格式的预设）。"))
        if keys:
            lines.append(f"预设里有直接按的键：{'、'.join(keys)}。和你的键位不一样的话会按错，导入后检查一下。")
        lines.append("自己的其他组和键位不动。点「保存」才真正写进文件。继续吗？")
        return "\n\n".join(lines)
