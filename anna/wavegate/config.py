"""波动门设置的公开格式。"""
from __future__ import annotations

from dataclasses import dataclass

from anna.vision import rewards
from anna.vision.gate import COLOR_LABELS, COLORS, Node

DEFAULTS: dict = {
    "max_refresh": 10,
    "accept_colors": list(COLORS),
    "color_priority": ["rainbow", "purple", "red", "yellow", "green", "blue"],
}
MAX_REFRESH_LIMIT = 50
#: 保底最多可以设成留几次奖励次数（每天 6 次），默认留 3 次
BURN_LIMIT = 6
BURN_DEFAULT = 3
#: 这个奖励以前归在红门，后来归到黄门。旧预设里勾在红门下的跟着挪过去
MOVED_REWARD = ("灿烂超能纤维", "red", "yellow")


def _names(value) -> list[str]:
    """一串名字：去掉空的和重复的，保持顺序。"""
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(text for item in value if item is not None and (text := str(item).strip())))


def _number(value, default: int, high: int) -> int:
    try:
        return max(0, min(high, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _low(value, taken) -> list[dict]:
    """低优先级的奖励，次序就是先后。颜色不认识、名字是空的、重复的、正常就会选的（`taken`）丢掉。"""
    result: list[dict] = []
    for item in value if isinstance(value, (list, tuple)) else ():
        if not isinstance(item, dict):
            continue
        color, names = str(item.get("color")), _names([item.get("name")])
        entry = {"color": color, "name": names[0]} if names else None
        if entry and color in COLORS and entry not in result and not taken(color, names[0]):
            result.append(entry)
    return result


def normalize(cfg) -> dict:
    """把筛选配置整理成合法的：缺的补默认，写错的丢掉。旧版的字段也认。"""
    cfg = cfg if isinstance(cfg, dict) else {}
    colors = cfg.get("accept_colors")
    if not isinstance(colors, (list, tuple)):
        colors = DEFAULTS["accept_colors"]
    colors = {str(color) for color in colors}
    order = cfg.get("color_priority")
    if not isinstance(order, (list, tuple)):
        order = DEFAULTS["color_priority"]
    # 没写进优先级的颜色补在后面，不然它永远排不上
    order = list(dict.fromkeys([str(color) for color in order if str(color) in COLORS] + list(COLORS)))
    result = {
        "max_refresh": _number(cfg.get("max_refresh", DEFAULTS["max_refresh"]), DEFAULTS["max_refresh"], MAX_REFRESH_LIMIT),
        "accept_colors": [color for color in COLORS if color in colors],
        "accept_rewards": _names(cfg.get("accept_rewards")),
        "burn_mode": "quick" if cfg.get("burn_mode") == "quick" else "priority",
        "burn_to_three": bool(cfg.get("burn_to_three", False)),
        "burn_target": _number(cfg.get("burn_target", BURN_DEFAULT), BURN_DEFAULT, BURN_LIMIT),
        "color_priority": order,
        "reward_priority": _names(cfg.get("reward_priority")),
    }
    by_color = cfg.get("order_by_color")
    if isinstance(by_color, dict):
        result["order_by_color"] = {color: _names(by_color.get(color)) for color in COLORS}
    by_color = cfg.get("rewards_by_color")
    if isinstance(by_color, dict):
        chosen = {color: _names(by_color.get(color)) for color in COLORS}
        name, old, new = MOVED_REWARD
        if name in chosen[old]:
            chosen[old].remove(name)
            chosen[new] = _names(chosen[new] + [name])
        result["rewards_by_color"] = chosen
        result["accept_rewards"] = _names([name for color in order for name in chosen[color]])
    # 关掉的门色里勾着的奖励并不会被选，所以可以放进低优先级。从来没选过奖励就是都要，这时开着的门色没有「没勾的」
    everything = not result["accept_rewards"] and "rewards_by_color" not in result
    result["low_priority"] = _low(cfg.get("low_priority"), lambda color, name: color in result["accept_colors"]
                                  and (everything or name in wanted(result, color)))
    return result


def by_reward(cfg: dict) -> bool:
    """正常挑的时候看不看奖励。

    一个奖励都没勾等于不看奖励；但低优先级里放了东西，没勾就真的是不要，不然那些奖励永远轮不到。
    """
    return bool(cfg["accept_rewards"] or (cfg["low_priority"] and "rewards_by_color" in cfg))


def wanted(cfg: dict, color: str) -> list[str]:
    """这种颜色的门勾选了哪些奖励。"""
    return cfg.get("rewards_by_color", {}).get(color, cfg["accept_rewards"])


def reward_order(cfg: dict, color: str) -> list[str]:
    """这种颜色的门里奖励按什么顺序挑。"""
    if "rewards_by_color" in cfg:
        return cfg["rewards_by_color"].get(color, [])
    return cfg.get("order_by_color", {}).get(color, cfg["reward_priority"])
