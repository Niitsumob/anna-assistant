"""在界面上「按一下键盘」来设置键位：技能栏的格子和中止热键。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from anna.config.settings import EXTRA_KEYS
from anna.platform import hotkey
from anna.platform.keys import VK
from anna.ui import theme
from anna.ui.widgets import Button, label

#: 虚拟键码 → 键名。同一个键有好几种写法时用后面的：小键盘 8 写 NUMPAD_8，不写 NUMPAD_UP
NAMES = {code: name for name, code in VK.items() if name not in ("NUMPAD_UP", "NUMPAD_DOWN", "NUMPAD_LEFT", "NUMPAD_RIGHT", "NUMPAD_ENTER")}
#: NumLock 关着时小键盘报的是导航键：换回小键盘上的位置
KEYPAD = {0x2D: "NUMPAD_0", 0x23: "NUMPAD_1", 0x28: "NUMPAD_2", 0x22: "NUMPAD_3", 0x25: "NUMPAD_4", 0x0C: "NUMPAD_5", 0x27: "NUMPAD_6",
          0x24: "NUMPAD_7", 0x26: "NUMPAD_8", 0x21: "NUMPAD_9", 0x2E: "NUMPAD_DOT"}
SHOWN = {"SPACE": "空格", "TAB": "Tab", "NUMLOCK": "Num\nLock", "NUM_LOCK": "Num\nLock", "NUMPAD_DIV": "小/", "NUMPAD_MUL": "小*", "NUMPAD_PLUS": "小+",
         "NUMPAD_MINUS": "小-", "NUMPAD_DOT": "小.", "BACKSPACE": "退格", "ENTER": "回车", "SHIFT": "Shift", "CTRL": "Ctrl", "ALT": "Alt"}


def key_name(event: QKeyEvent) -> str | None:
    """按下的是哪个键。认不出返回 None。"""
    code = event.nativeVirtualKey()
    if event.modifiers() & Qt.KeyboardModifier.KeypadModifier and code in KEYPAD:
        return KEYPAD[code]
    return NAMES.get(code)


def shown(name: str) -> str:
    return SHOWN.get(name, name.replace("NUMPAD_", "小"))


def hotkey_text(event: QKeyEvent) -> str | None:
    """按下的组合写成 `Ctrl+F9` 这样。只按了修饰键、或者这个键不能当热键时返回 None。"""
    code = event.nativeVirtualKey()
    key = next((name for name, value in hotkey.KEYS.items() if value == code), None)
    if key is None:
        return None
    held = event.modifiers()
    modifiers = [name for name, flag in (("Ctrl", Qt.KeyboardModifier.ControlModifier), ("Alt", Qt.KeyboardModifier.AltModifier),
                                         ("Shift", Qt.KeyboardModifier.ShiftModifier)) if held & flag]
    return "+".join([*modifiers, key])


class Catcher(Button):
    """按下以后等键盘的按钮。等的时候 Tab、空格、方向键都当作要设置的键，不再用来换焦点、点按钮。"""

    pressed_key = Signal(QKeyEvent)

    def __init__(self, text: str = "", *, tip: str = ""):
        super().__init__(text, checkable=True, tip=tip)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def event(self, event) -> bool:
        if self.isChecked() and event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride, QEvent.Type.KeyRelease):
            if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                self.pressed_key.emit(event)
            event.accept()
            return True
        return super().event(event)


class KeyCell(Catcher):
    """技能栏的一格：对照用的游戏截图铺在底下，键名写在上面。"""

    SIZE = 50

    def __init__(self, tip: str):
        super().__init__(tip=tip)
        self.setObjectName("keyCell")
        self.setFixedSize(self.SIZE, self.SIZE)
        self.key = ""
        self.picture: QPixmap | None = None
        self.doubtful = False           # 格子里有图标，但是认不出是什么

    def paintEvent(self, _event) -> None:  # noqa: N802
        palette = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        on = self.isChecked()
        lit = on or self.underMouse() or self.hasFocus()
        painter.setPen(QPen(QColor(palette.accent if lit else palette.bad if self.doubtful else palette.line), 2.2 if on or self.doubtful else 1.2))
        painter.setBrush(QColor(palette.accent_soft if on else palette.raised))
        painter.drawRoundedRect(area, 7, 7)
        text = shown(self.key) if self.key else ""
        painter.setFont(theme.font(12 if self.picture or len(text) > 2 else 15, True))
        box = self.rect()
        if self.picture is not None:
            painter.drawPixmap(self.rect().adjusted(5, 5, -5, -5), self.picture)
            text = text.split("\n")[0]
            width = painter.fontMetrics().horizontalAdvance(text) + 10
            box = QRect(self.width() - width - 2, self.height() - 19, width, 17)
            if text:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(palette.accent))
                painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QColor(palette.on_accent if self.picture is not None else palette.accent if on else palette.text))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class SkillBarKeys(QWidget):
    """照着游戏里技能栏的样子摆的 23 个格子，下面再加普通攻击、跳跃、副本技三个键。点一格，按键盘，自动跳到下一格。"""

    changed = Signal()

    #: 每排左边一组有几格
    SPLIT = {"top": 6, "bottom": 7}

    def __init__(self):
        super().__init__()
        self.cells: dict[str, list[KeyCell]] = {}
        self._keys: dict[str, list[str]] = {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(5)
        for row, count, title in (("top", 11, "上排"), ("bottom", 12, "下排")):
            line = QHBoxLayout()
            line.setSpacing(5)
            if row == "top":
                line.addSpacing(55)             # 游戏里上排比下排右移一格：Q 正对着 A
            self.cells[row], self._keys[row] = [], [""] * count
            for index in range(count):
                if index == self.SPLIT[row]:
                    line.addSpacing(18)
                cell = KeyCell(f"{title}第 {index + 1} 格")
                cell.clicked.connect(lambda _on=False, row=row, index=index: self.select(row, index))
                cell.pressed_key.connect(lambda event, row=row, index=index: self._typed(row, index, event))
                line.addWidget(cell)
                self.cells[row].append(cell)
            line.addStretch(1)
            column.addLayout(line)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.cells["extra"], self._keys["extra"] = [], [""] * len(EXTRA_KEYS)
        for index, title in enumerate(EXTRA_KEYS.values()):
            cell = KeyCell(title)
            cell.setAccessibleName(f"{title}键")
            cell.clicked.connect(lambda _on=False, index=index: self.select("extra", index))
            cell.pressed_key.connect(lambda event, index=index: self._typed("extra", index, event))
            line.addWidget(cell)
            line.addWidget(label(title, tone="2"))
            line.addSpacing(14)
            self.cells["extra"].append(cell)
        line.addStretch(1)
        column.addSpacing(6)
        column.addLayout(line)

    def _order(self) -> list[tuple[str, int]]:
        return [(row, index) for row in ("top", "bottom", "extra") for index in range(len(self.cells[row]))]

    def keys(self) -> dict[str, list[str]]:
        """技能栏上的键。"""
        return {row: list(self._keys[row]) for row in ("top", "bottom")}

    def extra(self) -> dict[str, str]:
        """普通攻击、跳跃、副本技。"""
        return dict(zip(EXTRA_KEYS, self._keys["extra"]))

    def show_keys(self, top, bottom, extra=None) -> None:
        """`extra` 是普通攻击、跳跃、副本技，不给就不动。"""
        self._keys = {"top": list(top), "bottom": list(bottom), "extra": [extra.get(name, "") for name in EXTRA_KEYS] if extra is not None else self._keys["extra"]}
        for row, index in self._order():
            self._show(row, index)

    def show_pictures(self, pictures: dict[tuple[str, int], QPixmap], doubtful=frozenset()) -> None:
        """每格铺上从游戏里截下来的那一格，方便对照。`doubtful` 是认不出的格子，框成红的。"""
        for row, index in self._order():
            cell = self.cells[row][index]
            cell.picture, cell.doubtful = pictures.get((row, index)), (row, index) in doubtful
            cell.update()

    def blank(self) -> int:
        """技能栏上还有几格空着。"""
        return sum(not key for row in ("top", "bottom") for key in self._keys[row])

    def repeated(self) -> list[str]:
        used = [key for keys in self._keys.values() for key in keys if key]
        return sorted({key for key in used if used.count(key) > 1})

    def _show(self, row: str, index: int) -> None:
        self.cells[row][index].key = self._keys[row][index]
        self.cells[row][index].update()

    def select(self, row: str | None, index: int = 0) -> None:
        """选中一格等键盘。给 None 就是都不选。"""
        for where in self._order():
            self.cells[where[0]][where[1]].setChecked(where == (row, index))
        if row is not None:
            self.cells[row][index].setFocus()

    def _typed(self, row: str, index: int, event: QKeyEvent) -> None:
        code = event.nativeVirtualKey()
        keypad = event.modifiers() & Qt.KeyboardModifier.KeypadModifier
        if code == VK["ESC"]:
            self.select(None)
            return
        clear = code == VK["BACKSPACE"] or code == VK["DELETE"] and not keypad
        key = "" if clear else key_name(event)
        if key is None:
            return
        self._keys[row][index] = key
        self._show(row, index)
        self.changed.emit()
        order = self._order()
        at = order.index((row, index)) + 1
        self.select(*order[at]) if at < len(order) else self.select(None)
