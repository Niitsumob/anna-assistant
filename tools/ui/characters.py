"""角色选区：**勾上 = 这个角色不进副本**（收在「波动门」卡片的折叠头里）。

为什么放在任务卡片里、而不是全局一列（用户 2026-12-11 明确）：
以后不止波动门一个副本，不同副本要进去的角色不一样。角色选择必须跟着
副本任务走，所以勾选结果存进**这个任务自己的选项**
（`ui_config.json` 的 `options.farm.skip`），由 app 的
`_on_options_changed` 统一持久化，不写全局配置文件。

头像读 `poc/assets/characters/<角色名>.png`（16 个模板）。
**必须用 char_detect._imread（cv2.imdecode）**：`cv2.imread` 在 Windows 上
遇到中文路径会静默返回 None。读出来是 BGR，转 QImage 前要 BGR→RGB。

副本状态面板里的行号来自 `poc/panel_map.json`（{"角色名": [[页,行],...]}），
显示成 `P3R1 P3R3 P3R7` 的小灰字。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from . import widgets as W
from .paths import app_root
from .theme import C, FS_SMALL

WORKSPACE = app_root()   # 角色模板是随包资源（只读）
CHAR_DIR = WORKSPACE / "poc" / "assets" / "characters"
#: 高清头像（128×128，2026-12-12 从客户端 COMBINE FILE 解包）
HD_CHAR_DIR = WORKSPACE / "poc" / "assets" / "characters_hd"
PANEL_MAP = WORKSPACE / "poc" / "panel_map.json"

AVATAR_W, AVATAR_H = 48, 44

sys.path.insert(0, str(WORKSPACE / "poc"))
try:                                    # 复用识别逻辑里那个「认中文路径」的读图
    from char_detect import _imread as _read_image
except Exception:                       # noqa: BLE001  编辑器单独打开时兜底
    import cv2

    def _read_image(path):              # noqa: ANN001
        try:
            data = np.fromfile(str(path), dtype=np.uint8)
            return None if data.size == 0 else cv2.imdecode(data, cv2.IMREAD_COLOR)
        except Exception:               # noqa: BLE001
            return None


# ---------------------------------------------------------------- 数据


def _panel_map() -> dict[str, list]:
    try:
        data = json.loads(PANEL_MAP.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:                   # noqa: BLE001
        return {}


def all_names() -> list[str]:
    """全部角色名：面板里出现过的优先，再补面板里没有的模板。

    **只列「有识别模板」的角色**（`poc/assets/characters/*.png`）。
    2026-12-12 讨论过：解包立绘还有 6 个角色（米斯丁/李世赫/J/纳塔/哈比/特莉丝），
    但识别模板必须从**副本状态面板截图**裁，而立绘不是同一张图（实测只能匹配到 0.6），
    所以列出来也没用 —— 程序在面板里认不出它们，勾了「不进副本」也不会生效。
    等哪天有账号拥有那些角色、能提供面板截图，再用 `build_from_pages.py` 加进模板即可，
    届时它们会自动出现在这里（`characters_hd/` 里已经有清晰头像了）。
    """
    stems = sorted(p.stem for p in CHAR_DIR.glob("*.png")) if CHAR_DIR.exists() else []
    if not stems:
        return []
    order = [n for n in _panel_map() if n in stems]
    return order + [n for n in stems if n not in order]


def panel_rows() -> dict[str, list]:
    return _panel_map()


def normalize(names) -> list[str]:
    """把存下来的勾选列表收敛成「当前真实存在的角色名」，顺序跟界面一致。

    不是列表（老配置 / 没存过）→ 默认全选。
    注意：现在角色区是「勾上 = 不进副本」，默认应该是**一个都不跳**，
    所以要用 `skip_list()`，别用这个。
    """
    every = all_names()
    if not isinstance(names, (list, tuple)):
        return list(every)
    picked = {str(n) for n in names}
    return [n for n in every if n in picked]


def skip_list(names) -> list[str]:
    """把「不进副本」的名单收敛成当前真实存在的角色名。

    不是列表（没存过 / 老配置）→ **空**，也就是谁都能进。
    用户的默认状态是「全都刷」，所以默认不能是全选（跟 normalize 相反）。
    """
    every = all_names()
    if not isinstance(names, (list, tuple)):
        return []
    picked = {str(n) for n in names}
    return [n for n in every if n in picked]


def rows_text(name: str, rows: dict | None = None) -> str:
    """`[[3,1],[3,3],[3,7]]` → `P3R1 P3R3 P3R7`。"""
    rows = panel_rows() if rows is None else rows
    cells = rows.get(name) or []
    out = []
    for cell in cells:
        try:
            page, row = int(cell[0]), int(cell[1])
        except (TypeError, ValueError, IndexError):
            continue
        out.append(f"P{page}R{row}")
    return " ".join(out)


_AVATARS: dict[str, QPixmap] = {}


def avatar_pixmap(name: str) -> QPixmap | None:
    """读头像并缩放到 48×44。

    优先用 `characters_hd/`（2026-12-12 从游戏客户端解包出来的 128×128 官方立绘），
    没有才退回 `characters/` 的 36×33 识别模板 —— 后者是从截图裁的，放到 48×44
    会很糊（用户反馈过）。
    """
    if name in _AVATARS:
        return _AVATARS[name]
    img = None
    for path in (HD_CHAR_DIR / f"{name}.PNG", HD_CHAR_DIR / f"{name}.png",
                 CHAR_DIR / f"{name}.png"):
        img = _read_image(path)
        if img is not None and getattr(img, "size", 0):
            break
        img = None
    if img is None:
        _AVATARS[name] = None            # type: ignore[assignment]
        return None
    # 解包的立绘是 RGBA，转 RGB 前先把 alpha 扔了（否则 cv2.cvtColor 会报通道数不对）
    if img.ndim == 3 and img.shape[2] == 4:
        img = img[..., :3]
    try:
        import cv2

        rgb = cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2RGB)
    except Exception:                   # noqa: BLE001
        rgb = img[..., ::-1]
    rgb = np.ascontiguousarray(rgb)
    h, w = rgb.shape[:2]
    qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg).scaled(
        AVATAR_W, AVATAR_H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _AVATARS[name] = pix
    return pix


# ---------------------------------------------------------------- 一行


class CharRow(QFrame):
    """头像 + 名字 + 勾选框。整行可点。

    2026-12-12 去掉了名字下面那行「P1R6」——那是「第几页第几行」，
    但**用户的角色列表位置不固定**（排序会变、页数会变），显示这个反而误导。
    面板里到底在哪一行，由程序在跑图时自己现找。
    """

    toggled = Signal()
    #: 点了这一行（不管勾没勾上）——app 拿它做「编辑这个角色的技能组」联动
    clicked = Signal(str)

    def __init__(self, name: str, checked: bool, rows: dict | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("roleTile")
        self.name = name
        self.static_rows = rows_text(name, rows)   # 只留作 tooltip 用
        self.setCursor(Qt.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(5, 4, 8, 4)
        row.setSpacing(8)

        self.avatar = QLabel()
        self.avatar.setFixedSize(AVATAR_W, AVATAR_H)
        self.avatar.setAlignment(Qt.AlignCenter)
        self.avatar.setStyleSheet(
            f"background: {C['bg_hover']}; border-radius: 6px;")
        pix = avatar_pixmap(name)
        if pix is not None:
            self.avatar.setPixmap(pix)
        else:
            self.avatar.setText("?")
        row.addWidget(self.avatar)

        self.lbl_name = W.label(name, FS_SMALL, C["text"], bold=True)
        if self.static_rows:
            self.lbl_name.setToolTip(f"{name}（上次见它在面板 {self.static_rows}，位置不固定）")
        row.addWidget(self.lbl_name, 1)

        self.check = W.RoundCheck(checked)
        self.check.toggled.connect(self._changed)
        row.addWidget(self.check)
        self._style()

    def _style(self):
        skip = self.isChecked()
        fill, border = ("#fff2ef", "#f2b8a9") if skip else ("#ffffff", "#dde5ef")
        self.setStyleSheet(f"QFrame#roleTile {{ background:{fill}; border:1px solid {border};"
                           "border-radius:9px; } QFrame#roleTile:hover {border-color:#44b592;}")
        self.setToolTip(f"{self.name} · {'跳过' if skip else '参与'} · 点击头像编辑技能")
        self.check.setToolTip("勾选后跳过该角色")

    def _changed(self, checked):
        self._style()
        self.toggled.emit()

    def isChecked(self) -> bool:  # noqa: N802
        return self.check.isChecked()

    def setChecked(self, value: bool) -> None:  # noqa: N802
        self.check.setChecked(value, emit=False)
        self._style()

    def mouseReleaseEvent(self, event):  # noqa: N802
        # 头像和名字只切换技能库，勾选框专管跳过。
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.name)
            event.accept()
            return
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------- 选区


class CharacterPicker(QWidget):
    """16 行角色勾选：**勾上 = 这个角色不进副本**。

    用户 2026-12-11 明确：这里是全自动刷图的唯一用户输入 ——
    「用户只要设定哪个角色不进副本就可以」，剩下的（读面板、挑角色、
    切到对应角色的技能组、进波动门）都由 `poc/farm_rotate.py` 自己完成。

    作为 TaskCard 的自定义区块挂上去；`extra_options()` 返回
    `{"skip": [...]}`，由卡片合进 options，走 app 现有的持久化通道。
    """

    optionsChanged = Signal()
    #: 点了某个角色那一行 —— app 把技能组的「编辑对象」切到这个角色
    focusRequested = Signal(str)

    def __init__(self, value=None, parent: QWidget | None = None):
        super().__init__(parent)
        self._names = all_names()
        self._rows_map = panel_rows()
        self._rows: dict[str, CharRow] = {}
        self._build()
        self.set_value(value)

    # ---- 构建

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(W.label("点击头像编辑技能", FS_SMALL, C["text_2"], bold=True))
        self.lbl_count = W.label("", FS_SMALL, C["text_muted"])
        head.addWidget(self.lbl_count)

        head.addStretch(1)
        for text, slot, tip in (
                ("全部可进", lambda: self._set_all(False), "一个都不跳过"),
                ("反选", self._invert, "跳过的和能进的对调")):
            btn = QPushButton(text)
            btn.setProperty("class", "mini")
            btn.setFixedHeight(26)
            btn.setMinimumWidth(76 if text == "全部可进" else 50)
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            head.addWidget(btn)
        root.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFixedHeight(336)
        self.scroll.setStyleSheet(
            f"QScrollArea {{ background: {C['bg_sub']}; "
            f"border: 1px solid {C['border']}; border-radius: 8px; }}")

        host = QWidget()
        lay = QGridLayout(host)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(6)
        for i, name in enumerate(self._names):
            # 勾上 = 这个角色不进副本（默认全都不勾 = 都能刷）
            row = CharRow(name, False, self._rows_map)
            row.toggled.connect(self._on_row_toggled)
            row.clicked.connect(self.focusRequested.emit)
            lay.addWidget(row, i // 3, i % 3)
            self._rows[name] = row
        self.scroll.setWidget(host)
        root.addWidget(self.scroll)

        self._refresh_count()

    # ---- 读写（值 = 「不进副本」的角色名列表）

    def set_value(self, value) -> None:
        skip = set(skip_list(value))
        for name, row in self._rows.items():
            row.setChecked(name in skip)
        self._refresh_count()

    def value(self) -> list[str]:
        """要跳过的角色（勾上的那些）。"""
        return [name for name in self._names if self._rows[name].isChecked()]

    def extra_options(self) -> dict:
        return {"skip": self.value()}

    def count_text(self) -> str:
        skipped = len(self.value())
        if not skipped:
            return f"全部可进副本（{len(self._names)} 个）"
        return f"跳过 {skipped} 个 / {len(self._names)}"

    # ---- 交互

    def _on_row_toggled(self) -> None:
        self._refresh_count()
        self.optionsChanged.emit()

    def _refresh_count(self) -> None:
        self.lbl_count.setText(self.count_text())

    def _set_all(self, on: bool) -> None:
        for row in self._rows.values():
            row.setChecked(on)
        self._refresh_count()
        self.optionsChanged.emit()

    def _invert(self) -> None:
        for row in self._rows.values():
            row.setChecked(not row.isChecked())
        self._refresh_count()
        self.optionsChanged.emit()
