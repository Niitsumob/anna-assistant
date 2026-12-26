"""颜色、字体和全局样式。浅色深色各一套，默认跟随系统。

界面经常和游戏并排开着，或者盖在游戏上，所以底色压得比较平，只有要人注意的东西才有颜色：青绿是可以按、
已经选上的，橙是要留意，红是出错和停止。门的六种颜色只用在和门有关的地方。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

from anna.vision.templates import DATA

FAMILY = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"]
MONO = ["Cascadia Mono", "Consolas", "Microsoft YaHei UI"]


@dataclass(frozen=True)
class Palette:
    ground: str         # 窗口底
    surface: str        # 卡片
    raised: str         # 卡片里再凸出来一层的：输入框、图块
    line: str
    text: str
    text2: str
    muted: str
    accent: str
    accent_hover: str
    accent_soft: str
    on_accent: str
    warn: str
    warn_soft: str
    bad: str
    bad_soft: str
    tick: str           # 勾选框里的对号，图片名


LIGHT = Palette("#EBEFF2", "#FFFFFF", "#F4F7F9", "#D5DDE4", "#15212B", "#465664", "#6B7A88",
                "#0B7A75", "#096661", "#D6EDEB", "#FFFFFF", "#965200", "#FCEFD9", "#B3261E", "#FAE3E1", "tick_light.png")
DARK = Palette("#11171C", "#1A2229", "#232D36", "#33404B", "#E7EDF2", "#B3C0CB", "#8796A3",
               "#3FC5B9", "#5AD5CA", "#173B3B", "#05201E", "#F0B45E", "#3B2D17", "#FF8D83", "#42211F", "tick_dark.png")

#: 六种门的颜色。彩门画成渐变，单色的地方用这里的粉
GATES = {"blue": "#2F86F6", "green": "#35B457", "yellow": "#D9A400", "red": "#E8622C", "purple": "#9B59F0", "rainbow": "#E45CB4"}
RAINBOW = ("#4C8BFF", "#36D1C4", "#7BD44B", "#F2C200", "#F0632E", "#D84CD8")

_current = LIGHT


def current() -> Palette:
    return _current


def is_dark() -> bool:
    return _current is DARK


def font(size: int = 13, bold: bool = False, mono: bool = False) -> QFont:
    result = QFont()
    result.setFamilies(MONO if mono else FAMILY)
    result.setPixelSize(size)
    result.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return result


def alpha(color: str, amount: float) -> QColor:
    result = QColor(color)
    result.setAlphaF(amount)
    return result


def _style(p: Palette) -> str:
    return f"""
* {{ outline: none; }}
QWidget {{ color: {p.text}; }}
QMainWindow, QDialog, QWidget#ground {{ background: {p.ground}; }}
QToolTip {{ background: {p.text}; color: {p.surface}; border: 0; padding: 6px 8px; }}

QFrame#card {{ background: {p.surface}; border: 1px solid {p.line}; border-radius: 10px; }}
QFrame#nav {{ background: {p.surface}; border: 0; border-right: 1px solid {p.line}; }}
QFrame#rule {{ background: {p.line}; border: 0; max-height: 1px; min-height: 1px; }}
QLabel[tone="2"] {{ color: {p.text2}; }}
QLabel[tone="muted"] {{ color: {p.muted}; }}
QLabel[tone="accent"] {{ color: {p.accent}; }}
QLabel[tone="warn"] {{ color: {p.warn}; }}
QLabel[tone="bad"] {{ color: {p.bad}; }}
QLabel#step {{ background: {p.accent_soft}; border-radius: 11px; }}
QLabel#banner {{ background: {p.warn_soft}; color: {p.warn}; border-radius: 8px; padding: 9px 12px; }}

QPushButton {{ background: {p.raised}; border: 1px solid {p.line}; border-radius: 7px; padding: 6px 14px; min-height: 18px; }}
QPushButton:hover {{ border-color: {p.accent}; }}
QPushButton:pressed {{ background: {p.accent_soft}; }}
QPushButton:focus {{ border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.muted}; border-color: {p.line}; }}
QPushButton:checked {{ background: {p.accent_soft}; color: {p.accent}; border-color: {p.accent}; }}
QPushButton[kind="primary"] {{ background: {p.accent}; color: {p.on_accent}; border-color: {p.accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {p.accent_hover}; }}
QPushButton[kind="primary"]:disabled {{ background: {p.raised}; color: {p.muted}; border-color: {p.line}; }}
QPushButton[kind="stop"] {{ background: {p.bad_soft}; color: {p.bad}; border-color: {p.bad}; font-weight: 600; }}
QPushButton[kind="stop"]:hover {{ background: {p.bad}; color: {p.surface}; }}
QPushButton[kind="quiet"] {{ background: transparent; border-color: transparent; padding: 5px 9px; }}
QPushButton[kind="quiet"]:hover {{ background: {p.raised}; border-color: {p.line}; }}
QPushButton[kind="quiet"]:checked {{ background: {p.accent_soft}; border-color: transparent; }}
QPushButton[kind="big"] {{ font-size: 15px; padding: 10px 26px; }}

QPushButton#keyCell {{ min-height: 50px; padding: 0; }}
QPushButton#navButton {{ background: transparent; border: 0; border-radius: 9px; padding: 0 0 0 12px; min-height: 40px; text-align: left; color: {p.text2}; }}
QPushButton#navButton:hover {{ background: {p.raised}; }}
QPushButton#navButton:checked {{ background: {p.accent_soft}; color: {p.accent}; font-weight: 600; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QTimeEdit, QComboBox {{ background: {p.raised}; border: 1px solid {p.line}; border-radius: 7px; padding: 4px 9px;
    min-height: 22px; selection-background-color: {p.accent}; selection-color: {p.on_accent}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QComboBox:focus {{ border-color: {p.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {p.muted}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: 0; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox {{ padding-right: 26px; }}
QComboBox QAbstractItemView {{ background: {p.surface}; border: 1px solid {p.line}; selection-background-color: {p.accent_soft};
    selection-color: {p.accent}; }}

QCheckBox {{ spacing: 8px; }}

QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.line}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.muted}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.line}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; width: 0; height: 0; }}

QListWidget {{ background: transparent; border: 0; }}
QListWidget::item {{ border-radius: 6px; }}
QListWidget::item:hover {{ background: {p.raised}; }}
QListWidget::item:selected {{ background: {p.accent_soft}; color: {p.text}; }}
QListWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {p.muted}; border-radius: 4px; background: {p.surface}; }}
QListWidget::indicator:checked {{ border-color: {p.accent}; background: {p.accent}; image: url({(DATA / "ui" / p.tick).as_posix()}); }}
QListWidget::indicator:disabled {{ border-color: {p.line}; background: {p.raised}; }}
QTextEdit {{ background: transparent; border: 0; }}
QMenu {{ background: {p.surface}; border: 1px solid {p.line}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {p.accent_soft}; color: {p.accent}; }}
QMenu::item:disabled {{ color: {p.muted}; }}
QMenu::separator {{ height: 1px; background: {p.line}; margin: 4px 6px; }}
QProgressBar {{ background: {p.raised}; border: 0; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}
"""


def apply(app: QApplication, dark: bool | None = None) -> None:
    """换上一套颜色。`dark` 给 None 就跟随系统。"""
    global _current
    if dark is None:
        dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    _current = DARK if dark else LIGHT
    app.setFont(font())
    app.setStyleSheet(_style(_current))
    for window in app.topLevelWidgets():
        for widget in [window, *window.findChildren(object)]:
            changed = getattr(widget, "theme_changed", None)
            if callable(changed):
                changed()
            elif hasattr(widget, "update") and hasattr(widget, "isVisible"):
                try:
                    widget.update()
                except TypeError:       # 列表控件的 update 要参数，它们有自己的重画
                    widget.viewport().update()
