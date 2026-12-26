"""打开界面。一次只开一个；没有管理员权限时请求提权后重开自己。"""

from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

from anna.config.files import Home, program_folder
from anna.platform import window as game_window

MUTEX = "AnnaAssistant.Remake.Window"
#: 句柄要一直留着，丢掉以后别的实例就看不到了
_mutex = None


def only_one() -> bool:
    """占住「正在运行」的标记。已经有一个开着时返回 False。"""
    global _mutex
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel32.CreateMutexW(None, False, MUTEX)
    return ctypes.get_last_error() not in (183, 5)          # 已经存在；已经存在而且权限比我高


def let_go() -> None:
    global _mutex
    if _mutex:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(_mutex))
        _mutex = None


def show_the_other(title: str) -> None:
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, title)
    if hwnd:
        user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
        user32.SetForegroundWindow(ctypes.c_void_p(hwnd))


def as_admin(arguments: list[str]) -> bool:
    """用管理员身份重开自己。用户在系统的确认框里点了「否」时返回 False。"""
    import subprocess

    frozen = getattr(sys, "frozen", False)
    parameters = subprocess.list2cmdline(arguments if frozen else ["-X", "utf8", "-m", "anna", *arguments])
    program = Path(sys.executable)
    if not frozen and (quiet := program.with_name("pythonw.exe")).is_file():
        program = quiet                 # 从源码开也不弹黑窗口
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", str(program), parameters, str(program_folder()), 1) > 32


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="anna", description="安娜小助手")
    parser.add_argument("--home", type=Path, help="用户文件夹，默认是程序旁边的「用户数据」")
    parser.add_argument("--no-admin", action="store_true", help="不请求管理员权限，只看界面")
    arguments = parser.parse_args(argv)
    game_window.enable_dpi_awareness()      # 要在量任何窗口之前

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from anna.config import settings
    from anna.ui import activation, theme
    from anna.ui import window

    if not only_one():
        show_the_other(window.NAME)
        return 0

    def relaunch() -> bool:
        let_go()                            # 先让出来，不然新开的那个以为已经有一个了
        return as_admin([item for item in argv if item != "--no-admin"]) or not only_one()

    if not arguments.no_admin and not window.is_admin() and relaunch():
        return 0
    app = QApplication([sys.argv[0]])
    app.setApplicationName(window.NAME)
    app.setStyle("Fusion")
    home = Home(arguments.home.resolve()) if arguments.home else Home.default()
    theme.apply(app, settings.load(home)["dark"])
    # 主窗口会注册热键和定时任务，确认通过以后再创建它。
    app.setQuitOnLastWindowClosed(False)
    try:
        if activation.activate(None) is None:
            return 0
    finally:
        app.setQuitOnLastWindowClosed(True)
    main_window = window.MainWindow(home, relaunch=relaunch)
    main_window.show()
    QTimer.singleShot(800, main_window.after_shown)
    return app.exec()
