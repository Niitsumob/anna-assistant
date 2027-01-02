import json
from pathlib import Path


def progress_mark(path: Path) -> object:
    """断点走到哪了：两次一样就是没往前走。没有断点或者读不了返回 None。

    只看是谁、打了多少，不看在面板的第几行：切号会让大家的行号都变，那不算往前走。
    """
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        current, pending = (role and role[2] for role in (state["current"], state["pending"]))
        return current, pending, len(state["used"]), state["done"], len(state.get("failed", [])), *([state["part"]] if "part" in state else [])
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None
