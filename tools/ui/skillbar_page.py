"""技能栏标定页：让用户对着游戏里的技能栏，填每个格子按的是什么键。

## 为什么让用户填（用户 2026-12-14 拍板）

技能栏是用户自定义的：格子可以拖、按键可以重绑。与其去识别每格那枚
像素字号（太小太糊，不可靠），不如让用户照着游戏截图填一遍。
**键位是全局通用的**（不会出现这个角色 QWE、别的角色 ZXC），所以只标一次；
每个角色不同的只是技能图标和释放顺序/CD。

## 交互（用户最在意的）

1. 点一个格子选中它（绿框）；
2. **直接在键盘上按那个键** —— Q / W / SPACE / TAB / NUMLOCK / 数字 / 小键盘
   都会自动写进该格；按 Delete 清空该格，Esc 取消选中；
3. 下拉框保留，给「按不出名字的键」兜底；
4. 点「保存」写盘。

## 布局对齐游戏

技能栏在游戏里是**两组面板**拼起来、中间有明显空隙：

    上排：[Q][W][E][R][T][G]  ┆  [1][2][3][4][TAB]
    下排：[SPACE][A][S][D][F][C][V]  ┆  [5][6][7][NUMLOCK][NUM/]

画布宽度不够时会整体缩小格子（不会横向截断）。

存储：`poc/skillbar.json`（见 poc/skill_recognizer.py::save_binding）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QPushButton,
                               QVBoxLayout, QWidget)

from . import widgets as W
from .theme import C, FONT, FONT_FALLBACK, FS_BASE, FS_SMALL, FS_TITLE
from .paths import app_root

WORKSPACE = app_root()


def _recognizer():
    sys.path.insert(0, str(WORKSPACE / "poc"))
    import skill_recognizer as SR
    return SR


#: 下拉候选（也可以直接打字，或选中格子后直接按键盘）
COMMON_KEYS = [
    "", "Q", "W", "E", "R", "T", "G", "1", "2", "3", "4", "5", "6", "7",
    "A", "S", "D", "F", "C", "V", "TAB", "SPACE", "NUMLOCK", "NUMPAD_DIV",
    "NUM0", "NUM1", "NUM2", "NUM3", "NUM4", "NUM5", "NUM6", "NUM7",
    "NUM8", "NUM9", "Z", "X", "H", "B", "N", "M",
]

#: 每排的分组：左上 6 格 / 右上 5 格；左下 7 格 / 右下 5 格（游戏原样）
GROUPS = {"top": 6, "bottom": 7}
ROWS = {"top": 11, "bottom": 12}
#: **上排整体比下排右移一格**。实机技能栏：下排 A 前面还有 SPACE，
#: 所以上排 Q 正对下排 A（不是正对 SPACE）。2026-12-14 用户指出界面画错了。
TOP_COL_SHIFT = 1

#: 默认**全部留空**（用户 2026-12-14 要求）：让用户自己一格一格填，
#: 不预设任何键位。格子位置/分组仍然按游戏画出来，方便对照。
DEFAULT_TOP = [""] * 11
DEFAULT_BOTTOM = [""] * 12

#: 画布用的游戏风格配色
_SLOT_BG = QColor(6, 12, 22, 180)
_SLOT_BG_EMPTY = QColor(6, 12, 22, 120)
_SLOT_BORDER = QColor("#7FC9E4")
_SLOT_BORDER_EMPTY = QColor("#50606C")
_PANEL_BG = QColor(8, 18, 30, 150)
_PANEL_BORDER = QColor("#41C6E8")
_KEY_TEXT = QColor("#F0E4BE")
_EMPTY_TEXT = QColor("#8B97A3")


def _qt_key_to_name(ev: QKeyEvent) -> str | None:
    """把 Qt 键事件翻译成技能栏标签，运行时由 slot_key 统一转换。

    支持：字母、主键盘数字、小键盘数字（NUM0~NUM9）、F1~F12、方向键、
    SPACE / TAB / NUMLOCK / SHIFT / CTRL / ALT、常见标点、小键盘 / * + - .
    认不出的返回 None。
    """
    k = ev.key()
    keypad = bool(ev.modifiers() & Qt.KeypadModifier)
    if keypad:
        # Num Lock 关闭时 Qt 会报告导航键，保留小键盘的物理位置。
        navigation = {
            Qt.Key_Insert: "NUM0", Qt.Key_End: "NUM1", Qt.Key_Down: "NUM2",
            Qt.Key_PageDown: "NUM3", Qt.Key_Left: "NUM4", Qt.Key_Clear: "NUM5",
            Qt.Key_Right: "NUM6", Qt.Key_Home: "NUM7", Qt.Key_Up: "NUM8",
            Qt.Key_PageUp: "NUM9", Qt.Key_Delete: "NUM.",
        }
        if k in navigation:
            return navigation[k]

    if Qt.Key_A <= k <= Qt.Key_Z:
        return chr(k)
    if Qt.Key_0 <= k <= Qt.Key_9:
        return ("NUM" if keypad else "") + chr(k)
    if Qt.Key_F1 <= k <= Qt.Key_F12:
        return f"F{k - Qt.Key_F1 + 1}"

    simple = {
        Qt.Key_Space: "SPACE",
        Qt.Key_Tab: "TAB",
        Qt.Key_NumLock: "NUMLOCK",
        Qt.Key_Up: "UP",
        Qt.Key_Down: "DOWN",
        Qt.Key_Left: "LEFT",
        Qt.Key_Right: "RIGHT",
        Qt.Key_Shift: "SHIFT",
        Qt.Key_Control: "CTRL",
        Qt.Key_Alt: "ALT",
    }
    if k in simple:
        return simple[k]

    punct = {
        Qt.Key_Comma: ",",
        Qt.Key_Period: "." if not keypad else "NUM.",
        Qt.Key_Semicolon: ";",
        Qt.Key_Apostrophe: "'",
        Qt.Key_BracketLeft: "[",
        Qt.Key_BracketRight: "]",
        Qt.Key_Backslash: "\\",
        Qt.Key_QuoteLeft: "`",
        Qt.Key_Equal: "=",
        Qt.Key_Minus: "-" if not keypad else "NUM-",
        Qt.Key_Slash: "NUMPAD_DIV" if keypad else "/",
        Qt.Key_Asterisk: "NUM*" if keypad else None,
        Qt.Key_Plus: "NUM+" if keypad else None,
    }
    return punct.get(k)


class SkillBarCanvas(QWidget):
    """两排两组技能格。点一下选中，键盘直接录入（见模块说明）。"""

    slotClicked = Signal(str, int)
    selectionCancelled = Signal()
    keyTyped = Signal(str)          # 空字符串 = 清空该格
    layoutChanged = Signal()        # 画布尺寸变化（父级据此刷新状态文字）

    #: 格子像素边长的上下限（宽屏大一点，窄列自动缩小）
    SLOT_MIN, SLOT_MAX = 26, 54

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.keys = {"top": list(DEFAULT_TOP), "bottom": list(DEFAULT_BOTTOM)}
        self.selected: tuple[str, int] | None = None
        self._hover: tuple[str, int] | None = None
        self._bg: QPixmap | None = None
        self._slot = 40
        self._pitch = 45
        self._group_gap = 20
        self._x0 = 10
        self._y_top = 10
        self._y_bottom = 60

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(1000, 170)

    # ---- 布局（随宽度自适应）

    #: 内容总宽 = 2*margin + (列数-1)*pitch + slot + group_gap。
    #: 用来反推最小宽度，避免右侧被裁掉（2026-12-14 用户报「显示不全」）。
    _COLS = 12

    def _recompute_layout(self) -> None:
        w = self.width()
        margin = 10
        slot = int((w - 2 * margin) / 14.0)
        slot = max(self.SLOT_MIN, min(self.SLOT_MAX, slot))
        pitch_gap = max(4, slot // 7)
        self._slot = slot
        self._pitch = slot + pitch_gap
        self._group_gap = max(10, slot // 2)
        self._x0 = margin
        self._y_top = margin
        self._y_bottom = margin + slot + max(6, slot // 6)
        # 算出「装得下全部格子」需要的最小宽度，作为画布最小尺寸。
        # 上排右移一格 + 组间隙都要算进去，否则最右两格会被裁掉。
        need_w = (margin * 2 + (self._COLS + TOP_COL_SHIFT) * self._pitch
                  + self._group_gap + 8)
        if self.minimumWidth() < need_w:
            self.setMinimumWidth(need_w)

    def sizeHint(self):  # noqa: N802
        from PySide6.QtCore import QSize
        return QSize(760, 160)

    def resizeEvent(self, ev):  # noqa: N802
        old = (self._slot, self._pitch, self._group_gap)
        self._recompute_layout()
        need_h = self._y_bottom + self._slot + 10
        if self.minimumHeight() != need_h:
            self.setMinimumHeight(need_h)
        if old != (self._slot, self._pitch, self._group_gap):
            self.layoutChanged.emit()
        super().resizeEvent(ev)

    # ---- 几何

    def _split(self, row: str) -> int:
        return GROUPS[row]

    def slot_x(self, row: str, col: int) -> int:
        shift = TOP_COL_SHIFT if row == "top" else 0
        x = self._x0 + (col + shift) * self._pitch
        if col >= self._split(row):
            x += self._group_gap
        return x

    def _slot_rect(self, row: str, col: int) -> QRect:
        y = self._y_top if row == "top" else self._y_bottom
        return QRect(self.slot_x(row, col), y, self._slot, self._slot)

    def _row_bounds(self, row: str) -> tuple[int, int]:
        n = ROWS[row]
        left = self._slot_rect(row, 0).left()
        right = self._slot_rect(row, n - 1).right()
        return left, right

    def _grid_bbox(self) -> QRect:
        left0, right0 = self._row_bounds("top")
        left1, right1 = self._row_bounds("bottom")
        return QRect(min(left0, left1), self._y_top,
                     max(right0, right1) - min(left0, left1),
                     (self._y_bottom + self._slot) - self._y_top)

    # ---- 数据

    def set_background(self, pixmap: QPixmap | None) -> None:
        self._bg = pixmap
        self.update()

    def set_keys(self, top: list[str], bottom: list[str]) -> None:
        self.keys = {"top": list(top), "bottom": list(bottom)}
        self.selected = None
        self.update()

    def set_one(self, row: str, col: int, key: str) -> None:
        if 0 <= col < len(self.keys[row]):
            self.keys[row][col] = key
            self.update()

    def snapshot(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return tuple(self.keys["top"]), tuple(self.keys["bottom"])

    # ---- 绘制

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(C["bg_sub"]))
        self._recompute_layout()

        # 底图：按格子网格外扩同样比例的边距铺（和 _crop_bar 的裁切边距对应）
        if self._bg is not None and not self._bg.isNull():
            box = self._grid_bbox()
            margin_x = int(14 * self._slot / 40)
            margin_y = int(12 * self._slot / 40)
            target = QRectF(box.left() - margin_x, box.top() - margin_y,
                            box.width() + margin_x * 2,
                            box.height() + margin_y * 2)
            p.drawPixmap(target, self._bg, QRectF(self._bg.rect()))

        # 两组面板底
        for row in ("top", "bottom"):
            n = ROWS[row]
            split = self._split(row)
            for c0, c1 in ((0, split - 1), (split, n - 1)):
                r = self._slot_rect(row, c0).united(self._slot_rect(row, c1))
                r = r.adjusted(-4, -4, 4, 4)
                p.setPen(QPen(_PANEL_BORDER, 1.2))
                p.setBrush(_PANEL_BG)
                p.drawRoundedRect(QRectF(r), 4, 4)
        p.setBrush(Qt.NoBrush)

        font = QFont(FONT)
        font.setFamilies([FONT, "Microsoft YaHei", "Segoe UI", "sans-serif"])
        font.setBold(True)
        for row in ("top", "bottom"):
            for col in range(ROWS[row]):
                self._paint_slot(p, row, col, font)

    def _paint_slot(self, p: QPainter, row: str, col: int, base_font: QFont) -> None:
        r = self._slot_rect(row, col)
        key = self.keys[row][col]
        sel = self.selected == (row, col)
        hover = self._hover == (row, col)

        if sel:
            p.setBrush(QColor(0, 185, 107, 70))
            p.setPen(QPen(QColor(C["accent"]), 2.4))
        elif hover:
            p.setBrush(_SLOT_BG)
            p.setPen(QPen(QColor("#C9F0FF"), 1.4))
        else:
            p.setBrush(_SLOT_BG if key else _SLOT_BG_EMPTY)
            p.setPen(QPen(_SLOT_BORDER if key else _SLOT_BORDER_EMPTY, 1.2))
        p.drawRoundedRect(QRectF(r), 2.5, 2.5)

        if not key:
            f = QFont(base_font)
            f.setPixelSize(max(9, self._slot // 3))
            p.setFont(f)
            p.setPen(_EMPTY_TEXT)
            p.drawText(r, Qt.AlignHCenter | Qt.AlignVCenter, "空")
            return

        # 键名：左上角奶白字（和游戏一致），名字长就缩小
        f = QFont(base_font)
        size = max(8, int(self._slot / 3.4))
        if len(key) >= 4:
            size = max(8, int(self._slot / 4.6))
        elif len(key) == 3:
            size = max(8, int(self._slot / 3.8))
        f.setPixelSize(size)
        p.setFont(f)
        p.setPen(_KEY_TEXT)
        box = r.adjusted(3, 1, -2, -2)
        p.drawText(box, Qt.AlignLeft | Qt.AlignTop, key)

    # ---- 鼠标

    def mousePressEvent(self, ev):  # noqa: N802
        pos = ev.position().toPoint()
        for row in ("top", "bottom"):
            for col in range(ROWS[row]):
                if self._slot_rect(row, col).contains(pos):
                    self.selected = (row, col)
                    self.setFocus(Qt.MouseFocusReason)
                    self.update()
                    self.slotClicked.emit(row, col)
                    return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):  # noqa: N802
        pos = ev.position().toPoint()
        hover = None
        for row in ("top", "bottom"):
            for col in range(ROWS[row]):
                if self._slot_rect(row, col).contains(pos):
                    hover = (row, col)
                    break
            if hover:
                break
        if hover != self._hover:
            self._hover = hover
            self.update()
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):  # noqa: N802
        if self._hover is not None:
            self._hover = None
            self.update()
        super().leaveEvent(ev)

    # ---- 键盘

    def event(self, ev):  # noqa: N802
        # Tab 默认会被当成焦点切换，先在这里截下来（TAB 是技能栏里的格子）
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Tab:
            if self.selected is not None:
                self._handle_key(ev)
                return True
        return super().event(ev)

    def keyPressEvent(self, ev):  # noqa: N802
        self._handle_key(ev)

    def _handle_key(self, ev: QKeyEvent) -> None:
        if self.selected is None:
            ev.ignore()
            return
        if ev.key() == Qt.Key_Escape:
            self.selected = None
            self.update()
            self.selectionCancelled.emit()
            ev.accept()
            return
        if ev.key() == Qt.Key_Backspace or (
                ev.key() == Qt.Key_Delete and not ev.modifiers() & Qt.KeypadModifier):
            self.keyTyped.emit("")
            ev.accept()
            return
        name = _qt_key_to_name(ev)
        if name:
            self.keyTyped.emit(name)
            ev.accept()
            return
        ev.ignore()


class SkillBarCalibrator(QWidget):
    """技能栏标定页。`frame_provider` 可选，给了就能把当前游戏画面当参照底图。"""

    saved = Signal()

    def __init__(self, parent: QWidget | None = None, frame_provider=None,
                 store_path: str | Path | None = None):
        super().__init__(parent)
        self.SR = _recognizer()
        self.frame_provider = frame_provider
        #: 写到哪个文件。None = 运行时默认 `poc/skillbar.json`；
        #: 测试时显式传临时路径，避免误写真实标定。
        self.store_path = Path(store_path) if store_path else None
        self._last_frame = None
        self._saved_snapshot: tuple[tuple[str, ...], tuple[str, ...]] | None = None
        self._build()

    # ---- 构建

    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)

        head = QHBoxLayout()
        head.addWidget(W.label("技能栏标定", FS_TITLE, C["text"], bold=True))
        v.addLayout(head)

        v.addWidget(W.label(
            "点一个格子，然后直接按键盘上对应的键（Q / SPACE / TAB / NUMLOCK…）。"
            "Delete 清空该格，Esc 取消选中。全部填完后才能保存。"
            "键位所有角色通用，只需要标一次。",
            FS_SMALL, C["text_muted"]))

        self.canvas = SkillBarCanvas()
        self.canvas.slotClicked.connect(self._on_slot_clicked)
        self.canvas.selectionCancelled.connect(self._on_selection_cancelled)
        self.canvas.keyTyped.connect(self._on_canvas_key)
        self.canvas.layoutChanged.connect(lambda: None)
        scroll = W.ScrollList()
        scroll.add(self.canvas)
        v.addWidget(scroll, 1)

        ops = QHBoxLayout()
        self.lbl_state = W.label("", FS_SMALL, C["text_muted"])
        self.lbl_state.setMinimumWidth(110)
        ops.addWidget(self.lbl_state)
        self.lbl_hint = W.label("", FS_SMALL, C["text_muted"])
        ops.addWidget(self.lbl_hint, 1)
        self.btn_default = QPushButton("恢复默认")
        self.btn_default.clicked.connect(self._on_default)
        ops.addWidget(self.btn_default)
        self.btn_save = QPushButton("保存")
        self.btn_save.setStyleSheet(
            f"QPushButton {{ background: {C['accent']}; color: white; border: none;"
            f" border-radius: 6px; padding: 6px 18px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {C['accent_hover']}; }}")
        self.btn_save.clicked.connect(self._on_save)
        ops.addWidget(self.btn_save)
        v.addLayout(ops)

        self.load()

    # ---- 读写

    def load(self) -> None:
        """载入标定：**有存过的才回填，没存过一律全空**。

        用户 2026-12-14：默认必须全留空，让用户自己一格一格填。
        不能拿 `SR.TOP_KEYS`（识别器的兜底默认键位）来预填界面 ——
        那会让「没标定过」看起来像「已经标定好了」。
        """
        SR = self.SR
        path = self.store_path or SR.BINDING_PATH
        loaded = bool(path.exists()) and SR.load_binding(path) is not None
        if loaded:
            self.canvas.set_keys(SR.TOP_KEYS, SR.BOT_KEYS)
        else:
            self.canvas.set_keys([""] * len(SR.TOP_KEYS), [""] * len(SR.BOT_KEYS))
        self._saved_snapshot = self.canvas.snapshot() if loaded else None
        missing = len(self._missing_slots())
        self._set_hint("已加载你保存过的标定" if loaded else
                       f"全部留空，请逐格录入按键（还差 {missing} 格）")
        self._refresh_state()

    def _on_default(self) -> None:
        self.canvas.set_keys(DEFAULT_TOP, DEFAULT_BOTTOM)
        self.canvas.selected = None
        self._on_selection_cancelled()
        self._set_hint("已恢复默认布局")
        self._refresh_state()

    def _missing_slots(self) -> list[str]:
        """还没填的格子（上排/下排 + 列号）。保存前必须填满。"""
        out = []
        for row in ("top", "bottom"):
            for col, key in enumerate(self.canvas.keys[row]):
                if not key:
                    out.append(f"{'上' if row == 'top' else '下'}排第 {col} 格")
        return out

    def _on_save(self) -> None:
        missing = self._missing_slots()
        if missing:
            show = "、".join(missing[:6])
            more = f" 等 {len(missing)} 格" if len(missing) > 6 else ""
            self._set_hint(f"还有格子没填：{show}{more}", error=True)
            return
        try:
            p = self.SR.save_binding(self.canvas.keys["top"],
                                     self.canvas.keys["bottom"],
                                     self.store_path)
        except Exception as exc:  # noqa: BLE001
            self._set_hint(f"保存失败：{exc}", error=True)
            return
        self._saved_snapshot = self.canvas.snapshot()
        self._set_hint(f"已保存到 {p.name}（{time.strftime('%H:%M:%S')}）")
        self._refresh_state()
        self.saved.emit()

    def _is_dirty(self) -> bool:
        if self._saved_snapshot is None:
            return True
        return self.canvas.snapshot() != self._saved_snapshot

    def _refresh_state(self) -> None:
        missing = self._missing_slots()
        if missing:
            self.lbl_state.setText(f"还差 {len(missing)} 格未填")
            self.lbl_state.setStyleSheet(
                f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {C["warn"]};')
            return
        if self._is_dirty():
            self.lbl_state.setText("● 有未保存修改")
            color = C["warn"]
        elif self._saved_snapshot is None:
            self.lbl_state.setText("未保存过")
            color = C["text_muted"]
        else:
            self.lbl_state.setText("已保存")
            color = C["text_muted"]
        self.lbl_state.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')

    # ---- 选中 / 填键

    def _on_slot_clicked(self, row: str, col: int) -> None:
        rn = "上排" if row == "top" else "下排"
        self._set_hint(f"已选中 {rn} 第 {col} 格 —— 直接按键盘上的键")

    def _on_selection_cancelled(self) -> None:
        self._set_hint("")

    def _on_canvas_key(self, key: str) -> None:
        if self.canvas.selected is None:
            return
        self._write_selected(key)

    def _write_selected(self, key: str) -> None:
        if self.canvas.selected is None:
            return
        row, col = self.canvas.selected
        key = (key or "").strip()
        if len(key) == 1:
            key = key.upper()
        self.canvas.set_one(row, col, key)
        self._set_hint(f"已写入 {key}" if key else "已清空该格")
        self._refresh_state()

    # ---- 提示条

    def _set_hint(self, text: str, error: bool = False) -> None:
        self.lbl_hint.setText(text)
        color = C["danger"] if error else C["text_muted"]
        self.lbl_hint.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')


class SkillBarDialog(QDialog):
    """启动时弹出的标定窗口（用户 2026-12-14 要求：没有标定就弹出来让用户填）。"""

    def __init__(self, parent: QWidget | None = None, frame_provider=None,
                 store_path: str | Path | None = None):
        super().__init__(parent)
        self.setWindowTitle("技能栏标定")
        self.setMinimumSize(1060, 520)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.page = SkillBarCalibrator(frame_provider=frame_provider,
                                       store_path=store_path)
        v.addWidget(self.page, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)
        bar.addWidget(self.btn_close)
        v.addLayout(bar)

    def page_widget(self) -> SkillBarCalibrator:
        return self.page
