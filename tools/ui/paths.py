"""程序根目录：源码运行和打包成 exe 后都能找到 `poc/`、`tools/`。

- 源码运行：`Path(__file__).resolve().parents[2]`（= C:\\DSH\\AIWORK）
- 打包运行（PyInstaller 的**文件夹**模式）：数据文件在 exe 旁边，
  根目录 = `Path(sys.executable).parent`
- 打包运行（单文件模式）：数据解到 `sys._MEIPASS` 临时目录，
  但**配置和输出**必须写回 exe 旁边（临时目录会被删）

所以分两个概念：
    app_root()   资源/代码根目录（只读，找 poc/tools 等随包数据）
    user_root()  用户数据根目录（可写，配置、日志、输出）
便携版两者相同；单文件模式下 app_root 是临时目录、user_root 是 exe 目录。
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """找资源（poc/assets、tools 等）。

    打包版把 `poc/` 放在 **exe 旁边**（不是 `_internal` 里），
    和用户数据同目录，所以这里也返回 exe 所在目录。
    源码运行返回项目根目录。
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def user_root() -> Path:
    """找 / 建用户数据（配置、输出）。打包时 = exe 所在目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def python_for_scripts() -> list[str]:
    """运行 poc/ 脚本用的命令前缀。

    源码运行：`[sys.executable, "-u"]`
    打包运行：PyInstaller 的 exe 不能当 Python 解释器用，**优先找系统 Python**：
      1. `sys.executable` 旁边（同一目录）的 python.exe（便携版可以附一个）
      2. PATH 里的 python
      3. 常见安装位置
    都找不到时返回 `[]`，调用方应把错误明确报给用户。
    """
    if not is_frozen():
        return [sys.executable, "-u"]
    import shutil
    candidates: list[str] = []
    exe_dir = Path(sys.executable).resolve().parent
    for name in ("python.exe", "pythonw.exe"):
        p = exe_dir / name
        if p.exists():
            candidates.append(str(p))
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    local = Path.home() / "AppData" / "Local" / "Programs" / "Python"
    if local.exists():
        for p in sorted(local.glob("Python3*/python.exe"), reverse=True):
            candidates.append(str(p))
    for prog in (Path("C:/Python312/python.exe"), Path("C:/Python311/python.exe")):
        if prog.exists():
            candidates.append(str(prog))
    if candidates:
        return [candidates[0], "-u"]
    return []


def scripts_root() -> Path:
    """poc/ 脚本所在目录（打包时是 exe 旁边的那份）。

    优先 exe 旁边的 `poc/`（可读可改），没有再退回资源目录里的 `poc/`。
    """
    if not is_frozen():
        return app_root() / "poc"
    beside = Path(sys.executable).resolve().parent / "poc"
    if beside.exists():
        return beside
    return app_root() / "poc"
