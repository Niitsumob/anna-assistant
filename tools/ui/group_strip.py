"""技能库拖入时复制组引用，释放顺序内部拖动时只移动一个位置。"""
from PySide6.QtCore import Qt, Signal, QSize, QMimeData
from PySide6.QtGui import QDrag, QPainter, QPen, QColor
from PySide6.QtWidgets import (QListWidget, QAbstractItemView, QFrame, QVBoxLayout,
                               QHBoxLayout, QGridLayout, QPushButton, QScrollArea,
                               QLabel, QWidget, QLineEdit, QMenu)


class GroupStrip(QListWidget):
    inserted = Signal(str, int)
    reordered = Signal()
    addRequested = Signal()
    removeRequested = Signal()

    def __init__(self, model, library=False):
        super().__init__()
        self.skill_model = model
        self.library = library
        self.drag_row = -1
        self.marker = None
        self.setIconSize(QSize(26, 28))
        self.setFlow(QListWidget.LeftToRight)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragDropMode((QAbstractItemView.DragOnly if library else QAbstractItemView.DragDrop))
        self.setDragEnabled(True)
        self.setAcceptDrops(not library)
        self.setSpacing(3)
        self.setStyleSheet("""
            QListWidget { background:#f6f8fb; border:1px solid #dce4ed; border-radius:9px; padding:2px; }
            QListWidget::item {background:white; padding:4px 8px; border:1px solid #e0e7ef;
                               border-radius:6px; color:#28405c;}
            QListWidget::item:hover {border-color:#7bcfb4; background:#f0fbf7;}
            QListWidget::item:selected {background:#daf7eb; color:#006c50; border-color:#53c397;}
        """)
        if library:
            self.setToolTip("拖到左侧释放顺序，或双击追加")
        else:
            self.setWrapping(False)
            self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setFixedHeight(62)
            self.setContextMenuPolicy(Qt.CustomContextMenu)
            self.customContextMenuRequested.connect(self._order_menu)
            self.setToolTip("右键技能组移除本次，右键空白处添加")

    def _order_menu(self, pos):
        item = self.itemAt(pos)
        menu = QMenu(self)
        if item is not None:
            self.setCurrentItem(item)
            menu.addAction("从释放顺序移除", self.removeRequested.emit)
        menu.addAction("添加技能组", self.addRequested.emit)
        menu.exec(self.viewport().mapToGlobal(pos))

    def startDrag(self, actions):
        self.drag_row = self.currentRow()
        if self.drag_row < 0:
            return
        drag = QDrag(self)
        data = QMimeData()
        data.setData("application/x-anna-group", b"1")
        drag.setMimeData(data)
        pm = self.viewport().grab(self.visualItemRect(self.currentItem()))
        drag.setPixmap(pm)
        drag.setHotSpot(pm.rect().center())
        try:
            drag.exec(Qt.CopyAction if self.library else Qt.MoveAction)
        finally:
            self.drag_row = -1
            self._mark(None)

    def _allowed(self, src):
        return (not self.library and isinstance(src, GroupStrip)
                and src.skill_model is self.skill_model and (src is self or src.library)
                and 0 <= src.drag_row < src.count())

    def _position(self, x):
        for i in range(self.count()):
            rect = self.visualItemRect(self.item(i))
            if x < rect.center().x():
                return i, rect.left()-2
        end = self.visualItemRect(self.item(self.count()-1)).right()+2 if self.count() else 4
        return self.count(), end

    def _mark(self, x):
        self.marker = x
        self.viewport().update()

    def dragEnterEvent(self, event):
        if self._allowed(event.source()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if not self._allowed(event.source()):
            event.ignore()
            return
        x = event.position().toPoint().x()
        bar = self.horizontalScrollBar()
        if x < 20 or x > self.viewport().width()-20:
            bar.setValue(bar.value() + (-12 if x < 20 else 12))
        self._mark(self._position(x)[1])
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._mark(None)
        event.accept()

    def dropEvent(self, event):
        self._mark(None)
        src = event.source()
        if not self._allowed(src):
            event.ignore()
            return
        dest = self._position(event.position().toPoint().x())[0]
        row = src.drag_row
        if src is self:
            dest -= int(dest > row)
            if row != dest:
                self.insertItem(dest, self.takeItem(row))
                self.setCurrentRow(dest)
                self.reordered.emit()
        else:
            self.inserted.emit(src.item(row).data(Qt.UserRole), dest)
        event.acceptProposedAction()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if not self.library and not self.count() and event.button() == Qt.LeftButton:
            self.addRequested.emit()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.marker is None and (self.library or self.count()):
            return
        painter = QPainter(self.viewport())
        if self.marker is not None:
            painter.setPen(QPen(QColor("#00ac77"), 3))
            painter.drawLine(self.marker, 5, self.marker, self.viewport().height()-5)
        else:
            painter.setPen(QColor("#637993"))
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, "＋  拖入技能组，或点击选择")
        painter.end()

class GroupChooser(QFrame):
    """内联选择器。保留已编排的顺序，允许连续点击追加。"""
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("groupChooser")
        self.setStyleSheet("""
            QFrame#groupChooser {background:#f5f8fb;border:1px solid #dfe6ef;border-radius:10px;}
            QPushButton#pickCard {background:white; border:1px solid #dee6ee; border-radius:9px;}
            QPushButton#pickCard:hover {background:#eefff8;border:1px solid #43bb92;}
            QPushButton#pickCard:pressed {background:#ccf6e4;}
            QLabel {background:transparent; border:none; color:#233c57;}
            QScrollArea {border:0;background:transparent;}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        head = QHBoxLayout()
        title = QLabel("添加技能组")
        title.setStyleSheet("font-weight:600;color:#173753;")
        head.addWidget(title)
        hint = QLabel("点击追加，可重复")
        hint.setStyleSheet("color:#71829a;font-size:12px;")
        head.addWidget(hint)
        head.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索技能组")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(154)
        self.search.textChanged.connect(self._filter)
        head.addWidget(self.search)
        self.close_btn = QPushButton("×")
        self.close_btn.setFixedSize(30, 28)
        self.close_btn.setToolTip("收起选择器")
        head.addWidget(self.close_btn)
        layout.addLayout(head)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("cardHost")
        host.setStyleSheet("QWidget#cardHost {background:transparent;}")
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(6)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.grid.setAlignment(Qt.AlignTop)
        self.area.setWidget(host)
        self.cards = {}
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.area)
        layout.addWidget(self.empty)
        self.hide()

    def populate(self, entries):
        for btn in self.cards.values():
            self.grid.removeWidget(btn)
            btn.hide()
            btn.deleteLater()
        self.cards.clear()
        for name, icons in entries:
            btn = QPushButton(self.area.widget())
            btn.setObjectName("pickCard")
            btn.setFixedHeight(74)
            btn.setAccessibleName(name)
            btn.setToolTip(f"{name} · {len(icons)} 个技能")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, n=name: self.picked.emit(n))
            content = QVBoxLayout(btn)
            content.setContentsMargins(10, 5, 10, 7)
            content.setSpacing(2)
            line = QHBoxLayout()
            label = QLabel(btn.fontMetrics().elidedText(name, Qt.ElideRight, 136))
            label.setTextFormat(Qt.PlainText)
            label.setStyleSheet("font-weight:600;")
            line.addWidget(label)
            line.addStretch()
            count = QLabel(f"{len(icons)} 步")
            count.setStyleSheet("color:#70829a;font-size:11px;")
            line.addWidget(count)
            add = QLabel("＋")
            add.setStyleSheet("color:#009b69;font-size:17px;font-weight:600;")
            line.addWidget(add)
            content.addLayout(line)
            preview = QHBoxLayout()
            preview.setSpacing(3)
            for icon in icons[:4]:
                pic = QLabel()
                pic.setPixmap(icon.pixmap(29, 32))
                preview.addWidget(pic)
            if len(icons) > 4:
                preview.addWidget(QLabel(f"+{len(icons)-4}"))
            if not icons:
                preview.addWidget(QLabel("尚未添加技能"))
            preview.addStretch()
            content.addLayout(preview)
            for child in btn.findChildren(QLabel):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
            btn.setEnabled(bool(icons))
            self.cards[name] = btn
        self._filter(self.search.text())

    def _filter(self, text):
        n = 0
        for name, btn in self.cards.items():
            self.grid.removeWidget(btn)
            visible = text.strip().casefold() in name.casefold()
            btn.setVisible(visible)
            if visible:
                self.grid.addWidget(btn, n//2, n%2)
                n += 1
        self.empty.setText("没有匹配的组" if self.cards else "请先在右侧新建或导入技能组")
        self.empty.setVisible(not n)
        self.area.setVisible(bool(n))
        self.area.setFixedHeight(min(3, (n+1)//2)*80)
