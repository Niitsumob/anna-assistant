"""界面的设置：有哪些任务、勾了哪些、每个任务的选项、定时、热键、窗口。"""

from __future__ import annotations

from anna import schedule
from anna.config import files, skills
from anna.config.files import Home
from anna.dungeon import DUNGEONS, own_plans
from anna.platform.hotkey import parse_hotkey
from anna.platform.keys import normalize_key
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import POTION_KINDS
from anna.vision.skillbar import BOTTOM_KEYS, TOP_KEYS, Layout
from anna.wavegate import config as filters

#: 任务的名字，按默认的执行次序
TASKS = ("mail", "sign_in", "reward", *DUNGEONS, "boxes", "single", "check")
#: 打完副本领每日、每周奖励：以前是清单里的一张卡片，现在是一个开关 `claim`（用户 2026-12-31：它不进本，只是一个功能）
OLD_CARD = "rewards"
#: 以前的「全套日常」：清单里换成上面那个开关，定时里换成它原来做的那几样
OLD_DAILY = "daily"
#: 能定时做的。自检是给人看结果的，定时做没有意义；开箱筛选要人先把背包清空、站好位置
PLANNABLE = tuple(name for name in TASKS if name not in ("check", "boxes"))
#: 后来才有的任务：在清单里默认显示出来，不勾。老用户的清单里补一次，自己移走以后不再补
NEWER = ("trio", "banquet", "chamber", "storage", "ball", "boxes")
#: 「点开时说一声」的内容改过第几版，和这一版要重新说给谁听：以前勾了「不再提示」的也再弹一次
TIPS_VERSION, TIPS_AGAIN = 2, ("banquet",)      # 2：巴力要关掉所有技能特效（用户 2026-12-25）
DEFAULT_HOTKEY = "F9"
#: 舞会打一把用几点疲劳度
RUN_COST = 10
#: 开箱筛选的伤害量、掉落率只能填它的倍数（用户 2026-12-31）
BOX_STEP = 5
#: 任务连续失败几次就放弃：默认值和范围。0 是失败就停，不重试
RETRIES = (3, 0, 99)

#: 每个任务的选项：默认值和范围。范围是最小、最大两个数，或者能选的那几个；没有范围的是开关、文字或名单
OPTIONS: dict[str, dict[str, tuple]] = {
    # 每种副本都有的：轮换的设置。副本自己的设置（比如选门）另外放，由副本自己读
    **{key: {"characters": (2, 1, 99), "per_role_limit": (0, 0, 99), "fight_seconds": (200, 30, 900), "training": (False,), "skip": ([],)}
       for key in DUNGEONS},
    "single": {"role": ("",), "runs": (1, 1, 99), "fight_seconds": (200, 30, 900), "fight_only": (False,), "stuck_debug": (False,)},
}

#: 打完哪些副本去领每日、每周奖励。总开关是设置里的 `claim`
OPTIONS["rewards"] = {key: (True,) for key in DUNGEONS}

#: 波动门：战力不到多少（万）就换下一个角色（用户 2026-12-31：和剪刀狐狸一样）
OPTIONS["wavegate"] |= {"check_power": (False,), "min_power": (10000, 1, 9999999)}
#: 剪刀狐狸自己的开关：战力不到多少（万）就换下一个角色，开打前把 PNA 换对，开局五大，不看次数。
#: 次数用完了也进得去，试技能直接进去打就行，不用训练场实测
del OPTIONS["trio"]["training"]
OPTIONS["trio"] |= {"check_power": (False,), "min_power": (10000, 1, 9999999), "check_pna": (False,), "big_five": (True,), "ignore_counts": (False,)}
#: 巴力：只打游戏里现在这个角色，不挑人、不换人。队长（也用于单刷）自己进图，队员等队长开；打几趟由用户填，0 是一直打；
#: 五大在首领的哪个机制放：召唤分身、陨石、不特意留着。一场比别的长得多
OPTIONS["banquet"] = {"team": ("leader", ("leader", "member")), "runs": (1, 0, 99), "fight_seconds": (900, 60, 1800),
                      "five_at": ("clones", ("clones", "meteor", "off")), "solo_again": (False,)}
#: 懒惰博士的密室：只打现在这个角色，一把接一把。打几把由用户填，0 是打到入场券用完；掉落药从第几个首领出来才喝
#: （第一个掉的东西不值得，用户 2026-12-29）
OPTIONS["chamber"] = {"runs": (0, 0, 9999), "fight_seconds": (120, 30, 900), "drop_from": ("second", ("first", "second", "third"))}
#: 懒惰之储物舱：每个角色每周一次，照常轮换；战力不到多少（万）就换下一个角色
OPTIONS["storage"] |= {"fight_seconds": (120, 30, 900), "check_power": (False,), "min_power": (10000, 1, 9999999)}
del OPTIONS["storage"]["training"]
#: 深夜摩天大厦的舞会：没有次数限制，只花疲劳度。`same` 一个角色连着刷，疲劳度不够就用道具补，打几把由用户填，0 是打到道具用完；
#: `rotate` 把每个角色的疲劳度刷到剩 `keep` 就换下一个，不用道具，打够几个角色停（用户 2026-12-31）。一把 10 点，所以 `keep` 是 10 的倍数
OPTIONS["ball"] = {"mode": ("same", ("same", "rotate")), "runs": (0, 0, 9999), "characters": (10, 1, 99), "keep": (0, 0, 990), "fight_seconds": (60, 30, 900), "skip": ([],), "big_five": (False,)}
#: 开箱筛选：四条词条的伤害量、掉落率合计到多少就留，0 是不看这一项，有一项达到就留；一共开多少箱，0 是开完为止
OPTIONS["boxes"] = {"damage": (310, 0, 360), "drop": (50, 0, 100), "count": (0, 0, 9999)}
#: 没有自己一套释放策略的，沿用哪个副本的
for _task in DUNGEONS:
    if _task not in own_plans():
        OPTIONS[_task]["plan"] = (own_plans()[0], own_plans())
#: 战斗中自己喝哪几种药。每种副本各记各的：波动门喝 PNA、巴力喝掉落，不用来回改（用户 2026-12-25）
for _task in (*DUNGEONS, "single"):
    OPTIONS[_task]["potions"] = (dict.fromkeys(POTION_KINDS, False),)
#: 这一轮打完要不要领每日、每周奖励：开始的时候照 `claim` 和上面选的副本填（`launch.jobs`），界面上不单独显示
for _task in DUNGEONS:
    OPTIONS[_task]["rewards"] = (False,)


def _option(default, *limits, value):
    """把一个选项整理成合法的值，写错了用默认值。"""
    if isinstance(default, dict):
        return {name: value.get(name) is True for name in default} if isinstance(value, dict) else dict(default)
    if limits and isinstance(limits[0], tuple):
        return value if value in limits[0] else default
    if limits:
        try:
            return max(limits[0], min(limits[1], int(value)))
        except (TypeError, ValueError, OverflowError):
            return default
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, list):
        return [name for name in CLASS_BY_NAME if name in value] if isinstance(value, list) else list(default)
    return value if value in CLASS_BY_NAME else default


def options(task: str, saved=None) -> dict:
    """一个任务的全部选项，缺的补默认，写错的改回默认。"""
    saved = saved if isinstance(saved, dict) else {}
    if task == "banquet" and saved.get("big_five") is False:        # 以前是一个开关
        saved = {"five_at": "off", **saved}
    chosen = {name: _option(*rule, value=saved.get(name, rule[0])) for name, rule in OPTIONS.get(task, {}).items()}
    if "keep" in chosen:
        chosen["keep"] -= chosen["keep"] % RUN_COST
    if task == "boxes":
        chosen |= {name: chosen[name] - chosen[name] % BOX_STEP for name in ("damage", "drop")}
    return chosen


def plan_of(task: str, chosen: dict) -> str:
    """这个任务用哪个副本的释放策略。`chosen` 是这个任务的选项。"""
    return chosen.get("plan", task)


def goes_last(name: str, options: dict) -> bool:
    """这个任务要固定在最后做。轮换着清疲劳度的先做的话，别的副本就没有疲劳度进图了。`options` 是所有任务的选项。"""
    return name == "ball" and options["ball"]["mode"] == "rotate"


def settle(tasks: list[str], options: dict) -> None:
    """把要最后做的挪到清单的最下面。直接改 `tasks`。"""
    tasks.sort(key=lambda name: goes_last(name, options))


def _claims(raw: dict) -> bool:
    """打完副本要不要领每日、每周奖励。以前是清单里的一张卡片，在清单里又勾着才算；哪个定时里选了它也算。"""
    if isinstance(raw.get("claim"), bool):
        return raw["claim"]

    def has(names, *wanted) -> bool:
        return isinstance(names, list) and any(name in names for name in wanted)
    plans = raw["plans"] if isinstance(raw.get("plans"), list) else []
    return (has(raw.get("tasks"), OLD_CARD, OLD_DAILY) and has(raw.get("checked"), OLD_CARD, OLD_DAILY)
            or any(isinstance(plan, dict) and has(plan.get("tasks"), OLD_CARD) for plan in plans))


def _known(names, daily=()) -> list[str]:
    """认识的任务，去掉重复的。以前的「全套日常」换成 `daily`。"""
    names = [new for name in names for new in (daily if name == OLD_DAILY else (name,))] if isinstance(names, list) else []
    return list(dict.fromkeys(name for name in names if name in TASKS))


def normalize(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    saved = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    if isinstance(raw.get("potions"), dict):                        # v3.2.6 以前所有任务共用一套：原样带到每个任务里
        saved = {task: {"potions": raw["potions"], **(saved[task] if isinstance(saved.get(task), dict) else {})} for task in OPTIONS}
    tasks = _known(raw["tasks"]) if isinstance(raw.get("tasks"), list) else ["wavegate"]
    shown = _known(raw.get("shown"))
    for name in NEWER:
        if name not in shown and name not in tasks:
            before = [tasks.index(one) for one in ("wavegate", *NEWER[:NEWER.index(name)]) if one in tasks]
            tasks.insert(max(before) + 1 if before else len(tasks), name)
    chosen = {task: options(task, saved.get(task)) for task in OPTIONS}
    settle(tasks, chosen)
    again = () if raw.get("tips_version") == TIPS_VERSION else TIPS_AGAIN
    window = raw.get("window")
    whole = isinstance(window, list) and len(window) == 4 and all(type(number) is int for number in window)
    hotkey = raw.get("hotkey")
    return {
        "tasks": tasks,
        "shown": list(NEWER),           # 已经在清单里显示过的新任务
        "checked": [name for name in _known(raw.get("checked", ["wavegate"])) if name in tasks],
        "options": chosen,
        "claim": _claims(raw),
        "together": raw.get("together") is True,            # 打完所有任务再换人（用户 2027-01-02）
        "plans": schedule.normalize(raw.get("plans"), lambda names: [name for name in PLANNABLE if name in _known(names, ("mail", "sign_in", "reward"))]),
        "retries": _option(*RETRIES, value=raw.get("retries")),
        "hotkey": hotkey if parse_hotkey(hotkey) else DEFAULT_HOTKEY,
        "window": window if whole else None,
        "dark": raw.get("dark") if isinstance(raw.get("dark"), bool) else None,        # None 是跟随系统
        "check_updates": raw.get("check_updates") is not False,
        "diagnose": raw.get("diagnose") is True,
        "tips_off": [name for name in TASKS if name in _known(raw.get("tips_off")) and name not in again],     # 点了「不再提示」的任务
        "tips_version": TIPS_VERSION,
        "keys_asked": raw["keys_asked"] if type(raw.get("keys_asked")) is int else 0,        # 弹出来请填键位的是第几版
    }


def load(home: Home, note=lambda text: None) -> dict:
    raw = files.read_or_reset(home.settings, note)
    chosen = normalize(raw)
    if not _has_potions(raw):           # 刚从没有这几个开关的版本升上来：原来的预设里编了哪种药，就先开着哪种
        turn_on(chosen, skills.potions_used(home.skills))
    return chosen


def _has_potions(raw) -> bool:
    raw = raw if isinstance(raw, dict) else {}
    saved = raw.get("options") if isinstance(raw.get("options"), dict) else {}
    return isinstance(raw.get("potions"), dict) or any(isinstance(one, dict) and "potions" in one for one in saved.values())


def turn_on(chosen: dict, kinds) -> None:
    """每个任务都把这几种药打开。直接改 `chosen`。"""
    for one in chosen["options"].values():
        if "potions" not in one:
            continue
        one["potions"] = {**one["potions"], **dict.fromkeys(kinds, True)}


def save(home: Home, settings: dict) -> None:
    files.write(home.settings, normalize(settings))


# ---------------------------------------------------------------- 波动门筛选

def load_filter(home: Home, note=lambda text: None) -> dict:
    return filters.normalize(files.read_or_reset(home.filter, note))


def save_filter(home: Home, cfg: dict) -> None:
    files.write(home.filter, filters.normalize(cfg))


# ---------------------------------------------------------------- 技能栏键位

#: 不在技能栏上的键，和给人看的名字
EXTRA_KEYS = {"attack": "普通攻击", "jump": "跳跃", "dungeon": "副本技"}
#: 打开软件时弹出来请用户填键位，说的内容改过第几版：改了就再弹一次（用户 2026-12-31，新增了副本技）
KEYS_VERSION = 1


def layout_of(data) -> Layout | None:
    """`{"top": [...], "bottom": [...], "attack": "X", "jump": "C"}` → 键位。写得不对返回 None。空字符串是这一格没有绑键。

    普通攻击、跳跃是 2026-12-24 加的，副本技是 2026-12-31 加的，以前存的文件里没有。
    """
    if not isinstance(data, dict):
        return None
    rows = []
    for name, usual in (("top", TOP_KEYS), ("bottom", BOTTOM_KEYS)):
        keys = data.get(name)
        if not isinstance(keys, list) or len(keys) > len(usual):
            return None
        keys = [str(key or "") for key in keys]
        if any(key and normalize_key(key) is None for key in keys):
            return None
        rows.append(tuple(keys + [""] * (len(usual) - len(keys))))
    extra = [str(data.get(name) or "") for name in EXTRA_KEYS]
    if any(key and normalize_key(key) is None for key in extra):
        return None
    return Layout(*rows, *extra)


def load_layout(home: Home, note=lambda text: None) -> Layout:
    """用户标定的键位。没标定过就用最常见的一套。"""
    data = files.read_or_reset(home.skillbar, note)
    layout = layout_of(data)
    if data is not None and layout is None:
        note(f"{home.skillbar.name} 的内容不对，先用默认键位")
    return layout or Layout()


def save_layout(home: Home, layout: Layout) -> None:
    files.write(home.skillbar, {"top": list(layout.top), "bottom": list(layout.bottom), **{name: getattr(layout, name) for name in EXTRA_KEYS}})


def extra_keys_asked(home: Home) -> bool:
    """填键位的时候，技能栏以外的那几个键都问过没有。以前存的键位里缺几项，要请用户补上。"""
    return not extra_keys_new(home)


def extra_keys_new(home: Home) -> list[str]:
    """技能栏以外的键里，存键位的时候还没有的是哪几个。"""
    try:
        data = files.read(home.skillbar)
    except files.Broken:
        data = None
    return [name for name in EXTRA_KEYS if not isinstance(data, dict) or name not in data]
