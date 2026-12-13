"""界面主题：配色、字体、QSS。

配色取自 MaaEnd（Tauri + WebView2 那套 UI）的实际截图采样：
白底、浅灰描边、圆角卡片、翠绿主色。改这里就能整体换肤。
"""

from __future__ import annotations

# ---------------------------------------------------------------- 调色板

C = {
    "bg": "#FFFFFF",
    "bg_sub": "#FAFBFC",
    "bg_hover": "#F4F6F8",
    "card": "#FFFFFF",
    "border": "#E8EAEE",
    "border_strong": "#D9DDE3",
    "text": "#1F2329",
    "text_2": "#4E5969",
    "text_muted": "#8A9099",
    "accent": "#00B96B",
    "accent_hover": "#00A65F",
    "accent_press": "#009A57",
    "accent_soft": "#E8F8F1",
    "accent_text": "#00A65F",
    "link": "#1668DC",
    "danger": "#E5484D",
    "danger_soft": "#FDECEC",
    "warn": "#D98E04",
    "warn_soft": "#FFF6E5",
    "titlebar": "#F7F8FA",
}

FONT = "Microsoft YaHei UI"
FONT_FALLBACK = "Microsoft YaHei, Segoe UI, sans-serif"

# 三档字号（px），跟 MaaEnd 的观感对齐
FS_SMALL = 12
FS_BASE = 13
FS_TITLE = 15
FS_H1 = 17


def font(size: int = FS_BASE, bold: bool = False) -> str:
    weight = "600" if bold else "400"
    return f'font-family: "{FONT}"; font-size: {size}px; font-weight: {weight};'


QSS = f"""
* {{
    font-family: "{FONT}";
    outline: none;
}}
QWidget {{
    color: {C['text']};
    font-size: {FS_BASE}px;
}}
QWidget#Root {{
    background: {C['bg']};
    border: 1px solid {C['border_strong']};
    border-radius: 10px;
}}
QWidget#Body {{
    background: {C['bg']};
}}
QToolTip {{
    background: #FFFFFF;
    color: {C['text']};
    border: 1px solid {C['border_strong']};
    padding: 5px 8px;
    border-radius: 6px;
}}

/* ---------------- 滚动条 ---------------- */
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    width: 9px;
    background: transparent;
    margin: 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: #DDE1E7;
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #C6CCD5;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
    background: none;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
}}
QScrollBar:horizontal {{
    height: 9px;
    background: transparent;
}}
QScrollBar::handle:horizontal {{
    background: #DDE1E7;
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
    background: none;
}}

/* ---------------- 卡片 ---------------- */
QFrame#Card {{
    background: {C['card']};
    border: 1px solid {C['border']};
    border-radius: 10px;
}}
QFrame#Card[state="running"] {{
    border: 1px solid {C['accent']};
    background: #FCFFFD;
}}
QFrame#Card[state="ok"] {{
    border: 1px solid #B7E7CE;
}}
QFrame#Card[state="fail"] {{
    border: 1px solid #F3C0C2;
}}
QFrame#SideCard {{
    background: {C['card']};
    border: 1px solid {C['border']};
    border-radius: 10px;
}}

/* ---------------- 输入控件 ---------------- */
QComboBox {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 7px;
    padding: 4px 10px;
    min-height: 22px;
    color: {C['text']};
}}
QComboBox:hover {{
    border: 1px solid {C['border_strong']};
    background: {C['bg_hover']};
}}
QComboBox::drop-down {{
    border: none;
    width: 18px;
}}
QComboBox QAbstractItemView {{
    background: #FFFFFF;
    border: 1px solid {C['border_strong']};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {C['accent_soft']};
    selection-color: {C['accent_text']};
    outline: none;
}}
QSpinBox {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 7px;
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: {C['accent']};
}}
QSpinBox:hover {{
    border: 1px solid {C['border_strong']};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 16px;
    border: none;
    background: transparent;
}}
QLineEdit {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 7px;
    padding: 5px 10px;
    selection-background-color: {C['accent']};
}}

/* ---------------- 按钮 ---------------- */
QPushButton {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 7px;
    padding: 5px 12px;
    color: {C['text_2']};
}}
QPushButton:hover {{
    background: {C['bg_hover']};
    border: 1px solid {C['border_strong']};
    color: {C['text']};
}}
QPushButton:pressed {{
    background: #EDEFF2;
}}
QPushButton[class="ghost"] {{
    background: transparent;
    border: none;
    color: {C['text_muted']};
    padding: 4px 8px;
}}
QPushButton[class="ghost"]:hover {{
    background: {C['bg_hover']};
    color: {C['text']};
}}
QPushButton[class="primary"] {{
    background: {C['accent']};
    border: 1px solid {C['accent']};
    color: #FFFFFF;
    font-weight: 600;
    border-radius: 8px;
    padding: 7px 20px;
}}
QPushButton[class="primary"]:hover {{
    background: {C['accent_hover']};
    border: 1px solid {C['accent_hover']};
}}
QPushButton[class="primary"]:pressed {{
    background: {C['accent_press']};
}}
QPushButton[class="primary"]:disabled {{
    background: #B9E7D2;
    border: 1px solid #B9E7D2;
    color: #FFFFFF;
}}
QPushButton[class="danger"] {{
    background: #FFFFFF;
    border: 1px solid {C['danger']};
    color: {C['danger']};
    border-radius: 8px;
    padding: 7px 18px;
    font-weight: 600;
}}
QPushButton[class="danger"]:hover {{
    background: {C['danger_soft']};
}}
QPushButton[class="tab"] {{
    background: transparent;
    border: none;
    border-radius: 7px;
    color: {C['text_2']};
    padding: 6px 14px;
}}
QPushButton[class="tab"]:hover {{
    background: {C['bg_hover']};
    color: {C['text']};
}}
QPushButton[class="tab"][active="true"] {{
    background: {C['accent_soft']};
    color: {C['accent_text']};
    font-weight: 600;
}}
QPushButton[class="winbtn"] {{
    background: transparent;
    border: none;
    color: {C['text_2']};
    border-radius: 6px;
    padding: 0px;
    font-size: 15px;
}}
QPushButton[class="winbtn"]:hover {{
    background: {C['bg_hover']};
}}
QPushButton[class="close"] {{
    background: transparent;
    border: none;
    color: {C['text_2']};
    border-radius: 6px;
    font-size: 15px;
}}
QPushButton[class="close"]:hover {{
    background: {C['danger']};
    color: #FFFFFF;
}}

QPushButton[class="mini"] {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 6px;
    color: {C['text_2']};
    padding: 0px;
    font-size: 13px;
}}
QPushButton[class="mini"]:hover {{
    background: {C['bg_hover']};
    border: 1px solid {C['border_strong']};
    color: {C['text']};
}}

QPushButton[class="fold"] {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    color: {C['text']};
    font-weight: 600;
    text-align: left;
    padding: 0px 10px;
}}
QPushButton[class="fold"]:hover {{
    background: {C['bg_hover']};
    border: 1px solid {C['border_strong']};
}}
QPushButton[class="fold"]:pressed {{
    background: #EDEFF2;
}}

/* ---------------- 列表 ---------------- */
QListWidget {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 4px;
    outline: none;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 6px;
    color: {C['text_2']};
}}
QListWidget::item:hover {{
    background: {C['bg_hover']};
}}
QListWidget::item:selected {{
    background: {C['accent_soft']};
    color: {C['accent_text']};
}}
QDialog {{
    background: #FFFFFF;
}}

/* ---------------- 日志 ---------------- */
QPlainTextEdit#Log {{
    background: {C['bg_sub']};
    border: 1px solid {C['border']};
    border-radius: 8px;
    padding: 8px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    color: {C['text_2']};
    selection-background-color: #CFE9DC;
}}

/* ---------------- 复选框（文本用） ---------------- */
QCheckBox {{
    color: {C['text_2']};
    spacing: 6px;
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 4px;
    border: 1px solid {C['border_strong']};
    background: #FFFFFF;
}}
QCheckBox::indicator:checked {{
    background: {C['accent']};
    border: 1px solid {C['accent']};
}}
QCheckBox::indicator:hover {{
    border: 1px solid {C['accent']};
}}
"""
