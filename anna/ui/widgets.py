"""各页共用的小控件。"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Property, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from anna.ui import icons, theme


def label(text: str = "", size: int = 13, *, bold: bool = False, tone: str = "", wrap: bool = False, mono: bool = False) -> QLabel:
    """一段字。`tone` 是 2（次要）、muted（说明）、accent、warn、bad。"""
    result = QLabel(text)
    result.setFont(theme.font(size, bold, mono))
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setWordWrap(wrap)
    set_tone(result, tone)
    return result


def set_tone(widget: QWidget, tone: str) -> None:
    if widget.property("tone") != tone:
        widget.setProperty("tone", tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class Button(QPushButton):
    """按钮。`kind` 是 primary、stop、quiet；`picture` 是图标的名字。只有图标的按钮一定要给 `tip`。"""

    def __init__(self, text: str = "", clicked=None, *, kind: str = "", picture: str = "", tip: str = "", checkable: bool = False):
        super().__init__(text)
        self.picture = picture
        if kind:
            self.setProperty("kind", kind)
        if tip:
            self.setToolTip(tip)
        self.setAccessibleName(text or tip)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if clicked is not None:
            self.clicked.connect(lambda _checked=False: clicked())
        self.theme_changed()

    def show_picture(self, name: str) -> None:
        self.picture = name
        self.theme_changed()

    def theme_changed(self) -> None:
        if not self.picture:
            return
        palette = theme.current()
        color = {"primary": palette.on_accent, "stop": palette.bad}.get(self.property("kind"), palette.text2)
        self.setIcon(icons.icon(self.picture, color))
        self.setIconSize(QSize(18, 18))


class Switch(QAbstractButton):
    """开关。"""

    def __init__(self, on: bool = False, *, tip: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self._at = 1.0 if on else 0.0
        self._slide = QPropertyAnimation(self, b"position", self)
        self._slide.setDuration(130)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._move)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(38, 22)

    def _move(self, on: bool) -> None:
        self._slide.stop()
        self._slide.setEndValue(1.0 if on else 0.0)
        self._slide.start()

    def _get(self) -> float:
        return self._at

    def _set(self, value: float) -> None:
        self._at = value
        self.update()

    position = Property(float, _get, _set)

    def paintEvent(self, _event) -> None:  # noqa: N802
        palette = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        track = QRectF(1, self.height() / 2 - 10, 36, 20)
        painter.setPen(QColor(palette.accent if self.isChecked() or self.hasFocus() else palette.muted))
        painter.setBrush(QColor(palette.accent if self.isChecked() else palette.raised))
        painter.drawRoundedRect(track, 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.on_accent if self.isChecked() else palette.muted))
        painter.drawEllipse(QRectF(track.x() + 3 + self._at * 16, track.y() + 3, 14, 14))


class _NoWheel:
    """没点进去的时候不理滚轮：滚动页面路过它，不会把里面的值改掉。"""

    def _settle(self) -> None:
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Choice(_NoWheel, QComboBox):
    """下拉选择，右边画一个箭头。"""

    def __init__(self):
        super().__init__()
        self._settle()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        palette = theme.current()
        QPainter(self).drawPixmap(self.width() - 24, (self.height() - 16) // 2, icons.pixmap("down", 16, palette.text2 if self.isEnabled() else palette.muted))


class Number(_NoWheel, QSpinBox):
    """填整数的框。`step` 大于 1 时只收它的倍数，打别的数进来会往下取整。"""

    def __init__(self, low: int, high: int, unit: str = "", step: int = 1):
        super().__init__()
        self._settle()
        self.setRange(low, high)
        self.setSingleStep(step)
        if step > 1:
            self.setKeyboardTracking(False)     # 打字时等打完才算
        self.setSuffix(f" {unit}" if unit else "")

    def valueFromText(self, text: str) -> int:  # noqa: N802
        value = super().valueFromText(text)
        return value - value % self.singleStep()


class Decimal(_NoWheel, QDoubleSpinBox):
    def __init__(self, low: float, high: float, step: float, digits: int, unit: str = " 秒"):
        super().__init__()
        self._settle()
        self.setDecimals(digits)
        self.setRange(low, high)
        self.setSingleStep(step)
        self.setSuffix(unit)


class Card(QFrame):
    """一块内容。`body` 是往里放东西的竖排布局，`head` 是标题那一行。"""

    def __init__(self, title: str = "", *, note: str = "", margin: int = 14):
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(margin, margin - 2, margin, margin)
        self.body.setSpacing(10)
        self.head = QHBoxLayout()
        self.head.setSpacing(8)
        if title:
            self.head.addWidget(label(title, 14, bold=True))
            if note:
                self.head.addWidget(label(note, 12, tone="muted"))
            self.head.addStretch(1)
            self.body.addLayout(self.head)


class Segments(QWidget):
    """几个选一个，横着排。"""

    chosen = Signal(object)

    def __init__(self, choices: list[tuple[object, str]], value=None):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self._group = QButtonGroup(self)
        self._values = [value_ for value_, _text in choices]
        for index, (_value, text) in enumerate(choices):
            button = Button(text, checkable=True)
            self._group.addButton(button, index)
            row.addWidget(button)
        self._group.idClicked.connect(lambda index: self.chosen.emit(self._values[index]))
        self.set_value(value if value is not None else self._values[0])

    def value(self):
        index = self._group.checkedId()
        return self._values[index] if index >= 0 else None

    def set_value(self, value) -> None:
        if value in self._values:
            self._group.button(self._values.index(value)).setChecked(True)

    def button(self, value) -> QPushButton:
        return self._group.button(self._values.index(value))


class Flow(QLayout):
    """从左到右放，放不下就换行。"""

    def __init__(self, spacing: int = 6):
        super().__init__()
        self._items: list = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), move=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, move=True)

    def _place(self, rect: QRect, move: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x > rect.x() and x + size.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + self.spacing(), 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), size))
            x += size.width() + self.spacing()
            line = max(line, size.height())
        return y + line - rect.y()

    def clear(self) -> None:
        while self._items:
            widget = self._items.pop().widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()


class Column(QScrollArea):
    """能上下滚动的一列。往 `body` 里放东西。"""

    def __init__(self, spacing: int = 12, margins=(0, 0, 0, 0)):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)
        self.setWidget(inner)
        inner.installEventFilter(self)

    def eventFilter(self, inner, event) -> bool:  # noqa: N802
        """里面的东西最少要多宽，这一列就不能再窄，不然右边会被裁掉。"""
        if event.type() == QEvent.Type.LayoutRequest:
            self.setMinimumWidth(inner.minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width())
        return super().eventFilter(inner, event)


class Field(QWidget):
    """一行设置：左边是名字和说明，右边是控件。"""

    def __init__(self, name: str, control: QWidget, note: str = ""):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(label(name))
        if note:
            words.addWidget(label(note, 12, tone="muted", wrap=True))
        row.addLayout(words, 1)
        row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        control.setAccessibleName(name)


class Picture(QLabel):
    """按比例缩放显示一张图。"""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self._picture: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(160, 90)
        self.setProperty("tone", "muted")

    def show_picture(self, picture: QPixmap | None, text: str = "") -> None:
        self._picture = picture
        self.setText(text)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.current().raised))
        painter.drawRoundedRect(self.rect(), 8, 8)
        if self._picture is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            size = self._picture.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawPixmap(QRect(QPoint((self.width() - size.width()) // 2, (self.height() - size.height()) // 2), size), self._picture)
        painter.end()
        super().paintEvent(event)


class Toast(QLabel):
    """窗口底部冒出来又自己消失的一句话：保存好了、导出好了。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFont(theme.font(13))
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def say(self, text: str, *, bad: bool = False) -> None:
        palette = theme.current()
        self.setStyleSheet(f"background: {palette.bad if bad else palette.text}; color: {palette.surface}; border-radius: 8px; padding: 9px 16px;")
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 24)
        self.raise_()
        self.show()
        self._timer.start(6000 if bad else 2600)


def rule() -> QFrame:
    line = QFrame()
    line.setObjectName("rule")
    return line
