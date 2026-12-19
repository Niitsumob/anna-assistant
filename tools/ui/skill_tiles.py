"""技能图标网格与跨档位拖放。"""
from PySide6.QtCore import Qt, QSize, QMimeData, Signal
from PySide6.QtGui import QDrag, QIcon, QPixmap, QPainter, QColor, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget,
                               QListWidgetItem, QPushButton, QMessageBox)
from . import widgets as W
from .skill_names import skill_name
from .theme import C, FS_SMALL
import skill_presets as presets
from role_skills import CLASS_BY_NAME, COMMON, CURRENT_PET, PETS, icons

COLORS = ("#13ae73", "#488cf0", "#dca714", "#ee803e", "#e35167", "#88899e")
LABELS = ("快速", "标准", "较慢", "慢速", "极慢", "原值")


def tile(key, path, index, note="", size=38, direction=None, casts=1, hold=0):
    item = QListWidgetItem()
    pm = QPixmap(size, size + 5)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    if key == CURRENT_PET:
        half = size // 2
        for i, icon in enumerate(list(PETS.values())[:4]):
            painter.drawPixmap((i % 2)*half, (i // 2)*half, half, half, QPixmap(str(icon)))
    elif path:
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
        badge = 19 if casts < 10 else 25
        painter.fillRect(size - badge, 0, badge, 15, QColor("#005b47"))
        painter.setPen(Qt.white)
        font = painter.font()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(size - badge, 0, badge, 15, Qt.AlignCenter, f"×{casts}")
        note += f" · 连按 {casts} 次"
    if hold:
        painter.fillRect(0, size-13, size, 13, QColor("#184786"))
        painter.setPen(Qt.white)
        font = painter.font()
        font.setPixelSize(10)
        painter.setFont(font)
        painter.drawText(0, size-13, size, 13, Qt.AlignCenter, f"{hold:g}s")
        note += f" · 每次长按 {hold:g} 秒"
    painter.end()
    item.setIcon(QIcon(pm))
    name = skill_name(key)
    if key == CURRENT_PET or key in PETS:
        name = f"当前宠物 · 自动匹配已收录的 {len(PETS)} 种图标"
    tip = f"{name} · {LABELS[index]} {note}" if index is not None else name
    if key == CURRENT_PET or key in PETS:
        previews = [f'<img src="{p.resolve().as_uri()}" width="32" height="32">'
                    for p in PETS.values() if p.is_file()]
        gallery = "<br>".join(" ".join(previews[i:i+5]) for i in range(0, len(previews), 5))
        tip = (f"<b>{tip}</b><br>只需添加一次，换号后无需重设。<br>"
               f"{gallery}<br>未识别到已收录的宠物时会跳过。")
    item.setToolTip(tip)
    item.setData(Qt.AccessibleTextRole, name)
    item.setSizeHint(QSize(size + 10, size + 14))
    item.setData(Qt.UserRole, key)
    return item


CAST_LABELS = ("单次", "双击", "自定义")
CHOICE_STYLE = """
    QPushButton {padding:4px 7px; border:1px solid #dce5ee; border-radius:6px; color:#304963; background:white;}
    QPushButton:hover {border-color:#50c599;}
    QPushButton:checked {background:#dcf8ee; border-color:#34bb8f; color:#006448;}
    QPushButton:disabled {color:#9caabb; background:#f5f7fa;}
"""


class Tiles(QListWidget):
    moved = Signal(object, int)
    placed = Signal(str, int, bool)

    def __init__(self, kind, size=38):
        super().__init__()
        self.kind = kind
        self.sources = ()
        self.marker = None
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
        if kind == "library":
            self.setDragDropMode(QListWidget.DragOnly)
            self.setDragEnabled(True)
        else:
            self.setDragDropMode(QListWidget.DragDrop)
            self.setDragEnabled(True)
            self.setAcceptDrops(True)
            # IconMode + Static 会单独禁用 viewport 收件，列表本身启用还不够。
            self.viewport().setAcceptDrops(True)
            self.setSelectionMode(QListWidget.ExtendedSelection if kind == "speed" else QListWidget.SingleSelection)

    def startDrag(self, actions):
        if not self.selectedItems():
            return
        drag = QDrag(self)
        data = QMimeData()
        data.setData("application/x-skill-tile", b"1")
        drag.setMimeData(data)
        drag.setPixmap(self.selectedItems()[0].icon().pixmap(self.iconSize()))
        drag.exec(Qt.CopyAction if self.kind == "library" else Qt.MoveAction)

    def dragEnterEvent(self, event):
        source = event.source()
        if source is self or source in self.sources or (self.kind == "speed" and isinstance(source, Tiles)
                              and source.kind == "speed" and source.window() == self.window()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def _placement(self, pos, external):
        # 中间一半用于替换，两边及缝隙用于插入。内部排序始终只移动。
        for row in range(self.count()):
            rect = self.visualItemRect(self.item(row))
            if not rect.adjusted(-2, 0, 2, 0).contains(pos):
                continue
            edge = rect.width() // 4
            if external and rect.adjusted(edge, 0, -edge, 0).contains(pos):
                return row, True, rect.adjusted(1, 1, -1, -1)
            after = pos.x() > rect.center().x()
            rect.moveLeft(rect.right() if after else rect.left())
            rect.setWidth(2)
            return row + int(after), False, rect
        return self.count(), False, None

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted() and self.kind == "steps":
            pos = event.position().toPoint()
            bar = self.verticalScrollBar()
            if pos.y() < 10 or pos.y() > self.viewport().height() - 10:
                bar.setValue(bar.value() + (-1 if pos.y() < 10 else 1))
            self.marker = self._placement(pos, event.source() in self.sources)[2]
            self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.marker is not None:
            painter = QPainter(self.viewport())
            painter.setPen(QPen(QColor("#00a875"), 2))
            painter.drawRoundedRect(self.marker, 4, 4)
            painter.end()

    def dragLeaveEvent(self, event):
        self.marker = None
        self.viewport().update()
        event.accept()

    def dropEvent(self, event):
        self.marker = None
        self.viewport().update()
        self.dragEnterEvent(event)
        if not event.isAccepted():
            return
        src = event.source()
        keys = [item.data(Qt.UserRole) for item in src.selectedItems()]
        if not keys:
            event.ignore()
            return
        if self.kind == "speed":
            self.moved.emit(keys, 0)
            return
        dest, replace, _ = self._placement(event.position().toPoint(), src in self.sources)
        if src in self.sources:
            self.placed.emit(keys[0], dest, replace)
        else:
            self.moved.emit(keys, dest)


class SpeedBoard(QWidget):
    changed = Signal()

    def __init__(self, model):
        super().__init__()
        self.model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 4)
        head = QHBoxLayout()
        head.addWidget(W.label("拖动调速 · Ctrl 多选 · 该角色所有组共享速度", FS_SMALL, C["text_muted"]))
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
            if key in COMMON:
                continue
            i = 5 if key in old else presets.speed_index(cfg, key)
            note = " / ".join(f"{d:g}s" for d in sorted(old.get(key, [])))
            self.bins[i].addItem(tile(key, images.get(key), i, note, 32))
        self.rows[5].setVisible(bool(self.bins[5].count()))
        self.bins[5].setAcceptDrops(False)
        self.bins[5].viewport().setAcceptDrops(False)
        for grid in self.bins:
            grid.setFixedHeight(12 + 50 * max(1, min(4, (grid.count()+5)//6)))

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
