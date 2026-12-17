"""技能图标网格与跨档位拖放。"""
from PySide6.QtCore import Qt, QSize, QMimeData, Signal
from PySide6.QtGui import QDrag, QIcon, QPixmap, QPainter, QColor, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget,
                               QListWidgetItem, QPushButton, QMessageBox, QMenu)
from . import widgets as W
from .theme import C, FS_SMALL
import skill_presets as presets
from role_skills import CLASS_BY_NAME, icons

COLORS = ("#13ae73", "#488cf0", "#dca714", "#ee803e", "#e35167", "#88899e")
LABELS = ("快速", "标准", "较慢", "慢速", "极慢", "原值")


def rules_icon():
    """独立绘制调节图标，避免系统字体缺少符号。"""
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("#384e68"), 2.5))
    painter.setBrush(Qt.white)
    for x, y in ((11, 8), (25, 18), (15, 28)):
        painter.drawLine(3, y, 33, y)
        painter.drawEllipse(x-4, y-4, 8, 8)
    painter.end()
    return QIcon(pm)


def tile(key, path, index, note="", size=38, direction=None, casts=1):
    item = QListWidgetItem()
    pm = QPixmap(size, size + 5)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    if path:
        painter.drawPixmap(0, 0, size, size, QPixmap(str(path)))
    else:
        painter.fillRect(0, 0, size, size, QColor("#344256"))
        painter.setPen(Qt.white)
        painter.drawText(0, 0, size, size, Qt.AlignCenter, key[:4])
    if index is not None:
        painter.fillRect(0, size + 1, size, 4, QColor(COLORS[index]))
    if direction:
        painter.fillRect(0, 0, 17, 17, QColor("#18314b"))
        painter.setPen(Qt.white)
        arrow = {"DOWN":"↓", "UP":"↑", "LEFT":"←", "RIGHT":"→"}.get(direction, "•")
        painter.drawText(0, 0, 17, 17, Qt.AlignCenter, arrow)
    if casts > 1:
        painter.fillRect(size - 19, 0, 19, 15, QColor("#005b47"))
        painter.setPen(Qt.white)
        font = painter.font()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(size - 19, 0, 19, 15, Qt.AlignCenter, f"×{casts}")
        note += f" · 连按 {casts} 次"
    painter.end()
    item.setIcon(QIcon(pm))
    item.setToolTip(f"{key} · {LABELS[index]} {note}" if index is not None else key)
    item.setSizeHint(QSize(size + 10, size + 14))
    item.setData(Qt.UserRole, key)
    return item


class Tiles(QListWidget):
    moved = Signal(object, int)

    def __init__(self, kind, size=38):
        super().__init__()
        self.kind = kind
        self.setViewMode(QListWidget.IconMode)
        self.setMovement(QListWidget.Static)
        self.setResizeMode(QListWidget.Adjust)
        self.setIconSize(QSize(size, size + 5))
        self.setSpacing(1)
        self.setWrapping(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("""
          QListWidget {border:1px solid #e1e7ee; border-radius:8px; background:#f8fafc;}
          QListWidget::item {padding:1px; border-radius:5px;}
          QListWidget::item:hover {background:#dfebf3;}
          QListWidget::item:selected {background:#9ee7cc;}
        """)
        if kind != "library":
            self.setDragDropMode(QListWidget.DragDrop)
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            self.setSelectionMode(QListWidget.ExtendedSelection if kind == "speed" else QListWidget.SingleSelection)

    def startDrag(self, actions):
        if not self.selectedItems():
            return
        drag = QDrag(self)
        data = QMimeData()
        data.setData("application/x-skill-tile", b"1")
        drag.setMimeData(data)
        drag.setPixmap(self.selectedItems()[0].icon().pixmap(self.iconSize()))
        drag.exec(Qt.MoveAction)

    def dragEnterEvent(self, event):
        source = event.source()
        if source is self or (self.kind == "speed" and isinstance(source, Tiles)
                              and source.kind == "speed" and source.window() == self.window()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        self.dragEnterEvent(event)
        if not event.isAccepted():
            return
        src = event.source()
        pos = event.position().toPoint()
        target = self.itemAt(pos)
        dest = self.row(target) if target else self.count()
        if target and pos.x() > self.visualItemRect(target).center().x():
            dest += 1
        self.moved.emit([item.data(Qt.UserRole) for item in src.selectedItems()], dest)


class SpeedBoard(QWidget):
    changed = Signal()

    def __init__(self, model):
        super().__init__()
        self.model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 4)
        head = QHBoxLayout()
        head.addWidget(W.label("拖动调速 · 右键连按 · Ctrl 多选", FS_SMALL, C["text_muted"]))
        head.addStretch()
        reset = QPushButton("↺")
        reset.setToolTip("恢复默认速度")
        reset.clicked.connect(self.reset)
        head.addWidget(reset)
        layout.addLayout(head)
        self.bins, self.spins, self.rows = [], [], []
        for i, label in enumerate(LABELS):
            container = QWidget()
            row = QHBoxLayout(container)
            row.setContentsMargins(0, 0, 0, 0)
            info = QVBoxLayout()
            info.setAlignment(Qt.AlignVCenter)
            title = W.label("●  " + label, FS_SMALL, COLORS[i], bold=True)
            title.setFixedWidth(92)
            info.addWidget(title)
            if i < len(presets.SPEEDS):
                spin = W.DoubleSpinBox()
                spin.setRange(0.03, 10)
                spin.setSingleStep(0.05)
                spin.setSuffix(" s")
                spin.setFixedWidth(92)
                spin.valueChanged.connect(lambda v, n=i: self.change_seconds(n, v))
                self.spins.append(spin)
                info.addWidget(spin)
            else:
                info.addWidget(W.label("保留旧连招", FS_SMALL, C["text_muted"]))
            row.addLayout(info)
            grid = Tiles("speed", 32)
            grid.setContextMenuPolicy(Qt.CustomContextMenu)
            grid.customContextMenuRequested.connect(lambda pos, g=grid: self._cast_menu(g, pos))
            grid.moved.connect(lambda keys, _, n=i: self.assign(keys, n))
            row.addWidget(grid, 1)
            layout.addWidget(container)
            self.bins.append(grid)
            self.rows.append(container)
        layout.addStretch()

    def refresh(self):
        cfg = self.model.cfg
        for i, spin in enumerate(self.spins):
            spin.blockSignals(True)
            spin.setValue(cfg["_seconds"][i])
            spin.blockSignals(False)
        for grid in self.bins:
            grid.clear()
        images = icons(CLASS_BY_NAME.get(self.model.path.stem, ""))
        old = {k: {v} for k, v in cfg.get("_custom_delays", {}).items()}
        for name in self.model.group_names():
            for step in cfg[name].get("steps", []):
                if isinstance(step, dict) and "_legacy_delay" in step:
                    old.setdefault(step["key"], set()).add(step["_legacy_delay"])
        keys = dict.fromkeys(images)
        for name in self.model.group_names():
            for step in cfg[name].get("steps", []):
                key = step if isinstance(step, str) else step["key"]
                keys[key] = None
        for key in keys:
            i = 5 if key in old else presets.speed_index(cfg, key)
            note = " / ".join(f"{d:g}s" for d in sorted(old.get(key, [])))
            self.bins[i].addItem(tile(key, images.get(key), i, note, 32, casts=presets.casts(cfg, key)))
        self.rows[5].setVisible(bool(self.bins[5].count()))
        self.bins[5].setAcceptDrops(False)
        for grid in self.bins:
            grid.setFixedHeight(12 + 50 * max(1, min(4, (grid.count()+5)//6)))

    def _cast_menu(self, grid, pos):
        item = grid.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            grid.clearSelection()
            item.setSelected(True)
        keys = [it.data(Qt.UserRole) for it in grid.selectedItems()]
        menu = QMenu(self)
        for n, label in enumerate(("单次", "双击", "三击"), 1):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(all(presets.casts(self.model.cfg, k) == n for k in keys))
            action.triggered.connect(lambda _, count=n: self.set_casts(keys, count))
        menu.exec(grid.viewport().mapToGlobal(pos))

    def set_casts(self, keys, count):
        if count not in (1, 2, 3):
            raise ValueError("连按次数应为 1 到 3")
        mapping = self.model.cfg.setdefault("_casts", {})
        for key in keys:
            if count == 1:
                mapping.pop(key, None)
            else:
                mapping[key] = count
        self.model.mark_dirty()
        self.refresh()
        self.changed.emit()

    def change_seconds(self, i, value):
        self.model.cfg["_seconds"][i] = round(value, 2)
        self.model.mark_dirty()
        self.changed.emit()

    def assign(self, keys, index):
        if not keys or index >= len(self.spins):
            return
        presets.assign(self.model.cfg, self.model.group_names(), keys, index)
        self.model.mark_dirty()
        self.refresh()
        self.changed.emit()

    def reset(self):
        if QMessageBox.question(self, "恢复速度", "将当前角色所有技能恢复为标准档，清除旧连招的单独等待？") != QMessageBox.Yes:
            return
        self.model.cfg["_seconds"] = list(presets.SPEEDS)
        self.model.cfg["_speeds"] = {}
        keys = [grid.item(i).data(Qt.UserRole) for grid in self.bins for i in range(grid.count())]
        self.model.cfg["_custom_delays"] = {}
        self.model.mark_dirty()
        self.assign(keys, presets.DEFAULT)
