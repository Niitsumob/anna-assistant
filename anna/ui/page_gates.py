"""「选门」页：六种颜色并排，越靠左越优先；每种颜色里的奖励从上到下，越靠上越优先。勾上的才要。
没勾的奖励可以放进下面的「低优先级」：刷新用完了还没有想要的，才按那里的次序挑，不看门色。放进去的就不在上面显示了，
移出来再回到原来的位置：一个奖励只在一个地方。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from anna.config import settings
from anna.config.files import Home
from anna.ui import icons, theme, tiles
from anna.ui.page_run import reward_picture
from anna.ui.widgets import Button, Card, Choice, Field, Number, Switch, label, set_tone
from anna.vision.gate import COLOR_LABELS, COLORS
from anna.vision.rewards import shared_tiers
from anna.wavegate import config as filters

CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked
#: 低优先级里的一项是哪种颜色的门
COLOR = Qt.ItemDataRole.UserRole
#: 低优先级的一块多高、块和块之间留多少。放得下几行就多高，窗口够高最多露两行，不够高只露一行，剩下的滚动看
CHIP_H, LOW_GAP, LOW_TALL_PAGE = 32, 6, 640
#: 一块里从左到右：门、奖励图、名字、叉
CHIP_GATE, CHIP_IMAGE, CHIP_CROSS = 24, 24, 18


def ordered(cfg: dict, color: str) -> list[str]:
    """这种颜色的奖励按什么次序摆：先是存着的次序，再是清单里剩下的。"""
    known = [item["name"] for item in shared_tiers().get(color, [])]
    saved = cfg.get("order_by_color", {}).get(color) or cfg.get("rewards_by_color", {}).get(color) or cfg["reward_priority"]
    return list(dict.fromkeys([name for name in saved if name in known] + known))


def ticked(cfg: dict, color: str) -> set[str]:
    """这种颜色勾了哪些奖励。从来没选过奖励就是全都要。"""
    if "rewards_by_color" in cfg:
        return set(cfg["rewards_by_color"].get(color, []))
    return set(cfg["accept_rewards"]) or {item["name"] for item in shared_tiers().get(color, [])}


class SortList(QListWidget):
    """能拖动、能用 Ctrl 加方向键换次序的列表。"""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setIconSize(QSize(24, 24))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.model().rowsMoved.connect(lambda *_args: self.changed.emit())

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Ctrl 加方向键换次序，不用鼠标也能排。"""
        step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step and event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier == Qt.KeyboardModifier.ControlModifier:
            self.nudge(step)
        else:
            super().keyPressEvent(event)

    def nudge(self, step: int) -> None:
        row = self.currentRow()
        to = row + step
        while 0 <= to < self.count() and self.item(to).isHidden():         # 跳过看不见的，不然按了像没反应
            to += step
        if row >= 0 and 0 <= to < self.count():
            self.blockSignals(True)
            self.insertItem(to, self.takeItem(row))
            self.setCurrentRow(to)
            self.blockSignals(False)
            self.changed.emit()


class RewardList(SortList):
    """一种颜色的奖励，能勾。放进「低优先级」的在这里藏起来。"""

    asked = Signal(str, QPoint)

    def __init__(self, color: str):
        super().__init__()
        self.color = color
        self._text = ""
        self._lowered: set[str] = set()
        self._off = False
        self.itemChanged.connect(lambda _item: self.changed.emit())

    def fill(self, names: list[str], on: set[str]) -> None:
        self.blockSignals(True)
        self.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setToolTip(name)
            image = reward_picture(self.color, name, 24)
            if image is not None:
                item.setIcon(image)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(CHECKED if name in on else UNCHECKED)
            item.setSizeHint(QSize(60, 34))
            self.addItem(item)
        self.blockSignals(False)

    def names(self) -> list[str]:
        return [self.item(row).text() for row in range(self.count())]

    def chosen(self) -> list[str]:
        return [self.item(row).text() for row in range(self.count()) if self.item(row).checkState() == CHECKED]

    def tick_all(self, on: bool) -> None:
        self.blockSignals(True)
        for row in range(self.count()):
            if not self.item(row).isHidden():
                self.item(row).setCheckState(CHECKED if on else UNCHECKED)
        self.blockSignals(False)
        self.changed.emit()

    def lower(self, names: set[str]) -> None:
        """这些在低优先级里，这里就不显示、也不算勾着。位置留着，移出来时回到老地方。"""
        self._lowered = names
        self.blockSignals(True)
        for row in range(self.count()):
            if self.item(row).text() in names:
                self.item(row).setCheckState(UNCHECKED)
        self.blockSignals(False)
        self._show()

    def search(self, text: str) -> None:
        self._text = text
        self._show()

    def _show(self) -> None:
        for row in range(self.count()):
            name = self.item(row).text()
            self.item(row).setHidden(name in self._lowered or self._text not in name.lower())

    def nudge(self, step: int) -> None:
        if not self._text:              # 正在找奖励、只显示一部分时不让换次序：中间夹着看不见的，换完和看到的不一样
            super().nudge(step)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._text:
            event.ignore()
        else:
            super().dragMoveEvent(event)

    def tick(self, name: str, on: bool) -> None:
        for item in self.findItems(name, Qt.MatchFlag.MatchExactly):
            item.setCheckState(CHECKED if on else UNCHECKED)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        item = self.itemAt(event.pos())
        if item is not None:
            self.asked.emit(item.text(), event.globalPos())

    def mute(self, off: bool) -> None:
        """这种颜色的门不进：变灰，但还能拖、能点右键，好把里面的奖励放进低优先级。"""
        self._off = off
        self.theme_changed()

    def theme_changed(self) -> None:
        palette = theme.current()
        self.setStyleSheet(f"QListWidget {{ color: {palette.muted}; }} QListWidget::indicator:checked {{ background: {palette.muted}; border-color: {palette.muted}; }}"
                           if self._off else "")


class ChipPainter(QStyledItemDelegate):
    """低优先级里的一块：门色的六边形里写着排第几，然后是奖励图、名字，最右边是移出用的叉。"""

    @staticmethod
    def cross(rect: QRect) -> QRect:
        """叉在哪。"""
        return QRect(rect.right() - CHIP_CROSS - 5, rect.center().y() - CHIP_CROSS // 2 + 1, CHIP_CROSS, CHIP_CROSS)

    def sizeHint(self, _option, index) -> QSize:  # noqa: N802
        words = QFontMetrics(theme.font(13)).horizontalAdvance(index.data())
        return QSize(7 + CHIP_GATE + 6 + CHIP_IMAGE + 7 + words + 6 + CHIP_CROSS + 6, CHIP_H)

    def paint(self, painter: QPainter, option, index) -> None:
        palette, rect = theme.current(), option.rect
        chosen, over = bool(option.state & QStyle.StateFlag.State_Selected), bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(QPen(QColor(palette.accent if chosen or over else palette.line), 1))
        painter.setBrush(QColor(palette.accent_soft if chosen else palette.surface))
        painter.drawRoundedRect(QRectF(rect).adjusted(.5, .5, -.5, -.5), 8, 8)
        x, middle = rect.x() + 7, rect.center().y() + 1
        painter.setBrush(Qt.BrushStyle.NoBrush)
        gate = QRectF(x, middle - CHIP_GATE / 2, CHIP_GATE, CHIP_GATE)
        icons.paint_gate(painter, gate, index.data(COLOR))
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(theme.font(11, True))
        painter.drawText(gate, Qt.AlignmentFlag.AlignCenter, str(index.row() + 1))
        x += CHIP_GATE + 6
        image = reward_picture(index.data(COLOR), index.data(), CHIP_IMAGE)
        if image is not None:
            painter.drawPixmap(QRect(x, middle - CHIP_IMAGE // 2, CHIP_IMAGE, CHIP_IMAGE), image)
        x += CHIP_IMAGE + 7
        painter.setPen(QColor(palette.text))
        painter.setFont(theme.font(13))
        cross = self.cross(rect)
        painter.drawText(QRect(x, rect.y(), cross.x() - x, rect.height()), Qt.AlignmentFlag.AlignVCenter, index.data())
        on_cross = over and cross.contains(self.parent().viewport().mapFromGlobal(QCursor.pos()))
        if on_cross:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette.bad_soft))
            painter.drawEllipse(cross)
        painter.setPen(QPen(QColor(palette.bad if on_cross else palette.muted), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        inner = QRectF(cross).adjusted(5.5, 5.5, -5.5, -5.5)
        painter.drawLine(inner.topLeft(), inner.bottomRight())
        painter.drawLine(inner.topRight(), inner.bottomLeft())
        painter.restore()


class LowList(SortList):
    """低优先级的奖励，各种门色混在一起排。从左到右、放满一行接着下一行。"""

    #: 从某一栏拖进来一个：门色、名字、放在第几个
    dropped = Signal(str, str, int)

    def __init__(self):
        super().__init__()
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setSpacing(LOW_GAP)
        self.setItemDelegate(ChipPainter(self))
        self.setMouseTracking(True)
        self.setObjectName("chips")
        self.setAccessibleName("低优先级的奖励")
        self._pressed = -1              # 在哪一块的叉上按下的
        self._mark = -1                 # 从上面拖着东西过来时，会插在第几个

    def entries(self) -> list[dict]:
        return [{"color": self.item(row).data(COLOR), "name": self.item(row).text()} for row in range(self.count())]

    def fill(self, entries: list[dict]) -> None:
        self.clear()
        for row, entry in enumerate(entries):
            self.put(entry["color"], entry["name"], row)

    def put(self, color: str, name: str, row: int) -> None:
        item = QListWidgetItem(name)
        item.setData(COLOR, color)
        item.setToolTip(f"{COLOR_LABELS[color]}门的{name}。拖动换次序，点右边的叉移出")
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled)
        self.insertItem(row, item)

    def find(self, color: str, name: str) -> int:
        """这一项排第几，没有是 -1。"""
        entry = {"color": color, "name": name}
        return self.entries().index(entry) if entry in self.entries() else -1

    def remove(self, row: int) -> None:
        if self.takeItem(row) is not None:
            self.changed.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Delete:
            self.remove(self.currentRow())
        else:
            super().keyPressEvent(event)

    def height_for(self, rows: int) -> int:
        """露出几行时多高。东西不够这么多行就矮一点，不留空的。"""
        used = len({self.visualItemRect(self.item(row)).y() for row in range(self.count())})
        return LOW_GAP + (CHIP_H + LOW_GAP) * max(1, min(rows, used)) + 2

    def _cross_at(self, at: QPoint) -> int:
        """这一点在第几块的叉上，不在是 -1。"""
        item = self.itemAt(at)
        return self.row(item) if item is not None and ChipPainter.cross(self.visualItemRect(item)).contains(at) else -1

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = self._cross_at(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else -1
        if self._pressed < 0:           # 按在叉上不算拖
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.viewport().update()        # 叉要跟着鼠标变色
        if self._pressed < 0:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pressed, self._pressed = self._pressed, -1
        if pressed < 0:
            super().mouseReleaseEvent(event)
        elif self._cross_at(event.position().toPoint()) == pressed:
            self.remove(pressed)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        item = self.itemAt(event.pos())
        if item is not None:
            menu = QMenu(self)
            menu.addAction("移出低优先级", lambda: self.remove(self.row(item)))
            menu.exec(event.globalPos())

    def paintEvent(self, event) -> None:  # noqa: N802
        """底下一层浅色的槽。空着时画虚线框和说明，让人看得出东西可以放进来。"""
        palette = theme.current()
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inviting = self._mark >= 0
        painter.setPen(QPen(QColor(palette.accent if inviting else palette.line), 1, Qt.PenStyle.SolidLine if self.count() and not inviting else Qt.PenStyle.DashLine))
        painter.setBrush(QColor(palette.accent_soft if inviting else palette.raised))
        painter.drawRoundedRect(QRectF(self.viewport().rect()).adjusted(.5, .5, -.5, -.5), 9, 9)
        if not self.count():
            painter.setPen(QColor(palette.accent if inviting else palette.muted))
            painter.setFont(theme.font(12))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "松手就放进来" if inviting else "把上面没勾的奖励拖到这里，或者在奖励上点右键")
        painter.end()
        super().paintEvent(event)
        if inviting and self.count():
            last = self._mark >= self.count()
            rect = self.visualItemRect(self.item(self.count() - 1 if last else self._mark))
            painter = QPainter(self.viewport())
            painter.fillRect(QRect(rect.right() + 1 if last else rect.x() - 3, rect.y() + 2, 3, rect.height() - 4), QColor(palette.accent))

    def _show_mark(self, row: int) -> None:
        if row != self._mark:
            self._mark = row
            self.viewport().update()

    def theme_changed(self) -> None:
        self.viewport().update()

    # ------------------------------------------------------------ 从上面拖进来
    def _place(self, at: QPoint) -> int:
        """放在这里是第几个。"""
        for row in range(self.count()):
            rect = self.visualItemRect(self.item(row))
            if at.y() < rect.bottom() and (at.y() < rect.top() or at.x() < rect.center().x()):
                return row
        return self.count()

    def _guest(self, event) -> bool:
        """是从某一栏拖来的：放得下，而且只是抄一份过来，原来那一栏里的不能删。"""
        if not isinstance(event.source(), RewardList):
            return False
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        return True

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not self._guest(event):
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._guest(event):
            self._show_mark(self._place(event.position().toPoint()))
        else:
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._show_mark(-1)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._show_mark(-1)
        if self._guest(event):
            source = event.source()
            self.dropped.emit(source.color, source.currentItem().text(), self._place(event.position().toPoint()))
        else:
            super().dropEvent(event)


class GateColumn(Card):
    """一种颜色的门。"""

    changed = Signal()
    shifted = Signal(str, int)

    def __init__(self, color: str):
        super().__init__(margin=8)
        self.color = color
        self.setMinimumWidth(128)
        head = QHBoxLayout()
        head.setSpacing(6)
        gate = label()
        gate.setPixmap(tiles.gate_icon(color, 22).pixmap(22, 22))
        head.addWidget(gate)
        head.addWidget(label(f"{COLOR_LABELS[color]}门", 14, bold=True), 1)
        self.switch = Switch(tip=f"要不要{COLOR_LABELS[color]}门")
        self.switch.toggled.connect(self._accept)
        head.addWidget(self.switch)
        self.body.addLayout(head)
        move = QHBoxLayout()
        move.setSpacing(0)
        self._left = Button(clicked=lambda: self.shifted.emit(color, -1), kind="quiet", picture="left", tip="往左挪，更优先")
        self._right = Button(clicked=lambda: self.shifted.emit(color, 1), kind="quiet", picture="right", tip="往右挪，靠后")
        self._count = label("", 12, tone="muted")
        self._count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        move.addWidget(self._left)
        move.addWidget(self._count, 1)
        move.addWidget(self._right)
        self.body.addLayout(move)
        self.list = RewardList(color)
        self.list.setAccessibleName(f"{COLOR_LABELS[color]}门的奖励")
        self.list.changed.connect(self._refresh)
        self.list.changed.connect(self.changed)
        self.body.addWidget(self.list, 1)
        both = QHBoxLayout()
        both.setSpacing(0)
        both.addWidget(Button("全要", lambda: self.list.tick_all(True), kind="quiet"))
        both.addWidget(Button("都不要", lambda: self.list.tick_all(False), kind="quiet"))
        self.body.addLayout(both)

    def fill(self, cfg: dict) -> None:
        self.switch.blockSignals(True)
        self.switch.setChecked(self.color in cfg["accept_colors"])
        self.switch.position = 1.0 if self.switch.isChecked() else 0.0
        self.switch.blockSignals(False)
        self.list.fill(ordered(cfg, self.color), ticked(cfg, self.color))
        self._refresh()

    def lower(self, names: set[str]) -> None:
        self.list.lower(names)
        self._refresh()

    def place(self, index: int) -> None:
        self._left.setEnabled(index > 0)
        self._right.setEnabled(index < len(COLORS) - 1)

    def _accept(self, _on: bool) -> None:
        self._refresh()
        self.changed.emit()

    def _refresh(self) -> None:
        on = self.switch.isChecked()
        self.list.mute(not on)
        chosen, total = len(self.list.chosen()), self.list.count()
        self._count.setText(("全都要" if chosen == total else f"要 {chosen}/{total}" if chosen else "没勾") if on else "不进")
        set_tone(self._count, "warn" if on and not chosen else "muted")


class GatesPage(QWidget):
    say = Signal(str, bool)

    def __init__(self, home: Home, note=lambda text: None):
        super().__init__()
        self._home = home
        self._loading = True
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 16, 18, 16)
        page.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label("选门", 18, bold=True))
        head.addWidget(label("先比颜色，越靠左越优先；同一种颜色再比奖励，越靠上越优先", 12, tone="muted"), 1)
        self._search = QLineEdit()
        self._search.setPlaceholderText("找奖励")
        self._search.setClearButtonEnabled(True)
        self._search.setFixedWidth(170)
        self._search.textChanged.connect(self._find)
        head.addWidget(self._search)
        page.addLayout(head)

        self._board = QHBoxLayout()
        self._board.setSpacing(8)
        self.columns = {color: GateColumn(color) for color in COLORS}
        for column in self.columns.values():
            column.changed.connect(self._touch)
            column.shifted.connect(self.shift)
            column.list.asked.connect(lambda name, at, color=column.color: self._menu(color, name).exec(at))
        page.addLayout(self._board, 1)

        low = Card(margin=10)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label("低优先级", 14, bold=True))
        head.addWidget(label("刷新用完了还没有想要的，就从 1 号开始挑这些，不看门色", 12, tone="muted"), 1)
        self._clear = Button("清空", self._empty_low, kind="quiet", tip="把低优先级里的全部移出")
        head.addWidget(self._clear)
        low.body.addLayout(head)
        self.low = LowList()
        self.low.changed.connect(self._lowered)
        self.low.dropped.connect(self.lower)
        for signal in (self.low.model().rowsInserted, self.low.model().rowsRemoved, self.low.model().modelReset):
            signal.connect(self._fit_low)
        self._clear.setVisible(False)
        low.body.addWidget(self.low)
        page.addWidget(low)

        rules = Card()
        line = QHBoxLayout()
        line.setSpacing(28)
        self._limit = Number(0, filters.MAX_REFRESH_LIMIT, "次")
        self._limit.valueChanged.connect(self._touch)
        line.addWidget(Field("没有想要的就刷新，最多", self._limit, "每个角色分开算，以游戏里写的次数为准。0 是不刷新"), 1)
        self._burn = Switch()
        self._burn.toggled.connect(self._touch)
        self._target = Number(0, filters.BURN_LIMIT, "次")
        self._target.valueChanged.connect(self._touch)
        self._mode = Choice()
        self._mode.addItem("照上面的次序挑", "priority")
        self._mode.addItem("随便进一个", "quick")
        self._mode.currentIndexChanged.connect(self._touch)
        burn = QWidget()
        controls = QHBoxLayout(burn)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        for control in (self._target, self._mode, self._burn):
            controls.addWidget(control)
        line.addWidget(Field("还是没有就保底，打到剩", burn, "次数每天只恢复 3 次、最多存 6 次，剩太多就换人会浪费"), 2)
        rules.body.addLayout(line)
        self._burn_note = label("", 12, tone="warn", wrap=True)
        rules.body.addWidget(self._burn_note)
        page.addWidget(rules)

        self._later = QTimer(self)          # 改完停一下就自己存，不用点保存
        self._later.setSingleShot(True)
        self._later.setInterval(400)
        self._later.timeout.connect(self.save)
        self.show_filter(settings.load_filter(home, note))

    def show_filter(self, cfg: dict) -> None:
        self._loading = True
        self.order = list(cfg["color_priority"])
        for color in COLORS:
            self.columns[color].fill(cfg)
        self.low.fill(cfg["low_priority"])
        self._hide_lowered()
        self._limit.setValue(cfg["max_refresh"])
        self._burn.setChecked(cfg["burn_to_three"])
        self._target.setValue(cfg["burn_target"])
        self._mode.setCurrentIndex(self._mode.findData(cfg["burn_mode"]))
        self._arrange()
        self._loading = False
        self._explain()

    def _arrange(self) -> None:
        for index, color in enumerate(self.order):
            self._board.removeWidget(self.columns[color])
            self._board.insertWidget(index, self.columns[color], 1)
            self.columns[color].place(index)

    def shift(self, color: str, step: int) -> None:
        index = self.order.index(color)
        if 0 <= index + step < len(self.order):
            self.order.insert(index + step, self.order.pop(index))
            self._arrange()
            self._touch()

    def lower(self, color: str, name: str, row: int) -> None:
        """放进低优先级的第 `row` 个，上面那一栏里就不显示了。勾着的会取消勾选，一个奖励不能两边都算。"""
        old = self.low.find(color, name)
        if old >= 0:
            self.low.takeItem(old)
            row -= old < row
        self.low.put(color, name, row)
        self.low.setCurrentRow(row)
        self._lowered()

    def _empty_low(self) -> None:
        self.low.clear()
        self._lowered()

    def _hide_lowered(self) -> None:
        entries = self.low.entries()
        for color, column in self.columns.items():
            column.lower({entry["name"] for entry in entries if entry["color"] == color})

    def _lowered(self) -> None:
        self._hide_lowered()
        self._touch()

    def _menu(self, color: str, name: str) -> QMenu:
        """奖励上的右键菜单：不用拖也能放进低优先级。"""
        menu = QMenu(self)
        ticked = name in self.columns[color].list.chosen()
        menu.addAction("取消勾选，放进低优先级" if ticked else "放进低优先级", lambda: self.lower(color, name, self.low.count()))
        return menu

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_low()

    def _fit_low(self, *_args) -> None:
        self._clear.setVisible(self.low.count() > 0)
        self.low.setFixedHeight(self.low.height_for(2 if self.height() >= LOW_TALL_PAGE else 1))

    def _find(self, text: str) -> None:
        for column in self.columns.values():
            column.list.search(text.strip().lower())

    def filter(self) -> dict:
        lists = {color: self.columns[color].list for color in COLORS}
        return filters.normalize({
            "max_refresh": self._limit.value(), "accept_colors": [color for color in COLORS if self.columns[color].switch.isChecked()],
            "rewards_by_color": {color: rewards.chosen() for color, rewards in lists.items()},
            "order_by_color": {color: rewards.names() for color, rewards in lists.items()},
            "low_priority": self.low.entries(), "color_priority": self.order, "burn_to_three": self._burn.isChecked(), "burn_target": self._target.value(), "burn_mode": self._mode.currentData()})

    def _explain(self) -> None:
        on = self._burn.isChecked()
        self._target.setEnabled(on)
        self._mode.setEnabled(on)
        low = self.low.count() > 0
        open_ones = [column for column in self.columns.values() if column.switch.isChecked()]
        text = ""
        if any(column.list.chosen() for column in open_ones):
            pass
        elif low:
            text = ("正常想要的一个都没有：" + ("先把刷新次数用完，再" if self._limit.value() else "不刷新，直接") + "按低优先级挑。")
        elif open_ones and not any(column.list.chosen() for column in self.columns.values()):
            text = "一个奖励都没勾，等于不看奖励：开着的门都会进。"
        else:
            text = "现在一扇门都不会进：至少留一种颜色，并勾上里面的奖励。"
        if on and (low or not text):
            text += ("保底时随便进一个能进的，不看颜色和奖励，也不再刷新。" if self._mode.currentData() == "quick"
                     else "保底时没勾的颜色和奖励也会进，仍然按这里的次序挑，不再刷新。")
        self._burn_note.setText(text)
        self._burn_note.setVisible(bool(text))

    def _touch(self, *_args) -> None:
        if not self._loading:
            self._explain()
            self._later.start()

    def flush(self) -> None:
        """有没存的就马上存：开始任务、关窗口之前调。"""
        if self._later.isActive():
            self._later.stop()
            self.save()

    def save(self) -> None:
        try:
            settings.save_filter(self._home, self.filter())
        except OSError as error:
            self.say.emit(f"选门设置没保存上：{error}", True)
