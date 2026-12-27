"""界面测试共用的东西：离屏的 Qt、假的窗口和热键、临时的用户文件夹。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from anna.config import files  # noqa: E402
from anna.config.files import Home  # noqa: E402
from anna.ui import theme  # noqa: E402

APP = QApplication.instance() or QApplication(["test"])
theme.apply(APP, False)
Button = QMessageBox.StandardButton


def skill(*keys):
    return {"steps": [{"key": key} for key in keys]}


def config(**more):
    return {"_skill_schema": 3, "甲": skill("A", "D"), "乙": skill("F"), "loop": {"attack_cycle": ["甲", "乙"]}, **more}


def key(code, *, keypad=False, ctrl=False, alt=False, shift=False, kind=QEvent.Type.KeyPress, again=False):
    held = Qt.KeyboardModifier.NoModifier
    for on, flag in ((keypad, Qt.KeyboardModifier.KeypadModifier), (ctrl, Qt.KeyboardModifier.ControlModifier),
                     (alt, Qt.KeyboardModifier.AltModifier), (shift, Qt.KeyboardModifier.ShiftModifier)):
        if on:
            held |= flag
    return QKeyEvent(kind, 0, held, 0, code, 0, "", again)


def pump(times=5):
    for _ in range(times):
        APP.processEvents()


def drop(widget):
    """马上销毁。只调 deleteLater 的话，没有事件循环时它一直留着，越积越慢。"""
    widget.deleteLater()
    APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class Windows:
    def __init__(self, client=(1280, 720), minimized=False, there=True):
        self.client, self.minimized, self.there = client, minimized, there

    def list_windows(self):
        return [(7, "Direct3DWindowClass", "CLOSERS")] if self.there else []

    def client_size(self, _hwnd):
        return (0, 0) if self.minimized else self.client

    def window_rect(self, _hwnd):
        return (0, 0, *self.client)

    def monitor_size(self, _hwnd):
        return 1920, 1080

    screen_size = lambda self: (1920, 1080)  # noqa: E731

    def is_minimized(self, _hwnd):
        return self.minimized

    def brightness(self, _hwnd):
        return 1.0


class Hotkeys:
    def __init__(self, taken=()):
        self.taken, self.bindings, self.stopped = taken, {}, False

    def start(self, bindings):
        self.bindings = dict(bindings)
        return {text: text not in self.taken for text in bindings}

    def stop(self):
        self.stopped = True


class UiTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.home = Home(self.folder / "用户数据")
        self.asked = []

    def role(self, name="塞特", **more):
        files.write(self.home.role(name), config(**more))

    def answer(self, *replies, kind="question"):
        """弹出来的对话框依次这样回答，问了什么记在 `asked` 里。"""
        left = list(replies)

        def reply(_parent, title, text="", *_rest):
            self.asked.append((title, text))
            return left.pop(0) if left else self.fail(f"多问了一次：{title}")
        patch = mock.patch.object(QMessageBox, kind, side_effect=reply)
        patch.start()
        self.addCleanup(patch.stop)

    def keep(self, widget):
        """测完就销毁，免得定时器接着跑。"""
        self.addCleanup(drop, widget)
        return widget
