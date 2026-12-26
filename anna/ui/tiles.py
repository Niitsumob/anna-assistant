"""技能图标块和可以拖动排序的列表。技能页的步骤、图标库、释放速度，选门页的奖励都用它们。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from anna.ui import icons, theme

MIME = "application/x-anna-key"
KEY = Qt.ItemDataRole.UserRole
#: 图标下面的小字、右上角的标记（次数、方向）、左上角的标记（长按）
NOTE, BADGE, HOLD = KEY + 1, KEY + 2, KEY + 3
#: 拖到离上下边多近（像素）开始滚动，每次滚多少
EDGE, SCROLL_STEP = 28, 8


@lru_cache(maxsize=2048)
def picture(path: str, size: int, ratio: float = 2.0) -> QPixmap:
    image = QPixmap(path)
    if image.isNull():
        return image
    image = image.scaled(round(size * ratio), round(size * ratio), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    image.setDevicePixelRatio(ratio)
    return image


class TilePainter(QStyledItemDelegate):
    """画一块：圆角底、图标、下面一行小字、角上的标记。"""

    def __init__(self, parent, size: int, note: bool):
        super().__init__(parent)
        self._size, self._note = size, note

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        return QSize(self._size + 12, self._size + (26 if self._note else 12))

    def paint(self, painter: QPainter, option, index) -> None:
        palette = theme.current()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5)
        chosen, over = bool(option.state & QStyle.StateFlag.State_Selected), bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.setPen(QPen(QColor(palette.accent if chosen or over else palette.line), 1.6 if chosen else 1))
        painter.setBrush(QColor(palette.accent_soft if chosen else palette.raised))
        painter.drawRoundedRect(area, 7, 7)
        box = QRect(option.rect.x() + 6, option.rect.y() + 6, self._size, self._size)
        image = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(image, QPixmap) and not image.isNull():
            painter.drawPixmap(box, image)
        else:
            painter.setPen(QColor(palette.text))
            painter.setFont(theme.font(14, True))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, str(index.data(Qt.ItemDataRole.DisplayRole) or "?"))
        if self._note:
            painter.setPen(QColor(palette.text2))
            painter.setFont(theme.font(11))
            painter.drawText(QRect(option.rect.x(), box.bottom() + 2, option.rect.width(), 16), Qt.AlignmentFlag.AlignCenter, str(index.data(NOTE) or ""))
        for text, right in ((index.data(BADGE), True), (index.data(HOLD), False)):
            if text:
                painter.setFont(theme.font(11, True))
                width = painter.fontMetrics().horizontalAdvance(text) + 8
                tag = QRectF(option.rect.right() - width - 1 if right else option.rect.x() + 2, option.rect.y() + 2, width, 16)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(palette.accent))
                painter.drawRoundedRect(tag, 5, 5)
                painter.setPen(QColor(palette.on_accent))
                painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class Tiles(QListWidget):
    """一排图标，放不下就换行。

    `take` 为真时能放进来：自己的拖动是换次序（发 `moved(原来的位置, 新位置)`），别处拖来的是插入
    （发 `inserted(标识, 位置)`）。放下以后由页面改数据再重画，列表自己不改。
    `ordered` 为假时里面的次序是固定的（释放速度的每一档）：提示放进哪一框，不提示插在哪，也不收自己的。
    """

    moved = Signal(int, int)
    inserted = Signal(str, int)

    def __init__(self, size: int = 40, *, note: bool = True, take: bool = False, single_line: bool = False,
                 ordered: bool = True):
        super().__init__()
        self._take, self._ordered = take, ordered
        self._mark: QRect | None = None
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(not single_line)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setSpacing(3)
        self.setItemDelegate(TilePainter(self, size, note))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        # 拖放是发给 viewport 的，上面的 setMovement 把它那边关掉了；只开列表自己这边，事件会被滚动区域直接丢掉
        self.setAcceptDrops(take)
        self.viewport().setAcceptDrops(take)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    def add(self, key: str, image: Path | None, *, name: str = "", note: str = "", badge: str = "", hold: str = "") -> QListWidgetItem:
        item = QListWidgetItem(name or key)
        item.setData(KEY, key)
        if image is not None:
            item.setData(Qt.ItemDataRole.DecorationRole, picture(str(image), 40))
        for role, text in ((NOTE, note), (BADGE, badge), (HOLD, hold)):
            item.setData(role, text)
        item.setToolTip(name or key)
        self.addItem(item)
        return item

    # ------------------------------------------------------------ 拖
    def startDrag(self, _actions) -> None:  # noqa: N802
        item = self.currentItem()
        if item is None:
            return
        data = QMimeData()
        data.setData(MIME, str(item.data(KEY)).encode())
        drag = QDrag(self)
        drag.setMimeData(data)
        image = item.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(image, QPixmap):
            drag.setPixmap(image)
            drag.setHotSpot(QPoint(20, 20))
        # 拖着的时候别的框收不到鼠标，由拖的这一边定时看鼠标在不在某个框的边上
        timer = QTimer(self)
        timer.timeout.connect(self._scroll_near_edge)
        timer.start(30)
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            timer.stop()
            timer.deleteLater()

    def _scroll_near_edge(self) -> None:
        """拖到能滚动的框（列表自己，或者外面整页）的上下边上，就往那边滚。"""
        window, at = self.window(), QCursor.pos()
        widget = window.childAt(window.mapFromGlobal(at)) or self       # 拖出窗口了：滚自己所在的那一页
        while widget is not None:
            if isinstance(widget, QAbstractScrollArea) and not (isinstance(widget, Tiles) and not widget._take):
                view, bar = widget.viewport(), widget.verticalScrollBar()
                y = view.mapFromGlobal(at).y()
                old = bar.value()
                bar.setValue(old + SCROLL_STEP * ((y > view.height() - EDGE) - (y < EDGE)))
                if bar.value() != old:
                    if isinstance(widget, Tiles) and widget._mark is not None:
                        widget._show_mark(view.mapFromGlobal(at))       # 内容动了，插入的位置也跟着变
                    return
            widget = widget.parentWidget()

    def _place(self, at: QPoint) -> int:
        """放在这里是第几个。"""
        for row in range(self.count()):
            rect = self.visualItemRect(self.item(row))
            if at.y() < rect.bottom() and (at.y() < rect.top() or at.x() < rect.center().x()):
                return row
        return self.count()

    def _show_mark(self, at: QPoint | None) -> None:
        row = -1 if at is None else self._place(at)
        if at is None:
            self._mark = None
        elif not self._ordered:
            self._mark = self.viewport().rect().adjusted(1, 1, -2, -2)
        elif row < self.count():
            rect = self.visualItemRect(self.item(row))
            self._mark = QRect(rect.x() - 3, rect.y(), 3, rect.height())
        elif self.count():
            rect = self.visualItemRect(self.item(self.count() - 1))
            self._mark = QRect(rect.right() + 1, rect.y(), 3, rect.height())
        else:
            self._mark = QRect(2, 4, 3, max(20, self.viewport().height() - 8))
        self.viewport().update()

    def _welcome(self, event) -> bool:
        return self._take and event.mimeData().hasFormat(MIME) and (self._ordered or event.source() is not self)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        event.setAccepted(self._welcome(event))

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._welcome(event):
            self._show_mark(event.position().toPoint())
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        self._show_mark(None)

    def dropEvent(self, event) -> None:  # noqa: N802
        row = self._place(event.position().toPoint())
        self._show_mark(None)
        event.acceptProposedAction()
        self.drop(bytes(event.mimeData().data(MIME)).decode(), row, own=event.source() is self)

    def drop(self, key: str, row: int, *, own: bool) -> None:
        if not own:
            self.inserted.emit(key, row)
            return
        old = self.currentRow()
        new = row - (row > old)
        if old >= 0 and new != old:
            self.moved.emit(old, new)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._mark is not None:
            painter = QPainter(self.viewport())
            if self._ordered:
                painter.fillRect(self._mark, QColor(theme.current().accent))
            else:
                painter.setPen(QPen(QColor(theme.current().accent), 2))
                painter.drawRoundedRect(self._mark, 7, 7)

    def theme_changed(self) -> None:
        self.viewport().update()


def gate_icon(color: str, size: int = 20) -> QIcon:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    icons.paint_gate(painter, QRectF(0, 0, size * 2, size * 2), color, width=2)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)
