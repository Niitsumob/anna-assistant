"""「运行」页：左边是任务清单，右边是现在的情况、日志、奖励和游戏画面。"""

from __future__ import annotations

import html
import re
import time
from collections import deque

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QProgressBar, QPushButton, QStackedWidget, QTextEdit,
                               QToolTip, QVBoxLayout, QWidget)

from anna.config import settings
from anna.dungeon import DUNGEONS
from anna.catalog import BANQUET, CHAMBER, MAPS, STORAGE
from anna.ui import icons, launch, theme, tiles
from anna.ui.widgets import Button, Card, Choice, Column, Field, Flow, Number, Picture, Segments, Switch, label, rule, set_tone
from anna.vision.gate import COLOR_LABELS
from anna.vision.rewards import CATALOG_FOLDER
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import POTION_KINDS, POTIONS
from anna.vision.templates import DATA

PORTRAITS = DATA / "portraits"


def portrait(name: str, size: int = 36) -> QPixmap:
    """角色头像。没有高清的就用识别用的小图。"""
    path = PORTRAITS / f"{name}.PNG"
    return tiles.picture(str(path if path.is_file() else DATA / "characters" / f"{name}.png"), size)


class RoleChips(QWidget):
    """参加的职业：点一下切换参加不参加。"""

    changed = Signal(list)

    def __init__(self, skip: list[str]):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        head = QHBoxLayout()
        self._count = label("", 12, tone="muted")
        head.addWidget(self._count, 1)
        for text, choose in (("全部参加", lambda _on: True), ("反过来", lambda on: not on), ("全不参加", lambda _on: False)):
            head.addWidget(Button(text, lambda choose=choose: self._all(choose), kind="quiet"))
        column.addLayout(head)
        grid = QWidget()
        flow = Flow(5)
        grid.setLayout(flow)
        self._chips: dict[str, QPushButton] = {}
        for name in CLASS_BY_NAME:
            chip = Button(name, checkable=True, tip=f"{name}：点一下切换参加或跳过")
            chip.setChecked(name not in skip)
            chip.setIcon(portrait(name, 26))
            chip.setIconSize(QSize(26, 26))
            chip.setStyleSheet("padding: 3px 9px 3px 4px;")
            chip.clicked.connect(self._tell)
            self._chips[name] = chip
            flow.addWidget(chip)
        column.addWidget(grid)
        self._recount()

    def skip(self) -> list[str]:
        return [name for name, chip in self._chips.items() if not chip.isChecked()]

    def _all(self, choose) -> None:
        for chip in self._chips.values():
            chip.setChecked(choose(chip.isChecked()))
        self._tell()

    def _recount(self) -> None:
        self._count.setText(f"{len(self._chips) - len(self.skip())} / {len(self._chips)} 种职业参加")

    def _tell(self) -> None:
        self._recount()
        self.changed.emit(self.skip())


class PotionChips(QWidget):
    """这个任务里自己喝哪几种药：一排小图标，点一下开关，亮着的会喝。"""

    changed = Signal(dict)

    def __init__(self, on: dict):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        self.chips: dict[str, QPushButton] = {}
        for kind, potion in POTION_KINDS.items():
            chip = self.chips[kind] = Button(launch.POTIONS[kind], checkable=True, tip=f"{potion.name}：{potion.note}。放在另一栏的会按 Shift 过去喝，喝完翻回来")
            chip.setAccessibleName(f"喝{potion.name}")
            chip.setChecked(on[kind])
            chip.setIcon(tiles.picture(str(POTIONS[potion.icons[0]]), 22))
            chip.setIconSize(QSize(22, 22))
            chip.setStyleSheet("padding: 3px 8px 3px 4px;")
            chip.clicked.connect(lambda: self.changed.emit({name: one.isChecked() for name, one in self.chips.items()}))
            row.addWidget(chip)


class ClaimSwitch(QWidget):
    """打完副本领每日、每周奖励：一个开关，和选哪些副本的菜单。`chosen` 是整份设置，直接改。"""

    changed = Signal()

    def __init__(self, chosen: dict):
        super().__init__()
        self._settings = chosen
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.pick = Button("", kind="quiet", tip="打完哪些副本去领")
        self.pick.setAccessibleName("打完哪些副本去领")
        self.menu = QMenu(self.pick)
        self.picks = {}
        for key, entry in DUNGEONS.items():
            action = self.picks[key] = self.menu.addAction(entry.name)
            action.setCheckable(True)
            action.toggled.connect(lambda on, key=key: self._choose(key, on))
        self.pick.setMenu(self.menu)
        row.addWidget(self.pick)
        self.switch = Switch(tip="自动领取每日、每周奖励")
        self.switch.setAccessibleName("自动领取每日、每周奖励")
        self.switch.toggled.connect(self._turn)
        row.addWidget(self.switch)
        self.refresh()

    def refresh(self) -> None:
        """设置从别处换过了：照着重画，不算用户改的。"""
        on = self._settings["options"]["rewards"]
        for widget, value in ((self.switch, self._settings["claim"]), *((action, on[key]) for key, action in self.picks.items())):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        self.switch.position = 1.0 if self._settings["claim"] else 0.0
        self._count()

    def _count(self) -> None:
        count = sum(self._settings["options"]["rewards"].values())
        self.pick.setText("所有副本" if count == len(DUNGEONS) else f"{count} 种副本" if count else "没选副本")
        self.pick.setEnabled(self._settings["claim"])

    def _turn(self, on: bool) -> None:
        self._settings["claim"] = on
        self._count()
        self.changed.emit()

    def _choose(self, key: str, on: bool) -> None:
        self._settings["options"]["rewards"][key] = on
        self._count()
        self.changed.emit()


#: 开始之前要用户自己在游戏里摆好的东西，点开这个任务时说
TIPS = {"trio": f"""<p>剪刀狐狸要靠下面两处找副本，<b>第一次用之前请先在游戏里摆好</b>：</p>
<p><b>1. 收藏夹</b><br>打开「整合入场系统」→「收藏夹组」→ <b>第一组</b>，放上这三个副本：<br>
{"<br>".join("　· " + one.name for one in MAPS)}<br>
要在前六个里，不用往下翻就看得到；次序和组名随便。</p>
<p><b>2. 副本状态面板</b><br>在面板的 <b>1组</b> 里也放上这三个副本，助手靠它看每个角色还有没有次数。<br>
打开了「不看次数直接进」的话，这一步可以不做。</p>
<p>少了哪一个，助手会停下来告诉你，不会去改你的设置。</p>""",
        "banquet": f"""<p>打巴力之前，<b>请先在游戏里弄好下面几样</b>：</p>
<p><b>关掉所有技能特效</b><br>到游戏设置里把技能特效全部关掉，<b>自己的、队友的、敌人的都要关</b>。特效会盖住首领和场地，关了助手才看得清该站哪。</p>
<p><b>收藏夹</b><br>打开「整合入场系统」→「收藏夹组」→ <b>第一组</b>，放上「{BANQUET[0].name}」，要在前六个里，不用往下翻就看得到。</p>
<p><b>站到要打的角色上</b><br>只打游戏里现在这个角色，不会换人。进一次用一张门票，打几趟自己填，填 0 就一直打到用完。疲劳度不够时会自动用恢复疲劳的道具，不想用掉就先收进仓库。</p>
<p><b>几个人一起挂</b><br>先在游戏里自己组好队。带队的那个人选「队长 / 单刷」，其他人都选「队员」：队员的助手会等着，队长一开就按准备。</p>
<p><b>打法</b><br>倒下就用复活胶囊起来，<b>不限次数</b>；最后召唤分身时放五大，组队时几个人可以错开。终结技用哪个，在「技能」页选。</p>
<p><b>中途停下了</b><br>人还在图里（站着或停在复活界面都行）就直接点开始，会起来接着打，不用回城，也不会多花门票。</p>""",
        "chamber": f"""<p>刷密室之前，<b>请先在游戏里弄好下面几样</b>：</p>
<p><b>站到要刷的角色上</b><br>只打游戏里现在这个角色，不会换人。每把用一张入场券，打几把自己填，填 0 就一直打到用完。<br>助手从「整合入场系统」→「副本分类」→「突破挑战」里找「{CHAMBER[0].name}」，<b>不用放收藏夹</b>。</p>
<p><b>疲劳度</b><br>不够时会自动用恢复疲劳的道具，不想用掉就先收进仓库。</p>
<p><b>药放在主技能栏</b><br>放在另一栏要翻过去喝，每次多花一秒左右。掉落药默认等第二个 Boss 出来才喝。</p>""",
        "storage": f"""<p>储物舱要靠下面两处找副本，<b>第一次用之前请先在游戏里摆好</b>：</p>
<p><b>1. 副本状态面板</b><br>在面板的 <b>1组</b>（第一页）里放上「{STORAGE[0].name}」，助手靠它看每个角色这周打过没有。</p>
<p><b>2. 收藏夹</b><br>打开「整合入场系统」→「收藏夹组」→ <b>第一组</b>，也放上「{STORAGE[0].name}」，要在前六个里，不用往下翻就看得到。</p>
<p>少了哪一个，助手会停下来告诉你，不会去改你的设置。</p>""",
        "boxes": """<p>开箱筛选会把不合要求的触发器<b>全部分解，分解了拿不回来</b>。开始之前请先弄好：</p>
<p><b>1. 用一个身上没戴触发器的小号</b><br>戴着的话先丢掉，舍不得就存进账号仓库，不要留在背包里。</p>
<p><b>2. 清空背包装备栏和个人仓库</b><br>装备栏里有东西就不会开始，免得一起分解掉。</p>
<p><b>3. 把「机械王触发器箱」放进背包</b></p>
<p><b>4. 站到博物馆的仓库机器人「克里斯蒂」旁边</b></p>
<p>留下的都在个人仓库。词条没读清的也会存进去，不会分解。鉴定每件要 17,100 金币。</p>"""}


class TaskRow(QFrame):
    """清单里的一个任务：开关、名字、现在的设置；有选项的点开能改。"""

    checked = Signal(str, bool)
    changed = Signal(str, dict)
    removed = Signal(str)
    plan_wanted = Signal(str)       # 去编这个副本的释放策略
    opened = Signal(str)            # 点开了选项
    dragged = Signal(str, int)      # 正拖着，鼠标到了屏幕上的哪一行
    dropped = Signal(str)
    nudged = Signal(str, int)       # 往上（-1）、往下（1）挪一个

    def __init__(self, name: str, on: bool, options: dict):
        super().__init__()
        self.setObjectName("card")
        self.name, self.options = name, dict(options)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 10, 10, 10)
        column.setSpacing(10)
        self._from: int | None = None   # 按下的地方；拖起来以后是 None
        self._dragging = False
        self._running = False           # 任务在跑，次序不能动
        self.pinned = self._last()      # 固定在最下面，不能拖
        self.movable = not self.pinned
        head = QHBoxLayout()
        head.setSpacing(8)
        self.grip = QLabel()
        self.grip.setPixmap(icons.pixmap("grip", 16, theme.current().muted))
        self.grip.setToolTip("按住上下拖，换任务的先后次序")
        self.grip.setCursor(Qt.CursorShape.SizeVerCursor)
        head.addWidget(self.grip)
        self.grip.setVisible(self.movable)
        self.switch = Switch(on, tip=f"做不做「{launch.LABELS[name][0]}」")
        self.switch.toggled.connect(lambda value: self.checked.emit(name, value))
        head.addWidget(self.switch)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(label(launch.LABELS[name][0], 14, bold=True))
        self._summary = label("", 12, tone="muted", wrap=True)
        words.addWidget(self._summary)
        head.addLayout(words, 1)
        self.state = label("", 12)
        head.addWidget(self.state)
        self._open = None
        if options:
            self._open = Button(picture="down", kind="quiet", tip="展开选项", checkable=True)
            self._open.toggled.connect(self._show_options)
            head.addWidget(self._open)
        column.addLayout(head)
        self._body: QWidget | None = None
        self._column = column
        self._refresh()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        for text, step in (("上移", -1), ("下移", 1)):
            menu.addAction(text, lambda step=step: self.nudged.emit(self.name, step)).setEnabled(self.movable)
        menu.addSeparator()
        menu.addAction("从清单移除", lambda: self.removed.emit(self.name))
        menu.exec(event.globalPos())

    # ------------------------------------------------------------ 拖着换次序。整张卡片空白的地方都能拖，不只是左边那几个点
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.movable:
            self._from = event.globalPosition().toPoint().y()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        at = event.globalPosition().toPoint().y()
        if self._from is not None and abs(at - self._from) >= QApplication.startDragDistance():
            self._from, self._dragging = None, True
            self._lift(True)
        if self._dragging:
            self.dragged.emit(self.name, at)

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        self._from = None
        if self._dragging:
            self._dragging = False
            self._lift(False)
            self.dropped.emit(self.name)

    def _lift(self, on: bool) -> None:
        """拖着的那张画得显眼一些。"""
        self.setStyleSheet(f"#card {{ border: 2px solid {theme.current().accent}; }}" if on else "")

    def _last(self) -> bool:
        return settings.goes_last(self.name, {self.name: self.options})

    def set_movable(self, on: bool) -> None:
        self._running = not on
        self.pinned = self._last()
        self.movable = on and not self.pinned
        self.grip.setVisible(self.movable)

    def theme_changed(self) -> None:
        self.grip.setPixmap(icons.pixmap("grip", 16, theme.current().muted))

    def open_options(self) -> None:
        if self._open is not None:
            self._open.setChecked(True)

    def _show_options(self, on: bool) -> None:
        self._open.show_picture("up" if on else "down")
        self._open.setToolTip("收起选项" if on else "展开选项")
        if on and self._body is None:
            self._body = self._build()
            self._column.addWidget(self._body)
        if self._body is not None:
            self._body.setVisible(on)
        if on:
            self.opened.emit(self.name)

    def _set(self, key: str, value) -> None:
        self.options[key] = value
        self._refresh()
        self.changed.emit(self.name, dict(self.options))

    def _set_mode(self, mode: str) -> None:
        """换了打法：能不能拖、有哪些选项都跟着变。"""
        self.options["mode"] = mode
        self.set_movable(not self._running)
        self._set("mode", mode)
        QTimer.singleShot(0, self, self._rebuild)          # 正点着的按钮就在里面，等它处理完再换掉

    def _rebuild(self) -> None:
        if self._body is None:
            return
        old, self._body = self._body, self._build()
        old.hide()
        self._column.replaceWidget(old, self._body)
        old.deleteLater()
        self._body.setVisible(self._open.isChecked())

    def _refresh(self) -> None:
        self._summary.setText(launch.summary(self.name, self.options))

    def set_state(self, text: str, tone: str = "muted") -> None:
        self.state.setText(text)
        set_tone(self.state, tone)

    # ------------------------------------------------------------ 选项
    def _number(self, key: str, unit: str, step: int = 1) -> Number:
        _default, low, high = settings.OPTIONS[self.name][key]
        box = Number(low, high, unit, step)
        box.setValue(self.options[key])
        box.setFixedWidth(92)
        box.valueChanged.connect(lambda value: self._set(key, value))
        return box

    def _toggle(self, key: str) -> Switch:
        switch = Switch(self.options[key])
        switch.toggled.connect(lambda value: self._set(key, value))
        return switch

    def _choice(self, key: str, choices: list[tuple[str, str]]) -> Segments:
        """几个里选一个，选了这个就不是那个。"""
        box = Segments(choices, self.options[key])
        box.chosen.connect(lambda value: self._set(key, value))
        return box

    def _potions(self) -> Field:
        chips = PotionChips(self.options["potions"])
        chips.changed.connect(lambda on: self._set("potions", on))
        return Field("喝药", chips, "亮着的会喝，只管这个任务。药最好放在主技能栏")

    def _least_power(self) -> QWidget:
        """战力的下限，后面跟着开关；关着时数字改不了。"""
        box = QWidget()
        both = QHBoxLayout(box)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(8)
        least = self._number("min_power", "万")
        least.setFixedWidth(116)
        least.setAccessibleName("最低战力")
        least.setEnabled(self.options["check_power"])
        switch = self._toggle("check_power")
        switch.toggled.connect(least.setEnabled)
        both.addWidget(least)
        both.addWidget(switch)
        return box

    def _build(self) -> QWidget:
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 4, 2)
        column.setSpacing(12)
        column.addWidget(rule())
        if self.name == "banquet":
            column.addWidget(Field("你是", self._choice("team", [("leader", "队长 / 单刷"), ("member", "队员")]),
                                   "队长或一个人打：自己走进图路径。队员：等队长开，弹出确认框就自己点准备。先在游戏里组好队，每队只能有一个队长"))
            column.addWidget(Field("打几趟", self._number("runs", "趟"), "只打现在这个角色，进一次用一张门票。填 0：队长一直打到门票用完，队员一直打到队长 10 分钟没开"))
            column.addWidget(Field("五大在哪放", self._choice("five_at", [("clones", "分身阶段"), ("meteor", "陨石阶段"), ("off", "不留着")]),
                                   "只有终结技留到那时放，宠物、超能爆发这些照你编的组平时就放。组队时几个人错开，免得全堆在分身上伤害溢出；"
                                   "选了陨石但这一场没出现，会改在分身阶段放"))
            column.addWidget(Field("一场最多打", self._number("fight_seconds", "秒"), "到时间他还在掉血就接着打，最多再打一倍，免得白花门票；打不动了才退出"))
            column.addWidget(Field("掉出副本后单人重进", self._toggle("solo_again"), "回到城镇就离开队伍了，再进是一个人，要再花门票。次数照「失败后自动重试」；关着就停下"))
            column.addWidget(self._potions())
            column.addWidget(Field("技能怎么放、终结技用哪个", Button("去设置", lambda: self.plan_wanted.emit(self.name), picture="skills"),
                                   "巴力可以有自己的一套释放策略，和波动门分开"))
        elif self.name == "chamber":
            runs = self._number("runs", "把")
            runs.setFixedWidth(104)
            column.addWidget(Field("打几把", runs, "只打现在这个角色，每把用一张入场券。填 0 就一直打到用完"))
            column.addWidget(self._potions())
            column.addWidget(Field("掉落药什么时候喝", self._choice("drop_from", list(launch.DROP_FROM.items())), "等这个 Boss 出来，先喝了再打。上面的掉落药要亮着"))
            column.addWidget(Field("一把最多打", self._number("fight_seconds", "秒"), "到时间还没打完就停下任务，人留在原地"))
        elif self.name == "ball":
            mode = Segments([("same", "单角色连刷"), ("rotate", "多角色清疲劳")], self.options["mode"])
            mode.chosen.connect(self._set_mode)
            same = self.options["mode"] == "same"
            column.addWidget(Field("怎么打", mode, "只打现在这个角色，疲劳度不够就用疲劳药" if same else "刷完剩下的疲劳度就换下一个，不用疲劳药。固定在最后做"))
            if same:
                runs = self._number("runs", "把")
                runs.setFixedWidth(104)
                column.addWidget(Field("打几把", runs, "填 0 就一直打到疲劳药用完"))
            else:
                column.addWidget(Field("打几个角色", self._number("characters", "个"), "刷完这么多个角色就停。一把都没打成的不算"))
                keep = self._number("keep", "疲劳", settings.RUN_COST)
                keep.setFixedWidth(104)
                column.addWidget(Field("剩多少疲劳就换人", keep, "每个角色开打前先看还有多少疲劳，算好打几把。10 的倍数；填 0 就是刷空才换"))
            column.addWidget(Field("开局五大", self._toggle("big_five"), "一开场连着放强制打断、超能爆发、宠物、终结技，代替开局组。几秒就能打死的角色不用开，终结技的动画更久"))
            column.addWidget(self._potions())
            column.addWidget(Field("一把最多打", self._number("fight_seconds", "秒"), "到时间还没打完就停下任务，人留在原地" if same else "到时间还没打完就退出来，换下一个角色"))
            if not same:
                column.addWidget(rule())
                chips = RoleChips(self.options["skip"])
                chips.changed.connect(lambda skip: self._set("skip", skip))
                column.addWidget(chips)
        elif self.name in DUNGEONS:
            column.addWidget(Field("打几个角色", self._number("characters", "个"), "打够这么多就停"))
            column.addWidget(Field("同名角色最多", self._number("per_role_limit", "个"), "0 是不限。同一个职业有好几个号时用"))
            column.addWidget(Field("一场最多打", self._number("fight_seconds", "秒"), "到时间就退出这一场"))
            column.addWidget(self._potions())
            if self.name == "trio":
                column.addWidget(Field("战力不够就换人", self._least_power(), "每换到一个角色先看综合战斗力，不到这么多就跳过他。10000 万就是 1 亿"))
                column.addWidget(Field("检查 PNA", self._toggle("check_pna"), "开始时看装的是不是「巴力的遮蔽视网膜」，不是就换上并保存。账号通用，只看一次"))
                column.addWidget(Field("开局五大", self._toggle("big_five"),
                                       "强制打断、超能爆发、宠物、终结技连着放。姐妹本一开场放，狐狸本等最终 boss 出来再放"))
                column.addWidget(Field("技能怎么放、终结技用哪个", Button("去设置", lambda: self.plan_wanted.emit(self.name), picture="skills"),
                                       "剪刀狐狸可以有自己的一套释放策略，和波动门分开"))
                column.addWidget(Field("不看次数直接进", self._toggle("ignore_counts"), "照常换角色，每人三张图各打一遍，次数用完了也照样进去打。用来试技能、试换角色"))
            elif self.name == "storage":
                column.addWidget(Field("战力不够就换人", self._least_power(), "每换到一个角色先看综合战斗力，不到这么多就跳过他。10000 万就是 1 亿"))
            else:
                if "check_power" in self.options:
                    column.addWidget(Field("战力不够就换人", self._least_power(), "每换到一个角色先看综合战斗力，不到这么多就跳过他。10000 万就是 1 亿"))
                column.addWidget(Field("训练场实测", self._toggle("training"), "在训练场里只跑「技能」页选着的角色的技能循环，不做别的任务"))
            column.addWidget(rule())
            chips = RoleChips(self.options["skip"])
            chips.changed.connect(lambda skip: self._set("skip", skip))
            column.addWidget(chips)
        elif self.name == "boxes":
            for key, title, note in (("damage", "伤害量至少", "物理/魔法、空中、背击、浮空的暴击伤害加起来。5 的倍数；填 0 就不看这一项"),
                                     ("drop", "掉落率至少", "追加获得道具加起来。5 的倍数；填 0 就不看这一项。两项有一项达到就留")):
                least = self._number(key, "%", settings.BOX_STEP)
                least.setAccessibleName(title)
                column.addWidget(Field(title, least, note))
            count = self._number("count", "箱")
            count.setFixedWidth(104)
            column.addWidget(Field("开多少箱", count, "填 0 就一直开到没有"))
            column.addWidget(label("先用身上没戴触发器的小号，清空装备栏和个人仓库，带着箱子站到博物馆的仓库机器人旁边。", 12, tone="muted", wrap=True))
        else:
            role = Choice()
            role.addItem("请选择", "")
            for name in CLASS_BY_NAME:
                role.addItem(name, name)
            role.setCurrentIndex(max(0, role.findData(self.options["role"])))
            role.currentIndexChanged.connect(lambda _index: self._set("role", role.currentData()))
            column.addWidget(Field("角色", role, "游戏里现在用的是哪个就选哪个"))
            column.addWidget(Field("打几趟", self._number("runs", "趟")))
            column.addWidget(Field("一场最多打", self._number("fight_seconds", "秒")))
            column.addWidget(self._potions())
            column.addWidget(Field("只测战斗循环", self._toggle("fight_only"), "不进门也不出本，人要先在副本里"))
            column.addWidget(Field("写出撞墙读数", self._toggle("stuck_debug"), "每一轮都写，用来核对撞墙判断准不准"))
        return body


#: 日志窗口里最多留多少行，更早的看日志文件
KEEP_LINES = 4000


class RunStrip(QWidget):
    """这次一趟一趟打下来的结果，每趟画成一个门，颜色是进的那扇门的。实心是通关了，空心是还没打完或者没打过，
    灰色是没认出门色。挑不到门、没进去的不画。"""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(28)
        self.runs: dict[int, dict] = {}
        self.setAccessibleName("每一趟的结果")

    def reset(self) -> None:
        self.runs.clear()
        self.update()

    def receive(self, event: dict) -> None:
        if event["step"] == "void":         # 没挑到门、没进去，不算一趟
            self.runs.pop(event["run"], None)
            self.update()
            return
        run = self.runs.setdefault(event["run"], {"color": None, "clear": False, "role": event["role"]})
        if event["step"] == "gate":
            run["color"] = event["color"]
        elif event["step"] == "claim":
            run["color"] = event["item"]["color"] or run["color"]
        run["clear"] = run["clear"] or event["step"] == "clear"
        self.update()

    def _shown(self) -> list[tuple[int, dict]]:
        """放得下的最近几趟。"""
        return list(self.runs.items())[-max(1, self.width() // 25):]

    def tip(self, x: int) -> str:
        """横坐标 `x` 上是哪一趟。"""
        shown = self._shown()
        if not 0 <= x // 25 < len(shown):
            return ""
        number, run = shown[x // 25]
        gate = f"{COLOR_LABELS[run['color']]}门" if run["color"] in COLOR_LABELS else run["color"] or "没认出门色"
        return f"第 {list(self.runs).index(number) + 1} 趟，{run['role']}，{gate}，{'通关' if run['clear'] else '还没打完，或者没打过'}"

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            QToolTip.showText(event.globalPos(), self.tip(event.pos().x()), self)
            return True
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        for index, (_number, run) in enumerate(self._shown()):
            icons.paint_gate(painter, QRectF(index * 25, 2, 24, 24), run["color"], filled=run["clear"])


class LogView(QTextEdit):
    """运行日志。奖励按门的颜色上色，警告和错误也有颜色。完整的在日志文件里。"""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFont(theme.font(12, mono=True))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.document().setMaximumBlockCount(KEEP_LINES)
        self.setPlaceholderText("开始以后，每一步做了什么、为什么都写在这里。")
        self.setAccessibleName("运行日志")
        self._stick = True
        self._lines: deque[str] = deque(maxlen=KEEP_LINES)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def _scrolled(self, value: int) -> None:
        self._stick = value >= self.verticalScrollBar().maximum() - 4

    @staticmethod
    def markup(line: str) -> str:
        """一行日志 → 带颜色的 HTML。"""
        palette = theme.current()
        text = html.escape(line).replace("  ", "&nbsp;&nbsp;")
        if "[奖励]" in line:
            for color, name in COLOR_LABELS.items():
                text = re.sub(rf"({name}门 [^ &]+)", rf'<span style="color:{theme.GATES[color]}">\1</span>', text)
        elif re.search(r"\[警告\]|\[提示\]|\[暂停\]|\[恢复\]|\[重试\]|\[联网\]", line):
            text = f'<span style="color:{palette.warn}">{text}</span>'
        elif re.search(r"失败|中止|\[启动失败\]|\[退出码|出错", line):
            text = f'<span style="color:{palette.bad}">{text}</span>'
        elif line.lstrip().startswith(("=====", "####", "===")):
            text = f'<span style="color:{palette.accent}"><b>{text}</b></span>'
        return f"<span>{text or '&nbsp;'}</span>"      # 外面一定有标签，不然会被当成纯文字

    def clear(self) -> None:
        self._lines.clear()
        super().clear()

    def theme_changed(self) -> None:
        """换了颜色，已经写出来的也重新上色。"""
        lines = "\n".join(self._lines)
        self.clear()
        if lines:
            self.write(lines)

    def write(self, text: str) -> None:
        stick = self._stick
        for line in text.split("\n"):
            self._lines.append(line)
            self.append(self.markup(line))
        if stick:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


def totals(items: list[dict]) -> list[tuple[str, str, str]]:
    """领到的奖励按种类加起来：(门色, 名字, 多少)。没认出数量的按次数算。"""
    amounts: dict[tuple[str, bool], int] = {}
    colors: dict[str, str] = {}
    for item in items:
        name = item.get("reward") or "没认出的奖励"
        known = bool(item.get("reward")) and isinstance(item.get("qty"), int) and item["qty"] > 0
        amounts[name, known] = amounts.get((name, known), 0) + (item["qty"] if known else 1)
        colors[name] = colors.get(name) or item.get("color") or ""      # 有一次认出门色就用它
    return [(colors[name], name, f"× {amount:,}" if known else f"{amount} 次") for (name, known), amount in amounts.items()]


def reward_picture(color: str, name: str, size: int = 26) -> QPixmap | None:
    """奖励的图标。门色没认出来、或者认错了的，用别的颜色里同名的：同一种东西图标差不多。"""
    for code in (color, *(other for other in COLOR_LABELS if other != color)):
        for path in (CATALOG_FOLDER / f"{code}_{name}.png", CATALOG_FOLDER / f"{code}_{name}(Lv.95-100).png"):
            if path.is_file():
                return tiles.picture(str(path), size)
    return None


class Rewards(QWidget):
    """这次领到的奖励，可以看全部的，也可以只看一个角色的。"""

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        self._who = Choice()
        self._who.setAccessibleName("看哪个角色的奖励")
        self._who.currentIndexChanged.connect(self._refresh)
        head.addWidget(self._who)
        self._total = label("", 13, tone="2")
        head.addWidget(self._total, 1)
        column.addLayout(head)
        self._list = Column(4)
        column.addWidget(self._list, 1)
        column.addWidget(label("数量按奖励清单折算；没认出数量的按领取次数算。", 12, tone="muted"))
        self.reset()

    def reset(self) -> None:
        #: 第几趟 → 领到的奖励；第几趟 → 第几个角色
        self.items: dict[int, list[dict]] = {}
        self._slots: dict[int, int] = {}
        self.clears: set[int] = set()
        self._who.blockSignals(True)
        self._who.clear()
        self._who.addItem("全部角色", 0)
        self._who.blockSignals(False)
        self._refresh()

    def receive(self, event: dict) -> None:
        """续跑和重试的进程会把断点里的每一趟从头报一遍，所以一趟开始时把这一趟记过的换掉，不会加两次。"""
        slot, run = event["slot"], event["run"]
        if event["step"] == "void":
            if not self.items.get(run):         # 没打，但是领到了以前没领的：奖励照样算
                self._slots.pop(run, None)
            self._refresh()
            return
        if slot not in self._slots.values():
            self._who.addItem(f"{slot}. {event['role']}" + (f"（{event['task']}）" if event.get("task") else ""), slot)
        self._slots[run] = slot
        if event["step"] == "start":
            self.items[run] = []
        elif event["step"] == "claim":
            self.items.setdefault(run, []).append(event["item"])
        elif event["step"] == "clear":
            self.clears.add(run)
        self._refresh()

    def _refresh(self) -> None:
        chosen = self._who.currentData()
        runs = [run for run, slot in self._slots.items() if not chosen or slot == chosen]
        items = [item for run in runs for item in self.items.get(run, [])]
        self._total.setText(f"{len({self._slots[run] for run in runs})} 个角色，通关 {len(self.clears.intersection(runs))} 趟，领奖 {len(items)} 次")
        body = self._list.body
        while body.count():
            widget = body.takeAt(0).widget()
            if widget is not None:
                widget.hide()               # 真正删掉要等一会儿，先藏起来，不然会叠在一起闪一下
                widget.deleteLater()
        for color, name, amount in totals(items):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(4, 3, 8, 3)
            image = QLabel()
            image.setFixedSize(28, 28)
            # 没有图的：波动门的画门色，别的副本没有门色，画一个礼盒
            image.setPixmap(reward_picture(color, name) or (tiles.gate_icon(color, 24).pixmap(24, 24) if color in COLOR_LABELS else icons.pixmap("gift", 24)))
            line.addWidget(image)
            line.addWidget(label(name), 1)
            line.addWidget(label(amount, bold=True))
            body.addWidget(row)
        if not items:
            body.addWidget(label("领到奖励以后，这里会按种类加起来。", tone="muted"))
        body.addStretch(1)


class RunPage(QWidget):
    start = Signal()
    pause = Signal()
    stop = Signal()
    find_game = Signal()
    restore_game = Signal()
    preview = Signal(bool)
    snapshot = Signal()
    open_logs = Signal()
    plan_wanted = Signal(str)
    changed = Signal()

    def __init__(self, chosen: dict):
        super().__init__()
        self.settings = chosen
        self.rows: dict[str, TaskRow] = {}
        self._tip: QMessageBox | None = None    # 正开着的提示
        self._tipped: set[str] = set()          # 这次打开助手以后提示过的
        page = QHBoxLayout(self)
        page.setContentsMargins(18, 16, 18, 16)
        page.setSpacing(16)
        page.addWidget(self._build_tasks(), 5)
        page.addLayout(self._build_right(), 7)
        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._tick)
        self._new_count()
        self._started = self._paused_at = None
        self._waiting = None                    # 等着重试：(到什么时候, 按剩下的秒数写成一句话)
        self.rebuild()
        self.show_idle()

    # ------------------------------------------------------------ 任务清单
    def _build_tasks(self) -> QWidget:
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label("任务", 18, bold=True))
        head.addWidget(label("从上到下依次执行，可拖动排序", 12, tone="muted"), 1)
        self._add = Button("添加", self._show_add, kind="quiet", picture="plus")
        head.addWidget(self._add)
        column.addLayout(head)
        self._list = Column(8)
        column.addWidget(self._list, 1)
        card = Card()
        _default, low, high = settings.RETRIES
        self.retries = Number(low, high, "次")
        self.retries.setFixedWidth(92)
        self.retries.valueChanged.connect(self._retries)
        self.together = Switch(self.settings["together"], tip="一个角色打完所有任务再换下一个")
        self.together.toggled.connect(self._together)
        card.body.addWidget(Field("打完所有任务再换人", self.together, "一个角色把勾选的都打完再换下一个，少切几次号。波动门、剪刀狐狸、储物舱、多角色舞会里勾了两个以上才起作用"))
        card.body.addWidget(Field("失败后自动重试", self.retries, "同一个角色连续失败这么多次就跳过它，别的任务就放弃。掉出副本也算失败，会重新进图（巴力要先打开卡片里的开关）。0 是失败就停"))
        self.claim = ClaimSwitch(self.settings)
        self.claim.changed.connect(self.changed)
        card.body.addWidget(Field("自动领取每日、每周奖励", self.claim, "角色打完选中的副本、换人之前，顺手把每日和每周任务的奖励领掉"))
        column.addWidget(card)
        return side

    def rebuild(self) -> None:
        body = self._list.body
        while body.count():
            widget = body.takeAt(0).widget()
            if widget is not None:
                widget.hide()               # 真正删掉要等一会儿，先藏起来，不然会叠在一起闪一下
                widget.deleteLater()
        self.rows = {}
        for name in self.settings["tasks"]:
            row = TaskRow(name, name in self.settings["checked"], self.settings["options"].get(name, {}))
            row.checked.connect(self._check)
            row.changed.connect(self._options)
            row.removed.connect(self.remove)
            row.plan_wanted.connect(self.plan_wanted)
            row.opened.connect(self.show_tip)
            row.dragged.connect(self._drag)
            row.dropped.connect(lambda _name: self.changed.emit())
            row.nudged.connect(self._nudge)
            self.rows[name] = row
            body.addWidget(row)
        if not self.rows:
            body.addWidget(label("清单是空的。点右上角「添加」加一个任务。", tone="muted", wrap=True))
        body.addStretch(1)
        self.retries.blockSignals(True)
        self.retries.setValue(self.settings["retries"])
        self.retries.blockSignals(False)
        self.together.blockSignals(True)
        self.together.setChecked(self.settings["together"])
        self.together.blockSignals(False)
        self.claim.refresh()

    def _show_add(self) -> None:
        menu = QMenu(self)
        for name in settings.TASKS:
            if name not in self.settings["tasks"]:
                menu.addAction(launch.LABELS[name][0], lambda name=name: self.add(name)).setToolTip(launch.LABELS[name][1])
        if menu.isEmpty():
            menu.addAction("所有任务都在清单里了").setEnabled(False)
        menu.setToolTipsVisible(True)
        menu.exec(self._add.mapToGlobal(self._add.rect().bottomLeft()))

    def _place(self, name: str, to: int) -> None:
        """把这个任务放到清单的第几个。卡片直接挪，不重画：正拖着的那张、展开着的选项都留着。"""
        tasks = self.settings["tasks"]
        tasks.remove(name)
        tasks.insert(to, name)
        self._list.body.removeWidget(self.rows[name])
        self._list.body.insertWidget(to, self.rows[name])
        self._list.body.activate()

    def _end(self) -> int:
        """能排队的任务到第几个为止：固定在最下面的那张不算。"""
        tasks = self.settings["tasks"]
        return len(tasks) - int(bool(tasks) and settings.goes_last(tasks[-1], self.settings["options"]))

    def _drag(self, name: str, at: int) -> None:
        """拖到了屏幕上的这一行：越过相邻那张的中线就换过去。"""
        inner = self._list.widget()
        y = inner.mapFromGlobal(QPoint(0, at)).y()
        tasks = self.settings["tasks"]
        while (index := tasks.index(name)) > 0 and y < self.rows[tasks[index - 1]].geometry().center().y():
            self._place(name, index - 1)
        while (index := tasks.index(name)) < self._end() - 1 and y > self.rows[tasks[index + 1]].geometry().center().y():
            self._place(name, index + 1)
        self._list.ensureVisible(0, y, 0, 40)

    def _nudge(self, name: str, step: int) -> None:
        to = self.settings["tasks"].index(name) + step
        if 0 <= to < self._end():
            self._place(name, to)
            self.changed.emit()

    def add(self, name: str) -> None:
        self.settings["tasks"].append(name)
        settings.settle(self.settings["tasks"], self.settings["options"])
        self.settings["checked"].append(name)
        self.rebuild()
        self.changed.emit()

    def remove(self, name: str) -> None:
        self.settings["tasks"].remove(name)
        if name in self.settings["checked"]:
            self.settings["checked"].remove(name)
        self.rebuild()
        self.changed.emit()

    def show_tip(self, name: str) -> None:
        """第一次用之前要在游戏里摆好什么。勾了「不再提示」就不再弹。"""
        if name not in TIPS or name in self.settings["tips_off"] or self._tip is not None:
            return
        self._tipped.add(name)
        box = self._tip = QMessageBox(QMessageBox.Icon.Information, f"{DUNGEONS[name].name if name in DUNGEONS else '开箱筛选'}：先在游戏里摆好", TIPS[name], QMessageBox.StandardButton.Ok, self)
        box.setTextFormat(Qt.TextFormat.RichText)
        box.button(QMessageBox.StandardButton.Ok).setText("知道了")
        self._never = QCheckBox("不再提示", box)       # 自己留着：只交给弹窗的话会被回收，一关就崩
        box.setCheckBox(self._never)
        box.finished.connect(lambda _result: self._tip_closed(name))
        box.open()

    def _tip_closed(self, name: str) -> None:
        box, self._tip = self._tip, None
        if self._never.isChecked():
            self.settings["tips_off"].append(name)
            self.changed.emit()
        box.deleteLater()

    def _check(self, name: str, on: bool) -> None:
        if on and name not in self._tipped:
            self.show_tip(name)
        if on != (name in self.settings["checked"]):
            (self.settings["checked"].append if on else self.settings["checked"].remove)(name)
        self.changed.emit()

    def _together(self, on: bool) -> None:
        self.settings["together"] = on
        self.changed.emit()

    def _retries(self, value: int) -> None:
        self.settings["retries"] = value
        self.changed.emit()

    def _options(self, name: str, options: dict) -> None:
        self.settings["options"][name] = options
        tasks, order = self.settings["tasks"], list(self.settings["tasks"])
        settings.settle(order, self.settings["options"])
        if order != tasks:
            self._place(name, order.index(name))
        self.changed.emit()

    # ------------------------------------------------------------ 右边
    def _build_right(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(12)
        column.addWidget(self._build_status())
        tabs = QHBoxLayout()
        self.tabs = Segments([("log", "日志"), ("rewards", "奖励"), ("picture", "游戏画面")])
        self.tabs.chosen.connect(self._show_tab)
        tabs.addWidget(self.tabs)
        tabs.addStretch(1)
        self._clear = Button(clicked=lambda: self.log.clear(), kind="quiet", picture="trash", tip="清空窗口里的日志，文件里的还在")
        self._folder = Button(clicked=self.open_logs.emit, kind="quiet", picture="folder", tip="打开日志和截图所在的文件夹")
        self._shot = Button("保存这一帧", self.snapshot.emit, kind="quiet", picture="camera")
        for button in (self._shot, self._clear, self._folder):
            tabs.addWidget(button)
        column.addLayout(tabs)
        self.log, self.rewards, self.picture = LogView(), Rewards(), Picture("正在连接游戏画面…")
        self._stack = QStackedWidget()
        for page in (self.log, self.rewards, self.picture):
            self._stack.addWidget(page)
        frame = Card(margin=10)
        frame.body.addWidget(self._stack)
        column.addWidget(frame, 1)
        self._show_tab("log")
        return column

    def show_tab(self, name: str) -> None:
        self.tabs.set_value(name)
        self._show_tab(name)

    def _show_tab(self, name: str) -> None:
        self._stack.setCurrentIndex(("log", "rewards", "picture").index(name))
        self._clear.setVisible(name == "log")
        self._folder.setVisible(name == "log")
        self._shot.setVisible(name == "picture")
        self.preview.emit(name == "picture")

    def _build_status(self) -> Card:
        card = Card(margin=16)
        top = QHBoxLayout()
        top.setSpacing(14)
        words = QVBoxLayout()
        words.setSpacing(3)
        self._title = label("", 20, bold=True)
        self._detail = label("", 13, tone="2", wrap=True)
        words.addWidget(self._title)
        words.addWidget(self._detail)
        top.addLayout(words, 1)
        self._start = Button("开始", self.start.emit, kind="primary", picture="play")
        self._pause = Button("暂停", self.pause.emit, picture="pause", tip="马上停手，进度留着。继续时先回城核对角色（Ctrl+F8）")
        self._stop = Button("停止", self.stop.emit, kind="stop", picture="stop")
        for button in (self._start, self._pause, self._stop):
            button.setFont(theme.font(15, True))
            button.setMinimumHeight(28)
            top.addWidget(button)
        card.body.addLayout(top)
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setAccessibleName("打完了几个角色")
        card.body.addWidget(self._bar)
        self.strip = RunStrip()
        card.body.addWidget(self.strip)
        card.body.addWidget(rule())
        game = QHBoxLayout()
        game.setSpacing(8)
        self._game_icon = QLabel()
        game.addWidget(self._game_icon)
        self._game = label("", 13)
        game.addWidget(self._game, 1)
        self._restore = Button("还原窗口", self.restore_game.emit, picture="window")
        game.addWidget(self._restore)
        game.addWidget(Button(clicked=self.find_game.emit, kind="quiet", picture="refresh", tip="重新找游戏窗口"))
        card.body.addLayout(game)
        self._plan = label("", 12, tone="2", wrap=True)
        self._plan.hide()
        card.body.addWidget(self._plan)
        return card

    def show_plan(self, text: str) -> None:
        """下一次定时是什么时候。没有定时就不占地方。"""
        if self._plan.text() != text:
            self._plan.setText(text)
            self._plan.setVisible(bool(text))

    def show_game(self, text: str, tone: str, *, minimized: bool = False) -> None:
        self._game.setText(text)
        set_tone(self._game, tone)
        palette = theme.current()
        self._game_icon.setPixmap(icons.pixmap("window", 18, {"accent": palette.accent, "warn": palette.warn, "bad": palette.bad}.get(tone)))
        self._restore.setVisible(minimized)

    # ------------------------------------------------------------ 状态
    def _buttons(self, *, running: bool, pausable: bool = False) -> None:
        self._start.setVisible(not running)
        self._stop.setVisible(running)
        self._stop.setEnabled(True)
        self._pause.setVisible(running and pausable)
        self._add.setEnabled(not running)
        for row in self.rows.values():          # 做到一半换次序不管用，免得以为换了
            row.set_movable(not running)

    def show_idle(self, title: str = "准备好了", detail: str = "勾上要做的任务，点「开始」。运行时按中止热键可以随时停下。") -> None:
        self._clock.stop()
        self._started = self._paused_at = None
        self._title.setText(title)
        self._detail.setText(detail)
        self._buttons(running=False)
        self._bar.setVisible(False)
        self.strip.setVisible(bool(self.strip.runs))

    def show_running(self) -> None:
        self._started = time.monotonic()
        self._paused_at = None
        self._progress = ""
        self.retried, self.skipped = 0, False       # 自动重试过几次，有没有跳过角色
        self._waiting = None
        self.strip.reset()
        self.rewards.reset()
        self._new_count()
        for row in self.rows.values():
            row.set_state("")
        self._buttons(running=True)
        self._clock.start()

    def _new_count(self) -> None:
        #: 正在做哪个任务；任务 → 它前面已经有几趟、几个角色
        self._job, self._members = "", ()
        self._offsets: dict[str, tuple[int, int]] = {}
        self._seen_runs: set[int] = set()
        self._seen_slots: set[int] = set()

    def _set_state(self, name: str, text: str, tone: str) -> None:
        """写在任务卡片上的状态。几个任务合着打的，每张都写。"""
        for one in self._members or (name,):
            if one in self.rows:
                self.rows[one].set_state(text, tone)

    def show_job(self, name: str, title: str, *, pausable: bool, members: tuple[str, ...] = ()) -> None:
        self._job, self._members = name, members
        self._title.setText(title)
        self._progress = ""
        self._bar.setVisible(False)
        self._buttons(running=True, pausable=pausable)
        self.strip.setVisible(pausable)
        self.show_paused(False)
        self._set_state(name, "进行中", "accent")
        self._tick()

    def show_job_done(self, name: str, ok: bool, seconds: float) -> None:
        self._set_state(name, f"{'做完了' if ok else '没做完'}，{duration(seconds)}", "muted" if ok else "bad")

    def show_retry(self, name: str, retry: dict) -> None:
        """失败了，过一会儿自己再来。"""
        count = f"{retry['failures']}/{retry['limit']}"
        what = f"跳过{retry['skip']}，接着往下做" if retry["skip"] else "自动重试"
        self._waiting = time.monotonic() + retry["seconds"], lambda left: f"第 {retry['failures']} 次失败：{retry['reason']}。{left} 秒后{what}（{count}）"
        self._set_state(name, f"等着重试 {count}", "warn")
        self._tick()

    def show_restarted(self, name: str) -> None:
        self.retried += 1
        self.show_online(name)

    def show_offline(self, name: str, seconds: int) -> None:
        """连不上服务器，等网络恢复。不算失败。"""
        self._waiting = time.monotonic() + seconds, lambda left: f"连不上服务器，网络恢复后自动接着做（最多再等 {duration(left)}）"
        self._set_state(name, "等网络恢复", "warn")
        self._tick()

    def show_online(self, name: str) -> None:
        self._waiting = None
        self._set_state(name, "进行中", "accent")
        self._tick()

    def show_progress(self, progress: dict) -> None:
        self._bar.setVisible(True)
        self._bar.setRange(0, progress["characters"])
        self._bar.setValue(progress["completed"])
        self._progress = f"{progress['role']}，打完 {progress['completed']} / {progress['characters']} 个角色，成功 {progress['runs']} 趟"
        self._tick()

    def show_paused(self, paused: bool) -> None:
        self._waiting = None                    # 等着重试时点了暂停，继续的时候马上就接着做
        if paused and self._paused_at is None:
            self._paused_at = time.monotonic()
        elif not paused and self._paused_at is not None:
            self._started += time.monotonic() - self._paused_at
            self._paused_at = None
        self._pause.setText("继续" if paused else "暂停")
        self._pause.show_picture("play" if paused else "pause")
        self._tick()

    def show_stopping(self) -> None:
        self._title.setText("正在停下…")
        self._stop.setEnabled(False)
        self._pause.setVisible(False)

    def _tick(self) -> None:
        if self._started is None:
            return
        if self._waiting:
            until, words = self._waiting
            self._detail.setText(words(max(0, round(until - time.monotonic()))))
            return
        elapsed = duration((self._paused_at or time.monotonic()) - self._started)
        state = "已暂停" if self._paused_at is not None else "已运行"
        self._detail.setText("，".join(filter(None, (self._progress, f"{state} {elapsed}"))))

    def receive(self, event: dict) -> None:
        """每个任务的趟数和角色都从 1 数。接在前面的任务后面往下数，不然后一个任务会把前一个的奖励盖掉。"""
        runs, slots = self._offsets.setdefault(self._job, (max(self._seen_runs, default=0), max(self._seen_slots, default=0)))
        event = {**event, "run": event["run"] + runs, "slot": event["slot"] + slots}
        if runs or slots:
            event["task"] = launch.LABELS[self._job][0].removesuffix("（实验版）") if self._job in launch.LABELS else ""
        self._seen_runs.add(event["run"])
        self._seen_slots.add(event["slot"])
        self.strip.receive(event)
        self.rewards.receive(event)


def duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} 秒"
    if seconds < 3600:
        return f"{seconds // 60} 分 {seconds % 60:02d} 秒"
    return f"{seconds // 3600} 小时 {seconds % 3600 // 60:02d} 分"
