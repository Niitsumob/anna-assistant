"""技能组执行器：读 `skills/<角色名>.json`，按配置好的键序列出招。

设计（用户 2026-12-08 的提议）：
  技能编排交给游戏里的预设，机器人只负责「照着一串键按下去」。

关键规则（用户确认）：
  1. **所有技能都必须按住 ←/→ 方向键释放**，否则朝向不对。
  2. 有些技能按住 ↓ 释放会有**形态差异**（例如 ↓G）。
  3. 有些技能有前摇，按键之间要留够间隔（R、6 后面的技能）。

所以每个步骤支持三种写法：
    "A"                                普通按一下
    {"key": "G", "dir": "DOWN"}        按住 DOWN 再按 G
    {"key": "R", "after": 0.35}        按完后多等 0.35 秒（前摇）

组级别的 `hold_dir: true` 表示整组都按住「前进」方向键
（方向由调用方传进来，通常是「前进」标识判出来的 left/right）。

用法：
    from skill_groups import GroupRunner, load_config
    g = GroupRunner(ctrl, load_config(path), skillbar_provider=capture_frame)
    g.run("form")
    g.run("move", direction="RIGHT")
    g.run("damage", direction="RIGHT")
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import keys as KB
import skill_presets as presets
from role_skills import CLASS_BY_NAME, usable_icons, CURRENT_PET, PETS

CONFIG: Path | None = None

# 键名统一走 keys.py 的表（那边带扫描码）
VK = KB.VK
normalize_key = KB.normalize_key

DIR_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")

# 「开局 BUFF 组」的组名。老配置里叫 form，新配置叫 open_buff，两个都认。
# 进副本后**只释放一次**（封印者这个角色就是按一下 A：上 BUFF + 刷新冷却）。
#
# 2026-12-12 用户要求「进图后放哪个组」可自定义（万一有人不想放这个 buff、
# 想放别的技能），配置从「只有一个开关」变成：
#     "open_buff": {"enabled": true, "group": "damage"}
# 老配置（只有 enabled、或者 open_buff 本身就是那个组）继续按 open_buff/form 处理。
OPEN_BUFF_ALIASES = ("open_buff", "form")

#: 游戏按键识别的**物理下限**（秒）。封印者用 DirectInput + 扫描码，
#: 按下时长低于 ~30ms 会被直接吃掉（`poc/poc.md` 3.3 实测：0ms/10ms 无效，30ms 起有效）。
#: 所有「间隔/等待」在运行时都会夹到不小于这个值 —— 用户 2026-12-12：
#: 这个数不能让用户改，配置里写小了会莫名其妙漏键。
MIN_KEY_GAP = 0.03


def load_config(path: Path | None = None, *, dungeon="wavegate") -> dict:
    """读配置。

    `path` 传 None 时用**模块级 CONFIG**（每次调用才查，不是默认参数绑定死）——
    这样 `farm_rotate` 可以在运行时把 CONFIG 指到「当前角色的技能组文件」。
    """
    p = Path(path) if path else CONFIG
    if p is None or not p.is_file():
        return {}
    cfg = presets.unpack(json.loads(p.read_text(encoding="utf-8")), dungeon)
    cfg["_class_code"] = CLASS_BY_NAME.get(p.stem, "")
    return cfg


def _is_group(name: str, v) -> bool:
    """判断某个顶层键是不是技能组。

    以 `_` 开头的是说明字段（`_说明` / `_字段` / `_规则`），必须跳过——
    否则 `_字段` 里那个 `"steps": "步骤列表..."` 会被当成按键序列，
    然后拿去遍历字符串的每个字符。
    """
    if name.startswith("_"):
        return False
    if not isinstance(v, dict):
        return False
    steps = v.get("steps")
    if isinstance(steps, list):
        return True
    keys = v.get("keys")
    return isinstance(keys, list)


def _steps(g: dict) -> list[dict]:
    """把组配置统一成 step 列表。"""
    raw = g.get("steps")
    if not isinstance(raw, list):
        raw = [{"key": k} for k in (g.get("keys") or [])
               if isinstance(k, str)]
    out = []
    for s in raw:
        if isinstance(s, str):
            out.append({"key": s})
        elif isinstance(s, dict) and isinstance(s.get("key"), str):
            out.append(dict(s))
    return out


class CastGuard:
    """连按步骤只登记一次。短暂的暗→亮可能是追加窗口，不能当作冷却完成。"""
    def __init__(self, now):
        self.start = now
        self.dark_since = None
        self.cooling = False
        self.saw_dark = False
        self.bright_since = None

    def recovered(self, now, bright):
        if not bright:
            self.saw_dark = True
            self.bright_since = None
            if self.dark_since is None:
                self.dark_since = now
            if now - self.dark_since >= 0.35:
                self.cooling = True
            return False
        self.dark_since = None
        if self.bright_since is None:
            self.bright_since = now
        if now - self.bright_since < 0.04:
            return False
        # 短暂变亮可能是追击窗口。长时间稳定亮起时允许从漏采样中恢复。
        return ((self.cooling and now - self.start >= 0.75)
                or now - self.bright_since >= 5.0  # 采样漏过完整冷却时避免永久锁死
                or (not self.saw_dark and now - self.bright_since >= 1.0))


class SkillBar:
    """每场战斗复用位置和基准亮度。用发键间隔采样，不与主循环争抢截图。"""
    PERIOD = 0.05

    def __init__(self, provider, code):
        self.provider = provider
        self.code = code
        self.slots = {}
        self.base = {}
        self.bright = {}
        self.guards = {}
        self.sample_at = self.scan_at = 0.0
        self.valid = False

    def sample(self, key=None, require_hud=True):
        import skill_recognizer as sr
        import cv2
        from hud_probe import hud_present
        now = time.monotonic()
        scan = key is not None and key not in self.slots and now >= self.scan_at
        checking_echo = self.code == "KNIVES" and key == sr.ECHO
        if now < self.sample_at and not scan and not checking_echo:
            return
        self.sample_at = now + self.PERIOD
        self.valid = False
        try:
            frame = self.provider()
        except Exception:
            return
        if frame is None or (require_hud and hud_present(frame) < 0.08):
            return
        if frame.shape[:2] != (720, 1280):
            frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
        values = sr.measure_baseline(frame)
        if scan:
            self.scan_at = now + 2
            bar = sr.recognize_bar(frame, class_code=self.code)
            # 同名只取最可信的格子。冷却时的空匹配不覆盖本场已知位置。
            found = {}
            for row in ("top", "bottom"):
                for item in bar[row]:
                    name = item["name"]
                    if name and item["score"] > found.get(name, (0,))[0]:
                        found[name] = (item["score"], (row, item["col"]))
            # 每场重新定位。旧预设优先用同名图标，缺失时共用当前宠物的格子和冷却。
            pet_slots = sorted((v for k, v in found.items() if k in PETS and v[0] >= .60),
                               reverse=True)
            occupied = set(self.slots.values())
            for name, (score, slot) in found.items():
                if name in self.slots or slot in occupied or score < 0.60:
                    continue
                self.slots[name] = slot
                self.base[slot] = max(1, values[slot[0]][slot[1]])
            if pet_slots and CURRENT_PET not in self.slots:
                slot = pet_slots[0][1]
                if any(self.slots.get(k) == slot for k in PETS):
                    self.slots[CURRENT_PET] = slot
                    for alias in PETS:
                        self.slots.setdefault(alias, slot)
        for slot, baseline in self.base.items():
            row, col = slot
            if self.code == "KNIVES" and slot == self.slots.get(sr.ECHO):
                # 灰色特殊技也可定位。亮度基准不能区分联动和普通图标。
                bright = sr.echo_ready(sr.crop_slot(frame, col, row == "top"))
            else:
                bright = values[row][col] >= baseline * 0.70
            self.bright[slot] = bright
            guard = self.guards.get(slot)
            if guard and guard.recovered(now, bright):
                del self.guards[slot]
        self.valid = True
        return frame

    def allow_combo_reset(self, key):
        """只在同组已成功按过其他键后调用。重置技能可能提前结束冷却。"""
        slot = self.slots.get(key)
        guard = self.guards.get(slot)
        if not guard or not guard.saw_dark:
            return
        end = time.monotonic() + 0.16
        while self.valid and self.guards.get(slot) is guard:
            if guard.bright_since is not None and time.monotonic() - guard.bright_since >= 0.04:
                del self.guards[slot]
                return
            if time.monotonic() >= end:
                return
            self.wait(0.06)

    def resolve(self, key, ready=False):
        import skill_recognizer as sr
        self.sample(key, require_hud=ready)
        slot = self.slots.get(key)
        if not self.valid or not slot:
            return None
        if ready and (slot in self.guards or not self.bright.get(slot)):
            return None
        return sr.slot_key(slot[1], slot[0] == "top") or None

    def wait(self, seconds, observe=None):
        end = time.monotonic() + seconds
        while True:
            now = time.monotonic()
            if end - now <= 0.02 or self.sample_at >= end - 0.015:
                time.sleep(max(0, end - now))
                return
            if self.sample_at > now:
                time.sleep(self.sample_at - now)
            frame = self.sample()
            if observe is not None and frame is not None:
                observe(frame)


class GroupRunner:
    """按配置执行技能组，并追踪每个组的冷却。"""

    def __init__(self, ctrl, config: dict | None = None, verbose: bool = False,
                 skillbar_provider=None):
        self.ctrl = ctrl
        self.cfg = config if config is not None else load_config()
        self.verbose = verbose
        #: 返回当前帧的函数（numpy BGR）。给了就能按**技能名**找格子、
        #: 再读用户标定的键（`poc/skillbar.json`）。不给则退回旧的按键直发。
        code = self.cfg.get("_class_code")
        self.bar = SkillBar(skillbar_provider, code) if skillbar_provider and code else None
        self.groups = {k: v for k, v in self.cfg.items() if _is_group(k, v)}
        self.loop_cfg = self.cfg.get("loop", {})
        # 每个组下一次可用的时间戳（time.monotonic）
        self._ready_at: dict[str, float] = {}
        self.before_key = None
        self.wall = None
        self.sent = []
        self._priority_at: float = 0.0
        self._dir_held: str | None = None

    # ------------------------------------------------------------ 基础

    def group(self, name: str) -> dict:
        g = self.groups.get(name)
        if not isinstance(g, dict):
            raise KeyError(f"没有这个技能组：{name}")
        return g

    def has(self, name: str) -> bool:
        return isinstance(self.groups.get(name), dict)

    def cooldown(self, name: str) -> float:
        try:
            return max(0.0, float(self.group(name).get("cooldown", 0.0)))
        except (TypeError, ValueError):
            return 0.0

    def is_ready(self, name: str) -> bool:
        return time.monotonic() >= self._ready_at.get(name, 0.0)

    def remaining(self, name: str) -> float:
        return max(0.0, self._ready_at.get(name, 0.0) - time.monotonic())

    def ready_groups(self, names) -> list[str]:
        return [n for n in names if self.has(n) and self.is_ready(n)]

    # ------------------------------------------------------------ 开局 BUFF

    def open_buff_section(self) -> dict:
        """`cfg["open_buff"]` 这一段配置：`{"enabled": bool, "group": "组名"}`。

        老配置里这一段**同时就是那个技能组本身**（带 steps/gap/note），
        所以这里只是只读地拿出来，别替换它 —— 否则按键序列就没了。
        """
        raw = self.cfg.get("open_buff")
        return raw if isinstance(raw, dict) else {}

    def open_buff_name(self) -> str | None:
        """进图后自动释放的组名；没有配置、被关掉、或者一个组都没有就返回 None。

        顺序（2026-12-12 起可自定义）：
          1. `cfg["open_buff"]["enabled"]` 是 false  → 不自动释放
          2. `cfg["open_buff"]["group"]` 且这个组真实存在 → 就用它
          3. 没写 group（老配置）/ 那个组被删了或改名了 → 退回 open_buff，再退到别名 form
        """
        sec = self.open_buff_section()
        if sec and not sec.get("enabled", True):
            return None
        chosen = sec.get("group")
        if isinstance(chosen, str) and chosen and self.has(chosen):
            return chosen
        # 兜底：open_buff / form 这两个老名字。组自己身上的 enabled 也还认
        # （2026-12-11 的老配置把开关记在组里，不能让它们突然开始乱放）。
        for name in OPEN_BUFF_ALIASES:
            g = self.groups.get(name)
            if isinstance(g, dict) and g.get("enabled", True):
                return name
        return None

    def has_open_buff(self) -> bool:
        return self.open_buff_name() is not None

    def run_open_buff(self, direction: str | None = None) -> int:
        """进副本后释放一次开局 BUFF 组（无视冷却）。"""
        name = self.open_buff_name()
        if not name:
            return 0
        result = self.run(name, direction=direction, force=True)
        if self.bar and self.verbose:
            for step in _steps(self.group(name)):
                key = step["key"]
                if key not in VK and key not in self.bar.slots:
                    print(f"  [开局] 技能栏未匹配「{key}」，已跳过", flush=True)
        return result

    @property
    def group_gap(self) -> float:
        """技能组与技能组之间的间隔秒数（loop.group_gap）。

        下限写死 MIN_KEY_GAP：低于 30ms 游戏识别不到（DirectInput + 扫描码）。
        """
        try:
            return max(MIN_KEY_GAP, float(self.loop_cfg.get("group_gap", 0.0) or 0.0))
        except (TypeError, ValueError):
            return MIN_KEY_GAP

    def stuck_config(self) -> dict:
        """卡墙检测参数（loop.stuck），缺的字段用默认值补齐。"""
        import stuck_detect
        return stuck_detect.config(self.loop_cfg.get("stuck"))

    # ------------------------------------------------------------ 最高优先级

    def priority(self) -> dict | None:
        """最高优先级可按就绪或固定间隔检查。

        `loop.priority = {"group": "move1", "interval": 2.0, "enabled": true}`
        没有 mode 的旧配置沿用定时模式。
        """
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
        cfg = self.priority()
        return bool(cfg and (cfg.get("mode") == "ready" or time.monotonic() >= self._priority_at))

    def run_priority(self, direction: str | None = None) -> int:
        cfg = self.priority()
        if not cfg:
            return 0
        pressed = self.run(cfg["group"], direction=direction, force=True)
        if pressed:
            self._priority_at = time.monotonic() + self.priority_interval()
        return pressed

    def triggers(self) -> list[dict]:
        """所有启用中的条件触发规则。"""
        out = []
        for rule in self.cfg.get("triggers") or []:
            if isinstance(rule, dict) and rule.get("enabled", True) \
                    and self.has(rule.get("group", "")):
                out.append(rule)
        return out

    def ready_triggers(self, frame) -> list[dict]:
        """每个组间边界用当前画面判定，技能就绪由技能栏控制。"""
        if not self.cfg.get("triggers"):
            return []
        import hud_probe as hud

        if frame is None or hud.hud_present(frame) < 0.08 or hud.hp_ratio(frame) <= 0:
            return []
        out = []
        for rule in self.triggers():
            try:
                if hud.evaluate(rule, frame):
                    out.append(rule)
            except Exception:  # noqa: BLE001
                continue
        return out

    def matching_rules(self, frame, capture):
        """执行一条规则后，后续规则用新画面判定。"""
        ready = self.ready_triggers(frame)
        rules = self.triggers()
        for index, rule in enumerate(rules):
            if rule in ready:
                yield rule
                if index + 1 < len(rules):
                    ready = self.ready_triggers(capture())

    def run_triggered(self, rule: dict, direction: str | None = None) -> int:
        """释放一条触发规则指向的技能组。"""
        group = rule.get("group", "")
        if not self.has(group):
            return 0
        return self.run(group, direction=direction)

    # ------------------------------------------------------------ 按技能名解析

    def resolve_key(self, step_key):
        if step_key in VK:
            return step_key
        return self.bar.resolve(step_key) if self.bar and step_key else None

    def _hold(self, key, seconds):
        if not KB.down(key):
            return False
        try:
            if self.verbose:
                print(f"  [长按] {key} {seconds:g} 秒", flush=True)
            end = time.monotonic() + seconds
            if self.before_key is None:
                time.sleep(seconds)
            else:
                while (left := end - time.monotonic()) > 0:
                    time.sleep(min(left, 0.12))
                    if left > 0.12:
                        self.before_key()
        finally:
            released = KB.up(key)
        return released

    def _press(self, step, gap, observe=None):
        key = step["key"]
        # 旧式纯按键没有图标身份，保持原有直发方式。
        tracked = self.bar is not None and key not in VK
        resolved = self.bar.resolve(key, ready=True) if tracked else self.resolve_key(key)
        if not resolved or resolved not in VK:
            return 0
        pressed = 0
        casts = presets.casts(step)
        for i in range(casts):
            if tracked and not self.bar.valid:
                break
            if self.before_key:
                self.before_key()
            duration = presets.hold_seconds(step)
            sent = self._hold(resolved, duration) if duration else KB.tap(resolved)
            if sent:
                self.sent.append(resolved)
                if tracked and self.bar.slots[key] not in self.bar.guards:
                    self.bar.guards[self.bar.slots[key]] = CastGuard(time.monotonic())
                pressed += 1
            # 整个连按和长按完成后才允许变更方向。
            if observe is not None and i == casts - 1:
                self._moving_wait(gap, observe)
            else:
                self.wait(gap)
        return pressed

    def _moving_wait(self, seconds, observe):
        if self.bar and self.bar.slots:
            self.bar.wait(seconds, observe)
            return
        # 纯键位旧组没有技能栏采样，仅到检测时间才截图。
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if time.monotonic() >= self.wall.next_sample:
                frame = self.ctrl.post_screencap().wait().get()
                observe(frame)
            delay = min(end, self.wall.next_sample) - time.monotonic()
            if delay <= 0:
                break
            time.sleep(delay)
        time.sleep(max(0, end - time.monotonic()))

    # ------------------------------------------------------------ 执行

    def wait(self, seconds):
        if self.bar and self.bar.slots:
            self.bar.wait(seconds)
        else:
            time.sleep(seconds)

    def run(self, name: str, direction: str | None = None,
            force: bool = False) -> int:
        """执行一个技能组，返回按下的键数。

        默认会检查冷却：没到时间就直接跳过（返回 0）。
        force=True 可以无视冷却（用于 form 这类一次性流程）。
        """
        self.sent = []
        if not force and not self.is_ready(name):
            if self.verbose:
                print(f"    [cd] {name} 还要 {self.remaining(name):.1f}s",
                      flush=True)
            return 0

        g = self.group(name)
        steps = _steps(g)
        if not steps:
            return 0
        if self.bar and not any(st["key"] in VK or self.bar.resolve(st["key"], ready=True)
                                for st in steps):
            return 0
        legacy_gap = max(MIN_KEY_GAP, float(g.get("gap", 0.16)))
        repeat = max(1, int(g.get("repeat", 1)))
        base_dir = None
        if g.get("hold_dir") and direction in DIR_KEYS:
            base_dir = direction

        pressed = 0
        for _ in range(repeat):
            # 战斗期间横向键由整场战斗持有。冷却/无可用技能已在上方返回，
            # 只有真正要执行的原地组才需要松开行走键。
            walking = self.wall is not None and base_dir in ("LEFT", "RIGHT")
            if walking:
                base_dir = self.wall.direction
                self.start_walk(base_dir)
            elif self.wall:
                self.stop_run()
            dir_held = base_dir
            # **关键**：如果这个方向键已经被 start_run() 按住了，
            # 这里就绝对不能再 press/release —— 否则会把跑步状态打断，
            # 角色停下来，技能全部原地放（2026-12-08 实测踩过）。
            own_key = not walking and dir_held is not None and self._dir_held != dir_held

            def check_turn(frame):
                nonlocal dir_held
                if self.wall.observe(frame):
                    dir_held = self.wall.direction
                    self.start_walk(dir_held)

            watch = walking and self.wall.cfg["enabled"] and self.running() == dir_held
            if own_key:
                KB.down(dir_held)
                time.sleep(0.03)
            try:
                used = {}
                for st in steps:
                    key = st["key"]
                    if self.bar and key in used and used[key] < len(self.sent):
                        self.bar.allow_combo_reset(key)
                    before = len(self.sent)
                    if self.bar and key not in VK and not self.bar.resolve(key, ready=True):
                        continue  # 跳过的技能也不应按方向键
                    gap = (max(MIN_KEY_GAP, presets.delay(self.cfg, st))
                           if "_seconds" in self.cfg else legacy_gap)
                    step_dir = st.get("dir") if st.get("dir") in ("UP", "DOWN") else None
                    if step_dir in DIR_KEYS and step_dir != dir_held:
                        if walking:
                            self.stop_run()
                        elif own_key:
                            KB.up(dir_held)
                        if self.before_key:
                            self.before_key()
                        KB.down(step_dir)
                        time.sleep(0.03)
                        try:
                            pressed += self._press(st, gap)
                        finally:
                            KB.up(step_dir)
                            if walking:
                                self.start_walk(dir_held)
                            elif own_key:
                                KB.down(dir_held)
                                time.sleep(0.03)
                        if watch:
                            self.wall.reset()  # 指定方向的位移不能算作当前方向受阻
                    elif watch and step_dir not in DIR_KEYS:
                        pressed += self._press(st, gap, check_turn)
                    else:
                        pressed += self._press(st, gap)
                    if len(self.sent) > before:
                        used[key] = len(self.sent)
                    # 「按完后等」也夹到物理下限，免得配了 0 秒导致下一个键被吃掉
                    extra = 0 if "_seconds" in self.cfg else max(0.0, float(st.get("after", 0.0)))
                    if extra:
                        if watch:
                            self._moving_wait(max(MIN_KEY_GAP, extra), check_turn)
                        else:
                            time.sleep(max(MIN_KEY_GAP, extra))
            finally:
                if own_key:
                    KB.up(dir_held)

        if pressed and self.verbose:
            print(f"  [技能] {name}  {' → '.join(self.sent)}", flush=True)
        cd = self.cooldown(name)
        if pressed and cd > 0:
            self._ready_at[name] = time.monotonic() + cd
        return pressed

    def run_sequence(self, names, direction: str | None = None,
                     force: bool = False) -> int:
        """按顺序释放多个技能组，组与组之间停 `loop.group_gap` 秒。

        组间间隔是 2026-12-09 新加的：之前 attack_cycle 是一组接一组硬连着，
        有些技能后摇没走完就按下去了，游戏会吃掉输入。
        只有**真的按下过键**的组才计间隔 —— 因为冷却没好被跳过是瞬时的，
        再等一下就纯属浪费时间。
        """
        seq = [n for n in names if self.has(n)]
        gap = self.group_gap
        total = 0
        for i, name in enumerate(seq):
            pressed = self.run(name, direction=direction, force=force)
            total += pressed
            if gap > 0 and pressed and i < len(seq) - 1:
                time.sleep(gap)
        return total

    # ------------------------------------------------------------ 跑步

    def start_run(self, direction: str, tap_gap: float = 0.07) -> bool:
        """双击方向键进入跑步，并保持按住。

        用户实测：双击方向键角色会跑起来。跑步比走路快很多，
        是刷图的主要移动手段，不用等位移技能冷却。
        """
        if direction not in DIR_KEYS:
            return False
        vk = VK[direction]
        if self._dir_held == direction:
            # 已经在按这个方向了，不要松开重按（会把跑步状态打断）
            return True
        self.stop_run()
        KB.tap(direction)
        time.sleep(tap_gap)
        KB.tap(direction)
        time.sleep(0.05)
        KB.down(direction)
        self._dir_held = direction
        return True

    def start_walk(self, direction: str) -> bool:
        """按住方向键但**不**双击，角色是走路而不是跑步。

        走路比跑慢，但配合技能可以在靠近怪的同时把它们打掉，
        比「一路狂奔过去」更容易清场。
        """
        if direction not in DIR_KEYS:
            return False
        if self._dir_held == direction:
            return True
        self.stop_run()
        if not KB.down(direction):
            return False
        self._dir_held = direction
        if self.wall and direction in ("LEFT", "RIGHT"):
            self.wall.resume()
        time.sleep(0.05)
        return True

    def stop_run(self):
        if self._dir_held:
            KB.up(self._dir_held)
            self._dir_held = None
        if self.wall:
            self.wall.pause()

    def running(self) -> str | None:
        return self._dir_held

    # ------------------------------------------------------------ 循环

    def attack_cycle(self, direction: str | None = None,
                     include_escape: bool = False) -> int:
        seq = list(self.loop_cfg.get("attack_cycle") or [])
        if include_escape and self.has("escape"):
            seq.append("escape")
        return self.run_sequence(seq, direction=direction)

    def best_move_group(self) -> str | None:
        """挑一个当前可用的位移组。都不可用就返回 None。"""
        names = self.loop_cfg.get("move_cycle") or [
            n for n in self.groups if n.startswith("move")
        ]
        ready = self.ready_groups(names)
        return ready[0] if ready else None

    def describe(self) -> str:
        lines = []
        for name, g in self.groups.items():
            if not isinstance(g, dict):
                continue
            keys = [s["key"] if isinstance(s, dict) else s for s in _steps(g)]
            lines.append(f"  {name:8} {'-'.join(keys):28} "
                         f"gap={g.get('gap')} cd={g.get('cooldown', 0)} "
                         f"hold_dir={g.get('hold_dir', False)} "
                         f"// {g.get('note', '')}")
        return "\n".join(lines)


def validate(path: Path | None = None) -> list[str]:
    problems = []
    cfg = load_config(path)
    valid = usable_icons(cfg.get("_class_code", ""))
    groups = {k: v for k, v in cfg.items() if _is_group(k, v)}
    for name, g in groups.items():
        for st in _steps(g):
            if st["key"] not in valid and KB.normalize_key(st["key"]) is None:
                problems.append(f"{name}: 未知键 {st['key']}")
            if st.get("dir") and st["dir"] not in DIR_KEYS:
                problems.append(f"{name}: 未知方向 {st['dir']}")
        try:
            float(g.get("gap", 0))
        except (TypeError, ValueError):
            problems.append(f"{name}: gap 不是数字")
    loop = cfg.get("loop", {})
    for key in ("attack_cycle", "move_cycle"):
        for n in loop.get(key, []) or []:
            if n not in groups:
                problems.append(f"loop.{key} 引用了不存在的组 {n}")
    for i, rule in enumerate(cfg.get("triggers") or [], 1):
        if not isinstance(rule, dict):
            problems.append(f"triggers 第 {i} 条不是对象")
            continue
        g = rule.get("group")
        if g not in groups:
            problems.append(f"triggers 第 {i} 条引用了不存在的组 {g}")
        if rule.get("when") not in ("mana_below", "hp_below", "mana_or_hp_below"):
            problems.append(f"triggers 第 {i} 条的条件类型不认识：{rule.get('when')}")
    prio = loop.get("priority")
    if isinstance(prio, dict) and prio.get("enabled"):
        if prio.get("group") not in groups:
            problems.append(f"loop.priority 引用了不存在的组 {prio.get('group')}")
        try:
            float(prio.get("interval", 2.0))
        except (TypeError, ValueError):
            problems.append("loop.priority.interval 不是数字")
    try:
        float(loop.get("group_gap", 0) or 0)
    except (TypeError, ValueError):
        problems.append("loop.group_gap 不是数字")
    return problems


if __name__ == "__main__":
    import sys

    import argparse

    parser = argparse.ArgumentParser(description="校验指定角色的技能组")
    parser.add_argument("character", choices=list(CLASS_BY_NAME))
    CONFIG = Path(__file__).resolve().parent / "skills" / f"{parser.parse_args().character}.json"
    if not CONFIG.is_file():
        parser.error(f"没有角色配置 {CONFIG.name}")
    probs = validate()
    if probs:
        print("配置有问题：")
        for p in probs:
            print("  -", p)
        sys.exit(1)
    cfg = load_config()
    print("技能组：")
    for name, g in cfg.items():
        if not _is_group(name, g):
            continue
        steps = _steps(g)
        desc = "  ".join(
            (f"[{s.get('dir')}]+{s['key']}" if s.get("dir") else s["key"])
            for s in steps
        )
        print(f"  {name:8} {desc:40} // {g.get('note', '')}")
    print(f"\n输出循环：{cfg.get('loop', {}).get('attack_cycle')}")
    print("配置校验通过")
