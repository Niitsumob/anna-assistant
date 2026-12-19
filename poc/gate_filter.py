"""波动门选图：决策层（挑哪个副本 / 要不要刷新）。

## 游戏机制（用户 2026-12-12 说明，代码按这个来）

- 选图界面上同时出现 **5~7 个副本节点，位置随机**
- 节点分 **6 个颜色档**：蓝 / 绿 / 黄 / 红 / 紫 / 彩。**蓝最差、彩最好**
- 选中节点后，右侧面板显示这一关的**通关奖励**（最多 5 个图标格）
- 点「刷新」会**消耗金币**把这一批节点**整体重随**（不是单个刷）
- 金币不是问题，但用户要能设「最多刷新几次」

## 决策流程（`choose`）

1. 过滤掉颜色不在 `accept_colors` 里的节点；
2. `accept_rewards` 非空时，只保留「至少含一个被勾选奖励」的节点
   （空数组 = 奖励不参与筛选，只看颜色）；
3. 在剩下的里排序：先按 `color_priority`，同色再按 `reward_priority`
   （命中越靠前的奖励越优先）；
4. 有候选 → `enter` 最优那个；没有候选且刷新次数没用完 → `refresh`；否则 `stop`。

## 配置

`poc/wavegate_filter.json`，第一次运行时自动生成默认值（见 `DEFAULT_CFG`）。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

POC_DIR = Path(__file__).resolve().parent
WORKSPACE = POC_DIR.parent
if str(POC_DIR) not in sys.path:
    sys.path.insert(0, str(POC_DIR))

CONFIG_PATH = POC_DIR / "wavegate_filter.json"

#: 六个颜色档，**从差到好**
COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")
COLOR_LABELS = {
    "blue": "蓝", "green": "绿", "yellow": "黄",
    "red": "橙", "purple": "紫", "rainbow": "彩", "?": "?",
}

DEFAULT_CFG: dict = {
    "max_refresh": 10,
    "accept_colors": list(COLORS),
    "accept_rewards": [],
    "color_priority": ["rainbow", "purple", "red", "yellow", "green", "blue"],
    "reward_priority": [],
}

#: max_refresh 的合理范围（界面上是 0..50）
MAX_REFRESH_LIMIT = 50


# ================================================================ 配置


def normalize(cfg: dict | None) -> dict:
    """把配置收敛成合法值：缺字段补默认、非法值丢掉。"""
    out = dict(DEFAULT_CFG)
    cfg = cfg if isinstance(cfg, dict) else {}

    try:
        out["max_refresh"] = max(0, min(MAX_REFRESH_LIMIT,
                                        int(cfg.get("max_refresh", 10))))
    except (TypeError, ValueError):
        out["max_refresh"] = DEFAULT_CFG["max_refresh"]

    colors = cfg.get("accept_colors")
    if not isinstance(colors, (list, tuple)):
        colors = DEFAULT_CFG["accept_colors"]
    picked = {str(c) for c in colors}
    out["accept_colors"] = [c for c in COLORS if c in picked]

    out["accept_rewards"] = _str_list(cfg.get("accept_rewards"))
    # 旧版默认屏蔽的红门奖励也由界面勾选决定。
    out["burn_mode"] = "quick" if cfg.get("burn_mode") == "quick" else "priority"
    order = cfg.get("order_by_color")
    if isinstance(order, dict):
        out["order_by_color"] = {c: _str_list(order.get(c)) for c in COLORS}

    # 旧版开关沿用，剩余次数单独配置。
    out["burn_to_three"] = bool(cfg.get("burn_to_three", False))
    try:
        out["burn_target"] = max(0, min(6, int(cfg.get("burn_target", 3))))
    except (TypeError, ValueError, OverflowError):
        out["burn_target"] = 3

    prio = cfg.get("color_priority")
    if not isinstance(prio, (list, tuple)):
        prio = DEFAULT_CFG["color_priority"]
    seen: list[str] = []
    for c in prio:
        c = str(c)
        if c in COLORS and c not in seen:
            seen.append(c)
    # 没写进优先级的颜色补在后面（不然它永远排不上）
    for c in COLORS:
        if c not in seen:
            seen.append(c)
    out["color_priority"] = seen

    out["reward_priority"] = _str_list(cfg.get("reward_priority"))
    by_color = cfg.get("rewards_by_color")
    if isinstance(by_color, dict):
        out["rewards_by_color"] = {c: _str_list(by_color.get(c)) for c in COLORS}
        # 旧分色预设保留纤维的勾选状态，跟随奖励迁移到黄门。
        tiers = out["rewards_by_color"]
        if "灿烂超能纤维" in tiers["red"]:
            tiers["red"].remove("灿烂超能纤维")
            if "灿烂超能纤维" not in tiers["yellow"]:
                tiers["yellow"].append("灿烂超能纤维")
        out["accept_rewards"] = _str_list([n for c in seen for n in out["rewards_by_color"][c]])
    return out


def _str_list(value) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if item is None:
            continue
        item = str(item).strip()
        if item and item not in out:
            out.append(item)
    return out


def load_config(path: Path | str | None = None, create: bool = True) -> dict:
    """读配置。文件不存在就写一份默认的（第一次运行）。"""
    path = Path(path) if path is not None else CONFIG_PATH
    data = None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = None
    except Exception:  # noqa: BLE001  坏文件：别抛，用默认值继续跑
        data = None
    cfg = normalize(data)
    if create and (data is None or (isinstance(data, dict) and "reject_rewards" in data)):
        try:
            if data is None:
                save_config(cfg, path)
            else:
                # 迁移只移除旧字段，保留不属于筛选器的额外配置。
                data.pop("reject_rewards")
                tmp = path.with_suffix(".migrating")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                tmp.replace(path)
        except Exception:  # noqa: BLE001  只读目录之类，写不了就算了
            pass
    return cfg


def save_config(cfg: dict, path: Path | str | None = None) -> dict:
    """写配置（先归一化再落盘），返回真正写进去的那份。"""
    path = Path(path) if path is not None else CONFIG_PATH
    cfg = normalize(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    return cfg


# ================================================================ 决策


def describe(node: dict) -> str:
    """`紫 645,409 奖励[HQ_1001_CHIP]` 这种一行摘要（日志用）。"""
    if not node:
        return "-"
    color = COLOR_LABELS.get(node.get("color", "?"), node.get("color", "?"))
    rewards = node.get("rewards") or []
    tail = f" 奖励{rewards}" if rewards else ""
    if node.get("skipped"):
        tail = " 已跳过"
    elif node.get("rewards_known") is False:
        tail = " 奖励未读"
    sel = "（当前选中）" if node.get("selected") else ""
    return f"{color} ({node.get('x')},{node.get('y')}){tail}{sel}"


def _color_rank(color: str, priority: list[str]) -> int:
    try:
        return priority.index(color)
    except ValueError:
        return len(priority)


def _reward_rank(node: dict, priority: list[str]) -> int:
    """这个节点里「优先级最高」的奖励排第几；没命中就是 len(priority)。"""
    if not priority:
        return 0
    rewards = node.get("rewards") or []
    best = len(priority)
    for name in rewards:
        try:
            best = min(best, priority.index(name))
        except ValueError:
            continue
    return best


def filter_nodes(nodes, cfg: dict) -> tuple[list[dict], list[tuple[dict, str]]]:
    """按配置过滤，返回 (留下的, [(被刷掉的, 原因)])。"""
    accept_colors = set(cfg.get("accept_colors") or [])
    accept_rewards = cfg.get("accept_rewards") or []
    kept: list[dict] = []
    dropped: list[tuple[dict, str]] = []
    for nd in nodes or []:
        color = nd.get("color", "?")
        if color not in accept_colors:
            label = COLOR_LABELS.get(color, color)
            dropped.append((nd, f"{label}色不在接受范围"))
            continue
        rewards = set(nd.get("rewards") or [])
        if nd.get("skipped"):
            dropped.append((nd, "已有更优候选或该色没有勾选奖励"))
            continue
        if accept_rewards:
            allowed = cfg.get("rewards_by_color", {}).get(color, accept_rewards)
            if not allowed:
                dropped.append((nd, "该门色没有勾选奖励"))
                continue
            if not rewards:
                # **认不出来就放行**（用户 2026-12-12：库里缺东西的时候，
                # 认不出就不打会白白缺资源）。未知只记一笔，不影响进本。
                kept.append(nd)
                continue
            hits = [r for r in allowed if r in rewards]
            if not hits:
                dropped.append((nd, "奖励不在勾选范围内"))
                continue
        kept.append(nd)
    return kept, dropped


def _priority(cfg, color):
    if "rewards_by_color" in cfg:
        return cfg["rewards_by_color"].get(color, [])
    return cfg.get("order_by_color", {}).get(color, cfg.get("reward_priority", []))


def rank(nodes, cfg: dict) -> list[dict]:
    """按「颜色优先级 → 奖励优先级」排序（稳定排序，同分保持原顺序）。"""
    priority = cfg.get("color_priority") or list(COLORS)
    return sorted(nodes, key=lambda nd: (
        _color_rank(nd.get("color", "?"), priority),
        _reward_rank(nd, _priority(cfg, nd.get("color"))),
    ))


def choose(nodes, cfg: dict | None = None, refreshes_used: int = 0) -> dict:
    """在当前这批节点里做决定。

    返回::

        {"action": "enter"|"refresh"|"stop",
         "node":  选中的节点（只有 enter 有）,
         "reason": 中文说明,
         "ranked": 排好序的候选（调试用）}

    `refreshes_used` 是**已经刷过几次**，由调用方（`filter_gate`）累加。
    """
    cfg = normalize(cfg)
    nodes = list(nodes or [])
    if not nodes:
        return {"action": "stop", "node": None, "reason": "地图上没有节点",
                "ranked": []}

    kept, dropped = filter_nodes(nodes, cfg)
    ranked = rank(kept, cfg)
    max_refresh = int(cfg.get("max_refresh") or 0)

    if ranked:
        best = ranked[0]
        reasons = []
        prio = cfg.get("color_priority") or []
        reasons.append(f"颜色优先级第 {_color_rank(best.get('color'), prio) + 1}"
                       f"（{COLOR_LABELS.get(best.get('color'), best.get('color'))}）")
        rewards = _priority(cfg, best["color"])
        if rewards:
            rk = _reward_rank(best, rewards)
            if rk < len(rewards):
                reasons.append(f"命中奖励优先级第 {rk + 1}（{rewards[rk]}）")
        return {
            "action": "enter",
            "node": best,
            "reason": f"选中 {describe(best)}；" + "，".join(reasons)
                      + f"；候选 {len(ranked)} 个",
            "ranked": ranked,
            "dropped": dropped,
        }

    why = "没有可接受的副本"
    if dropped:
        why += "（" + "；".join(sorted({r for _nd, r in dropped})) + "）"
    used = max(0, int(refreshes_used))
    if used < max_refresh:
        return {"action": "refresh", "node": None,
                "reason": f"{why}，刷新 {used + 1}/{max_refresh}",
                "ranked": [], "dropped": dropped}
    return {"action": "stop", "node": None, "exhausted": True,
            "reason": f"{why}，刷新次数已用完（{used}/{max_refresh}）",
            "ranked": [], "dropped": dropped}


# ================================================================ 串流程


def fallback_config(cfg):
    """保底沿用完整顺序，不刷新，不受正常模式勾选限制。"""
    cfg = normalize(cfg)
    if cfg["burn_mode"] == "quick":
        return None
    try:
        tiers = json.loads((POC_DIR / "wavegate_rewards_by_color.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tiers = {}
    order = {}
    for color in COLORS:
        old = cfg.get("rewards_by_color", {}).get(color, cfg["reward_priority"])
        names = cfg.get("order_by_color", {}).get(color) or old
        order[color] = _str_list(names + [item["name"] for item in tiers.get(color, [])])
    return normalize({"accept_colors": list(COLORS), "color_priority": cfg["color_priority"],
                      "max_refresh": 0, "reward_priority": [], "order_by_color": order})


def _scan_candidates(scan_fn, ctrl, cfg, dry_run, cache=None):
    """按门色逐档查找。没有读取的节点不能当作「识别失败」放行。"""
    import gate_scan as GS
    if dry_run:
        return scan_fn(ctrl, dry_run=True)
    res = scan_fn(ctrl, dry_run=True, read_reward_icons=False)
    if not res.get("ok"):
        return res
    nodes = res["nodes"]
    selected = next((nd for nd in nodes if nd.get("selected")), None)
    for nd in nodes:
        nd["skipped"] = True
    # 仅复用同一角色、同一批次从正常筛选直接转保底时的结果。
    # 选中时图标会放大，中心可能偏移几个像素。
    sig = [(nd["color"], nd["x"], nd["y"]) for nd in nodes]
    if cache is None:
        cache = {}
    old = cache.get("layout", [])
    if len(old) != len(sig) or any(a != b or abs(x-u) > 8 or abs(y-v) > 8
                                   for (a, x, y), (b, u, v) in zip(old, sig)):
        cache.clear()
        cache["layout"] = sig
    keys = {(nd["x"], nd["y"]): key for nd, key in zip(nodes, cache["layout"])}
    for color in cfg["color_priority"]:
        if color not in cfg["accept_colors"]:
            continue
        allowed = cfg.get("rewards_by_color", {}).get(color, cfg["accept_rewards"])
        if cfg["accept_rewards"] and not allowed:
            continue
        order = _priority(cfg, color)
        batch = [n for n in nodes if n["color"] == color]
        batch.sort(key=lambda n: n is not selected)
        found = False
        for nd in batch:
            nd["skipped"] = False
            if not order or (len(batch) == 1 and not cfg["accept_rewards"]):
                return res
            key = keys[nd["x"], nd["y"]]
            if key not in cache:
                if nd is not selected:
                    GS.click_node(ctrl, nd)
                    selected = nd
                frame = GS.normalize(GS.grab(ctrl))
                if frame is None or not GS.is_gate(frame):
                    return {"ok": False, "reason": "读取奖励时选图界面消失"}
                current = next((n for n in GS.find_nodes(frame) if n.get("selected")), None)
                if current and (current["color"] != color or abs(current["x"] - nd["x"]) > 25
                                or abs(current["y"] - nd["y"]) > 25):
                    return {"ok": False, "reason": "所选节点与预期不符，暂停筛选"}
                cache[key] = GS._node_reward_names(frame, GS.locate_reward_panel(frame), color=color)
            nd["rewards"] = cache[key]
            nd["rewards_known"] = True
            for n in nodes:
                n["selected"] = n is selected
            if filter_nodes([nd], cfg)[0]:
                found = True
                if _reward_rank(nd, order) == 0:
                    return res
        if found:
            break
    return res


def filter_gate(ctrl, cfg: dict | None = None, verbose: bool = True,
                dry_run: bool = False, scan_fn=None, settle_node: float = 0.6,
                settle_refresh: float = 1.2, max_rounds: int = 64,
                counter: dict | None = None):
    """扫描 → 决策 → 必要时刷新 → 再扫描，直到选中一个可接的副本或用完次数。

    返回 `(ok, node, info)`：

      - `ok=True` 且 `node` 是选中的那个（已经点过它了；`dry_run` 时只选不点）
      - `ok=False` 表示没挑到（次数用完 / 不在选图界面 / 干跑到此为止）

    `info` 里带 `reason`、`refreshes`、`elapsed`、`history`（每一轮的决策），
    失败时看 `info["reason"]` 就能知道卡在哪一步。

    `dry_run=True`：**一次都不点**。静态画面刷新也不会变，所以只做一轮决策就返回。

    `counter`：**角色级刷新计数器**（`{"used": int}`）。用户 2026-12-14 定：
    每个角色总共最多刷 `max_refresh` 次，**进本不重置、换角色才重置**。
    本轮累计值只作下限。每次确认刷新前都核对游戏显示的角色累计次数。

    2026-12-13：真扫时不再对**每个**节点点一遍读奖励（用户看到「每个副本
    被看了两三遍」），只有 `accept_rewards` 非空时才读，且只读颜色可接受的节点。
    """
    import gate_scan as GS

    t0 = time.time()
    cfg = load_config() if cfg is None else normalize(cfg)
    scan_fn = scan_fn or GS.scan

    used = int(counter.get("used", 0)) if counter is not None else 0
    history: list[dict] = []
    info = {"reason": "", "refreshes": 0, "elapsed": 0.0, "history": history,
            "cfg": cfg}

    cache = counter.pop("last_scan", {}) if counter is not None else {}
    after_refresh = False
    for _round in range(max_rounds):
        res = _scan_candidates(scan_fn, ctrl, cfg, dry_run, cache)
        if after_refresh and not res.get("ok") and res.get("nodes") == []:
            # 过渡帧只重读地图，不重发刷新或付费确认。
            for _ in range(8):
                time.sleep(0.2)
                res = _scan_candidates(scan_fn, ctrl, cfg, dry_run, cache)
                if res.get("ok") or res.get("nodes") != []:
                    break
        nodes = res.get("nodes") or []
        if not res.get("ok"):
            info["reason"] = res.get("reason") or "不在波动门选图界面"
            info["refreshes"] = used
            info["elapsed"] = round(time.time() - t0, 2)
            return False, None, info
        if verbose:
            print(f"  [gate] 第 {used + 1} 批：{len(nodes)} 个节点 "
                  + " | ".join(describe(nd) for nd in nodes), flush=True)

        dec = choose(nodes, cfg, refreshes_used=used)
        history.append({"batch": used, "action": dec["action"],
                        "reason": dec["reason"],
                        "colors": [nd.get("color") for nd in nodes]})
        if verbose:
            print(f"  [gate] 决策：{dec['action']} —— {dec['reason']}", flush=True)

        if dec["action"] == "enter":
            node = dec["node"]
            if not dry_run and not node.get("selected"):
                GS.click_node(ctrl, node, settle=settle_node)
            info.update(reason=dec["reason"], node=node, refreshes=used,
                        elapsed=round(time.time() - t0, 2))
            return True, node, info

        if dec["action"] == "refresh":
            if dry_run:
                info.update(reason="干跑：需要刷新，但没有真点", refreshes=used,
                            elapsed=round(time.time() - t0, 2))
                return False, None, info
            action, used, reason, xy = GS.refresh_once(
                ctrl, cfg["max_refresh"], used, settle=settle_refresh)
            if counter is not None:
                counter["used"] = used
                if counter.get("save"):
                    counter["save"]()
            if action != "refreshed":
                if verbose:
                    print(f"  [gate] {reason}", flush=True)
                if action == "limit" and counter is not None:
                    counter["last_scan"] = cache
                info.update(reason=reason, refreshes=used, exhausted=action == "limit",
                            elapsed=round(time.time() - t0, 2))
                return False, None, info
            if verbose:
                print(f"  [gate] 刷新后地图已恢复 @ {xy}（本角色 {used}/{cfg['max_refresh']}）", flush=True)
            cache.clear()
            after_refresh = True
            continue

        if counter is not None and dec.get("exhausted"):
            counter["last_scan"] = cache
        info.update(reason=dec["reason"], refreshes=used, exhausted=dec.get("exhausted", False),
                    elapsed=round(time.time() - t0, 2))
        return False, None, info

    info.update(reason=f"决策轮数超过 {max_rounds}", refreshes=used,
                elapsed=round(time.time() - t0, 2))
    return False, None, info


# ================================================================ 自测


def _node(x, y, color, rewards=(), selected=False):
    return {"x": x, "y": y, "color": color, "rewards": list(rewards),
            "selected": selected, "rewards_known": True}


def selftest(verbose: bool = True) -> int:
    """5 个断言用例（离线，不碰游戏）。返回失败数。"""
    fails = 0

    def check(name, cond, extra=""):
        nonlocal fails
        if cond:
            if verbose:
                print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    # ---- 用例 1：只有一个可接受色
    cfg = normalize({"accept_colors": ["purple"], "max_refresh": 3})
    nodes = [_node(1, 1, "blue"), _node(2, 2, "purple"), _node(3, 3, "yellow")]
    dec = choose(nodes, cfg)
    check("1 只有一个可接受色 → enter 紫色",
          dec["action"] == "enter" and dec["node"]["color"] == "purple",
          dec)

    # ---- 用例 2：颜色全不接受 → 刷新；次数用完 → stop
    cfg = normalize({"accept_colors": [], "max_refresh": 2})
    nodes = [_node(1, 1, "blue"), _node(2, 2, "green")]
    dec = choose(nodes, cfg)
    check("2a 颜色全不接受且有次数 → refresh",
          dec["action"] == "refresh", dec)
    dec = choose(nodes, cfg, refreshes_used=2)
    check("2b 颜色全不接受且次数用完 → stop", dec["action"] == "stop", dec)

    # ---- 用例 3：奖励筛选（accept_rewards 非空）
    cfg = normalize({
        "accept_colors": list(COLORS),
        "accept_rewards": ["HQ_1001_CHIP"],
        "max_refresh": 0,
    })
    nodes = [
        _node(1, 1, "rainbow", ["HQ_9999_CONSUMABLE"]),
        _node(2, 2, "blue", ["HQ_1001_CHIP"]),
        _node(3, 3, "blue", []),
    ]
    dec = choose(nodes, cfg)
    check("3 奖励筛选 → 只剩含 HQ_1001_CHIP 的蓝色节点",
          dec["action"] == "enter" and dec["node"]["x"] == 2, dec)
    cfg2 = normalize({"accept_rewards": ["HQ_NOT_THERE"], "max_refresh": 0})
    # 2026-12-12 改：**认不出来的奖励放行**（库里缺东西时不能因为不认识就不打，
    # 否则用户白白缺资源）。所以「对不上」的节点里，只剩那个「未知」的会被留下。
    dec = choose(nodes, cfg2)
    check("3b 奖励对不上 → 明确奖励的都被刷掉，只留未知的那个（放行）",
          dec["action"] == "enter" and dec["node"]["x"] == 3, dec)
    # 全都有明确奖励、且都对不上 → 才是真的 stop
    nodes_known = [_node(4, 4, "blue", ["HQ_9999_CONSUMABLE"])]
    check("3c 全是明确奖励且都对不上 → stop",
          choose(nodes_known, cfg2)["action"] == "stop")

    # ---- 用例 4：优先级排序（先颜色、同色再奖励）
    cfg = normalize({
        "color_priority": ["rainbow", "purple", "red", "yellow", "green", "blue"],
        "reward_priority": ["HQ_1001_CHIP", "HQ_1002_CHIP"],
        "max_refresh": 0,
    })
    nodes = [
        _node(1, 1, "purple", ["HQ_1002_CHIP"]),
        _node(2, 2, "red", ["HQ_1002_CHIP"]),
        _node(3, 3, "purple", ["HQ_1002_CHIP", "HQ_1001_CHIP"]),
    ]
    dec = choose(nodes, cfg)
    check("4a 颜色优先 → 紫色组里的那个（不是红）",
          dec["action"] == "enter" and dec["node"]["color"] == "purple", dec)
    check("4b 同色再按奖励优先 → 命中 HQ_1001_CHIP 的 x=3 排第一",
          dec["node"]["x"] == 3, dec)
    # 颜色优先级**压过**奖励优先级：彩色就算没奖励，也排在「紫色+最优奖励」前面
    cfg_nc = normalize({"color_priority": ["rainbow", "purple", "red", "yellow",
                                           "green", "blue"],
                        "reward_priority": ["HQ_1001_CHIP", "HQ_1002_CHIP"],
                        "max_refresh": 0})
    nodes2 = [_node(1, 1, "purple", ["HQ_1001_CHIP"]),
              _node(2, 2, "rainbow", []),
              _node(3, 3, "rainbow", ["HQ_1002_CHIP"])]
    check("4c 颜色优先级压过奖励优先级（彩 > 紫，哪怕紫有最优奖励）",
          choose(nodes2, cfg_nc)["node"]["color"] == "rainbow", choose(nodes2, cfg_nc))
    check("4d 同色彩里再挑奖励优先级高的（彩+HQ_1002 vs 彩+空 → 前者）",
          choose(nodes2, cfg_nc)["node"]["x"] == 3, choose(nodes2, cfg_nc))
    check("4e 空 reward_priority 不参与排序（不报错）",
          choose(nodes2, normalize({"max_refresh": 0}))["action"] == "enter")

    # ---- 用例 5：刷新次数用尽
    cfg = normalize({"accept_colors": ["rainbow"], "max_refresh": 1})
    nodes = [_node(1, 1, "blue")]
    check("5a 还有 1 次 → refresh",
          choose(nodes, cfg, refreshes_used=0)["action"] == "refresh")
    check("5b 已用 1 次 → stop",
          choose(nodes, cfg, refreshes_used=1)["action"] == "stop")
    check("5c max_refresh=0 → 直接 stop",
          choose(nodes, normalize({"accept_colors": ["rainbow"],
                                   "max_refresh": 0}))["action"] == "stop")

    # ---- 附加：配置归一化 / 读写
    bad = normalize({"max_refresh": 999, "accept_colors": ["pink", "blue"],
                     "color_priority": ["purple"]})
    check("6a max_refresh 夹到上限", bad["max_refresh"] == MAX_REFRESH_LIMIT, bad)
    check("6b 非法颜色被丢掉", bad["accept_colors"] == ["blue"], bad)
    check("6c color_priority 补齐六色且去重",
          sorted(bad["color_priority"]) == sorted(COLORS), bad)

    # ---- 附加：filter_gate 的干跑（不点任何东西）
    class _FakeCtrl:
        """只有截图，没有任何输入接口 —— 干跑时不该被调到。"""
        def post_screencap(self):
            raise AssertionError("干跑时不该截图")

    import gate_scan as GS
    sample = POC_DIR / "out" / "gate_now.png"
    frame = GS._imread(sample) if sample.exists() else None
    if frame is not None:
        cfg = normalize({"accept_colors": ["yellow"], "max_refresh": 5})
        ok, node, info = filter_gate(
            _FakeCtrl(), cfg, verbose=False, dry_run=True,
            scan_fn=lambda _c, dry_run=True: GS.scan(frame, dry_run=True))
        check("7 filter_gate 干跑能选出黄色节点",
              ok and node and node["color"] == "yellow", info)
        check("7b 干跑没有真刷新", info["refreshes"] == 0, info)

        cfg = normalize({"accept_colors": ["rainbow"], "max_refresh": 5})
        ok, node, info = filter_gate(
            _FakeCtrl(), cfg, verbose=False, dry_run=True,
            scan_fn=lambda _c, dry_run=True: GS.scan(frame, dry_run=True))
        check("7c 干跑需要刷新时停在原地（不点）",
              (not ok) and "干跑" in info["reason"], info)

        # ---- 附加：scan(ctrl, dry_run=True) —— 用真控制器接口，只读不点
        class _Wait:
            def __init__(self, value):
                self._v = value

            def wait(self):
                return self

            def get(self):
                return self._v

        class _StubCtrl:
            """只有截图接口；任何点击都会 AttributeError（= 一个都没点）。"""
            resolution = (1280, 720)

            def __init__(self, img):
                self._img = img

            def post_screencap(self):
                return _Wait(self._img)

        res = GS.scan(_StubCtrl(frame), dry_run=True)
        colors = sorted(nd["color"] for nd in res["nodes"])
        check("8a scan(ctrl, dry_run=True) 认出 7 个节点、5 蓝 1 黄 1 绿",
              res["ok"] and len(res["nodes"]) == 7
              and colors == ["blue"] * 5 + ["green", "yellow"], colors)
        check("8b 选中态标出来了（面积 + 光晕判据）",
              sum(1 for nd in res["nodes"] if nd["selected"]) == 1,
              [nd["selected"] for nd in res["nodes"]])

    if verbose:
        print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


def _main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "--show":
        cfg = load_config()
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0
    if len(argv) > 1 and argv[1] == "--reset":
        path = CONFIG_PATH
        if path.exists():
            path.unlink()
        print(f"已删除 {path}（下次运行会重新生成默认值）")
        load_config()
        return 0
    print("== 决策层自测 ==")
    return 1 if selftest() else 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
