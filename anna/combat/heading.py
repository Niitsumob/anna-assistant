"""战斗里的前进方向，以及按画面判断是不是撞墙了。

撞墙的判据是旧项目 2026-12-09 改了两次定下来的：

- 第一版逐像素比整幅画面。训练场里好用，真副本里聊天栏一直刷伤害数字、任务提示在闪、技能栏
  转冷却、怪在动、特效在飞，站着没动也有几万个像素在变，门槛压不住。
- 第二版只比世界区域、缩成小格子，看变化的格子占多少。特效只要盖住 3% 的格子就判成在动。
- 现在的做法：同样的小格子，取亮度差的中位数。角色在走时整个画面平移，大多数格子都变，
  中位数大；放技能只有角色附近几格变，中位数小。中位数不受少数格子剧烈变化的影响，特效和
  怪物正是这个样子。实测（1280×720，真副本）：角色在跑的相邻帧是 16~44，同一帧和自己比是 0，
  训练场里顶着墙站着是 0。

读数是 0~255 的亮度差，越小越像没动。两条判据满足一条就算一次「没动」：

- 低于绝对下限（5.0）：无论如何都算，并且直接算够次数；
- 低于平时值的一半、同时低于两倍下限：算一次。平时值是最近几次读数的中位数。大招的亮度变化
  会把平时值抬高，所以还要压一个两倍下限，免得把正常移动（16 以上）算成没动。

连续没动够次数、又持续够久，就掉头。掉头有保护：两次之间至少隔一个冷却时间；8 秒之内掉第二次
头以后，至少 5 秒不再掉，并且保证滚动的 8 秒里不出现第三次。前进箭头的换向（`advance`）和撞墙
共用这套冷却。

没有带入的：旧项目里靠一个开关文件打开的「位移对照」输出，它只打印读数，不参与判断。
"""

from __future__ import annotations

import time
from typing import Callable

from anna.vision import motion

METRIC = "median"
#: 角色配置里 loop.stuck 的默认值
DEFAULTS = {
    "enabled": True,
    "metric": METRIC,      # 读数的标度。不带这个标记的老配置整个不用
    "floor": 5.0,          # 绝对下限：读数低于它，无论如何都算没动
    "ratio": 0.5,          # 相对判据：低于平时值的这个比例算没动
    "window_s": 0.8,       # 和多少秒前的那一帧比
    "hold_s": 0.6,         # 连续没动这么久才掉头
    "cooldown_s": 2.5,     # 两次换向至少隔多久。撞墙和前进箭头共用
    "count": 2,            # 连续几次读数都低才算数
    "region": list(motion.WORLD_REGION),    # 世界区域，按画面比例：左、上、右、下
    "grid": list(motion.WORLD_GRID),        # 把世界区域缩成多少格
    "base_n": 8,           # 平时值用最近多少次读数来算
}


def settings(raw: dict | None) -> dict:
    """把配置里的 loop.stuck 补齐。

    只认现在的标度。老配置的数是 0~1 的占比，意思完全不同，整个丢掉用默认值，免得把 0.005
    当成亮度差来用。
    """
    result = dict(DEFAULTS)
    if isinstance(raw, dict) and raw.get("metric") == METRIC:
        for key in DEFAULTS:
            if raw.get(key) is not None:
                result[key] = raw[key]
    for key in ("floor", "ratio", "window_s", "hold_s", "cooldown_s"):
        try:
            result[key] = float(result[key])
        except (TypeError, ValueError):
            result[key] = DEFAULTS[key]
    for key in ("count", "base_n"):
        try:
            result[key] = max(1, int(result[key]))
        except (TypeError, ValueError):
            result[key] = DEFAULTS[key]
    for key, length in (("region", 4), ("grid", 2)):
        if not (isinstance(result[key], (list, tuple)) and len(result[key]) == length):
            result[key] = list(DEFAULTS[key])
    result["enabled"] = bool(result["enabled"])
    return result


class Heading:
    """战斗里的前进方向。战斗循环把它交给技能组执行器，两边只用这里列出的成员。

    两种实现：`WallTurn` 按画面读数判撞墙；追怪的那一种既追怪也判撞墙。实现还要有 `cfg`
    （补齐后的 loop.stuck）和 `scores`（画面读数，可以是空的）。
    """

    #: 现在的前进方向，"LEFT" 或 "RIGHT"
    direction = "RIGHT"
    #: 下一次取样的时刻。调用方按它安排截图，早于它的 observe 不取样
    next_sample = 0.0
    #: 贴近了就停步。为真时不起步，技能原地放
    hold_position = False
    #: 先别放技能：正在赶路，或者正按着上下和怪对位。为真时调用方只管一帧一帧地看，直到它变回假
    hold_fire = False
    #: 要跑着去：起步时双击方向键。平时都是走，见 `groups.start_walk`
    sprint = False
    #: 正在赶路（`hold_fire` 的一种）：可能要走好几秒，这段时间可以喝血药
    marching = False
    #: 可选：画面 → 还在不在战斗。技能组里每次取样前用它确认，返回假就中断当前这一组
    combat_frame: Callable | None = None
    #: 撞墙掉头的次数，和最近的平时值（`base`）。只用在结果和日志里
    turns = 0
    #: 现在在做什么、「前进」在哪边（left / right / none）、过了几个区域。只用在日志和结果里
    doing = ""
    advance_side = "none"
    area_breaks = 0
    base: float | None = None
    cfg: dict
    scores: list

    @property
    def enabled(self) -> bool:
        """关着的时候 observe 永远返回假，调用方也不用为它截图。"""
        return self.cfg["enabled"]

    def observe(self, frame) -> bool:
        """看一帧。返回真时调用方应该按 `direction` 重新起步。"""
        raise NotImplementedError

    def reset(self) -> None:
        """丢掉攒下的观察，方向不变。"""
        raise NotImplementedError

    def look_first(self) -> None:
        """刚到一个新地方（复活了、刚进首领的场地）：先看清首领在哪、走到位，再放技能。不会走位的实现不用管。"""

    def pause(self) -> None:
        """横向的方向键松开了。起步前也会先调一次，可能连着调好几次。"""
        raise NotImplementedError

    def resume(self) -> None:
        """横向的方向键重新按下了。"""
        raise NotImplementedError


class WallTurn(Heading):
    """按画面读数判撞墙。一场战斗只有一个前进方向，技能组里和组与组之间共用取样的时钟和历史。"""

    #: 多久取一次样
    period = 0.30
    #: 这么长时间里不出现第三次换向
    turn_window = 8.0
    #: 连着换向以后，至少这么久不再换
    protection = 5.0

    def __init__(self, raw: dict | None = None, log: Callable[[str], None] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.cfg = settings(raw)
        self.direction = "RIGHT"
        self._log = log
        self._clock = clock
        self._start = clock()
        self._last_turn = float("-inf")
        self._blocked_until = float("-inf")
        self._paused_at: float | None = None
        self.turns = 0
        self.scores: list[float] = []
        self.reset()

    def reset(self) -> None:
        self._history: list[tuple[float, object]] = []      # (时刻, 小格子)
        self._recent: list[float] = []
        self._since: float | None = None
        self._hits = 0
        self.next_sample = 0.0
        self.base = None

    def pause(self) -> None:
        if self._paused_at is None:
            self._paused_at = self._clock()

    def resume(self) -> None:
        """松键的时间很短时，只是把取样的历史往后挪；换向的保护照真实时间算。"""
        if self._paused_at is None:
            return
        gap = self._clock() - self._paused_at
        self._paused_at = None
        if gap > self.cfg["window_s"] + self.period:
            self.reset()
        elif self._history:
            self._history = [(stamp + gap, grid) for stamp, grid in self._history]
            self.next_sample += gap
            if self._since is not None:
                self._since += gap

    def advance(self, direction: str) -> bool:
        """换到指定的方向。方向不对、和现在一样、或者还在保护时间里，返回假。"""
        if direction not in ("LEFT", "RIGHT") or direction == self.direction:
            return False
        now = self._clock()
        if now < self._blocked_until or now - self._last_turn < self.cfg["cooldown_s"]:
            return False
        if now - self._last_turn < self.turn_window:
            # 第二次以后至少保护 5 秒，同时保证滚动的 8 秒里不出现第三次
            self._blocked_until = max(now + self.protection, self._last_turn + self.turn_window)
            if self._log:
                self._log(f"  [turn] 连续换向，保持 {direction} {self._blocked_until - now:.1f}s")
        self._last_turn = now
        self.direction = direction
        self.reset()
        return True

    def observe(self, frame) -> bool:
        now = self._clock()
        cfg = self.cfg
        if self._paused_at is not None or not cfg["enabled"] or now < self.next_sample:
            return False
        grid = motion.world_grid(frame, cfg["region"], cfg["grid"])
        if grid is None:
            return False
        window = max(0.6, cfg["window_s"])
        if self._history and now - self._history[-1][0] > window + self.period:
            self.reset()                                    # 长按、过场、掉帧的那段时间不算站着没动
        self.next_sample = now + self.period
        self._history = [row for row in self._history if now - row[0] <= window + self.period]
        self._history.append((now, grid))
        if len(self._history) < 2:
            return False
        stamp, reference = min(self._history[:-1], key=lambda row: abs(now - row[0] - window))
        if now - stamp < min(window, max(self.period, cfg["hold_s"])):       # 拿来比的那一幅要够早
            return False
        score = motion.grid_difference(reference, grid)
        self.scores.append(score)
        self.base = sorted(self._recent)[len(self._recent) // 2] if len(self._recent) >= 3 else None
        self._recent = (self._recent + [score])[-max(3, cfg["base_n"]):]
        if score < cfg["floor"]:
            self._hits = cfg["count"]
        elif self.base is not None and score < min(self.base * cfg["ratio"], 2 * cfg["floor"]):
            self._hits += 1
        else:
            self._hits = 0
            self._since = None
            return False
        if self._since is None:
            self._since = stamp
        if self._hits < cfg["count"] or now - self._since < cfg["hold_s"]:
            return False
        if not self.advance("LEFT" if self.direction == "RIGHT" else "RIGHT"):
            return False
        self.turns += 1
        if self._log:
            self._log(f"  [stuck] {now - self._start:.2f}s 画面变化={score:.1f}，"
                      f"窗口={now - stamp:.2f}s，换方向 -> {self.direction}")
        return True
