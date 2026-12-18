"""波动门选图筛选面板：最多刷新次数 / 接受的颜色 / 奖励筛选 / 优先级。

挂在「波动门」卡片的折叠头里（`W.Collapsible(...).set_content(GateFilterPanel())`）。
**配置存在自己的 `poc/wavegate_filter.json` 里**，不跟 `ui_config.json` 混 ——
刷图脚本（`poc/gate_filter.py`）要直接读它，而 `ui_config.json` 是界面私有的。

## 跟卡片的关系

`TaskCard.add_extra()` 会把额外的控件包一层、并在它有 `optionsChanged` 时
连到卡片的 `_on_extra_changed`（用来刷新摘要）。所以这里也提供
`optionsChanged` 信号和 `extra_options()`（返回 `{}`，故意不往卡片里塞东西）。

## 布局

    刷新策略   [最多刷新次数 10]  金币不是问题，主要是防止无限刷
    颜色       6 行（色块 + 名字 + 勾选），全选 / 全不选
    奖励       搜索框 + 按类别分组折叠的 779 项 + 预览缩略图 + 「从当前画面抓取」占位
    优先级     左：颜色的先后顺序；右：奖励的先后顺序（↑↓ 调整）
    底部       状态 + 保存 / 重新载入 / 恢复默认
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QRectF, Qt, Signal, QSize, QMimeData
from PySide6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter,
                           QPen, QPixmap, QDrag)
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QLabel,
                               QHBoxLayout, QPushButton, QSpinBox, QLineEdit, QHeaderView,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from . import widgets as W
from .paths import app_root, user_root
from .theme import C, FONT, FS_BASE, FS_SMALL

WORKSPACE = app_root()
REWARD_DIR = WORKSPACE / "poc" / "assets" / "extracted" / "rewards"
CFG_PATH = user_root() / "poc" / "wavegate_filter.json"
#: 采集脚本攒出来的「颜色 → 奖励」表（`poc/collect_rewards.py` 写的）
TIERS_PATH = user_root() / "poc" / "wavegate_rewards_by_color.json"
#: 奖励格截图（采集时顺手存的，界面直接显示这张图）
ICON_DIR = WORKSPACE / "poc" / "assets" / "reward_icons"
#: 人工扣好的图标包（49 个，6 个颜色档齐全、干净无边框）—— 界面优先用这个
CATALOG_ICON_DIR = WORKSPACE / "poc" / "assets" / "catalog_icons"


def load_tiers() -> dict[str, list[dict]]:
    """读「颜色 → 奖励」表。没有就返回空 dict。

    表结构（`collect_rewards.py` 产出）：
        {"blue": [{"name": "原始芯片", "count": 9, "qty": 10,
                   "icon": "blue_原始芯片.png"}, ...], ...}
    """
    try:
        import json
        data = json.loads(TIERS_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, list[dict]] = {}
    for color in COLORS:
        items = data.get(color)
        if isinstance(items, list) and items:
            out[color] = items
    return out

sys.path.insert(0, str(WORKSPACE / "poc"))
try:
    from gate_filter import (COLORS, COLOR_LABELS, MAX_REFRESH_LIMIT,
                             load_config, normalize, save_config)
except Exception:  # noqa: BLE001  单独打开编辑器时兜底
    COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")
    COLOR_LABELS = {"blue": "蓝", "green": "绿", "yellow": "黄", "red": "橙",
                    "purple": "紫", "rainbow": "彩"}
    MAX_REFRESH_LIMIT = 50

    CFG_PATH = WORKSPACE / "poc" / "wavegate_filter.json"

    def normalize(cfg):  # type: ignore[misc]
        return dict(cfg or {})

    def load_config(path=None):  # type: ignore[misc]
        import json
        try:
            return normalize(json.loads(Path(path or CFG_PATH).read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            return {"max_refresh": 10, "accept_colors": list(COLORS),
                    "accept_rewards": [], "color_priority": list(COLORS)[::-1],
                    "reward_priority": []}

    def save_config(cfg, path=None):  # type: ignore[misc]
        import json
        Path(path or CFG_PATH).write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cfg


#: 六色在界面上的代表色（跟游戏里那六档观感对齐）
COLOR_HEX = {
    "blue": "#2E86FF",
    "green": "#3ECF5A",
    "yellow": "#F2C200",
    "red": "#F05252",
    "purple": "#A855F7",
    "rainbow": "#FF7AD9",
}
RAINBOW_STOPS = ("#4C8BFF", "#36D1C4", "#7BD44B", "#F2C200", "#F0632E", "#D84CD8")

#: 奖励分组的匹配顺序（先长后短，避免 CHIP 抢在 NEW_CHIP 前面）
GROUP_RULES = (
    ("VFRAME", "物品框"),
    ("GUST_INVALID_SELECTBOX", "可选宝箱（无效）"),
    ("NEW_CHIP", "新芯片"),
    ("CHIP", "芯片"),
    ("SELECTBOX", "可选宝箱"),
    ("CONSUMABLE_GRAY", "消耗品（灰）"),
    ("CONSUMABLE", "消耗品"),
    ("PNA", "PNA 徽章"),
)
GROUP_ORDER = [name for _key, name in GROUP_RULES] + ["其他"]


def group_of(name: str) -> str:
    for key, label in GROUP_RULES:
        if key in name:
            return label
    return "其他"


def reward_names() -> list[str]:
    """可选的奖励图标。

    2026-12-12 用户：「那些无效的奖励挂上来干啥」——`GUST_INVALID_*` 是客户端里的
    占位/废弃资源，游戏里根本不会掉，直接不进列表。
    """
    if not REWARD_DIR.exists():
        return []
    return sorted(p.stem for p in REWARD_DIR.glob("*.PNG")
                  if "INVALID" not in p.stem.upper())


def _read_bgr(path) -> np.ndarray | None:
    """读图（不能用 cv2.imread：中文路径会静默返回 None）。"""
    try:
        import cv2
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


_ICONS: dict[str, QPixmap | None] = {}


def reward_pixmap(name: str, size: int = 40) -> QPixmap | None:
    """奖励图标缩略图（带缓存；读不到返回 None）。"""
    key = f"{name}@{size}"
    if key in _ICONS:
        return _ICONS[key]
    img = _read_bgr(REWARD_DIR / f"{name}.PNG")
    if img is None or img.size == 0:
        _ICONS[key] = None
        return None
    rgb = np.ascontiguousarray(img[..., ::-1])
    h, w = rgb.shape[:2]
    qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg).scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _ICONS[key] = pix
    return pix


def reward_pixmap_icon(fname: str, size: int = 26) -> QPixmap | None:
    """采集时存下来的「奖励格截图」当图标用。

    为什么不用客户端素材：波动门的奖励图标是引擎实时渲染的（3D 模型），
    客户端里根本没有对应的二维图，只有从游戏画面截下来的才是准的。
    """
    if not fname:
        return None
    key = f"icon:{fname}@{size}"
    if key in _ICONS:
        return _ICONS[key]
    img = _read_bgr(ICON_DIR / fname)
    if img is None or img.size == 0:
        _ICONS[key] = None
        return None
    img = brighten(img)
    rgb = np.ascontiguousarray(img[..., ::-1])
    h, w = rgb.shape[:2]
    qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg).scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _ICONS[key] = pix
    return pix


def brighten(img: np.ndarray, gain: float = 1.45, lift: int = 26) -> np.ndarray:
    """把采集来的格子截图提亮。

    用户 2026-12-12：格子图太黑，看不清是啥。采集时游戏里那格本来就偏暗
    （奖励不可领取时会更暗），所以显示的时候线性提亮 + 抬一点黑位，
    只用于**界面显示**，不影响识别（识别走的是灰度归一，亮度无关）。
    """
    out = img.astype(np.float32) * gain + lift
    return np.clip(out, 0, 255).astype(np.uint8)


def catalog_pixmap(color: str, name: str, size: int = 26) -> QPixmap | None:
    """人工扣的图标包（`poc/assets/catalog_icons/<颜色>_<名字>.png`）。

    比游戏内截图干净得多（没有 UI 边框、也不偏暗），所以界面优先用它。
    """
    key = f"cat:{color}_{name}@{size}"
    if key in _ICONS:
        return _ICONS[key]
    path = CATALOG_ICON_DIR / f"{color}_{name}.png"
    if not path.is_file():
        path = CATALOG_ICON_DIR / f"{color}_{name}(Lv.95-100).png"
    img = _read_bgr(path)
    if img is None or img.size == 0:
        _ICONS[key] = None
        return None
    rgb = np.ascontiguousarray(img[..., ::-1])
    h, w = rgb.shape[:2]
    qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg).scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _ICONS[key] = pix
    return pix


# ---------------------------------------------------------------- 小控件


class RewardTree(QTreeWidget):
    """用独立拖动和显式插入替代树控件默认的父子节点移动。"""

    dropped = Signal()
    _dragged = None
    _line = None

    def startDrag(self, actions):
        item = self.currentItem()
        if not item or not item.parent():
            return
        self._dragged = item
        drag = QDrag(self)
        data = QMimeData()
        data.setData("application/x-anna-reward", b"1")
        drag.setMimeData(data)
        drag.setPixmap(self.viewport().grab(self.visualItemRect(item)))
        try:
            drag.exec(Qt.MoveAction)
        finally:
            self._dragged = None
            self._indicator(None)

    def _indicator(self, y):
        self._line = y
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._line is not None:
            painter = QPainter(self.viewport())
            painter.setPen(QPen(QColor(C["accent"]), 3))
            painter.drawLine(20, self._line, self.viewport().width()-5, self._line)
            painter.end()

    def dragEnterEvent(self, event):
        if event.source() is self and self._dragged is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def _destination(self, pos):
        item = self._dragged
        # 整行包括图标、文字、优先级列和两侧留白均可落下。
        target = self.itemAt(pos)
        if item is None or target is None or not item.parent() or target.parent() is not item.parent():
            return None
        rect = self.visualItemRect(target)
        below = pos.y() >= rect.center().y()
        return (item.parent().indexOfChild(target) + int(below),
                rect.bottom() if below else rect.top())

    def dragMoveEvent(self, event):
        pos = event.position().toPoint()
        if event.source() is self:
            bar = self.verticalScrollBar()
            if pos.y() < 18 or pos.y() > self.viewport().height()-18:
                bar.setValue(bar.value() + (-1 if pos.y() < 18 else 1))
            target = self._destination(pos)
            if target:
                self._indicator(target[1])
                event.acceptProposedAction()
                return
        self._indicator(None)
        event.ignore()

    def dragLeaveEvent(self, event):
        self._indicator(None)
        event.accept()

    def dropEvent(self, event):
        self._indicator(None)
        target = self._destination(event.position().toPoint()) if event.source() is self else None
        if target is None:
            event.ignore()
            return
        item = self._dragged
        parent = item.parent()
        old = parent.indexOfChild(item)
        dest = target[0] - int(target[0] > old)
        if old != dest:
            parent.takeChild(old)
            parent.insertChild(dest, item)
            self.setCurrentItem(item)
            self.dropped.emit()
        event.acceptProposedAction()


def gate_icon(color):
    """从玩家提供的六色门截图提取的透明图标。"""
    return QIcon(str(WORKSPACE / "poc" / "assets" / "ui" / f"gate_{color}.png"))


class ColorChip(QWidget):
    """六边形色档的小色块（「彩」用渐变）。"""

    def __init__(self, color: str, size: int = 16, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = color
        self.setFixedSize(size, size)

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(0.5, 1.5, self.width() - 1.0, self.height() - 3.0)
        if self._color == "rainbow":
            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            for i, stop in enumerate(RAINBOW_STOPS):
                grad.setColorAt(i / (len(RAINBOW_STOPS) - 1.0), QColor(stop))
            p.setBrush(grad)
            p.setPen(QPen(QColor(C["border_strong"]), 1.0))
        else:
            p.setBrush(QColor(COLOR_HEX.get(self._color, "#C9CFD8")))
            p.setPen(QPen(QColor(C["border_strong"]), 1.0))
        p.drawRoundedRect(rect, 3, 3)


class ColorRow(QWidget):
    """色块 + 名字 + 勾选框，整行可点。"""

    toggled = Signal()

    def __init__(self, color: str, checked: bool = True,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.color = color
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 4, 2)
        row.setSpacing(7)
        row.addWidget(ColorChip(color))
        row.addWidget(W.label(COLOR_LABELS.get(color, color), FS_SMALL, C["text"]))
        row.addStretch(1)
        self.check = W.RoundCheck(checked)
        self.check.toggled.connect(lambda _v: self.toggled.emit())
        row.addWidget(self.check)

    def isChecked(self) -> bool:  # noqa: N802
        return self.check.isChecked()

    def setChecked(self, value: bool) -> None:  # noqa: N802
        self.check.setChecked(value, emit=False)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.check.setChecked(not self.check.isChecked())
            self.toggled.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------- 面板


class GateFilterPanel(QWidget):
    """波动门选图筛选面板（自包含，读写 `poc/wavegate_filter.json`）。"""

    #: 有改动（卡片拿它刷新摘要；参数是空的，跟 CharacterPicker 一致）
    optionsChanged = Signal()
    #: 「从当前画面抓取奖励」被点了 —— app 想接就接，没接就只提示
    captureRequested = Signal()

    def __init__(self, cfg_path: Path | str | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.cfg_path = Path(cfg_path) if cfg_path else CFG_PATH
        self._names = reward_names()
        self._groups: dict[str, QTreeWidgetItem] = {}
        self._items: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._color_rows: dict[str, ColorRow] = {}
        self._suspend = False
        self._dirty = False
        self._build()
        self.load()

    # ------------------------------------------------------------ 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        root.addWidget(self._build_refresh_card())
        # 2026-12-12 用户：「接受的节点颜色」并进奖励树里勾就行，单独一张卡是多余的；
        # 优先级也不用单独一张卡 —— **树的顺序就是优先级**，拖着排。
        # 2026-12-13 用户：连「优先级预览」折叠卡也删掉 —— 顺序跟着奖励筛选走，
        # 在奖励树里拖动勾选就够了，不需要第二个只读入口。
        root.addWidget(self._build_reward_card())
        root.addLayout(self._build_footer())

    def _card(self, title: str, hint: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("SideCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(W.label(title, FS_BASE, C["text"], bold=True))
        head.addStretch(1)
        if hint:
            lb = W.label(hint, FS_SMALL, C["text_muted"])
            head.addWidget(lb)
        lay.addLayout(head)
        return card, lay

    def _build_refresh_card(self) -> QWidget:
        card, lay = self._card("刷新策略")
        row = QHBoxLayout()
        row.addWidget(W.label("最多刷新", FS_SMALL, C["text_2"]))
        self.sp_max_refresh = W.SpinBox()
        self.sp_max_refresh.setRange(0, MAX_REFRESH_LIMIT)
        self.sp_max_refresh.setSuffix(" 次")
        self.sp_max_refresh.setToolTip("按游戏弹窗显示的本角色累计刷新次数计算，重启任务不重置。读不清次数时不会确认刷新。")
        self.sp_max_refresh.setFixedWidth(85)
        self.sp_max_refresh.valueChanged.connect(self._touch)
        row.addWidget(self.sp_max_refresh)
        row.addStretch()
        self.chk_burn = W.RoundCheck(False)
        self.sp_target = W.SpinBox()
        self.sp_target.setRange(0, 6)
        self.sp_target.setSuffix(" 次")
        self.sp_target.setFixedWidth(76)
        self.sp_target.valueChanged.connect(self._touch)
        self.chk_burn.toggled.connect(self.sp_target.setEnabled)
        self.chk_burn.toggled.connect(self._touch)
        row.addWidget(self.chk_burn)
        row.addWidget(W.label("未命中时打到剩", FS_SMALL, C["text_2"]))
        row.addWidget(self.sp_target)
        hint = "刷新用尽仍未命中时，不再刷新，剩余奖励次数达到目标就换号。关闭则直接换号。"
        self.chk_burn.setToolTip(hint)
        self.sp_target.setToolTip(hint)
        lay.addLayout(row)
        mode = QHBoxLayout()
        mode.addWidget(W.label("保底选图", FS_SMALL, C["text_2"]))
        self.burn_mode = W.ComboBox()
        self.burn_mode.addItem("按奖励优先级选择", "priority")
        self.burn_mode.addItem("快速进入任意副本", "quick")
        mode.addWidget(self.burn_mode, 1)
        lay.addLayout(mode)
        self.burn_hint = QLabel()
        self.burn_hint.setWordWrap(True)
        self.burn_hint.setStyleSheet("background:#FFF4DB;color:#894600;border:1px solid #F6D38C;"
                                     "border-radius:6px;padding:7px;font-weight:600;")
        lay.addWidget(self.burn_hint)
        self.chk_burn.toggled.connect(self._update_burn)
        self.burn_mode.currentIndexChanged.connect(self._update_burn)
        self.burn_mode.currentIndexChanged.connect(lambda: self._touch())
        return card

    def _update_burn(self):
        enabled = self.chk_burn.isChecked()
        self.burn_mode.setEnabled(enabled)
        self.burn_hint.setVisible(enabled)
        if self.burn_mode.currentData() == "priority":
            self.burn_hint.setText("注意  ·  保底时，未勾选的门色和奖励也参与排序。先看门色，再看门内奖励，越靠上越优先。可拖动未勾选的奖励调整顺序。")
        else:
            self.burn_hint.setText("注意  ·  快速保底会进入任意副本，忽略勾选和优先级，不再刷新。")

    def _build_color_card(self) -> QWidget:
        card, lay = self._card("接受的节点颜色", "勾上的才会进")

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(2)
        for i, color in enumerate(COLORS):
            row = ColorRow(color, True)
            row.toggled.connect(self._on_color_toggled)
            self._color_rows[color] = row
            grid.addWidget(row, i // 3, i % 3)
        lay.addLayout(grid)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        for text, slot, tip in (
                ("全选", lambda: self._set_all_colors(True), "六档全部接受"),
                ("全不选", lambda: self._set_all_colors(False), "一个都不接（会一直刷到底）"),
                ("只要彩/紫/红", lambda: self._set_colors(["rainbow", "purple", "red"]),
                 "只接高档位")):
            btn = QPushButton(text)
            btn.setProperty("class", "mini")
            btn.setFixedHeight(26)
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            btns.addWidget(btn)
        btns.addStretch(1)
        self.lbl_color_count = W.label("", FS_SMALL, C["text_muted"])
        btns.addWidget(self.lbl_color_count)
        lay.addLayout(btns)
        return card

    def _build_reward_card(self) -> QWidget:
        """奖励筛选：按颜色分组，勾选即接受，**拖动排序 = 优先级**（越上面越优先）。"""
        card, lay = self._card("奖励优先级", "先看门色 · 同色内拖动排序")
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索奖励或门色")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_search)
        bar.addWidget(self.search, 1)
        self.only_checked = QPushButton("已选")
        self.only_checked.setCheckable(True)
        self.only_checked.setStyleSheet("QPushButton:checked {background:#ddf6ec;color:#007951;}")
        self.only_checked.toggled.connect(lambda _: self._apply_search(self.search.text()))
        bar.addWidget(self.only_checked)
        for text, tip, fn in (("↑","提高优先级",lambda: self._move_selected(-1)),
                              ("↓","降低优先级",lambda: self._move_selected(1)),
                              ("×","清空奖励限制，保留门色",self._clear_rewards)):
            btn = QPushButton(text)
            btn.setFixedSize(34, 28)
            btn.setToolTip(tip)
            btn.clicked.connect(fn)
            bar.addWidget(btn)
        lay.addLayout(bar)

        self.tree = RewardTree()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 74)
        self.tree.setIconSize(QSize(26, 26))
        self.tree.setIndentation(17)
        self.tree.setAlternatingRowColors(True)
        self.tree.setFixedHeight(234)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        # 拖动排序：**只在同一颜色门内、且只能落在同门奖励之间**。
        # 2026-12-13 用户实测「拖动后原始芯片箱变成了润滑剂的子选项」——
        # 根因是 QTreeWidget 默认把「拖到某一项上」当成设为子项，
        # 且内部移动不发 rowsMoved，事后校验收不到。现在由 RewardTree.dropEvent
        # 在模型改动**之前**拒绝不合法的落点。
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.setDropIndicatorShown(False)
        self.tree.setStyleSheet(
            f"QTreeWidget {{ background: {C['bg_sub']}; border: 1px solid {C['border']}; "
            f"border-radius: 8px; padding: 2px; }}"
            f"QTreeWidget::item {{ padding: 2px 0px; color: {C['text_2']}; }}"
            f"QTreeWidget::item:selected {{ background: {C['accent_soft']}; "
            f"color: {C['accent_text']}; }}")
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.dropped.connect(self._on_tree_moved)
        self.tree.model().rowsMoved.connect(lambda *_: self._on_tree_moved())
        self._build_tree()
        self._layout_before = self._layout_state()
        lay.addWidget(self.tree)
        self.lbl_reward_count = W.label("", FS_SMALL, C["text_muted"])
        lay.addWidget(self.lbl_reward_count)
        return card

    def _move_selected(self, delta):
        item = self.tree.currentItem()
        if not item or not item.parent():
            return
        parent = item.parent()
        old = parent.indexOfChild(item)
        dest = old + delta
        while 0 <= dest < parent.childCount() and parent.child(dest).isHidden():
            dest += delta
        if 0 <= dest < parent.childCount():
            parent.takeChild(old)
            parent.insertChild(dest, item)
            self.tree.setCurrentItem(item)
            self._on_tree_moved()

    def _ranks(self):
        blocked = self.tree.blockSignals(True)
        try:
            for color, parent in self._groups.items():
                index = 0
                for j in range(parent.childCount()):
                    item = parent.child(j)
                    on = item.checkState(0) == Qt.Checked
                    index += int(on)
                    item.setText(1, f"#{index:02}" if on else "")
                    item.setForeground(1, QColor(C["accent_text"]))
                parent.setText(1, f"{index} / {parent.childCount()}" if parent.checkState(0) == Qt.Checked else "已跳过")
                parent.setForeground(1, QColor(C["text_muted"]))
        finally:
            self.tree.blockSignals(blocked)


    def _layout_state(self) -> dict:
        """当前树的「骨架」：每行属于哪个门、门顺序。

        注意不能按奖励名做键：同一个奖励名在多个门里都有（如
        「试做型觉醒材料胶囊」在蓝门和黄门），按名会互相顶掉。
        所以这里按 `QTreeWidgetItem` 对象本身记录归属。
        """
        items = {}
        dupes = 0
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            color = parent.data(0, Qt.UserRole + 1)
            for j in range(parent.childCount()):
                child = parent.child(j)
                if child in items:
                    dupes += 1
                items[child] = color
        return {"items": items, "dupes": dupes,
                "top": [self.tree.topLevelItem(i).data(0, Qt.UserRole + 1)
                        for i in range(self.tree.topLevelItemCount())]}

    def _on_tree_moved(self) -> None:
        """拖动之后：同门排序 = 改优先级；**跨门/合并 = 撤销这次拖拽**。

        用户 2026-12-13 反馈：想只在蓝门里调顺序，结果能把奖励拖进别的门
        甚至和门合并掉。所以：
          - 门节点禁止拖（见 `_build_tree` 里的 flags）；
          - 奖励只要被发现换了门、或者出现了重复项，就按拖动前的状态
            **整棵树重建**（重建比逐项挪回去稳，勾选状态会保留）。
        """
        if self._suspend:
            return
        before = getattr(self, "_layout_before", None)
        now = self._layout_state()
        if before is not None and (now["items"] != before["items"]
                                   or now["dupes"] or now["top"] != before["top"]):
            self._rebuild_from_snapshot(before)
            self._touch()
            return
        self._layout_before = now
        self._ranks()
        self._touch()

    def _rebuild_from_snapshot(self, snap: dict) -> None:
        """按快照恢复奖励树的归属与门内顺序（勾选状态原样保留）。

        做法：把六个门里的所有子行全部摘到临时池，再按快照顺序挂回去。
        池里没被挂回去的 = 拖拽多出来的残留（比如合并产生的重复行），丢弃。
        """
        checked = {obj: (obj.checkState(0) == Qt.Checked) for obj in snap["items"]}
        group_checked = {c: (p.checkState(0) == Qt.Checked)
                         for c, p in self._groups.items()}
        self._suspend = True
        try:
            order = [c for c in snap["top"] if c in self._groups]
            order += [c for c in COLORS if c not in order]
            for idx, color in enumerate(order):
                parent = self._groups.get(color)
                if parent is None:
                    continue
                cur = self.tree.indexOfTopLevelItem(parent)
                if cur != idx:
                    self.tree.takeTopLevelItem(cur)
                    self.tree.insertTopLevelItem(idx, parent)

            for parent in self._groups.values():
                while parent.childCount():
                    parent.takeChild(0)          # 离开树的对象引用还在快照里
            for obj, color in snap["items"].items():
                parent = self._groups.get(color)
                if parent is not None:
                    parent.addChild(obj)
                    if obj.flags() & Qt.ItemIsUserCheckable:
                        obj.setCheckState(0, Qt.Checked if checked.get(obj)
                                          else Qt.Unchecked)
            for color, parent in self._groups.items():
                parent.setCheckState(0, Qt.Checked if group_checked.get(color)
                                     else Qt.Unchecked)
        finally:
            self._suspend = False
        self._layout_before = self._layout_state()
        self._ranks()

    def _build_footer(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.lbl_status = W.label("", FS_SMALL, C["text_muted"])
        row.addWidget(self.lbl_status, 1)
        for text, slot, cls in (
                ("重新载入", self._on_reload, "ghost"),
                ("恢复默认", self._on_reset, "ghost"),
                ("保存筛选", self.save, "primary")):
            btn = QPushButton({"重新载入":"↻","恢复默认":"↺","保存筛选":"保存"}[text])
            btn.setToolTip(text)
            btn.setProperty("class", cls)
            if cls == "primary":
                btn.setFixedHeight(30)
            else:
                btn.setFixedHeight(28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            row.addWidget(btn)
        return row

    # ------------------------------------------------------------ 奖励树

    def _build_tree(self) -> None:
        """奖励树：**按颜色分组**（用户 2026-12-12 要求）。

        数据来自 `poc/wavegate_rewards_by_color.json`（采集脚本攒的）。
        红/紫/彩基本刷不出来、也采不到，所以那三档不做奖励筛选 —— 看到就接。
        """
        self.tree.blockSignals(True)
        self.tree.clear()
        self._groups.clear()
        self._items.clear()

        tiers = load_tiers()
        # 2026-12-12 晚：六个颜色档都有目录了（用户从总表扣出 49 个图标），
        # 所以全都展开，不再只做蓝绿黄。
        for color in COLORS:
            items = tiers.get(color) or []
            parent = QTreeWidgetItem(self.tree)
            label = COLOR_LABELS.get(color, color)
            parent.setIcon(0, gate_icon(color))
            parent.setText(0, f"{label}门" if items
                           else f"{label}　（没样本，只按颜色接）")
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            # 顶层节点的勾选 = **接不接这一档颜色**（原来那张「接受的节点颜色」卡片并进来了）
            parent.setFlags(parent.flags() | Qt.ItemIsUserCheckable)
            parent.setCheckState(0, Qt.Checked)
            # 门颜色记在 UserRole+1（子项靠它判断自己属于哪个门，拖拽守卫要用）
            parent.setData(0, Qt.UserRole + 1, color)
            # 门节点本身**不可拖**（门的顺序就是颜色优先级，界面不提供改）
            parent.setFlags(parent.flags() & ~Qt.ItemIsDragEnabled)
            self._groups[color] = parent
            if not items:
                note = QTreeWidgetItem(parent)
                note.setText(0, "刷不出来，勾上就整档都接")
                note.setFlags(note.flags() & ~Qt.ItemIsUserCheckable)
                note.setForeground(0, QColor(C["text_muted"]))
                continue

            for it in items:
                name = str(it.get("name") or "")
                if not name:
                    continue
                qty = it.get("qty")
                child = QTreeWidgetItem(parent)
                display = name + (" (Lv.95-100)" if name in ("欧米伽重铸均衡器", "灿烂重铸零件") else "")
                child.setText(0, f"{display}　×{qty}" if qty else display)
                child.setForeground(0, QColor(C["text"]))
                # 图标优先用**人工扣的图标包**（干净、全），没有再退回游戏内截图
                pix = catalog_pixmap(color, name, 26)
                if pix is None:
                    pix = reward_pixmap_icon(it.get("icon") or "", 26)
                if pix is not None:
                    child.setIcon(0, QIcon(pix))
                child.setToolTip(0, f"{name}　出现 {it.get('count', 0)} 次")
                child.setData(0, Qt.UserRole, name)
                child.setFlags((child.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsDropEnabled)
                child.setCheckState(0, Qt.Unchecked)
                self._items[color, name] = child
        self.tree.blockSignals(False)

    def _apply_search(self, text: str) -> None:
        text = (text or "").strip().lower()
        for group, parent in self._groups.items():
            visible = 0
            for i in range(parent.childCount()):
                child = parent.child(i)
                name = child.data(0, Qt.UserRole) or ""
                match = (not text) or (text in str(name).lower()) or (text in group.lower())
                match = match or text in COLOR_LABELS.get(group, "")
                if self.only_checked.isChecked():
                    match = match and child.checkState(0) == Qt.Checked
                child.setHidden(not match)
                visible += int(match)
            parent.setHidden(visible == 0)
            if (text or self.only_checked.isChecked()) and visible:
                parent.setExpanded(True)

    def _on_item_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._suspend:
            return
        # 组勾选 = 全组子项跟着走（AutoTristate 会给父项算半选，这里只处理全选/全不选）
        name = item.data(0, Qt.UserRole)
        if name is None:      # 是组
            state = item.checkState(0)
            if state != Qt.PartiallyChecked:
                self._suspend = True
                for i in range(item.childCount()):
                    child = item.child(i)
                    if child.data(0, Qt.UserRole):
                        child.setCheckState(0, state)
                self._suspend = False
        self._refresh_reward_count()
        self._touch()

    def _item_icon(self, name: str):
        """从奖励树里拿这个名字对应的图标。"""
        node = next((it for (_, n), it in self._items.items() if n == name), None)
        return None if node is None else node.icon(0)

    def _reward_label(self, name: str) -> str:
        return str(name)

    def _on_tree_current(self, current: QTreeWidgetItem | None,
                         _prev: QTreeWidgetItem | None) -> None:
        if not hasattr(self, "lbl_preview"):
            return
        if current is None:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText("预览")
            self.lbl_pick.setText("")
            return
        name = current.data(0, Qt.UserRole)
        if name is None:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText("分组")
            self.lbl_pick.setText(current.text(0))
            return
        pix = self._item_icon(str(name))
        if pix is not None:
            self.lbl_preview.setPixmap(pix)
        else:
            self.lbl_preview.setText("无图")
        self.lbl_pick.setText(str(name))

    # ------------------------------------------------------------ 读写

    def load(self) -> None:
        cfg = load_config(self.cfg_path)
        self.set_config(cfg)
        self._dirty = False
        self._update_status()

    def set_config(self, cfg: dict) -> None:
        cfg = normalize(cfg)
        self._suspend = True
        self.sp_max_refresh.setValue(int(cfg.get("max_refresh", 10)))
        self.chk_burn.setChecked(bool(cfg.get("burn_to_three")))
        self.sp_target.setValue(cfg.get("burn_target", 3))
        self.sp_target.setEnabled(self.chk_burn.isChecked())
        self.burn_mode.setCurrentIndex(self.burn_mode.findData(cfg.get("burn_mode", "priority")))
        self._update_burn()
        self._full_order = cfg.get("order_by_color", {})

        accepted = set(cfg.get("accept_colors") or [])
        # 颜色档的勾选在树的顶层节点上（2026-12-12 把独立的颜色卡片并进来了）
        for color, parent in self._groups.items():
            parent.setCheckState(0, Qt.Checked if color in accepted else Qt.Unchecked)

        wanted = set(cfg.get("accept_rewards") or [])
        self._by_color = cfg.get("rewards_by_color", {})
        for (color, name), item in self._items.items():
            allowed = self._by_color.get(color, wanted)
            item.setCheckState(0, Qt.Checked if name in allowed else Qt.Unchecked)

        # 顺序 = 优先级：按配置里的 color_priority / reward_priority 把树重排一遍
        self._apply_priority_order(cfg.get("color_priority") or list(COLORS),
                                   cfg.get("reward_priority") or [])
        self._suspend = False
        self._layout_before = self._layout_state()

        self._refresh_color_count()
        self._refresh_reward_count()
        first = next((c for c in self._color_priority() if c in accepted), None)
        if first and not self.search.text() and not self.only_checked.isChecked():
            self._groups[first].setExpanded(True)

    def config(self) -> dict:
        selected = {}
        for color, group in self._groups.items():
            selected[color] = [group.child(i).data(0, Qt.UserRole) for i in range(group.childCount())
                               if group.child(i).checkState(0) == Qt.Checked]
        return normalize({
            "max_refresh": int(self.sp_max_refresh.value()),
            "accept_colors": [c for c in COLORS
                              if c in self._groups
                              and self._groups[c].checkState(0) == Qt.Checked],
            "rewards_by_color": selected,
            "burn_mode": self.burn_mode.currentData(),
            "order_by_color": {c: [group.child(i).data(0, Qt.UserRole)
                                   for i in range(group.childCount())]
                               for c, group in self._groups.items()},
            "burn_target": self.sp_target.value(),
            "color_priority": self._color_priority(),
            "reward_priority": self._reward_priority(),
            "burn_to_three": bool(self.chk_burn.isChecked()),
        })

    def extra_options(self) -> dict:
        """卡片的 options 里不塞东西 —— 配置在 `wavegate_filter.json` 里。"""
        return {}

    def is_dirty(self) -> bool:
        return self._dirty

    def save(self) -> bool:
        cfg = self.config()
        try:
            save_config(cfg, self.cfg_path)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存失败：{exc}", C["danger"])
            return False
        self._dirty = False
        self._set_status(f"已保存到 {self.cfg_path.name}", C["accent_text"])
        self.optionsChanged.emit()
        return True

    # ------------------------------------------------------------ 优先级
    #
    # 2026-12-12 用户：「优先级直接在这个界面里就行了，拖动换位置，靠上的优先级高」——
    # 所以**奖励树的顺序就是优先级**，下面这些函数只是按树的顺序读/写配置。

    def _apply_priority_order(self, colors, rewards) -> None:
        """按配置里的顺序重排奖励树（颜色之间、同色奖励之间都排）。"""
        if not hasattr(self, "tree"):
            return
        order = [c for c in colors if c in COLORS]
        order += [c for c in COLORS if c not in order]
        for idx, color in enumerate(order):
            parent = self._groups.get(color)
            if parent is None:
                continue
            cur = self.tree.indexOfTopLevelItem(parent)
            if cur != idx and 0 <= idx <= self.tree.topLevelItemCount():
                self.tree.takeTopLevelItem(cur)
                self.tree.insertTopLevelItem(idx, parent)
        for color in COLORS:
            rorder = self._full_order.get(color) or self._by_color.get(color, rewards)
            parent = self._groups.get(color)
            if parent is None or parent.childCount() == 0:
                continue
            kids = [parent.child(i) for i in range(parent.childCount())]
            kids.sort(key=lambda k: (rorder.index(str(k.data(0, Qt.UserRole)))
                                     if str(k.data(0, Qt.UserRole)) in rorder
                                     else len(rorder)))
            for k in kids:
                parent.removeChild(k)
            parent.addChildren(kids)
        self._layout_before = self._layout_state()

    def _color_priority(self) -> list[str]:
        """颜色优先级 = 奖励树顶层节点的顺序。"""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            for c, p in self._groups.items():
                if p is parent:
                    out.append(c)
                    break
        return out

    def _reward_priority(self) -> list[str]:
        """奖励优先级 = 奖励树里从上到下、同色内的顺序（只算勾上的）。"""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            for j in range(parent.childCount()):
                child = parent.child(j)
                name = child.data(0, Qt.UserRole)
                if name and child.checkState(0) == Qt.Checked:
                    out.append(str(name))
        return out

    # ------------------------------------------------------------ 交互

    def _touch(self) -> None:
        if self._suspend:
            return
        self._dirty = True
        self._update_status()
        self.optionsChanged.emit()

    def _on_color_toggled(self) -> None:
        self._refresh_color_count()
        self._touch()

    def _set_all_colors(self, on: bool) -> None:
        for row in self._color_rows.values():
            row.setChecked(on)
        self._refresh_color_count()
        self._touch()

    def _set_colors(self, colors) -> None:
        picked = set(colors)
        for color, row in self._color_rows.items():
            row.setChecked(color in picked)
        self._refresh_color_count()
        self._touch()

    def _clear_rewards(self) -> None:
        self._suspend = True
        for item in self._items.values():
            item.setCheckState(0, Qt.Unchecked)
        self._suspend = False
        self._refresh_reward_count()
        self._touch()

    def _invert_rewards(self) -> None:
        self._suspend = True
        for item in self._items.values():
            state = Qt.Unchecked if item.checkState(0) == Qt.Checked else Qt.Checked
            item.setCheckState(0, state)
        self._suspend = False
        self._refresh_reward_count()
        self._touch()

    def _on_capture(self) -> None:
        """占位：真接线由 app 连 `captureRequested`（要能截图+跑识别）。"""
        self.captureRequested.emit()
        self._set_status("「从当前画面抓取奖励」还没接线（需要游戏画面）", C["warn"])

    def _on_reload(self) -> None:
        self.load()

    def _on_reset(self) -> None:
        self.set_config(normalize({}))
        self._dirty = True
        self._update_status()
        self.optionsChanged.emit()

    # ------------------------------------------------------------ 状态

    def _refresh_color_count(self) -> None:
        """更新「接受 N/6 档」的小字。卡片并进树以后这个标签可能不存在，容错。"""
        lbl = getattr(self, "lbl_color_count", None)
        if lbl is None:
            return
        n = sum(1 for parent in self._groups.values()
                if parent.checkState(0) == Qt.Checked)
        lbl.setText(f"接受 {n}/6 档")
        color = C["danger"] if n == 0 else C["text_muted"]
        lbl.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')

    def _refresh_reward_count(self) -> None:
        self._ranks()
        self._apply_search(self.search.text())
        n = sum(1 for it in self._items.values() if it.checkState(0) == Qt.Checked)
        lbl = getattr(self, "lbl_reward_count", None)
        if lbl is None:       # 那个小标签在 2026-12-12 的精简里删掉了
            return
        if n:
            text = f"常规筛选 · 已选 {n} 项，只接勾选门色中命中的奖励"
            color = C["text_2"]
        else:
            text = f"常规筛选 · 未勾奖励时只看门色（共 {len(self._items)} 个可选）"
            color = C["text_muted"]
        lbl.setText(text)
        lbl.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')

    def _update_status(self, message: str = "") -> None:
        if self._dirty:
            self._set_status("● 有未保存的修改", C["warn"])
        else:
            self._set_status(message or "已是最新", C["text_muted"])

    def _set_status(self, text: str, color: str) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(
            f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {color};')


# ---------------------------------------------------------------- 自测


def _selftest() -> int:  # pragma: no cover - 手动跑
    """无头构造 + 读改写配置文件。`QT_QPA_PLATFORM=offscreen python ...`"""
    import json
    import os
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp()) / "wavegate_filter.json"
    fails = 0

    def check(name, cond, extra=""):
        nonlocal fails
        if cond:
            print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    panel = GateFilterPanel(tmp)
    check("构造成功", panel is not None)
    check("默认生成了配置文件", tmp.exists())
    check("奖励树按颜色分了 6 档", panel.tree.topLevelItemCount() == 6,
          panel.tree.topLevelItemCount())
    check("有采集数据的档才有奖励条目", len(panel._items) > 0, len(panel._items))
    check("默认全色接受", len(panel.config()["accept_colors"]) == 6)

    # 改：上限 3、只留红紫彩、勾 2 个奖励、拖动调颜色优先级
    panel.sp_max_refresh.setValue(3)
    for c, parent in panel._groups.items():
        parent.setCheckState(0, Qt.Checked if c in ("red", "purple", "rainbow")
                             else Qt.Unchecked)
    names = list(panel._items)
    for name in names[:2]:
        panel._items[name].setCheckState(0, Qt.Checked)
    # 拖动同门内排序（门的顺序现在不许拖 —— 用户 2026-12-13：
    # 优先级跟着奖励筛选走，门与门之间不该能随便换）
    blue0 = panel._groups["blue"]
    if blue0.childCount() >= 2:
        first_item = blue0.takeChild(0)
        blue0.insertChild(1, first_item)
    panel._on_tree_moved()
    check("有未保存标记", panel.is_dirty())
    ok = panel.save()
    check("保存成功", ok)
    saved = json.loads(tmp.read_text(encoding="utf-8"))
    check("max_refresh 落盘 = 3", saved["max_refresh"] == 3, saved)
    check("accept_colors 落盘 = 红紫彩",
          saved["accept_colors"] == ["red", "purple", "rainbow"], saved)
    check("accept_rewards 落盘 2 个", len(saved["accept_rewards"]) == 2, saved)
    check("颜色顺序没被意外改动",
          saved["color_priority"][0] == "rainbow", saved)

    # 重新构造：应该读回刚才那份
    other = GateFilterPanel(tmp)
    cfg2 = other.config()
    check("重新读回一致",
          cfg2["max_refresh"] == 3 and cfg2["accept_colors"] == ["red", "purple", "rainbow"]
          and len(cfg2["accept_rewards"]) == 2, cfg2)
    check("无隐藏奖励黑名单", "reject_rewards" not in cfg2, cfg2)
    # 恢复默认
    other._on_reset()
    check("恢复默认后 6 色全接受", len(other.config()["accept_colors"]) == 6)

    # ---- 拖拽守卫：只允许同门内排序（用户 2026-12-13 反馈跨门合并）
    other._on_reset()
    other._layout_before = other._layout_state()
    blue = other._groups["blue"]
    green = other._groups["green"]
    if blue.childCount() >= 2 and green.childCount() >= 1:
        n0 = str(blue.child(0).data(0, Qt.UserRole))
        n1 = str(blue.child(1).data(0, Qt.UserRole))
        gname = str(green.child(0).data(0, Qt.UserRole))
        # 跨门拖：把蓝门奖励塞进绿门 → 应被撤销
        moved = blue.takeChild(0)
        green.addChild(moved)
        other._on_tree_moved()
        after = other._layout_state()
        names_by_color = {}
        for i in range(other.tree.topLevelItemCount()):
            p = other.tree.topLevelItem(i)
            c = p.data(0, Qt.UserRole + 1)
            names_by_color[c] = [str(p.child(j).data(0, Qt.UserRole))
                                 for j in range(p.childCount())]
        check("9b 跨门拖动被撤销（奖励回到原门）",
              n0 in names_by_color.get("blue", []), names_by_color.get("blue"))
        check("9c 没有产生重复项", after["dupes"] == 0, after["dupes"])
        check("9d 别的门的奖励没被挪走", gname in names_by_color.get("green", []),
              names_by_color.get("green"))
        # 同门内排序：允许，顺序真的变了
        cur_blue = other._groups["blue"]
        first = str(cur_blue.child(0).data(0, Qt.UserRole))
        second = str(cur_blue.child(1).data(0, Qt.UserRole))
        item = cur_blue.takeChild(0)
        cur_blue.insertChild(1, item)
        other._on_tree_moved()
        now = [str(other._groups["blue"].child(j).data(0, Qt.UserRole))
               for j in range(other._groups["blue"].childCount())]
        check("9a 同门内拖动 → 允许，顺序变化",
              now[:2] == [second, first], now[:3])

    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    del app
    return fails


if __name__ == "__main__":  # pragma: no cover
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    raise SystemExit(_selftest())
