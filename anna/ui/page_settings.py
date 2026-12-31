"""「设置」页：技能栏键位、中止热键、外观、更新、诊断记录、从旧版搬配置、打开文件夹。"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from anna import diagnose
from anna.config import legacy, settings
from anna.config.files import Home
from anna.platform.hotkey import parse_hotkey
from anna.platform.keys import normalize_key
from anna.ui import skill_names
from anna.ui.keys import Catcher, SkillBarKeys, hotkey_text, shown
from anna.ui.widgets import Button, Card, Column, Field, Segments, Switch, label, rule, set_tone
from anna.ui.workers import to_image
from anna.version import VERSION
from anna.vision.skillbar import BOTTOM_KEYS, TOP_KEYS, BarSeen, Layout

PAUSE_HOTKEY = "Ctrl+F8"
#: 追怪要按的键，也不能单独当热键
MOVES = {"UP", "DOWN", "LEFT", "RIGHT", "ESC"}
#: 技能栏以外的键没填，会用不了什么
USED_FOR = {"attack": "自动强普", "jump": "自动强普", "dungeon": "巴力里回血"}


def hotkey_problem(text: str, layout: Layout) -> str:
    """这个组合能不能当中止热键。能用返回空字符串。"""
    parsed = parse_hotkey(text)
    if parsed is None:
        return "这个键不能当热键，换一个"
    if parsed == parse_hotkey(PAUSE_HOTKEY):
        return f"{PAUSE_HOTKEY} 已经用来暂停了"
    used = {normalize_key(key) for key in (*layout.top, *layout.bottom, *(getattr(layout, name) for name in settings.EXTRA_KEYS)) if key} | MOVES
    if "+" not in text and normalize_key(text) in used:
        return f"{text} 是助手打怪时要按的键，一按就会把自己停掉。加上 Ctrl 或 Alt，或者换一个"
    return ""


class SettingsPage(QWidget):
    say = Signal(str, bool)
    hotkey_changed = Signal(str)
    theme_chosen = Signal(object)
    changed = Signal()
    keys_saved = Signal()
    picture_wanted = Signal()
    legacy_brought = Signal()
    update_wanted = Signal()
    install_wanted = Signal()

    def __init__(self, home: Home, chosen: dict, note=lambda text: None):
        super().__init__()
        self._home, self._settings = home, chosen
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 16, 8, 16)
        page.setSpacing(12)
        page.addWidget(label("设置", 18, bold=True))
        scroll = Column(12, (0, 0, 10, 0))
        page.addWidget(scroll, 1)
        self._layout = settings.load_layout(home, note)
        for card in (self._build_keys(), self._build_control(), self._build_update(), self._build_diagnose(), self._build_files()):
            scroll.body.addWidget(card)
        scroll.body.addStretch(1)

    # ------------------------------------------------------------ 技能栏键位
    def _build_keys(self) -> Card:
        card = Card("技能栏键位", note="所有角色共用，只要填一次")
        card.body.addWidget(label("点一格，再按游戏里这一格的键，会自动跳到下一格。退格清空，Esc 不填了。最下面是游戏里的普通攻击键、跳跃键，和副本技的键：巴力副本里，血条右上方那个蓝色的回血技能。", tone="2", wrap=True))
        self.keys = SkillBarKeys()
        self.keys.changed.connect(self._keys_touched)
        card.body.addWidget(self.keys)
        self._bar_seen = label("", 12, tone="2", wrap=True)
        self._bar_seen.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._bar_seen.hide()
        card.body.addWidget(self._bar_seen)
        self._keys_state = label("", 12, wrap=True)
        row = QHBoxLayout()
        row.addWidget(self._keys_state, 1)
        row.addWidget(Button("读游戏里的技能栏", self.picture_wanted.emit, picture="camera", tip="截一张技能栏铺在格子上，并按「技能」页选着的角色认一遍"))
        row.addWidget(Button("填上默认键位", self.fill_usual, tip="游戏刚装好时的键位"))
        self._keys_save = Button("保存键位", self.save_keys, kind="primary", picture="check")
        row.addWidget(self._keys_save)
        card.body.addLayout(row)
        self.reload_keys()
        return card

    @property
    def calibrated(self) -> bool:
        return self._home.skillbar.is_file()

    @property
    def extra_missing(self) -> bool:
        """以前填过键位，但那时还没有普通攻击、跳跃、副本技这几项。"""
        return self.calibrated and not settings.extra_keys_asked(self._home)

    def ask_extra(self) -> None:
        """直接选中新加的那一格，按键盘就行。"""
        new = self.new_keys or list(settings.EXTRA_KEYS)
        self.keys.select("extra", list(settings.EXTRA_KEYS).index(new[0]))

    def ask_keys(self) -> None:
        """请用户填键位：只差新加的就选中新加的，从来没填过就从第一格开始。"""
        if self.extra_missing:
            self.ask_extra()
        elif not self.calibrated:
            self.keys.select("top", 0)

    @property
    def new_keys(self) -> list[str]:
        """以前填键位的时候还没有的那几项。"""
        return settings.extra_keys_new(self._home) if self.calibrated else []

    def reload_keys(self) -> None:
        """没标定过的时候格子是空的，免得看着像已经填好了。"""
        self._layout = settings.load_layout(self._home)
        if self.calibrated:
            self.keys.show_keys(self._layout.top, self._layout.bottom, {name: getattr(self._layout, name) for name in settings.EXTRA_KEYS})
        else:
            self.keys.show_keys([""] * len(TOP_KEYS), [""] * len(BOTTOM_KEYS), {})
        self._keys_state_text(False)

    def fill_usual(self) -> None:
        self.keys.show_keys(TOP_KEYS, BOTTOM_KEYS)
        self._keys_touched()

    def _keys_touched(self) -> None:
        self._keys_state_text(True)

    def _keys_state_text(self, dirty: bool) -> None:
        blank, repeated = self.keys.blank(), self.keys.repeated()
        missing = [name for name, key in self.keys.extra().items() if not key]
        text, tone = "已保存", "muted"
        if repeated:
            text, tone = f"{'、'.join(repeated)} 填了不止一格", "bad"
        elif blank == len(TOP_KEYS) + len(BOTTOM_KEYS):
            text, tone = "还没填。助手靠这个知道每个技能该按哪个键", "warn"
        elif dirty:
            text, tone = "有没保存的改动" + (f"，还有 {blank} 格空着，空着的格子里的技能不会放" if blank else ""), "warn"
        elif blank:
            text = f"已保存，{blank} 格没有绑键"
        if missing and not repeated and blank < len(TOP_KEYS) + len(BOTTOM_KEYS):
            uses = list(dict.fromkeys(USED_FOR[name] for name in missing))
            text += "。" + "；".join(f"{'、'.join(settings.EXTRA_KEYS[name] for name in missing if USED_FOR[name] == use)}键还没填，{use}要用" for use in uses)
            tone = "warn"
        self._keys_state.setText(text)
        set_tone(self._keys_state, tone)
        # 新加的键用不上、不想填的，什么都没改也要能存一次，存过就不再提醒
        self._keys_save.setEnabled((dirty or bool(self.new_keys)) and not repeated and blank < len(TOP_KEYS) + len(BOTTOM_KEYS))

    def save_keys(self) -> None:
        keys = self.keys.keys()
        layout = Layout(tuple(keys["top"]), tuple(keys["bottom"]), **self.keys.extra())
        try:
            settings.save_layout(self._home, layout)
        except OSError as error:
            self.say.emit(f"键位没保存上：{error}", True)
            return
        self._layout = layout
        self.keys.select(None)
        self._keys_state_text(False)
        problem = hotkey_problem(self._settings["hotkey"], layout)
        self.say.emit(f"键位已保存。中止热键要改一下：{problem}" if problem else "技能栏键位已保存", bool(problem))
        self.keys_saved.emit()

    def show_bar(self, bar: BarSeen) -> None:
        """把截到的每一格铺到格子上，写出按这个角色认出了什么。"""
        self.keys.show_pictures({where: QPixmap.fromImage(to_image(tile)) for where, tile in bar.tiles.items()}, bar.unknown)
        keys = self.keys.keys()

        def place(where) -> str:
            key = keys[where[0]][where[1]]
            return shown(key).replace("\n", "") if key else f"{'上' if where[0] == 'top' else '下'}{where[1] + 1}"
        lines = [f"按「{bar.role}」认出 {len(bar.found)} 格：" + "、".join(f"{place(where)} {skill_names.name(name)}" for where, name in bar.found.items())]
        if bar.unknown:
            lines.append(f"认不出 {len(bar.unknown)} 格：" + "、".join(place(where) for where in sorted(bar.unknown, reverse=True)))
        if not bar.on_screen:
            lines.insert(0, "画面上没看到技能栏，下面认的不一定对。人要在副本或训练场里，没有别的界面挡着。")
        self._bar_seen.setText("\n".join(lines))
        self._bar_seen.show()

    # ------------------------------------------------------------ 热键和外观
    def _build_control(self) -> Card:
        card = Card("操作和外观")
        self._hotkey = Catcher(self._settings["hotkey"], tip="中止热键")
        self._hotkey.setMinimumWidth(120)
        self._hotkey.toggled.connect(self._hotkey_waiting)
        self._hotkey.pressed_key.connect(self._hotkey_typed)
        card.body.addWidget(Field("中止热键", self._hotkey, "游戏在前台、全屏时也有效，按下马上停手并松开按着的键。点右边的按钮再按新的键"))
        pause = label(PAUSE_HOTKEY, bold=True)
        card.body.addWidget(Field("暂停和继续", pause, "打波动门时可以暂停，进度留着，继续时先回城核对角色"))
        self._hotkey_state = label("", 12, tone="bad", wrap=True)
        self._hotkey_state.hide()
        card.body.addWidget(self._hotkey_state)
        card.body.addWidget(rule())
        look = Segments([(None, "跟随系统"), (False, "浅色"), (True, "深色")])
        look.set_value(self._settings["dark"])
        look.chosen.connect(self.theme_chosen)
        card.body.addWidget(Field("外观", look))
        return card

    def _hotkey_waiting(self, on: bool) -> None:
        self._hotkey.setText("按新的键…" if on else self._settings["hotkey"])

    def _hotkey_typed(self, event) -> None:
        text = hotkey_text(event)
        if text is None:
            return                      # 还只按着 Ctrl 之类的，接着等
        self._hotkey.setChecked(False)
        if text == "ESC":
            return
        problem = hotkey_problem(text, self._layout)
        if problem:
            self.say.emit(problem, True)
            return
        self._settings["hotkey"] = text
        self._hotkey.setText(text)
        self.hotkey_changed.emit(text)

    def show_hotkey_state(self, results: dict[str, bool]) -> None:
        taken = [text for text, ok in results.items() if not ok]
        self._hotkey_state.setText(f"{'、'.join(taken)} 被别的程序占用了，现在按了没有用。换一个热键，或者关掉占用它的程序。" if taken else "")
        self._hotkey_state.setVisible(bool(taken))

    # ------------------------------------------------------------ 更新
    def _build_update(self) -> Card:
        card = Card("更新")
        row = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(label(f"现在的版本：{VERSION}"))
        self._update_state = label("更新只换程序，「用户数据」文件夹不动", 12, tone="muted", wrap=True)
        words.addWidget(self._update_state)
        row.addLayout(words, 1)
        self._update_check = Button("检查更新", self.update_wanted.emit, picture="refresh")
        self._update_install = Button("下载并更新", self.install_wanted.emit, kind="primary", picture="import")
        self._update_install.hide()
        row.addWidget(self._update_check)
        row.addWidget(self._update_install)
        card.body.addLayout(row)
        auto = Switch(self._settings["check_updates"])
        auto.toggled.connect(lambda on: self._set("check_updates", on))
        card.body.addWidget(Field("打开助手时检查新版本", auto))
        return card

    def show_update(self, text: str, tone: str = "muted", *, can_install: bool = False, busy: bool = False) -> None:
        self._update_state.setText(text)
        set_tone(self._update_state, tone)
        self._update_install.setVisible(can_install)
        self._update_install.setEnabled(not busy)
        self._update_check.setEnabled(not busy)

    def _set(self, key: str, value) -> None:
        self._settings[key] = value
        self.changed.emit()

    # ------------------------------------------------------------ 诊断记录
    def _build_diagnose(self) -> Card:
        card = Card("诊断记录", note="出了问题要查原因时才打开，平时关着")
        switch = Switch(self._settings["diagnose"])
        switch.toggled.connect(lambda on: self._set("diagnose", on))
        gigabyte = 1024 ** 3
        card.body.addWidget(Field("记下游戏画面和助手的判断", switch, (
            "打开以后，每次做任务都会把游戏画面（平时每秒 1 张，战斗中每秒 4 张）和助手认出了什么、往哪走存进这次的反馈包。画面里有昵称和聊天，"
            "只存在本机，不会自己发出去，查问题时由你把那个文件夹发给开发的人。\n"
            f"大约每小时 2 到 3 GB。一次最多留 {diagnose.MAX_BYTES // gigabyte} GB（不超过 {diagnose.MAX_SECONDS // 3600} 小时），再多就删最早的画面；只留最近 {diagnose.KEEP} 次，"
            f"加起来最多 {diagnose.MAX_BYTES * diagnose.KEEP // gigabyte} GB；硬盘剩余不到 {diagnose.MIN_FREE // gigabyte} GB 会自己停下。下次点「开始」时生效")))
        return card

    # ------------------------------------------------------------ 文件
    def _build_files(self) -> Card:
        card = Card("配置文件", note="都在「用户数据」里，备份或搬到别的电脑复制这一个文件夹就行")
        card.body.addWidget(label("每次运行会记一个反馈包，日志和出错的截图都在里面。出问题时把最新的那个文件夹整个压缩了发给开发的人，截图里会有昵称和聊天。", 12, tone="muted", wrap=True))
        row = QHBoxLayout()
        for text, folder in (("用户数据", self._home.root), ("日志", self._home.logs), ("截图", self._home.shots), ("反馈包", self._home.feedback)):
            row.addWidget(Button(text, lambda folder=folder: self.open_folder(folder), picture="folder"))
        row.addStretch(1)
        card.body.addLayout(row)
        card.body.addWidget(Field("从旧版搬配置", Button("选旧版的文件夹", self.bring_legacy, picture="import"),
                                  "v2.0.9 及以前的技能、键位、选门、任务选项。只读旧版的文件，不改也不删"))
        return card

    def open_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)            # noqa: S606  打开自己的文件夹

    def bring_legacy(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "选旧版安娜小助手所在的文件夹")
        if not name:
            return
        place = legacy.find(Path(name))
        if place is None:
            QMessageBox.warning(self, "这里没有旧版的配置", "选装着旧版「安娜小助手.exe」的那个文件夹。")
            return
        self.bring(place)

    def bring(self, place: Path) -> None:
        replace = False
        if any(path.is_file() for path in (self._home.skillbar, self._home.filter)) or any(self._home.skills.glob("*.json")):
            answer = QMessageBox.question(self, "这边已经有配置了", "两边都有的，要换成旧版的吗？\n\n选「否」只搬这边没有的。",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Cancel:
                return
            replace = answer == QMessageBox.StandardButton.Yes
        try:
            report = legacy.bring(place, self._home, replace=replace)
        except OSError as error:
            QMessageBox.warning(self, "没搬完", str(error))
            return
        self.legacy_brought.emit()
        text = f"搬过来 {len(report.copied)} 项。" if report.copied else "没有可以搬的。"
        if report.skipped:
            text += "\n\n没搬的：\n" + "\n".join(report.skipped[:12]) + ("\n…" if len(report.skipped) > 12 else "")
        box = QMessageBox(QMessageBox.Icon.Information, "从旧版搬配置", text, QMessageBox.StandardButton.Ok, self)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()
