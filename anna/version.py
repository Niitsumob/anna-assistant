"""版本号。发布时改，要比发布页上的大，用户才收得到更新；写着「开发版」的时候不检查更新，免得被旧版的安装包盖掉。"""

from __future__ import annotations

import subprocess
from pathlib import Path

VERSION = "v3.2.13"
#: 打包时把当时的提交号写在这个文件里
BUILD_FILE = Path(__file__).resolve().parent / "提交.txt"


def commit() -> str:
    """这份代码是哪个提交，前七位。有没提交的改动就在后面加 `+`，查不到是空的。"""
    try:
        return BUILD_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        done = subprocess.run(["git", "describe", "--always", "--dirty=+", "--abbrev=7", "--exclude=*"], cwd=BUILD_FILE.parent, capture_output=True, text=True,
                              timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""
