"""日界/周界与状态文件的纯逻辑部分（不依赖框架，可单测）。

封印者的刷新时间：
  日常 每天 04:00
  周常 每周六 04:00

状态文件记的是「某个角色、某一项，在哪个周期内已经完成」。
判断「这一项今天做过了吗」只需要比较周期键，不需要记录具体时间戳。
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

DAILY_RESET = time(4, 0)
WEEKLY_RESET_WEEKDAY = 5      # Monday=0，所以 5 = 星期六
WEEKLY_RESET = time(4, 0)


def daily_period(now: datetime) -> date:
    """返回当前所属的「日常周期」对应的日期。

    04:00 之前算前一天，所以 03:59 仍属于昨天的周期。
    """
    if now.time() < DAILY_RESET:
        return (now - timedelta(days=1)).date()
    return now.date()


def weekly_period(now: datetime) -> date:
    """返回当前所属的「周常周期」的起始日期（周六）。

    每周六 04:00 刷新。用「最近一个已发生的周六」作为周期键。
    """
    d = now.date()
    # 往前找到最近一个周六
    delta = (d.weekday() - WEEKLY_RESET_WEEKDAY) % 7
    candidate = d - timedelta(days=delta)
    # 如果今天就是周六但还没到 04:00，则还属于上一周
    if candidate == d and now.time() < WEEKLY_RESET:
        candidate -= timedelta(days=7)
    return candidate


def period_key(kind: str, now: datetime) -> str:
    if kind == "daily":
        return f"D{daily_period(now).isoformat()}"
    if kind == "weekly":
        return f"W{weekly_period(now).isoformat()}"
    raise ValueError(f"未知周期类型：{kind}")


@dataclass
class CharacterState:
    """一个角色的完成记录。键是「任务项名」，值是周期键。"""

    name: str
    done: dict[str, str] = field(default_factory=dict)

    def mark(self, item: str, kind: str, now: datetime) -> None:
        self.done[item] = period_key(kind, now)

    def is_done(self, item: str, kind: str, now: datetime) -> bool:
        return self.done.get(item) == period_key(kind, now)


@dataclass
class StateStore:
    characters: dict[str, CharacterState] = field(default_factory=dict)

    # ------------------------------------------------------------ 查询

    def character(self, name: str) -> CharacterState:
        if name not in self.characters:
            self.characters[name] = CharacterState(name=name)
        return self.characters[name]

    def is_done(self, char: str, item: str, kind: str, now: datetime) -> bool:
        return self.character(char).is_done(item, kind, now)

    def mark_done(self, char: str, item: str, kind: str, now: datetime) -> None:
        self.character(char).mark(item, kind, now)

    def pending(self, char: str, items: list[tuple[str, str]], now: datetime) -> list[str]:
        """返回还没做完的项名。items 是 (项名, 周期类型) 的列表。"""
        return [name for name, kind in items
                if not self.is_done(char, name, kind, now)]

    # ------------------------------------------------------------ 持久化

    @classmethod
    def load(cls, path: Path) -> "StateStore":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return cls()
        store = cls()
        for name, rec in (data.get("characters") or {}).items():
            store.characters[name] = CharacterState(
                name=name, done=dict(rec.get("done") or {}))
        return store

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "characters": {
                name: {"done": cs.done} for name, cs in self.characters.items()
            },
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, path)


def user_data_dir() -> Path:
    """用户数据目录：PI_USER_DATA_DIR，取不到时回落到当前工作目录。"""
    env = os.environ.get("PI_USER_DATA_DIR")
    if env:
        return Path(env)
    return Path.cwd()


def state_path() -> Path:
    return user_data_dir() / "config" / "closers_state.json"
