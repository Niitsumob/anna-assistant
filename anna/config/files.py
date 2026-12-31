"""用户文件夹，以及里面每个文件的读和写。

用户的东西全放在一个文件夹（`用户数据`）里，和程序分开：更新时整个程序可以换掉，用户的配置不动；要备份
或者搬到别的电脑，复制这一个文件夹就行。

写文件都是先写临时文件再整个换上去，写到一半断电不会留下半个文件。读不出来的文件不会被默认值盖掉：先改名
留底，再用默认值。
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

FOLDER = "用户数据"


def program_folder() -> Path:
    """程序所在的文件夹：打包后是 exe 所在的地方，从源码运行时是项目目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Home:
    """用户文件夹里各个文件的位置。"""

    root: Path

    @classmethod
    def default(cls) -> "Home":
        return cls(program_folder() / FOLDER)

    @property
    def settings(self) -> Path:
        return self.root / "设置.json"

    @property
    def skillbar(self) -> Path:
        return self.root / "技能栏键位.json"

    @property
    def filter(self) -> Path:
        return self.root / "波动门筛选.json"

    @property
    def skills(self) -> Path:
        return self.root / "技能"

    def role(self, name: str) -> Path:
        return self.skills / f"{name}.json"

    def progress(self, dungeon: str) -> Path:
        """每种副本各有自己的断点。"""
        return self.root / "记录" / f"轮换断点-{dungeon}.json"

    @property
    def called_off(self) -> Path:
        """有这个文件，正在跑的任务打完手上这一把就收工，见 `runner.TaskQueue.wrap_up`。"""
        return self.root / "记录" / "收工"

    @property
    def boxes(self) -> Path:
        """有这个文件，背包里还有开箱筛选开出来没处理完的，下次接着处理。"""
        return self.root / "记录" / "开箱筛选.json"

    @property
    def claims(self) -> Path:
        return self.root / "记录" / "领奖记录.jsonl"

    @property
    def logs(self) -> Path:
        return self.root / "日志"

    @property
    def feedback(self) -> Path:
        return self.root / "反馈"

    @property
    def shots(self) -> Path:
        return self.root / "截图"


class Broken(ValueError):
    """文件在，但是读不出来。"""


def read(path: Path):
    """读一个 JSON 文件。没有这个文件返回 None；内容坏了、或者读不了抛 `Broken`。"""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        raise Broken(f"{path.name} 读不出来：{error}") from error


def write(path: Path, data) -> None:
    """写一个 JSON 文件，整个换掉。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def set_aside(path: Path, now=time.localtime) -> Path:
    """把读不出来的文件改名留底，返回新的名字。"""
    stamp = time.strftime("%Y%m%d-%H%M%S", now())
    for number in range(1000):
        kept = path.with_name(f"{path.stem}.坏了-{stamp}{f'-{number}' if number else ''}{path.suffix}")
        if not kept.exists():
            path.replace(kept)
            return kept
    raise OSError(f"{path.name} 没法改名留底")


def read_or_reset(path: Path, note=lambda text: None):
    """读一个 JSON 文件，坏了就改名留底、写一句说明，返回 None。"""
    try:
        return read(path)
    except Broken as error:
        try:
            note(f"{error}。已改名为 {set_aside(path).name}，先用默认设置")
        except OSError:
            note(f"{error}。先用默认设置，原文件没有动")
        return None
