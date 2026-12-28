"""技能组执行器：照着配置好的一串技能按下去，并记着每个组的冷却。

一个技能组是一串步骤，每一步是一个技能名（或者直接是一个键）：

    {"steps": [{"key": "技能名"}, {"key": "技能名", "dir": "DOWN", "casts": 3, "hold_seconds": 1.5}],
     "cooldown": 8, "hold_dir": true, "repeat": 1}

- 步骤写的是技能名时，先在技能栏上找到它在哪一格，再按那一格绑的键；没好的技能跳过，不占时间。
- `dir` 是 UP 或 DOWN：这一步要按住上或下放（有的技能按住下是另一种形态）。
- `casts` 连按几次，`hold_seconds` 长按多少秒。
- 每一步按完以后等多久由技能的速度档决定（见 `presets`）。等的时候顺便读技能栏的亮度。
- `hold_dir`：整组按住前进方向放。方向由调用方给。

方向键归谁（旧项目 2026-12-08 实测踩过的坑：方向键已经按着的时候再按一次、松一次，跑步状态会被
打断，角色停下来，技能全在原地放）：

- 战斗中（`wall` 不是 None）左右方向键归整场战斗：往哪边走由 `wall.direction` 说了算，技能组结束
  以后继续按着。按完技能等待的时候把画面交给 `wall` 看：撞墙了就掉头；已经不在战斗画面了就立刻
  停下，这一组不进冷却。`wall` 要求先走再打（赶路、上下对位）时也停下这一组，不进冷却，走完再从头放：
  已经放过的技能还没好，会自己跳过。
- 上下方向键（`lean`）和左右的分开记，可以同时按着，就是斜着走。`stop_run` 两个都松。
- 其余情况技能组自己按住方向键，结束时自己松开。方向键已经被按住时不重复按。
- 带 `dir` 的步骤先让出原来的方向键，放完再恢复。

按键之间最少隔 0.03 秒：游戏用扫描码读键，按下不到 30 毫秒的键会被吃掉（旧项目实测：0 和 10 毫秒
无效，30 毫秒起有效）。配置里写得再小也按 0.03 秒算。

旧项目里没有调用方的几个方法（按顺序放多个组、挑位移组、双击起跑、配置校验）没有带过来；「组间
间隔」这项设置旧项目的任务流程里没有任何地方用到，这里同样不起作用。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable

from anna.combat import heading, presets
from anna.combat.stagger import BREAK, Stagger
from anna.combat.strong import Strong
from anna.combat.tracker import BarTracker, CastGuard
from anna.platform.keys import VK
from anna.vision import hud, skillbar
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import COMMON

DIR_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")
#: 一个技能这一场读到这么多次、亮着的占到这么多，才说它一直没用上
IDLE_READS, IDLE_LIT = 150, 0.97
#: 用完强制打断等多久再接着放（秒）
BREAK_WAIT = 0.15
#: 开局放的组没有另外指定时，就是叫这两个名字的组。老配置叫 form，后来叫 open_buff
OPENING_NAMES = ("open_buff", "form")
#: 按键之间最少隔多久（秒）
MIN_KEY_GAP = 0.03
#: 双击方向键跑步：第一下按多久，隔多久按第二下（秒）
RUN_TAP, RUN_GAP = 0.04, 0.06


def load(path, dungeon: str = "wavegate") -> dict:
    """读一个角色的技能配置，摊成这个副本用的样子。文件名就是角色名。没有这个文件返回空配置。"""
    path = Path(path)
    if not path.is_file():
        return {}
    cfg = presets.unpack(json.loads(path.read_text(encoding="utf-8")), dungeon)
    cfg["_class_code"] = CLASS_BY_NAME.get(path.stem, "")
    return cfg


def is_group(name: str, value) -> bool:
    """配置最外层的这一项是不是技能组。下划线开头的是说明和设置，不是组。"""
    if name.startswith("_") or not isinstance(value, dict):
        return False
    return isinstance(value.get("steps"), list) or isinstance(value.get("keys"), list)


def steps_of(group: dict) -> list[dict]:
    """一个组的步骤，统一成 `{"key": ...}` 的列表。写得不对的步骤丢掉。"""
    raw = group.get("steps")
    if not isinstance(raw, list):
        raw = [{"key": key} for key in (group.get("keys") or [])]
    steps = []
    for step in raw:
        if isinstance(step, str):
            steps.append({"key": step})
        elif isinstance(step, dict) and isinstance(step.get("key"), str):
            steps.append(dict(step))
    return steps


class _NoKey:
    """一个组执行期间方向键归谁。这一种是：本组不碰方向键（或者要的方向键已经按着了）。"""

    #: 等待的时候要不要把画面交给 wall 看
    watch = False
    #: 等待的时候发现已经不在战斗了，或者要先走再打，剩下的步骤不放了
    interrupted = False

    def __init__(self, runner: "GroupRunner", direction: str | None = None):
        self.runner = runner
        self.direction = direction

    def holds(self, key: str) -> bool:
        """这个上下方向键是不是已经按着。是的话这一步不用换键。"""
        return key == self.direction

    def give_way(self) -> None:
        """带方向的步骤要按自己的方向键，先让出原来的。"""

    def take_back(self) -> None:
        """带方向的步骤放完了，恢复原来的方向键。"""

    def release(self) -> None:
        """这一轮结束。"""


class _OwnKey(_NoKey):
    """本组自己按住方向键，结束时自己松开。"""

    def __init__(self, runner: "GroupRunner", direction: str):
        super().__init__(runner, direction)
        self.take_back()

    def give_way(self) -> None:
        self.runner.kb.up(self.direction)

    def take_back(self) -> None:
        self.runner.kb.down(self.direction)
        self.runner.sleep(0.03)

    def release(self) -> None:
        self.runner.kb.up(self.direction)


class _WalkKey(_NoKey):
    """战斗中：左右方向键归整场战斗，方向以 wall.direction 为准，本组结束后继续按着。"""

    def __init__(self, runner: "GroupRunner"):
        super().__init__(runner)
        wall = runner.wall
        runner.start_walk(wall.direction)
        self.on_the_way = wall.hold_fire        # 赶路途中喝药：本来就在走，不因此停下
        self.watch = wall.enabled and (runner.running() == wall.direction or wall.hold_position)

    def holds(self, key: str) -> bool:
        return False                    # 按着的是左右方向键

    def observe(self, frame):
        """等待的时候看一帧。返回 False 表示这一组到此为止，不必再等。"""
        wall = self.runner.wall
        check = wall.combat_frame
        if self.interrupted or (check and self.runner.clock() >= wall.next_sample and not check(frame)):
            self.interrupted = True
            return False
        if wall.observe(frame):
            self.runner.start_walk(wall.direction)
        if wall.hold_fire and not self.on_the_way:
            self.interrupted = True
            return False
        return None

    def give_way(self) -> None:
        self.runner.stop_run()

    def take_back(self) -> None:
        self.runner.start_walk(self.runner.wall.direction)


class GroupRunner:
    """一场任务用一个。`cfg` 是 `load` 读出来的配置，`capture` 返回当前画面，`keyboard` 有 down / up / tap。

    `log` 给了就把放了什么、跳过了什么写出来；不给就不写。
    """

    def __init__(self, cfg: dict, keyboard, capture: Callable[[], object], *,
                 layout: skillbar.Layout = skillbar.Layout(), log: Callable[[str], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep, potions: dict | None = None):
        self.cfg = cfg
        self.layout = layout
        self.kb = keyboard
        self.capture = capture
        self.log = log
        self.clock = clock
        self.sleep = sleep
        code = cfg.get("_class_code")
        #: 认不出是哪个角色时没有技能栏跟踪，只能放直接写键的步骤
        self.bar = BarTracker(capture, code, layout, clock=clock, sleep=sleep) if code else None
        from anna.combat.otherpage import OtherPage     # 它要用 skillpage，skillpage 又要用这个模块
        #: 临时借用另一栏。一场只有这一个，谁要用都从这里走
        self.other = OtherPage(self)
        from anna.combat.potions import Potions
        #: 自己喝药。战斗循环每一轮问一次；喝哪几种是设置里的开关
        self.potions = Potions(self, potions)
        self.groups = {name: value for name, value in cfg.items() if is_group(name, value)}
        self.loop_cfg = cfg.get("loop", {})
        self._ready_at: dict[str, float] = {}
        self._priority_at = 0.0
        #: 每次发键之前调用（任务用它检查游戏窗口还在不在前面、要不要停）
        self.before_key: Callable[[], object] | None = None
        #: 是不是正被怪连着打、放不出技能
        self.stagger = Stagger()
        self.potions.able = lambda: not self.stagger.caught(self.clock())       # 正被连击时喝不了
        if self.bar:
            self.bar.watcher = self._watch
        #: 银河的自动强普
        self.strong = Strong(self)
        self._no_break = False                  # 说过这一栏没有强制打断了
        #: 上一次放技能的时刻（`clock` 的读数）。放完有一阵在收招，走不动
        self.cast_at = float("-inf")
        #: 这一场首领的名字到脚多高（像素），副本知道的才填，上下对位用。0 是不知道
        self.boss_drop = 0
        #: 上面那个数准不准：不准时差得多才上下走
        self.boss_sure = True
        #: 首领头上没有名字和血条的副本给的：`(画面, 角色横坐标, 时刻)` → 首领在哪（有 `x`、`foot`），看不到是 None
        self.boss_eye: Callable[[object, int | None, float], object] | None = None
        #: 有自己一套走位的副本给的，`(执行器, log)` → `heading.Heading`。不给就是平常的追怪
        self.hurry: Callable[[], bool] | None = None     # 放一组的中途问一声：有更要紧的事就返回真，剩下的不放了
        self.heading: Callable | None = None
        #: 战斗期间由战斗循环放进来的 `heading.Heading`，其余时间是 None
        self.wall = None
        #: 最近一次 `run` 发出去的键
        self.sent: list[str] = []
        #: 现在按着的方向键。想往哪边走由 wall.direction 决定，这里记的是实际按着的
        self._held: str | None = None
        #: 现在按着的上下方向键（追怪用来对位）。和上面那个各管各的
        self._lean: str | None = None

    def _watch(self, frame, bright: dict, now: float) -> None:
        """每读一次技能栏，顺便看的东西。"""
        self.stagger.look(frame, bright, now)
        self.strong.look(frame, now)
        self.potions.sip(frame, bright, now)
        self.other.watch(frame, now)

    # ------------------------------------------------------------ 组和冷却
    def group(self, name: str) -> dict:
        group = self.groups.get(name)
        if not isinstance(group, dict):
            raise KeyError(f"没有这个技能组：{name}")
        return group

    def has(self, name) -> bool:
        return isinstance(self.groups.get(name), dict)

    def cooldown(self, name: str) -> float:
        try:
            return max(0.0, float(self.group(name).get("cooldown", 0.0)))
        except (TypeError, ValueError):
            return 0.0

    def is_ready(self, name: str) -> bool:
        return self.clock() >= self._ready_at.get(name, 0.0)

    def remaining(self, name: str) -> float:
        return max(0.0, self._ready_at.get(name, 0.0) - self.clock())

    def stuck_settings(self) -> dict:
        """撞墙判定的参数（loop.stuck），缺的用默认值补齐。"""
        return heading.settings(self.loop_cfg.get("stuck"))

    # ------------------------------------------------------------ 开局放的组
    def opening_name(self) -> str | None:
        """进图后自动放一次的组。没有、关掉了返回 None。

        `open_buff` 这一段是 `{"enabled": 真假, "group": "组名"}`；老配置里它同时就是那个组本身。
        指定的组不存在（被删了、改名了）时退回叫 open_buff、form 的组，组自己身上的开关也认。
        """
        section = self.cfg.get("open_buff")
        section = section if isinstance(section, dict) else {}
        if not section.get("enabled", True):
            return None
        chosen = section.get("group")
        if isinstance(chosen, str) and chosen and self.has(chosen):
            return chosen
        for name in OPENING_NAMES:
            group = self.groups.get(name)
            if isinstance(group, dict) and group.get("enabled", True):
                return name
        return None

    def run_opening(self, direction: str | None = None) -> int:
        """放一次开局的组，不管冷却。"""
        name = self.opening_name()
        if not name:
            return 0
        pressed = self.run(name, direction=direction, force=True)
        if self.bar and self.log:
            for step in steps_of(self.group(name)):
                key = step["key"]
                if key not in VK and key not in self.bar.slots:
                    self.log(f"  [开局] 技能栏未匹配「{key}」，已跳过")
        return pressed

    # ------------------------------------------------------------ 最优先的组
    def priority(self) -> dict | None:
        """`loop.priority = {"group": 组名, "interval": 2.0, "enabled": true, "mode": "ready"}`。没开或者组不存在返回 None。"""
        cfg = self.loop_cfg.get("priority")
        if not isinstance(cfg, dict) or not cfg.get("enabled", False):
            return None
        group = cfg.get("group")
        if not group or not self.has(group):
            return None
        return cfg

    def priority_interval(self) -> float:
        cfg = self.priority()
        if not cfg:
            return 0.0
        try:
            return max(0.1, float(cfg.get("interval", 2.0) or 2.0))
        except (TypeError, ValueError):
            return 2.0

    def priority_due(self) -> bool:
        """该不该放最优先的组了。`mode` 是 ready 时每次都试（技能没好自然放不出来），否则按间隔。"""
        cfg = self.priority()
        return bool(cfg and (cfg.get("mode") == "ready" or self.clock() >= self._priority_at))

    def run_priority(self, direction: str | None = None) -> int:
        cfg = self.priority()
        if not cfg:
            return 0
        pressed = self.run(cfg["group"], direction=direction, force=True)
        if pressed:
            self._priority_at = self.clock() + self.priority_interval()
        return pressed

    # ------------------------------------------------------------ 条件触发
    def triggers(self) -> list[dict]:
        """所有开着的、指向的组存在的触发规则。"""
        return [rule for rule in self.cfg.get("triggers") or []
                if isinstance(rule, dict) and rule.get("enabled", True) and self.has(rule.get("group", ""))]

    def ready_triggers(self, frame) -> list[dict]:
        """这一帧上条件成立的规则。不是战斗画面、读不到生命条时一条都不算。"""
        if not self.cfg.get("triggers"):
            return []
        if hud.hud_present(frame) < 0.08 or hud.hp_ratio(frame) <= 0:
            return []
        met = []
        for rule in self.triggers():
            try:
                if hud.trigger_met(rule, frame):
                    met.append(rule)
            except Exception:  # noqa: BLE001  一条规则写坏了不该连累别的
                continue
        return met

    def healing_triggers(self, frame) -> list[dict]:
        """这一帧上因为血量低而成立的规则。赶路途中只看这些：没有怪的时候回蓝可以等，血不能等。"""
        return [rule for rule in self.ready_triggers(frame)
                if rule["when"] in ("hp_below", "mana_or_hp_below") and hud.hp_ratio(frame) < float(rule.get("threshold", 0.5))]

    def matching_rules(self, frame, capture: Callable[[], object]):
        """依次给出条件成立的规则。调用方每放完一条，后面的规则用新截的画面再判。"""
        ready = self.ready_triggers(frame)
        rules = self.triggers()
        for index, rule in enumerate(rules):
            if rule in ready:
                yield rule
                if index + 1 < len(rules):
                    ready = self.ready_triggers(capture())

    def run_triggered(self, rule: dict, direction: str | None = None) -> int:
        group = rule.get("group", "")
        if not self.has(group):
            return 0
        return self.run(group, direction=direction)

    # ------------------------------------------------------------ 发键
    def _hold(self, key: str, seconds: float) -> bool:
        if not self.kb.down(key):
            return False
        try:
            if self.log:
                self.log(f"  [长按] {key} {seconds:g} 秒")
            end = self.clock() + seconds
            if self.before_key is None:
                self.sleep(seconds)
            else:
                while (left := end - self.clock()) > 0:
                    self.sleep(min(left, 0.12))
                    if left > 0.12:
                        self.before_key()
        finally:
            released = self.kb.up(key)
        return released

    def _press(self, step: dict, gap: float, observe=None) -> int:
        key = step["key"]
        # 直接写键的步骤不知道是哪个技能，没法看冷却，照原样直接发
        tracked = self.bar is not None and key not in VK
        resolved = self.bar.resolve(key, ready=True) if tracked else key
        if not resolved or resolved not in VK:
            return 0
        pressed = 0
        casts = presets.casts(step)
        for index in range(casts):
            if tracked and not self.bar.valid:
                break
            if self.before_key:
                self.before_key()
            duration = presets.hold_seconds(step)
            sent = self._hold(resolved, duration) if duration else self.kb.tap(resolved)
            if sent:
                self.cast_at = self.clock()
                self.sent.append(resolved)
                if tracked:
                    self.stagger.pressed(self.bar.slots[key], self.clock())
                if tracked and self.bar.slots[key] not in self.bar.guards:
                    self.bar.guards[self.bar.slots[key]] = CastGuard(self.clock())
                pressed += 1
            # 整个连按和长按都完成以后才看要不要掉头
            if observe is not None and index == casts - 1:
                self._moving_wait(gap, observe)
            else:
                self.wait(gap)
        return pressed

    def break_free(self, sure: bool = False) -> bool:
        """正被怪连着打的话，用「强制打断」挣脱。返回用了没有。正留着给五大（`reserved`）的时候不用：
        它冷却要 33 秒，拿去挣脱了，放五大时就没有那两秒无敌（用户 2026-12-27）。`sure` 是调用方已经知道动不了，不用再判断。"""
        if self.bar is None or BREAK in self.bar.reserved or not (sure or self.stagger.caught(self.clock())):
            return False
        self.stagger.tried(self.clock())
        self.bar.sample(BREAK)
        slot = self.bar.slots.get(BREAK)
        key = self.layout.key(slot[1], slot[0] == "top") if slot else ""
        if not key:
            if self.log and not self._no_break:
                self.log("  [挣脱] 被怪连着打，技能放不出来。这一栏技能栏上没有「强制打断」，只能等")
            self._no_break = True
            return False
        if not self.bar.valid or slot in self.bar.guards or not self.bar.bright.get(slot):
            return False                        # 还在冷却
        if self.before_key:
            self.before_key()
        if not self.kb.tap(key):
            return False
        self.bar.guards[slot] = CastGuard(self.clock())
        if self.log:
            self.log(f"  [挣脱] 被怪连着打，技能放不出来，用强制打断（{key}）")
        self.wait(BREAK_WAIT)
        return True

    def _moving_wait(self, seconds: float, observe) -> None:
        """等这么久，其间把画面交给 `observe` 看；它返回 False 就不等了。"""
        if self.bar and self.bar.slots:
            self.bar.wait(seconds, observe)
            return
        # 只有直接写键的组：没有技能栏要读，到了 wall 要看的时间才截图
        end = self.clock() + seconds
        while self.clock() < end:
            if self.clock() >= self.wall.next_sample:
                if observe(self.capture()) is False:
                    return
            delay = min(end, self.wall.next_sample) - self.clock()
            if delay <= 0:
                break
            self.sleep(delay)
        self.sleep(max(0, end - self.clock()))

    def wait(self, seconds: float) -> None:
        """等这么久，有技能栏要读就顺便读。"""
        if self.bar and self.bar.slots:
            self.bar.wait(seconds)
        else:
            self.sleep(seconds)

    def _direction_keys(self, wanted: str | None) -> _NoKey:
        """决定这一轮由谁按方向键。`wanted` 是调用方给的方向；组不带方向时是 None。"""
        # 战斗期间左右方向键归整场战斗。没好的组在 run 开头就返回了，
        # 所以只有真要放的原地组才会走到下面去松开行走键。
        if self.wall is not None and wanted in ("LEFT", "RIGHT"):
            return _WalkKey(self)
        if self.wall:
            self.stop_run()
        # 这个方向键已经按着的话绝对不能再按一次、松一次：会把跑步打断
        if wanted is not None and self._held != wanted:
            return _OwnKey(self, wanted)
        return _NoKey(self, wanted)

    def _run_steps(self, steps: list[dict], legacy_gap: float, hold: _NoKey) -> int:
        """按顺序放完一轮步骤，返回按下的键数。`hold.interrupted` 为真时是中途停下的。"""
        pressed = 0
        used: dict[str, int] = {}
        for step in steps:
            if self.hurry is not None and self.hurry():
                hold.interrupted = True
                return pressed
            key = step["key"]
            if self.bar and key in used and used[key] < len(self.sent):
                self.bar.allow_combo_reset(key)
            self.break_free()
            self.strong.strike()
            before = len(self.sent)
            if self.bar and key not in VK and not self.bar.resolve(key, ready=True):
                continue                # 跳过的技能也不该按方向键
            gap = max(MIN_KEY_GAP, presets.delay(self.cfg, step)) if "_seconds" in self.cfg else legacy_gap
            facing = step.get("dir") if step.get("dir") in ("UP", "DOWN") else None
            if facing and not hold.holds(facing):
                pressed += self._press_facing(step, gap, facing, hold)
                if hold.watch:
                    self.wall.reset()   # 按着上下放出去的位移不能算成往前走不动
            elif hold.watch:
                pressed += self._press(step, gap, hold.observe)
            else:
                pressed += self._press(step, gap)
            if hold.interrupted:
                return pressed
            if len(self.sent) > before:
                used[key] = len(self.sent)
            # 老配置的「按完后等」。写了 0 秒以外的值也夹到下限，免得下一个键被吃掉
            extra = 0 if "_seconds" in self.cfg else max(0.0, float(step.get("after", 0.0)))
            if extra:
                if hold.watch:
                    self._moving_wait(max(MIN_KEY_GAP, extra), hold.observe)
                    if hold.interrupted:
                        return pressed
                else:
                    self.sleep(max(MIN_KEY_GAP, extra))
        return pressed

    def _press_facing(self, step: dict, gap: float, facing: str, hold: _NoKey) -> int:
        """按住上或下放这一步。之前让出原来的方向键，之后恢复。"""
        hold.give_way()
        if self.before_key:
            self.before_key()
        self.kb.down(facing)
        self.sleep(0.03)
        try:
            return self._press(step, gap)
        finally:
            self.kb.up(facing)
            hold.take_back()

    def run(self, name: str, direction: str | None = None, force: bool = False) -> int:
        """放一个技能组，返回按下的键数。冷却没好就不放（返回 0）；`force` 为真时不管冷却。"""
        self.sent = []
        self.strong.strike()                    # 技能全在冷却时也要打：下面没有要放的就直接回去了
        if not self.other.recover():            # 技能栏还停在另一栏：按出去的会是别的东西
            return 0
        if not force and not self.is_ready(name):
            if self.log:
                self.log(f"    [cd] {name} 还要 {self.remaining(name):.1f}s")
            return 0
        group = self.group(name)
        steps = steps_of(group)
        if not steps:
            return 0
        if self.bar and not any(step["key"] in VK or self.bar.resolve(step["key"], ready=True) for step in steps):
            return 0
        legacy_gap = max(MIN_KEY_GAP, float(group.get("gap", 0.16)))
        repeat = max(1, int(group.get("repeat", 1)))
        wanted = direction if group.get("hold_dir") and direction in DIR_KEYS else None
        pressed = 0
        for _ in range(repeat):
            hold = self._direction_keys(wanted)
            try:
                pressed += self._run_steps(steps, legacy_gap, hold)
            finally:
                hold.release()
            if hold.interrupted:
                if pressed and self.log and self.wall and self.wall.hold_fire:
                    self.log(f"  [技能] {name}  {' → '.join(self.sent)}（要先走位，剩下的走完再放）")
                return pressed          # 中途停下：不进冷却，剩下的重复次数也不放了
        if pressed and self.log:
            self.log(f"  [技能] {name}  {' → '.join(self.sent)}")
        cooldown = self.cooldown(name)
        if pressed and cooldown > 0:
            self._ready_at[name] = self.clock() + cooldown
        return pressed

    def used_steps(self) -> set[str]:
        """这个副本的释放策略里用得到的全部技能。"""
        priority = self.priority() or {}
        names = {self.opening_name(), priority.get("group"), *(rule.get("group") for rule in self.triggers()), *(self.loop_cfg.get("attack_cycle") or [])}
        return {step["key"] for name in names if name and self.has(name) for step in steps_of(self.group(name))}

    def idle_keys(self) -> list[str]:
        """整场都亮着、释放策略里又没有哪个组用到的技能，绑的是哪些键。宠物、药水、装备技能不算。"""
        if self.bar is None:
            return []
        steps = self.used_steps()
        used = {self.bar.slots.get(key) for key in steps} | {self.bar.slots[key] for key in self.bar.reserved if key in self.bar.slots}
        keys = []
        for name, slot in sorted(self.bar.slots.items(), key=lambda item: (item[1][0] != "top", item[1][1])):
            lit, total = self.bar.lit.get(slot, (0, 0))
            key = self.layout.key(slot[1], slot[0] == "top")
            if name not in COMMON and slot not in used and key and key not in steps and key not in keys and total >= IDLE_READS and lit >= IDLE_LIT * total:
                keys.append(key)
        return keys

    # ------------------------------------------------------------ 走和停
    def start_walk(self, direction: str) -> bool:
        """按住方向键往这边走（不双击，是走不是跑：边靠近边放技能比一路冲过去更容易清场）。`wall.sprint` 为真时才跑。"""
        if direction not in DIR_KEYS:
            return False
        if self.wall and self.wall.hold_position:
            return False
        if self._held == direction:
            return True
        self.stop_walk()
        if self.wall and getattr(self.wall, "sprint", False):
            self._first_tap(direction)
        if not self.kb.down(direction):
            return False
        self._held = direction
        if self.wall and direction in ("LEFT", "RIGHT"):
            self.wall.resume()
        self.sleep(0.05)
        return True

    def _first_tap(self, key: str) -> None:
        """双击的第一下。接着按住第二下就是跑。"""
        self.kb.down(key)
        self.sleep(RUN_TAP)
        self.kb.up(key)
        self.sleep(RUN_GAP)

    def lean(self, key: str | None, run: bool = False) -> None:
        """按住上或下，直到换一个或者给 None 松开。按着的时候不要放技能：有的技能带上下是另一种形态。

        `run` 是跑着去：快速点一下再按住（用户 2026-12-24：双击方向键，第二下按住）。只用在上下，左右照旧是走：左右跑起来会
        冲过头，放技能时也会断。
        """
        if key == self._lean:
            return
        if self._lean:
            self.kb.up(self._lean)
            self._lean = None
        if key:
            if self.before_key:
                self.before_key()
            if run:
                self._first_tap(key)
            if self.kb.down(key):
                self._lean = key

    def stop_run(self) -> None:
        """松开按着的所有方向键。"""
        self.lean(None)
        self.stop_walk()

    def stop_walk(self) -> None:
        """只松开左右（`start_walk` 按下的那个），上下不动。"""
        if self._held:
            self.kb.up(self._held)
            self._held = None
        if self.wall:
            self.wall.pause()

    def leaning(self) -> str | None:
        """现在按着上还是下，没按是 None。"""
        return self._lean

    def running(self) -> str | None:
        """现在按着的方向键，没按是 None。"""
        return self._held
