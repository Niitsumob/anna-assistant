"""本轮波动门的确认领奖记录。每次轮换使用独立编号，允许同名角色。"""
from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import widgets as W
from .gate_filter_panel import COLOR_HEX, COLOR_LABELS, catalog_pixmap
from .theme import C, FS_BASE, FS_SMALL


def totals(items):
    amounts = Counter()
    for item in items:
        name = item.get("reward") or "未识别奖励"
        qty = item.get("qty")
        known = bool(item.get("reward")) and isinstance(qty, int) and qty > 0
        key = (name, known)
        amounts[key] += qty if known else 1
    return amounts


class RewardSummary(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(8)
        self.selector = W.ComboBox()
        layout.addWidget(self.selector)
        self.summary = W.label("", FS_BASE, C["text"], bold=True)
        layout.addWidget(self.summary)
        self.rows = W.ScrollList()
        layout.addWidget(self.rows, 1)
        note = W.label("数量按奖励表折算，未知数量按领取次数统计。", FS_SMALL, C["text_2"])
        note.setWordWrap(True)
        layout.addWidget(note)
        self.selector.currentIndexChanged.connect(self.refresh)
        self.reset()

    def reset(self):
        self.items = {}
        self.clears = set()
        self.selector.blockSignals(True)
        self.selector.clear()
        self.selector.addItem("全部角色", 0)
        self.selector.blockSignals(False)
        self.refresh()

    def receive(self, event):
        slot = event["slot"]
        if slot not in self.items:
            self.items[slot] = []
            self.selector.addItem(f"{slot:02d}  ·  {event['role']}", slot)
        if event["kind"] == "claim":
            self.items[slot].append(event["item"])
        elif event["kind"] == "clear":
            self.clears.add((slot, event["run"]))
        self.refresh()

    def refresh(self):
        slot = self.selector.currentData()
        selected = [slot] if slot else list(self.items)
        items = [item for k in selected for item in self.items[k]]
        clears = sum(k in selected for k, _ in self.clears)
        self.summary.setWordWrap(True)
        self.summary.setText(f"{len(selected)} 个角色    ·    通关 {clears} 趟    ·    领奖 {len(items)} 次")
        self.rows.clear()
        if not items:
            self.rows.add(W.label("确认领奖后将在这里显示", FS_SMALL, C["text_muted"]))
        for (name, known), value in totals(items).items():
            colors = list(dict.fromkeys(i.get("color") or "" for i in items
                                        if (i.get("reward") or "未识别奖励") == name))
            color = colors[0]
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 4, 0, 4)
            line.setSpacing(7)
            icon = QLabel()
            icon.setFixedSize(30, 30)
            icon.setAlignment(Qt.AlignCenter)
            icon.setStyleSheet(f"border: 2px solid {COLOR_HEX.get(color, C['border'])}; border-radius: 5px;")
            pix = catalog_pixmap(color, name, 24)
            if pix is not None:
                icon.setPixmap(pix)
            else:
                icon.setText(COLOR_LABELS.get(color, "?"))
            icon.setToolTip("、".join(COLOR_LABELS.get(c, "未知") + "门" for c in colors))
            line.addWidget(icon)
            title = W.label(name, FS_BASE, C["text"])
            title.setWordWrap(True)
            title.setTextFormat(Qt.PlainText)
            line.addWidget(title, 1)
            line.addWidget(W.label(f"× {value:,}" if known else f"{value} 次",
                                   FS_BASE, C["accent_text"], bold=True))
            self.rows.add(row)
