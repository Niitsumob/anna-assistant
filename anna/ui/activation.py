"""打开程序时的窗口。网络都在后台线程里等，界面一直能动。"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QGridLayout, QHBoxLayout, QLineEdit, QProgressBar, QVBoxLayout, QWidget

from anna import cloud, netcheck, update
from anna.config.files import program_folder
from anna.ui.widgets import Button, Card, label, rule, set_tone
from anna.version import VERSION
from anna.vision.templates import DATA

#: 多久看一次后台做完没有（毫秒）
LOOK = 50
WIDTH = 420
#: 检测结果的记号和颜色：正常、不通、只是提醒
MARKS = {True: ("✓", "accent"), False: ("✕", "bad"), None: ("!", "warn")}


def _step(number: int, text: str, *more: QWidget) -> QHBoxLayout:
    """带圆圈数字的一步。"""
    row, mark = QHBoxLayout(), label(str(number), 12, bold=True, tone="accent")
    row.setSpacing(10)
    mark.setObjectName("step")
    mark.setFixedSize(22, 22)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    row.addStrut(30)                # 有没有按钮都一样高
    row.addWidget(mark)
    row.addWidget(label(text), 1)
    for widget in more:
        row.addWidget(widget)
    return row


class Report(Card):
    """连不上时一项一项查出来的结果。"""

    def __init__(self) -> None:
        super().__init__("连接检测", margin=16)
        self.note = label("正在检测…", 12, tone="muted")
        self.copy = Button("复制结果", self._copied)
        self.copy.setAutoDefault(False)
        self.head.addWidget(self.note)
        self.head.addWidget(self.copy)
        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(10)
        self.rows.setVerticalSpacing(6)
        self.rows.setColumnStretch(2, 1)
        self.body.addLayout(self.rows)
        self.check: netcheck.Check | None = None
        self._shown = 0

    def begin(self) -> None:
        while (item := self.rows.takeAt(0)) is not None:
            item.widget().hide()
            item.widget().deleteLater()
        self._shown = 0
        self.note.setVisible(True)
        self.copy.setVisible(False)
        self.copy.setText("复制结果")
        self.check = netcheck.Check()

    def update_rows(self) -> bool:
        """把新查出来的几项加上去。返回有没有变。"""
        fresh = self.check.items[self._shown:]
        for item in fresh:
            sign, tone = MARKS[item.good]
            for column, widget in enumerate((label(sign, bold=True, tone=tone), label(item.name, tone="2"), label(item.text, wrap=True))):
                widget.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                self.rows.addWidget(widget, self._shown, column)
                widget.show()                       # 不等下一轮事件：没显示的不算高度，窗口会矮一截
            self._shown += 1
        return bool(fresh)

    def finish(self) -> None:
        self.note.setVisible(False)
        self.copy.setVisible(True)

    def _copied(self) -> None:
        QApplication.clipboard().setText(self.check.text())
        self.copy.setText("已复制")


class Activation(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.core: bytes | None = None
        self.setWindowTitle("安娜小助手")
        self.setWindowIcon(QIcon(str(DATA / "ui" / "logo.ico")))
        self.setFixedWidth(WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        layout.addLayout(self._head())
        self.form = self._form()
        layout.addWidget(self.form)
        self.info = label(wrap=True, tone="2")
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.info)
        self.report = Report()
        self.report.setVisible(False)
        layout.addWidget(self.report)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        self.go = Button("激活", self._bind, kind="primary")
        self.go.setDefault(True)
        self.renew = Button("更新", self._update)
        self.again = Button("重试", self._begin)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        for button in (self.go, self.renew, self.again):
            buttons.addWidget(button, 1)
        layout.addLayout(buttons)
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = None
        self._binding = self._updating = self._closed = False
        self._at = (0, 0)               # 更新下载到哪了：(已下载, 总共)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._look)
        self._checking = QTimer(self)               # 检测的时候按钮照样能点，所以和上面那个分开
        self._checking.timeout.connect(self._look_at_check)
        self.finished.connect(self._close)
        self._ask_for_code(False)
        self._begin()

    def _head(self) -> QHBoxLayout:
        row, logo, words = QHBoxLayout(), label(), QVBoxLayout()
        ratio = self.devicePixelRatioF()
        picture = QPixmap(str(DATA / "ui" / "logo_256.png")).scaledToHeight(round(52 * ratio), Qt.TransformationMode.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        logo.setPixmap(picture)
        words.setSpacing(2)
        words.addStretch(1)
        words.addWidget(label("安娜小助手", 18, bold=True))
        words.addWidget(label("永久免费，谨防倒卖", tone="muted"))
        words.addStretch(1)
        row.setSpacing(14)
        row.addWidget(logo)
        row.addLayout(words, 1)
        return row

    def _form(self) -> Card:
        card = Card("激活这台电脑", note="只要激活一次", margin=16)
        copy = Button("复制群号")
        copy.setAutoDefault(False)

        def copied() -> None:
            QApplication.clipboard().setText(cloud.GROUP)
            copy.setText("已复制")
        copy.clicked.connect(copied)
        steps = QVBoxLayout()
        steps.setSpacing(4)
        for step in (_step(1, f"加 QQ 群 {cloud.GROUP}", copy), _step(2, "在群里 @机器人，发送「获取授权」"), _step(3, "十分钟内把收到的授权码填在下面")):
            steps.addLayout(step)
        card.body.addLayout(steps)
        card.body.addWidget(rule())
        self.qq, self.code = QLineEdit(), QLineEdit()
        for name, field, hint in (("QQ 号", self.qq, "@机器人 的那个 QQ 号"), ("授权码", self.code, "XXXX-XXXX-XXXX")):
            field.setPlaceholderText(hint)
            field.setAccessibleName(name)
            column = QVBoxLayout()
            column.setSpacing(5)
            column.addWidget(label(name, 12, tone="2"))
            column.addWidget(field)
            card.body.addLayout(column)
        return card

    def _say(self, text: str, tone: str = "2") -> None:
        self.info.setText(text)
        self.info.setVisible(bool(text))
        set_tone(self.info, tone)
        self._fit()

    def _fit(self) -> None:
        """窗口的高度跟着内容走。"""
        layout = self.layout()
        self.report.layout().activate()
        layout.activate()
        # 没有会换行的字时 totalHeightForWidth 是 -1
        self.setFixedHeight(layout.totalHeightForWidth(WIDTH) if layout.hasHeightForWidth() else layout.totalSizeHint().height())

    def _ask_for_code(self, yes: bool) -> None:
        self.form.setVisible(yes)
        self.go.setVisible(yes)
        self._fit()

    def _send(self, binding: bool, work, *arguments) -> None:
        self._binding = binding
        self._checking.stop()
        self.report.setVisible(False)
        self.again.setVisible(False)
        self.renew.setVisible(False)
        self.form.setEnabled(False)
        self.go.setEnabled(False)
        self.bar.setRange(0, 0)             # 不知道要多久，来回滚
        self.bar.setVisible(True)
        self._fit()
        self._future = self._pool.submit(work, *arguments)
        self._timer.start(LOOK)

    def _begin(self) -> None:
        self._say("正在联网验证…")
        self._send(False, cloud.fetch)

    def _bind(self) -> None:
        self._say("正在核对 QQ 号和授权码，要几秒钟…")
        self._send(True, cloud.bind, self.qq.text(), self.code.text())

    # 版本停用、验证不了的时候进不了主界面，要在这里就能更新
    def _update(self) -> None:
        if not getattr(sys, "frozen", False):
            self._say("现在是从源码运行的，用 git 更新")
            return
        self._say("正在检查新版本…")
        self._updating, self._at = True, (0, 0)
        self._send(False, self._get_new)

    def _get_new(self) -> str:
        """在后台查新版本、下载好。返回新版本号，已经是最新的返回空的。"""
        found = update.check(VERSION, update.runtime_of(program_folder()))
        if found is None:
            return ""

        def report(done: int, total: int) -> None:
            if self._closed:                        # 窗口关了就不下了，不然程序要等它下完才退得掉
                raise OSError("取消了")
            self._at = done, total
        update.download(found, program_folder(), report)
        return found.version

    def _updated(self, future) -> None:
        self._updating = False
        try:
            version = future.result()
        except Exception as problem:  # noqa: BLE001  查不了、下不了、写不进去，都是说清楚原因，可以再点
            self._failed(f"更新没成功：{problem}")
            return
        if not version:
            self._failed("已经是最新版本了")
            return
        update.install(program_folder())            # 换文件的脚本在等程序退出，换好会自己重新打开
        self.reject()

    def _look(self) -> None:
        if not self._future.done():
            done, total = self._at
            if self._updating and done:
                self.bar.setRange(0, total // 1024)
                self.bar.setValue(done // 1024)
                self._say(f"正在下载 {done / 1048576:.0f}" + (f" / {total / 1048576:.0f}" if total else "") + " MB，下好会自动重新打开")
            return
        self._timer.stop()
        self.bar.setVisible(False)
        future, self._future = self._future, None
        if self._updating:
            self._updated(future)
            return
        self.form.setEnabled(True)
        self.go.setEnabled(True)
        try:
            result = future.result()
        except cloud.NotActivated:
            self._say("")
            self._ask_for_code(True)
            self.qq.setFocus()
        except cloud.Unreachable as problem:
            self._failed(str(problem))
            self._find_out()
        except cloud.Refused as problem:
            self._failed(str(problem))
        except Exception as problem:  # noqa: BLE001  后台线程里的错误要说出来，不能让窗口一直转
            self._failed(f"验证时出错：{type(problem).__name__}: {problem}")
        else:
            if self._binding:                       # 绑好了，接着验证、取核心
                self._ask_for_code(False)
                self._begin()
            else:
                self.core = result
                self.accept()

    def _failed(self, text: str) -> None:
        self.again.setVisible(not self._binding)
        self.renew.setVisible(not self._binding)
        self._say(text, "bad")

    # 连不上：先把原来的错误说出来，同时在后台查是哪里不通，查完换成查出来的结论
    def _find_out(self) -> None:
        self.report.begin()
        self.report.setVisible(not self._binding)       # 填写的地方开着时窗口已经很高了，只说结论
        self._fit()
        self._checking.start(LOOK)

    def _look_at_check(self) -> None:
        found = self.report.check.found                 # 先看查完没有再看有几项，不会漏掉最后一项
        changed = self.report.update_rows()
        if found is not None:
            self._checking.stop()
            self.report.finish()
            self._say(found.text, "accent" if found.fine else "bad")
        elif changed:
            self._fit()

    def _close(self, _result=0) -> None:
        self._closed = True
        self._timer.stop()
        self._checking.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)


def activate(parent) -> bytes | None:
    """用户关掉窗口返回 None。"""
    if cloud.from_source():
        return b""
    box = Activation(parent)
    try:
        return box.core if box.exec() == QDialog.DialogCode.Accepted else None
    finally:
        box.deleteLater()
