"""自绘控件：标题栏、任务卡片、侧栏卡片、截图显示、日志区。

这里刻意不用 QSS 能做的部分（勾选框对勾、圆点、圆角进度）手绘，
因为 QSS 画不了对勾图形，而 MaaEnd 那个「绿色圆角方块 + 白勾」是视觉重点。
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QPixmap, QPainter,
                           QPainterPath, QPen, QTextOption)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame,
                               QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout,
                               QWidget)

from .theme import C, FONT, FS_BASE, FS_SMALL, FS_TITLE


# ---------------------------------------------------------------- 防滚轮误触
#
# 默认情况下，鼠标滚轮划过 QSpinBox / QComboBox 就会改值 ——
# 想翻页时正好扫过某个「秒数」，数值就被悄悄改了（用户 2026-12-11 提的）。
# 这里统一改成：**必须先点选获得焦点，滚轮才生效**；
# 没焦点时忽略滚轮事件，让它冒泡给滚动区，页面照常滚动。


class SpinBox(QSpinBox):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class DoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class ComboBox(QComboBox):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


# ---------------------------------------------------------------- 基础件


class RoundCheck(QWidget):
    """MaaEnd 那种圆角方形勾选框（自绘，带白色对勾）。"""

    toggled = Signal(bool)

    def __init__(self, checked: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._enabled_visual = True
        self.setFixedSize(18, 18)
        self.setCursor(Qt.PointingHandCursor)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, value: bool, emit: bool = True) -> None:
        value = bool(value)
        if value != self._checked:
            self._checked = value
            self.update()
            if emit:
                self.toggled.emit(value)

    def setEnabledVisual(self, on: bool) -> None:
        self._enabled_visual = on
        self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.setChecked(not self._checked)

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(1.0, 1.0, 16.0, 16.0)

        if not self._enabled_visual:
            p.setPen(QPen(QColor(C["border"]), 1.2))
            p.setBrush(QColor(C["bg_sub"]))
            p.drawRoundedRect(rect, 4, 4)
            return

        if self._checked:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["accent"]))
            p.drawRoundedRect(rect, 4, 4)
            pen = QPen(QColor("#FFFFFF"))
            pen.setWidthF(1.9)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            path = QPainterPath(QPointF(4.7, 9.2))
            path.lineTo(7.5, 12.0)
            path.lineTo(13.2, 5.6)
            p.drawPath(path)
        else:
            p.setPen(QPen(QColor(C["border_strong"]), 1.2))
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(rect, 4, 4)


class LabeledCheck(QWidget):
    """「勾选框 + 文字」整体可点，用于「全选」。"""

    toggled = Signal(bool)

    def __init__(self, text: str, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(7)
        self.check = RoundCheck(checked)
        self.check.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        row.addWidget(self.check)
        row.addWidget(label(text, FS_SMALL, C["text_2"]))

    def isChecked(self) -> bool:  # noqa: N802
        return self.check.isChecked()

    def setChecked(self, value: bool) -> None:  # noqa: N802
        self.check.setChecked(value, emit=False)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.check.setChecked(not self.check.isChecked())
            self.toggled.emit(self.check.isChecked())


class Dot(QWidget):
    """状态圆点。"""

    COLORS = {
        "idle": "#C9CFD8",
        "running": C["accent"],
        "ok": C["accent"],
        "fail": C["danger"],
        "warn": C["warn"],
    }

    def __init__(self, state: str = "idle", parent: QWidget | None = None):
        super().__init__(parent)
        self._state = state
        self.setFixedSize(10, 10)

    def setState(self, state: str) -> None:  # noqa: N802
        if state != self._state:
            self._state = state
            self.update()

    def state(self) -> str:
        return self._state

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        color = QColor(self.COLORS.get(self._state, "#C9CFD8"))
        if self._state == "running":
            halo = QColor(color)
            halo.setAlpha(60)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QRectF(0, 0, 10, 10))
            p.setBrush(color)
            p.drawEllipse(QRectF(2.5, 2.5, 5, 5))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QRectF(2, 2, 6, 6))


class Collapsible(QWidget):
    """带折叠头的区块：点标题展开 / 收起。

    用在卡片展开区里，把「技能组」「刷新奖励机制」这类大块配置折起来，
    免得一张卡片撑到两屏高。
    """

    def __init__(self, title: str, subtitle: str = "", expanded: bool = False,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._expanded = bool(expanded)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.header = QPushButton()
        self.header.setProperty("class", "fold")
        self.header.setCursor(Qt.PointingHandCursor)
        self.header.setFixedHeight(34)
        self.header.clicked.connect(self.toggle)
        outer.addWidget(self.header)

        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(0, 0, 0, 0)
        self.content_lay.setSpacing(6)
        outer.addWidget(self.content)

        self._subtitle = subtitle
        self._sync()

    def set_content(self, widget: QWidget) -> None:
        self.content_lay.addWidget(widget)

    def set_expanded(self, on: bool) -> None:
        self._expanded = bool(on)
        self._sync()

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def is_expanded(self) -> bool:
        return self._expanded

    def _sync(self) -> None:
        arrow = "⌄" if self._expanded else "›"
        text = f"{arrow}    {self._title}"
        if self._subtitle:
            text += f"      {self._subtitle}"
        self.header.setText(text)
        self.content.setVisible(self._expanded)


def hline() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {C['border']}; border: none;")
    return line


def label(text: str, size: int = FS_BASE, color: str | None = None,
          bold: bool = False) -> QLabel:
    lb = QLabel(text)
    lb.setStyleSheet(
        f'font-family: "{FONT}"; font-size: {size}px; '
        f'font-weight: {"600" if bold else "400"}; '
        f'color: {color or C["text"]}; background: transparent;'
    )
    return lb


# ---------------------------------------------------------------- 标题栏


class TitleBar(QWidget):
    """自绘标题栏（窗口是无边框的）。"""

    def __init__(self, window: QWidget, title: str, version: str,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._win = window
        self.setFixedHeight(38)
        self.setObjectName("TitleBar")
        self.setStyleSheet(
            f"QWidget#TitleBar {{ background: {C['titlebar']}; "
            f"border-top-left-radius: 10px; border-top-right-radius: 10px; }}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 8, 0)
        row.setSpacing(9)

        logo = QLabel()
        logo.setFixedSize(22, 22)
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet("background: transparent;")
        from .paths import app_root
        _logo_path = app_root() / "poc" / "assets" / "ui" / "logo_64.png"
        if _logo_path.exists():
            pix = QPixmap(str(_logo_path)).scaled(
                22, 22, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo.setPixmap(pix)
        else:  # 图标文件缺失时退回文字方块
            logo.setText("安")
            logo.setStyleSheet(
                f"background: {C['accent']}; color: white; border-radius: 5px; "
                f'font-family: "{FONT}"; font-size: 12px; font-weight: 600;')
        row.addWidget(logo)

        row.addWidget(label(title, FS_SMALL, C["text"], bold=True))
        row.addWidget(label(version, FS_SMALL, C["text_muted"]))
        row.addStretch(1)

        for text, slot, cls in (
            ("—", self._win.showMinimized, "winbtn"),
            ("□", self._toggle_max, "winbtn"),
            ("✕", self._win.close, "close"),
        ):
            btn = QPushButton(text)
            btn.setProperty("class", cls)
            btn.setFixedSize(30, 24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            row.addWidget(btn)

    def _toggle_max(self) -> None:
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()

    # 拖动
    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802
        if event.buttons() & Qt.LeftButton and hasattr(self, "_drag_from"):
            if not self._win.isMaximized():
                self._win.move(event.globalPosition().toPoint() - self._drag_from)
            event.accept()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        self._toggle_max()


# ---------------------------------------------------------------- 任务卡片


class OptionRow(QWidget):
    """卡片展开后的一行选项。"""

    changed = Signal()

    def __init__(self, spec, value: Any, parent: QWidget | None = None):
        super().__init__(parent)
        self.spec = spec
        self._value = value

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        name = label(spec.label, FS_SMALL, C["text_2"])
        name.setFixedWidth(96)
        row.addWidget(name)

        if spec.kind == "int":
            box = SpinBox()
            box.setRange(spec.minimum, spec.maximum)
            box.setValue(int(value))
            box.setSingleStep(spec.step)
            box.setFixedWidth(92)
            if spec.suffix:
                box.setSuffix(" " + spec.suffix)
            box.valueChanged.connect(self._on_int)
            row.addWidget(box)
        elif spec.kind == "choice":
            box = ComboBox()
            for val, text in spec.choices:
                box.addItem(text, val)
            idx = box.findData(value)
            box.setCurrentIndex(max(0, idx))
            box.setFixedWidth(132)
            box.currentIndexChanged.connect(self._on_choice)
            row.addWidget(box)
        elif spec.kind == "bool":
            box = QCheckBox()
            box.setChecked(bool(value))
            box.toggled.connect(self._on_bool)
            row.addWidget(box)
        else:  # text
            from PySide6.QtWidgets import QLineEdit
            box = QLineEdit(str(value))
            box.setFixedWidth(180)
            box.textChanged.connect(self._on_text)
            row.addWidget(box)

        if spec.hint:
            hint = label(spec.hint, FS_SMALL, C["text_muted"])
            # 任务列表列变窄后，长提示会把整行顶出可视区；允许换行就不会被裁掉
            hint.setWordWrap(True)
            row.addWidget(hint, 1)
        else:
            row.addStretch(1)

    def _on_int(self, v): self._value = int(v); self.changed.emit()
    def _on_bool(self, v): self._value = bool(v); self.changed.emit()
    def _on_text(self, v): self._value = v; self.changed.emit()

    def _on_choice(self, _idx):
        box = self.sender()
        self._value = box.currentData()
        self.changed.emit()

    def value(self) -> Any:
        return self._value

    # 点在这一行的空白/文字上时不要把整张卡片折叠掉
    def mousePressEvent(self, event):  # noqa: N802
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802
        event.accept()


class BlockClicks(QWidget):
    """吃掉鼠标事件的容器。

    卡片里嵌大块控件（技能组编辑器）时必须包一层：
    否则点在编辑器空白处会冒泡到卡片，把整张卡片折叠掉。
    """

    def mousePressEvent(self, event):  # noqa: N802
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802
        event.accept()


class TaskCard(QFrame):
    """一个任务行：勾选框 + 图标 + 名称 + 选项摘要 + 展开箭头。"""

    toggled = Signal(str, bool)
    optionsChanged = Signal()

    def __init__(self, spec, options: dict, checked: bool = True,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.spec = spec
        self._expanded = False
        self._status = "idle"
        self._extra: QWidget | None = None
        self._extra_widget: QWidget | None = None

        self.setObjectName("Card")
        self.setProperty("state", "idle")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 0, 12, 0)
        outer.setSpacing(0)

        # ---- 主行
        self.head = QWidget()
        self.head.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self.head)
        row.setContentsMargins(0, 9, 0, 9)
        row.setSpacing(10)

        self.check = RoundCheck(checked)
        self.check.toggled.connect(lambda v: self.toggled.emit(self.spec.key, v))
        row.addWidget(self.check)

        icon = QLabel(spec.emoji)
        icon.setFixedWidth(24)
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet('font-family: "Segoe UI Emoji"; font-size: 17px; background: transparent;')
        row.addWidget(icon)

        row.addWidget(label(spec.label, FS_TITLE - 1, C["text"], bold=True))

        self.summary = label("", FS_SMALL, C["text_muted"])
        self.summary.setTextFormat(Qt.RichText)
        row.addWidget(self.summary)
        row.addStretch(1)

        self.status_text = label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.status_text)

        self.chevron = label("›", FS_TITLE + 2, C["text_muted"])
        self.chevron.setFixedWidth(14)
        self.chevron.setAlignment(Qt.AlignCenter)
        row.addWidget(self.chevron)

        outer.addWidget(self.head)

        # ---- 展开区
        self.body = QWidget()
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(40, 0, 4, 12)
        body_lay.setSpacing(8)
        self._option_rows: list[OptionRow] = []
        for opt in spec.options:
            value = options.get(opt.key, opt.default)
            opt_row = OptionRow(opt, value)
            opt_row.changed.connect(self._refresh_summary)
            self._option_rows.append(opt_row)
            body_lay.addWidget(opt_row)
        if spec.description:
            desc = label(spec.description, FS_SMALL, C["text_muted"])
            desc.setWordWrap(True)
            body_lay.addWidget(desc)
        self.body.setVisible(False)
        outer.addWidget(self.body)

        self._refresh_summary()

    # ---- 交互
    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.setExpanded(not self._expanded)

    def head_mouse_filter(self):
        return None

    def setExpanded(self, on: bool) -> None:  # noqa: N802
        self._expanded = bool(on)
        self.body.setVisible(self._expanded)
        self.chevron.setText("⌄" if self._expanded else "›")
        if self._expanded:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def isExpanded(self) -> bool:  # noqa: N802
        return self._expanded

    def isChecked(self) -> bool:  # noqa: N802
        return self.check.isChecked()

    def setChecked(self, value: bool) -> None:  # noqa: N802
        self.check.setChecked(value, emit=False)

    def add_extra(self, widget: QWidget) -> None:
        """在选项下面挂一块自定义区域（例如波动门的技能组编辑器）。

        widget 如果带有 `optionsChanged` 信号和 `extra_options()` 方法，
        它自己的状态会被并进 `options()`，跟着卡片一起持久化
        （「波动门·多角色」的角色勾选就是这么存的）。
        """
        if self._extra is not None:
            return
        # 大块控件不需要 40px 的缩进，撑满更好用
        self.body.layout().setContentsMargins(8, 0, 4, 12)
        wrap = BlockClicks()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(hline())
        lay.addWidget(widget)
        self._extra = wrap
        self._extra_widget = widget
        if hasattr(widget, "optionsChanged"):
            widget.optionsChanged.connect(self._on_extra_changed)
        self.body.layout().addWidget(wrap)

    def _on_extra_changed(self) -> None:
        self._refresh_summary()
        self.optionsChanged.emit()

    def options(self) -> dict:
        opts = {row.spec.key: row.value() for row in self._option_rows}
        extra = getattr(self, "_extra_widget", None)
        if extra is not None and hasattr(extra, "extra_options"):
            try:
                opts.update(extra.extra_options())
            except Exception:  # noqa: BLE001
                pass
        return opts

    # ---- 状态
    def setStatus(self, status: str, text: str = "") -> None:  # noqa: N802
        self._status = status
        self.setProperty("state", status)
        self.style().unpolish(self)
        self.style().polish(self)
        self.status_text.setText(text)
        color = {"running": C["accent_text"], "ok": C["accent_text"],
                 "fail": C["danger"], "idle": C["text_muted"]}.get(status, C["text_muted"])
        self.status_text.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color}; background: transparent;'
        )

    def _refresh_summary(self) -> None:
        self.summary.setText(self.spec.summary(self.options()))


# ---------------------------------------------------------------- 侧栏卡片


class SideCard(QFrame):
    """右侧栏的卡片：标题行 + 内容区，标题行可点击折叠。"""

    def __init__(self, title: str, icon: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SideCard")
        self._collapsed = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        self.head = QWidget()
        head_lay = QHBoxLayout(self.head)
        head_lay.setContentsMargins(0, 0, 0, 0)
        head_lay.setSpacing(6)
        if icon:
            ic = QLabel(icon)
            ic.setStyleSheet('font-family: "Segoe UI Emoji"; font-size: 13px; background: transparent;')
            head_lay.addWidget(ic)
        head_lay.addWidget(label(title, FS_BASE, C["text"], bold=True))
        head_lay.addStretch(1)
        self._chev = label("⌄", FS_BASE, C["text_muted"])
        head_lay.addWidget(self._chev)
        lay.addWidget(self.head)

        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(8)
        lay.addWidget(self.body)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() != Qt.LeftButton or not self.head.geometry().contains(event.pos()):
            return super().mouseReleaseEvent(event)
        self._collapsed = not self._collapsed
        self.body.setVisible(not self._collapsed)
        self._chev.setText("⌃" if self._collapsed else "⌄")


# ---------------------------------------------------------------- 截图


class ShotView(QWidget):
    """实时截图显示区（16:9，自动等比缩放）。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pix: QPixmap | None = None
        self.setMinimumHeight(120)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            f"background: {C['bg_sub']}; border: 1px solid {C['border']}; border-radius: 8px;"
        )
        self._placeholder = "未连接"
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def setPlaceholder(self, text: str) -> None:  # noqa: N802
        self._placeholder = text
        self._pix = None
        self.update()

    def setImage(self, image) -> None:  # noqa: N802
        """image: QImage。"""
        self._pix = QPixmap.fromImage(image)
        self.update()

    def clear(self) -> None:
        self._pix = None
        self.update()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self._pix is None or self._pix.isNull():
            p.setPen(QColor(C["text_muted"]))
            f = QFont(FONT, 9)
            p.setFont(f)
            p.drawText(rect, Qt.AlignCenter, self._placeholder)
            return
        scaled = self._pix.scaled(rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = rect.x() + (rect.width() - scaled.width()) // 2
        y = rect.y() + (rect.height() - scaled.height()) // 2
        p.drawPixmap(x, y, scaled)


# ---------------------------------------------------------------- 日志


class LogView(QPlainTextEdit):
    """带颜色的日志区。

    识别两类着色来源：
    1. 子进程输出的 **ANSI 颜色码**（`\\x1b[94m…\\x1b[0m`，刷图脚本按门颜色标记奖励）；
    2. 按关键字兜底（错误红、警告黄、完成绿）。
    """

    _ANSI = {
        "30": "#8A8F98", "31": "#F05252", "32": "#3ECF5A", "33": "#F2C200",
        "34": "#2E86FF", "35": "#A855F7", "36": "#36D1C4", "37": "#C9CFD8",
        "90": "#8A8F98", "91": "#FF6B6B", "92": "#4ADE80", "93": "#FACC15",
        "94": "#60A5FA", "95": "#C084FC", "96": "#22D3EE", "97": "#E5E7EB",
    }

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Log")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setMaximumBlockCount(4000)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setPlaceholderText("暂无日志")

    def _parse_ansi(self, text: str) -> str | None:
        """有 ANSI 码就转成 HTML（一行里可以多种颜色），没有返回 None。"""
        if "\x1b[" not in text:
            return None
        out = []
        pos = 0
        cur = None
        for m in re.finditer(r"\x1b\[(\d+)m", text):
            seg = html.escape(text[pos:m.start()])
            if seg:
                out.append(f'<span style="color:{cur};">{seg}</span>' if cur else seg)
            code = m.group(1)
            if code == "0":
                cur = None
            elif code in self._ANSI:
                cur = self._ANSI[code]
            else:
                cur = None
            pos = m.end()
        seg = html.escape(text[pos:])
        if seg:
            out.append(f'<span style="color:{cur};">{seg}</span>' if cur else seg)
        return "".join(out)

    def append_line(self, text: str) -> None:
        html_line = self._parse_ansi(text)
        if html_line is not None:
            self.appendHtml(html_line)
        else:
            low = text.lower()
            if any(k in low for k in ("error", "fail", "traceback", "退出码", "异常", "错误")) \
                    or "[失败]" in text:
                color = C["danger"]
            elif any(k in low for k in ("warn", "警告", "提示")):
                color = C["warn"]
            elif any(k in low for k in ("完成", "全部成功", "  ok", "ok=true")) or "✅" in text:
                color = C["accent_text"]
            else:
                color = C["text_2"]
            escaped = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
            self.appendHtml(f'<span style="color:{color};">{escaped}</span>')
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())


class ScrollList(QScrollArea):
    """竖向卡片列表容器。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self._host = QWidget()
        self.lay = QVBoxLayout(self._host)
        self.lay.setContentsMargins(0, 0, 6, 0)
        self.lay.setSpacing(8)
        self.lay.addStretch(1)
        self.setWidget(self._host)

    def add(self, widget: QWidget) -> None:
        self.lay.insertWidget(self.lay.count() - 1, widget)

    def clear(self) -> None:
        while self.lay.count() > 1:
            item = self.lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
