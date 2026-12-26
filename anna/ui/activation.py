"""打开程序时的窗口。网络都在后台线程里等，界面一直能动。"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from PySide6.QtWidgets import QApplication, QProgressBar
from anna.ui.widgets import Button
from anna import cloud, update

WIDTH = 480
from anna.config.files import program_folder
from anna.version import VERSION

#: 多久看一次后台做完没有（毫秒）
LOOK = 50
STEPS = f"""这台电脑还没有激活，激活一次就行：
1. 加 QQ 群 {cloud.GROUP}，在群里 @机器人，发送：获取授权
2. 机器人在群里回你的授权码，十分钟内填在下面
3. QQ 号要填 @机器人 的那个号

会核对头像是不是同一个人；用默认头像的请先换一个。
每个 QQ 只能绑定一台电脑，重新领码后旧码失效。\n服务端记录账号、设备公钥、IP 和使用时间，用于管理授权。"""


def _plain(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class Activation(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.core: bytes | None = None
        self.setWindowTitle("安娜小助手 · 联网验证")
        self.setFixedWidth(WIDTH)
        layout = QVBoxLayout(self)
        layout.addWidget(_plain("安娜小助手永久免费，谨防倒卖。"))
        self.form = QWidget()
        form = QFormLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow(_plain(STEPS))
        copy = Button("复制群号")
        def copy_group():
            QApplication.clipboard().setText(cloud.GROUP)
            copy.setText("已复制")
        copy.clicked.connect(copy_group)
        form.addRow(copy)
        self.qq, self.code = QLineEdit(), QLineEdit()
        self.qq.setPlaceholderText("你自己的 QQ 号")
        self.code.setPlaceholderText("XXXX-XXXX-XXXX")
        form.addRow("QQ 号", self.qq)
        form.addRow("授权码", self.code)
        layout.addWidget(self.form)
        self.info = _plain()
        layout.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.go = QPushButton("激活")
        self.go.setDefault(True)
        self.go.clicked.connect(self._bind)
        self.again = QPushButton("重试")
        self.again.clicked.connect(self._begin)
        self.renew = QPushButton("更新")
        self.renew.clicked.connect(self._update)
        for button in (self.go, self.renew, self.again):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = None
        self._binding = self._updating = self._closed = False
        self._at = (0, 0)               # 更新下载到哪了：(已下载, 总共)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._look)
        self.finished.connect(self._close)
        self._ask_for_code(False)
        self._begin()

    def _ask_for_code(self, yes: bool) -> None:
        self.form.setVisible(yes)
        self.go.setVisible(yes)
        self.info.setVisible(bool(self.info.text()))
        self.setFixedHeight(self.layout().totalHeightForWidth(WIDTH))

    def _send(self, binding: bool, work, *arguments) -> None:
        self._binding = binding
        self.info.setProperty("tone", "")
        self.info.show()
        self.bar.show()
        self.again.setVisible(False)
        self.renew.setVisible(False)
        self.form.setEnabled(False)
        self.go.setEnabled(False)
        self._future = self._pool.submit(work, *arguments)
        self.setFixedHeight(self.layout().totalHeightForWidth(WIDTH))
        self._timer.start(LOOK)

    def _begin(self) -> None:
        self.info.setText("正在联网验证…")
        self._send(False, cloud.fetch)

    def _bind(self) -> None:
        self.info.setText("正在核对 QQ 号和授权码，要几秒钟…")
        self._send(True, cloud.bind, self.qq.text(), self.code.text())

    # 版本停用、验证不了的时候进不了主界面，要在这里就能更新
    def _update(self) -> None:
        if not getattr(sys, "frozen", False):
            self.info.setText("现在是从源码运行的，用 git 更新")
            return
        self.info.setText("正在检查新版本…")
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
                self.info.setText(f"正在下载 {done / 1048576:.0f}" + (f" / {total / 1048576:.0f}" if total else "") + " MB，下好会自动重新打开")
            return
        self._timer.stop()
        self.bar.hide()
        future, self._future = self._future, None
        if self._updating:
            self._updated(future)
            return
        self.form.setEnabled(True)
        self.go.setEnabled(True)
        try:
            result = future.result()
        except cloud.NotActivated:
            self.info.setText("")
            self._ask_for_code(True)
            self.qq.setFocus()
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
        self.info.setText(text)
        self.again.setVisible(not self._binding)
        self.renew.setVisible(not self._binding)
        self.info.setProperty("tone", "bad")
        self.info.show()
        self.setFixedHeight(self.layout().totalHeightForWidth(WIDTH))

    def _close(self, _result=0) -> None:
        self._closed = True
        self._timer.stop()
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
