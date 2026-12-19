"""副本刷图（M3）：进本 → 刷图 → 退出。

流程（按用户 2026-12-08 的说明）：

    城镇 → 右下角「剧本快速入口」打开整合入场系统
        → 收藏夹1 第二排第一个「操作：逆战波动」（波动门）
        → F5 打开选图界面
        → 点「开始战斗 F5」
        → 加载 → 副本内
        → 边打边按「前进」标识的方向推进
        → 清完 → 结算 → 回城

关键实测（全部来自本机）：

  1. **「前进」是闪烁的**，单帧抓不到，必须连拍几帧取最大值。
     它出现在屏幕左侧 (70~130, 350~390) 或右侧对称位置。
     右半屏有个常驻的青色 HUD 元素（面积恒为 335），
     所以要用「面积 + 相对大小」判断，不能只看有没有。
  2. **技能分两套**：
     - 技能栏（下排）：SPACE / A / S / D / F / G / V / 5 / 6
     - 快捷链（上排）：Q / W / E / R / T
     两套都能用，一起轮转输出更高。
  3. **5 是「超能爆发」**：开了会持续掉血，自动刷图**不开**，提升容错。
  4. **C 是「强制打断」**：被怪打中会进入无法操作的硬直，按 C 能强行脱出。
     这是保命键，必须周期性补按。
  5. 普通攻击是 Z、跳跃是 X，刷图不用。
  6. 每个技能键都要**配合方向键**来调整朝向和位移方向。

跑法：
    python poc\\dungeon_farm.py --once      # 刷一趟
    python poc\\dungeon_farm.py --runs 3    # 刷三趟
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
from capture_recovery import CaptureWatch
import dungeon_death  # noqa: E402
import dungeon_gate as gate  # noqa: E402
import entry_ui  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import m0_lib as L  # noqa: E402
import scene  # noqa: E402
import ui_coords  # noqa: E402
import ui_state  # noqa: E402
from dungeon_nav import detect_advance_multi, is_area_break, sample  # noqa: E402
from skill_groups import GroupRunner, load_config, _steps  # noqa: E402
from hud_probe import hud_present, hp_ratio  # noqa: E402
from stuck_detect import scene_diff as _scene_diff, WallTurn  # noqa: E402

OUT = L.OUT_DIR / "m3" / "farm"
SHOTS = OUT

# ---- 城镇 HUD
HUD_ENTRY = (1200, 655)          # 剧本快速入口

#: 判定「真的进本了」的 HUD 门槛。**别调太低**：结算界面底部也画技能栏，
#: 加载/入场动画时 HUD 就已经能到 0.15~0.4（2026-12-13 用户观察到 BUFF 不触发，
#: 就是这个窗口里按的键被游戏吃掉了）。副本内实测 0.31~0.53。
HUD_ENTER_MIN = 0.15

#: HUD 出现后再等多久，让入场动画走完（之后按键才有效）。
#: 2026-12-13 加；太短会把 C→A 发在动画里（C 生效、A 被吃 → BUFF 没开）。
ANIM_WAIT = 4.0  # 首次连续看到血条后，给入场动画留出可操作前的等待时间

# ---- 整合入场系统
FAV_1 = (142, 127)               # 收藏夹1
WAVEGATE_TILE = (383, 455)       # 操作：逆战波动（收藏夹1 第二排第一个）
VK_F5 = 0x74

# ---- 波动门选图界面
START_BATTLE = (920, 424)        # 开始战斗 F5

# ---- 战斗键位
#
# 2026-12-08 从技能栏高清截图逐格读出（技能图标左上角的小字就是按键）：
#   下排（主技能栏）：SPACE / A / S / D / F / C / V / 5 / 6 / (空) / NUMLOCK / NUM
#   上排（快捷链）  ：Q / W / E / R / T / …（另有一套，也能出伤害）
#
# 重要约定（用户确认）：
#   **5 = 超能爆发**，开了会持续掉血 —— 自动刷图不开，用来提升容错。
#   **C = 强制打断**，被怪打中进入硬直时按它可以强行脱出，是保命键。
#   Z = 普通攻击，X = 跳跃，刷图都不用。
VK = {
    # 主技能栏
    "SPACE": 0x20, "A": 0x41, "S": 0x53, "D": 0x44, "F": 0x46,
    "C": 0x43, "V": 0x56, "6": 0x36,
    # 快捷链
    "Q": 0x51, "W": 0x57, "E": 0x45, "R": 0x52, "T": 0x54,
    # 方向
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
}

# 刷图轮转：主技能栏里除了 5（超能爆发）以外全用，再加快捷链。
ROTATION = ["A", "S", "D", "F", "V", "6", "Q", "W", "E", "R", "T"]

KEY_GAP = 0.16                   # 每个键之后
DODGE_EVERY = 4                  # 每 4 轮闪避
INTERRUPT_EVERY = 8              # 每 8 轮按一次 C（强制打断有 33s 冷却，别浪费）
MOVE_HOLD = 0.55                 # 每次按方向键走多久
MOVE_EVERY = 1                   # 每轮都走

DIR_TO_KEY = {"left": "LEFT", "right": "RIGHT"}

# 刷图节奏：跑多久、走位输出几轮。
# 一直狂奔会直接从怪旁边冲过去清不掉，所以跑一段就改成走路边输出。
# 实测 2026-12-08：CAST_ROUNDS=2 时清一波要 40s，太慢，改成 1 轮。
RUN_SECONDS = 1.5
CAST_ROUNDS = 1


@dataclass
class FarmResult:
    entered: bool = False
    rounds: int = 0
    keys: int = 0
    area_breaks: int = 0
    deaths: int = 0
    claimed: bool = False
    cleared: bool = False
    stop_reason: str = ""
    direction: str = ""
    #: 筛选那边没找到满意的副本（刷新次数用完）—— 主循环据此决定「耗次数」还是换号
    filter_failed: bool = False
    exited: bool = False
    duration_s: float = 0.0
    notes: list[str] = field(default_factory=list)
    # 卡墙检测的原始读数，调阈值时看这个：采样数 / 最小 / 中位 / 最大
    stuck_diff: list[float] = field(default_factory=list)
    stuck_turns: int = 0

    @property
    def ok(self) -> bool:
        return self.entered and (self.exited or self.cleared)

    def __str__(self) -> str:
        return (f"entered={self.entered} rounds={self.rounds} keys={self.keys} "
                f"breaks={self.area_breaks} 死亡={self.deaths} "
                f"通关={self.cleared} 领奖={self.claimed} dir={self.direction} "
                f"stop={self.stop_reason} {self.duration_s:.0f}s")


# ---------------------------------------------------------------- 进本


#: OCR 判定选图界面的**时间缓存**。
#: OCR 单次 600~700ms，战斗循环里每放一组技能都要查一次 —— 不缓存会拖慢一倍。
#: 按 `id(frame)` 缓存没用：截图每帧都是新数组对象，永远不命中。
#: 改成「N 秒内复用上次结果」：选图界面/战斗场景不会在 1.5 秒内来回切。
_gate_ocr_cache: dict = {"t": 0.0, "value": False}
_GATE_OCR_TTL = 1.5

#: 调试开关：只用 OCR 判选图界面（跳过模板）。
#: 用户 2026-12-16 要求实测时验证 OCR 单独能不能判准。
#: 设成 True 时 `in_gate` 完全不走 `gate.is_gate`。
_GATE_OCR_ONLY = [False]


def in_gate(frame) -> bool:
    """是不是波动门选图界面：**模板或 OCR 任一命中**。

    2026-12-16：以前各处只写 `gate.is_gate(frame)`，模板在加载/过渡帧判不出
    时会把「已经在选图界面」误报成「没到选图界面」，整个 run_once 直接返回。
    统一走这个函数，两套判据都试。

    **模板判定优先**（便宜）；模板判否定时才跑一次 OCR，结果缓存 2 秒。
    """
    if not _GATE_OCR_ONLY[0] and gate.is_gate(frame):
        return True
    # OCR 兜底（时间缓存：1.5 秒内复用上次结果）
    import time as _t
    now = _t.monotonic()
    if now - _gate_ocr_cache["t"] < _GATE_OCR_TTL:
        return _gate_ocr_cache["value"]
    val = entry_ui.is_gate_by_ocr(frame)
    _gate_ocr_cache.update(t=now, value=val)
    return val


def _wait_gate(ctrl, timeout: float = 15.0, verbose: bool = True) -> bool:
    """等波动门选图界面出现（模板或 OCR 任一判定命中）。

    F5 之后有一段加载，模板判据要等 UI 画完才成立；OCR 更早能认出来。
    """
    watch = CaptureWatch(ctrl, "gate")
    watch.transition()
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        frame = watch.read()
        if frame is not None and in_gate(frame):
            watch.known()
            if verbose:
                print(f"  选图界面已就绪（{time.monotonic()-t0:.1f}s）", flush=True)
            return True
        if frame is not None and entry_ui.is_entry(frame):
            watch.known()
        else:
            watch.unknown()
        time.sleep(0.6)
    watch.timeout()
    if verbose:
        print(f"  {timeout:.0f}s 内没等到选图界面", flush=True)
    return False


def open_after_switch(ctrl, timeout=60, verbose=True):
    """切号后的加载、迟到公告和吞点击只在城镇内恢复，绝不走脱离副本。"""
    import panel_reader as panel
    watch = CaptureWatch(ctrl, "entrance")
    start = next_click = time.monotonic()
    clicks = notices = 0
    last = None
    while time.monotonic() - start < timeout:
        frame = watch.read()
        now = time.monotonic()
        if frame is None or not frame.size:
            watch.unknown()
            stage = "等待截图"
        elif gate.is_gate(frame) or entry_ui.is_entry(frame):
            watch.known()
            if verbose:
                print(f"  [town] 入口已响应 +{now-start:.1f}s，点击 {clicks} 次", flush=True)
            return True
        elif notices < 3 and panel.close_town_notice(ctrl, frame, verbose):
            watch.known()
            notices += 1
            stage = "关闭迟到公告"
        elif scene.quickmenu_open(frame):
            watch.known()
            KB.tap("ESC")
            time.sleep(1)
            stage = "关闭快捷菜单"
        elif panel.town_ready(frame):
            watch.known()
            stage = "等待入口响应"
            if now >= next_click and clicks < 6:
                clicks += 1
                if verbose:
                    print(f"  [town] +{now-start:.1f}s 点击剧本快速入口 第 {clicks} 次", flush=True)
                click(ctrl, HUD_ENTRY, settle=0.45)
                next_click = time.monotonic() + min(8, 2 * clicks)
        else:
            watch.unknown()
            stage = "等待城镇加载"
        if verbose and stage != last:
            print(f"  [town] +{now-start:.1f}s {stage}", flush=True)
        last = stage
        time.sleep(0.35)
    watch.timeout()
    if verbose:
        print(f"  [town] 等入口超时，最后状态 {last}，点击 {clicks} 次", flush=True)
    return False


def enter_wavegate(ctrl, verbose=True) -> bool:
    """把界面带到「波动门选图界面」。

    起点可能是：
      1. 已经在选图界面  -> 直接用
      2. 在整合入场系统  -> 点波动门瓦片 + F5
      3. 在城镇          -> 先开整合入场系统，再走 2
      4. **角色死了**    -> 先复活（不然一切操作都是空按）
      5. 还留在副本里    -> 先走退出流程
    """
    watch = CaptureWatch(ctrl, "navigate")
    attempts = 0
    deadline = time.monotonic() + 45
    while attempts < 6:
        frame = watch.read()
        if frame is None:
            watch.unknown()
            if time.monotonic() >= deadline:
                watch.timeout()
                return False
            time.sleep(.4)
            continue

        if in_gate(frame):
            watch.known()
            if verbose:
                print("  已在波动门选图界面", flush=True)
            return True
        # OCR 兜底：加载/过渡帧里模板判不出来，但「操作员变更/开始战斗/刷新」
        # 这些文字一直在（用户 2026-12-16 建议）。不加这一步会在过渡帧
        # 掉进「尝试退出副本」把自己打断。
        if entry_ui.is_gate_by_ocr(frame):
            watch.known()
            if verbose:
                print("  已在波动门选图界面（OCR 判定）", flush=True)
            return True

        attempts += 1
        # 整合入场系统：按窗口标题认（不依赖 ui_state，那个跟标签页高亮状态有关）
        if entry_ui.is_entry(frame):
            watch.known()
            if verbose:
                print("  在整合入场系统：副本分类 → 特殊 → 波动门", flush=True)
            if entry_ui.prepare_wavegate(ctrl, verbose=verbose):
                KB.tap("F5")
                # 等选图界面出来（F5 之后有一段加载）。**不能只 sleep 然后
                # continue** —— 过渡帧里模板判不出 gate，会掉进「退出副本」
                # 分支把整个流程打断（2026-12-16 用户实测）。
                if _wait_gate(ctrl, timeout=15.0, verbose=verbose):
                    return True
                continue
            if verbose:
                print("  模板没找到，退回老路径（收藏夹 → 固定坐标）", flush=True)
            click(ctrl, FAV_1, settle=0.8)
            click(ctrl, WAVEGATE_TILE, settle=1.0)
            KB.tap("F5")
            time.sleep(2.6)
            continue

        st, sc = ui_state.detect(frame)

        # 城镇菜单开着（快捷菜单命中，但右下角城镇 HUD 还在）：
        # 这**不是**在副本里，只要把菜单关掉就好。
        # 不区分的话会陷入「ESC 开菜单 → 找不到脱离作战 → 再 ESC」的死循环，
        # 而且会误点到菜单里的「等候室」。
        # 快捷菜单：**用标题模板判**，不能听 `ui_state` 的标签。
        # 实测：人站在城镇、菜单关着，`ui_state.detect` 也返回 quickmenu=1.0
        # （城镇右下那排 HUD 图标跟菜单模板撞了），照它的结果按 ESC 会
        # 「关菜单 → 开菜单 → 关菜单」无限循环，看起来就是一直在按 ESC。
        if scene.quickmenu_open(frame):
            watch.known()
            if verbose:
                print("  快捷菜单开着，先关掉", flush=True)
            KB.tap("ESC")
            time.sleep(1.2)
            continue

        # 死了就复活，否则后面的每一次按键都没有意义
        if dungeon_death.is_dead(frame):
            watch.known()
            if verbose:
                print("  角色死了，先复活", flush=True)
            if not dungeon_death.revive(ctrl, verbose=verbose):
                return False
            continue

        if st == "entry":
            watch.known()
            # 兜底：上面用标题模板没认出来、但 ui_state 认成 entry 的情况
            if verbose:
                print("  在整合入场系统（ui_state 判定），走三步导航", flush=True)
            if entry_ui.prepare_wavegate(ctrl, verbose=verbose):
                KB.tap("F5")
                # 等选图界面出来（F5 之后有一段加载）。**不能只 sleep 然后
                # continue** —— 过渡帧里模板判不出 gate，会掉进「退出副本」
                # 分支把整个流程打断（2026-12-16 用户实测）。
                if _wait_gate(ctrl, timeout=15.0, verbose=verbose):
                    return True
                continue
            click(ctrl, FAV_1, settle=0.8)
            click(ctrl, WAVEGATE_TILE, settle=1.0)
            KB.tap("F5")
            time.sleep(2.6)
            continue

        if scene.is_free_town(frame):
            watch.known()
            if verbose:
                print("  在城镇，打开剧本快速入口", flush=True)
            click(ctrl, HUD_ENTRY, settle=2.4)
            continue

        # 未确认副本时只恢复截图，避免加载期间误开菜单。
        if watch.enabled and not scene.result_menu_open(frame) and hud_present(frame) < HUD_ENTER_MIN:
            watch.unknown()
            if time.monotonic() >= deadline:
                watch.timeout()
                return False
            attempts -= 1
            time.sleep(.4)
            continue
        watch.known()
        if verbose:
            print(f"  当前 {st}，尝试退出副本回到城镇", flush=True)
        if gate.exit_dungeon(ctrl, timeout=40, verbose=verbose):
            continue
        # 退出失败就再按一次 ESC 兜底
        KB.tap("ESC")
        time.sleep(1.4)

    frame = watch.read()
    ok = frame is not None and in_gate(frame)
    if verbose and not ok:
        print("  最终没能到选图界面", flush=True)
    return ok


def start_battle(ctrl, wait_load: float = 20.0, verbose=True) -> bool:
    """选图界面 → 点「开始战斗」→ 等进副本。"""
    click(ctrl, START_BATTLE, settle=3.0)
    t0 = time.time()
    while time.time() - t0 < wait_load:
        time.sleep(1.0)
        frame = ctrl.post_screencap().wait().get()
        st, sc = ui_state.detect(frame)
        if st == "world" and sc.get("_mass", 1) < 0.15:
            if verbose:
                print(f"  已进副本（{time.time()-t0:.0f}s）", flush=True)
            return True
    if verbose:
        print(f"  {wait_load}s 内没进副本", flush=True)
    return False


def click(ctrl, xy, settle: float = 1.0):
    """唯一的点击写法：坐标按实际分辨率缩放，先 hover 再按下 40ms。"""
    ui_coords.click(ctrl, xy, settle=settle, hold_ms=40)


# ---------------------------------------------------------------- 刷图


def hold(ctrl, name: str, seconds: float):
    vk = VK[name]
    ctrl.post_key_down(vk).wait()
    time.sleep(seconds)
    ctrl.post_key_up(vk).wait()


def scene_diff(a, b) -> float:
    """两张图「整体不同」的像素比例。

    只用来判「加载有没有结束」这类大变化。
    **卡墙检测不要用它** —— 原因见 poc/stuck_detect.py 开头的说明。
    """
    return _scene_diff(a, b)


# 卡墙判据（2026-12-09 改版，细节见 poc/stuck_detect.py）
#
# 旧判据是全屏像素差，阈值 0.045。它在训练场很好用（站着 0.006 / 撞墙 0.031 /
# 移动 0.067+），但真副本里聊天栏、任务提示、技能栏一直在变，
# 「站着没动」也能有几万像素变化 —— 所以一直判不出来。
# 现在比较世界区域缩小后的亮度差中位数。
STUCK_LIMIT_DEFAULT = 1
# 由 --stuck-debug 打开：每轮都打印卡墙读数
STUCK_DEBUG = [False]
# 换方向的顺序：**只左右**。
#
# 2026-12-09 用户观察：原来还有 UP/DOWN，撞墙后会按上去 —— 在走廊图里
# 上下挪一小段是**真的会动**（贴着墙滑动），卡墙判据读到「有变化」就永远判不出来。
# 而且这个游戏绝大部分本用左右键就能跑完。
DIR_CYCLE = ["RIGHT", "LEFT"]


def fight(ctrl, max_seconds: float = 180.0, verbose=True, runner=None) -> FarmResult:
    """边走边打。

    **移动方向的判定方式（2026-12-09 改版）**

    原来的做法是找屏幕上闪烁的蓝色「前进」标识。
    但用户指出：像「新首尔乐园」这种**一条长过道**的图根本没有房间切换，
    也就没有「前进」标识 —— 于是方向永远判不出来，角色原地打转。

    组内复用技能栏采样，组间复用战斗截图。换向后从下一步继续。
    """
    res = FarmResult()
    t0 = time.time()
    rnd = 0
    adv = None          # 「前进」判定结果，每 4 轮才更新一次

    if runner is None:
        runner = GroupRunner(ctrl, load_config(), verbose=False,
                             skillbar_provider=lambda: ctrl.post_screencap().wait().get())

    def check_priority():
        if not runner.priority_due():
            return True
        n = runner.run_priority(direction=wall.direction)
        res.keys += n
        if n and verbose:
            pr = runner.priority()
            mode = "就绪" if pr.get("mode") == "ready" else f"间隔 {runner.priority_interval():g}s"
            print(f"  [priority] {time.time()-t0:.1f}s {pr['group']}（{mode}，{n} 键）", flush=True)

        return not n or still_fighting()

    def still_fighting():
        current = ctrl.post_screencap().wait().get()
        return combat_frame(current)

    def combat_frame(current):
        if gate.is_gate(current) or dungeon_death.is_dead(current):
            runner.stop_run()
            return False
        return True

    def observe_walk(current):
        if wall.observe(current):
            runner.start_walk(wall.direction)

    # 每组之间检查条件。触发组执行后刷新画面，再判断下一条。
    def conditions(current=None):
        if not runner.triggers():
            return True
        if current is None:
            current = ctrl.post_screencap().wait().get()
        for rule in runner.matching_rules(current, lambda: ctrl.post_screencap().wait().get()):
            n = runner.run_triggered(rule, direction=wall.direction)
            res.keys += n
            if n:
                if verbose:
                    print(f"  [trigger] {rule.get('when')} -> {rule.get('group')}", flush=True)
                if not still_fighting() or not check_priority():
                    return False
        return True

    wall = WallTurn(runner.stuck_config(), verbose)
    if Path(__file__).with_name("walk_observer.enabled").is_file():
        import walk_observer
        wall.observer = walk_observer
    wall.pause()  # 实际按下横向键后才开始累计受阻时间
    runner.wall = wall
    stuck_floor, stuck_ratio = wall.cfg["floor"], wall.cfg["ratio"]
    if verbose and wall.cfg["enabled"]:
        print(f"  卡墙检测：每 {wall.period:g}s 采样，窗口 {wall.cfg['window_s']:g}s，"
              f"持续 {wall.cfg['hold_s']:g}s 换向，冷却 {wall.cfg['cooldown_s']:g}s", flush=True)

    try:
        while time.time() - t0 < max_seconds:
            frame = ctrl.post_screencap().wait().get()

            # 回到选图界面 = 这一趟结束了（通关或退出）
            # 战斗循环里**只用模板**（OCR 600ms 太慢）：模板判不出说明还在打，
            # 真回到选图界面时模板一定判得出来（界面是静止的）。
            if gate.is_gate(frame):
                if verbose:
                    print(f"  [fight] {time.time()-t0:.0f}s 已回到选图界面，"
                          f"结束战斗", flush=True)
                res.stop_reason = "back_to_gate"
                res.cleared = True
                break

            # 死了的话一切都「跑不动」——必须优先处理
            if dungeon_death.is_dead(frame):
                res.deaths += 1
                if verbose:
                    print(f"  [dead] {time.time()-t0:.0f}s 第 {res.deaths} 次阵亡，"
                          f"立即复活", flush=True)
                runner.stop_run()
                if not dungeon_death.revive(ctrl, verbose=verbose):
                    res.stop_reason = "revive_failed"
                    res.notes.append("复活失败")
                    break
                wall.reset()
                continue

            # 「前进」标识只作为**辅助**：某些图有、走廊图没有。
            # 它要连拍 3 帧才抓得到闪烁信号（约 0.27 秒），
            # 所以不用每轮都查 —— 每 4 轮查一次就够。
            if rnd % 4 == 0:
                frames = [frame] + sample(ctrl, n=2, gap=0.12)
                adv = detect_advance_multi(frames)
                if adv.side in ("left", "right"):
                    want = DIR_TO_KEY[adv.side]
                    if wall.advance(want):
                        if runner.running():
                            runner.start_walk(want)
                        if verbose:
                            print(f"  [advance] {time.time()-t0:.0f}s 前进标识在"
                                  f"{adv.side} -> 方向改成 {want}", flush=True)
            res.direction = wall.direction.lower()

            rnd += 1
            res.rounds = rnd

            before = res.keys
            if not check_priority():
                continue
            if res.keys != before:
                frame = ctrl.post_screencap().wait().get()

            interrupted = False
            if not conditions(frame):
                continue

            # 不根据组名加塞位移技能。按用户设置的顺序推进。
            runner.wait(0.10)
            quiet = ctrl.post_screencap().wait().get()
            if not combat_frame(quiet):
                continue
            observe_walk(quiet)

            # 组内技能间隙和组间共用同一个换向判定。
            cleared = False
            for index, name in enumerate(runner.loop_cfg.get("attack_cycle") or []):
                if index and (not check_priority() or not conditions()):
                    interrupted = True
                    break
                n = runner.run(name, direction=wall.direction)
                if not n:
                    continue
                res.keys += n

                shot = ctrl.post_screencap().wait().get()
                # 通关的话，选图界面会立刻弹出来，而**方向键在那上面会切换选中的副本**，
                # 所以每组之后都查一次，一旦发现就马上松手。
                if gate.is_gate(shot):
                    runner.stop_run()
                    if verbose:
                        print(f"  [fight] {time.time()-t0:.0f}s 通关，已松开方向键",
                              flush=True)
                    res.stop_reason = "back_to_gate"
                    res.cleared = True
                    cleared = True
                    break
                if dungeon_death.is_dead(shot):
                    runner.stop_run()
                    interrupted = True
                    break
                observe_walk(shot)

            if cleared:
                break
            if interrupted:
                continue
            if res.keys == before:
                # 冷却期间跨轮保持普通行走，不双击，不额外释放位移技能。
                runner.start_walk(wall.direction)
                runner.wait(0.10)

            # 注意：这里**不再**硬编码「每 N 轮放一次闪避/打断/回蓝」。
            # 2026-12-09 用户反馈「我没把闪避和打断编进循环，它自己还在放」——
            # 就是这几行干的。现在一切周期性释放都走配置：
            #   · 想让它按 CD 循环 → 加进「输出循环」
            #   · 想按条件放     → 加进「条件触发」
            #   · 想固定间隔放   → 用「最高优先级」

            last_diff = wall.scores[-1] if wall.scores else None
            last_base = wall.base
            if verbose and STUCK_DEBUG[0] and last_diff is not None:
                base_txt = f" 平时={last_base:.1f}" if last_base is not None else ""
                print(f"  [stuckdbg] {time.time()-t0:.0f}s 画面变化={last_diff:.1f}"
                      f"{base_txt} 下限={stuck_floor:.1f} 比例={stuck_ratio:.2f} "
                      f"方向={wall.direction}", flush=True)

            if verbose and rnd % 5 == 0:
                L.save_png(quiet, SHOTS / f"fight_{rnd:03d}.png")
                extra = ""
                if wall.cfg["enabled"] and last_diff is not None:
                    base_txt = f"/平时{last_base:.1f}" if last_base is not None else ""
                    extra = (f" 画面变化={last_diff:.1f}{base_txt} 换向{wall.turns}")
                print(f"  [fight] {rnd} 轮 {time.time()-t0:.0f}s "
                      f"dir={wall.direction} 本轮按键={res.keys-before} "
                      f"breaks={res.area_breaks} "
                      f"前进标识={(adv.side if adv else chr(45))}{extra}",
                      flush=True)
    finally:
        runner.wall = None
        runner.stop_run()

    res.direction = wall.direction.lower()
    res.stuck_diff = wall.scores
    res.stuck_turns = stuck_turns = wall.turns
    if stuck_turns:
        res.notes.append(f"卡墙换向 {stuck_turns} 次")
    if res.stuck_diff:
        vals = sorted(res.stuck_diff)
        mid = vals[len(vals) // 2]
        res.notes.append(
            f"卡墙读数 {len(vals)} 次：最小 {vals[0]:.1f} 中位 {mid:.1f} "
            f"最大 {vals[-1]:.1f}（下限 {stuck_floor:.1f}，比例 {stuck_ratio:.2f}）")
        if verbose:
            print(f"  [stuck] 读数汇总：{len(vals)} 次，最小 {vals[0]:.1f}，"
                  f"中位 {mid:.1f}，最大 {vals[-1]:.1f}，换向 {stuck_turns} 次",
                  flush=True)
    res.duration_s = round(time.time() - t0, 1)
    return res


def exit_dungeon(ctrl, verbose=True) -> bool:
    """退出副本。走 gate.exit_dungeon（ESC → 脱离作战 → 确认）。"""
    return gate.exit_dungeon(ctrl, verbose=verbose)


# ---------------------------------------------------------------- 主流程


def run_once(ctrl, fight_seconds: float = 180, verbose=True,
             filter_cfg: dict | None = None, run_no: int = 0,
             char_name: str = "", refresh_counter: dict | None = None) -> FarmResult:
    """一趟完整流程：进本 → 刷图 → 回选图界面 → 领奖。

    `filter_cfg` 给了就按「波动门筛选」挑本（颜色/奖励/优先级/刷新），
    没给就照老办法「挨个节点试到能进为止」。

    `run_no` / `char_name` 只用于领奖侧信道记录（界面运行日志按趟号汇总
    这一轮拿到了什么奖励），不参与任何决策。

    `refresh_counter`：**角色级刷新计数**（`{"used": int}`，跨趟累积）。
    用户 2026-12-14：「每个角色的最大刷新次数为 10 次，进本不重置次数，
    换角色重置次数」。由调用方（farm_rotate）维护，这里只透传给
    `filter_gate`，保证一趟里多次筛选共用同一个额度。
    """
    try:
        import gate_scan
        gate_scan.set_claim_run(run_no, char_name)
    except Exception:  # noqa: BLE001
        pass
    res = FarmResult()
    t0 = time.time()

    if not enter_wavegate(ctrl, verbose):
        res.notes.append("进不了波动门")
        return res

    # 已经在选图界面的话，直接点开始战斗
    frame = ctrl.post_screencap().wait().get()
    if not in_gate(frame):
        res.notes.append("没到选图界面")
        return res

    # 先把地图上所有挂着小宝箱的副本奖励领掉
    # （用户实测：不领奖就点「开始战斗」完全没反应）
    n_claimed = gate.claim_pending(ctrl, verbose=verbose)
    res.claimed = n_claimed > 0
    time.sleep(0.6)
    if gate.has_pending(ctrl.post_screencap().wait().get()):
        res.stop_reason = "claim_pending"
        res.notes.append("仍有未领取的宝箱，暂停筛选和进本")
        return res

    GF = None
    if filter_cfg:
        import gate_filter as GF  # noqa: F811

    if filter_cfg:
        # 按筛选配置挑一个可接的副本（内部会刷新，直到选中或次数用完）
        ok, node, info = GF.filter_gate(ctrl, filter_cfg, verbose=verbose,
                                        counter=refresh_counter)
        if not ok:
            res.notes.append(info.get("reason") or "副本筛选失败")
            res.filter_failed = bool(info.get("exhausted"))
            if not res.filter_failed:
                res.stop_reason = "filter_error"
            return res
        if verbose:
            print(f"  [filter] {GF.describe(node) if node else ''}", flush=True)
        if not gate.start_battle(ctrl, settle=3.0, verbose=verbose):
            res.stop_reason = "claim_pending"
            res.notes.append("筛选后发现未领取的宝箱，已取消进本")
            return res
    # 依次试各个副本节点，直到进得去
    elif not gate.enter_any_dungeon(ctrl, verbose=verbose):
        res.notes.append("所有副本节点都进不去")
        return res

    # 同一次入场只等一次。仅在确认仍在选图界面时才尝试领奖重进。
    for attempt in range(2):
        if start_battle_wait(ctrl, verbose=verbose, result=res):
            break
        if res.stop_reason == "revive_failed":
            return res
        retry_frame = None if attempt else CaptureWatch(ctrl, "entry").read()
        if retry_frame is None or not gate.is_gate(retry_frame):
            res.stop_reason = "entry_unconfirmed"
            res.notes.append("进不了副本")
            return res
        if not gate.claim_pending(ctrl, verbose=verbose, recover=True):
            res.stop_reason = "entry_unconfirmed"
            res.notes.append("仍在选图界面，取消战斗")
            return res
        res.claimed = True
        if filter_cfg:
            ok, _, _ = GF.filter_gate(ctrl, filter_cfg, verbose=verbose,
                                      counter=refresh_counter)
            if not ok:
                res.stop_reason = "filter_error"
                res.notes.append("领奖后没挑到可进的副本")
                return res
        if not gate.start_battle(ctrl, settle=3.0, verbose=verbose):
            res.stop_reason = "claim_pending"
            res.notes.append("仍有未领取的宝箱，取消重试")
            return res

    # 动画结束后复查 HUD。形态开关只能发一次。
    if not _wait_buff_ready(ctrl, verbose=verbose, result=res):
        res.stop_reason = res.stop_reason or "entry_unconfirmed"
        res.notes.append("未确认副本画面，取消开局 BUFF 和战斗")
        return res
    res.entered = True
    runner = GroupRunner(ctrl, load_config(), verbose=verbose,
                         skillbar_provider=lambda: ctrl.post_screencap().wait().get())
    ob = runner.open_buff_name()
    if ob:
        seq = [s.get("key", "?") for s in _steps(runner.group(ob))]
        pressed = runner.run_open_buff()
        if verbose:
            print(f"  开局 BUFF 组「{ob}」：{' → '.join(seq)}"
                  f"（发出 {pressed} 个键，只放一次）", flush=True)
        runner.wait(1.0)

    out = fight(ctrl, max_seconds=fight_seconds, verbose=verbose, runner=runner)
    res.rounds = out.rounds
    res.keys = out.keys
    res.area_breaks = out.area_breaks
    res.deaths += out.deaths
    res.cleared = out.cleared
    res.stop_reason = out.stop_reason
    res.direction = out.direction
    res.stuck_diff = list(out.stuck_diff)
    res.stuck_turns = out.stuck_turns
    res.notes.extend(out.notes)
    if out.stop_reason == "revive_failed":
        res.duration_s = round(time.time() - t0, 1)
        return res

    # 回到选图界面就领奖。**先确认真的回到选图界面再点**：
    # 通关瞬间可能还在加载/动画里，这时点「领取奖励」的坐标会点到地图上，
    # 反而把别的节点选中（2026-12-13 实测走了一轮才回到）。
    if not in_gate(ctrl.post_screencap().wait().get()):
        for _ in range(12):
            time.sleep(0.5)
            if in_gate(ctrl.post_screencap().wait().get()):
                break
    frame = ctrl.post_screencap().wait().get()
    if in_gate(frame):
        if verbose:
            print("  已回到选图界面，领取通关奖励", flush=True)
        res.claimed = gate.claim_pending(ctrl, verbose=verbose) > 0 or res.claimed
        res.exited = True
    else:
        res.exited = exit_dungeon(ctrl, verbose)

    res.duration_s = round(time.time() - t0, 1)
    return res


def _wait_combat_hud(ctrl, timeout, verbose, result, *, entering):
    """进本后高频采样只用当前帧模板，避免整屏 OCR 阻塞和旧选图缓存。"""
    start = time.monotonic()
    watch = CaptureWatch(ctrl, "entry" if entering else "buff")
    if entering:
        watch.transition()
    last_log = -10.0
    hits = 0
    gate_since = None
    first = None
    while time.monotonic() - start < timeout:
        frame = watch.read()
        now = time.monotonic()
        if frame is None:
            watch.unknown()
            hits = 0
            gate_since = None
        elif gate.is_gate(frame):
            watch.known()
            gate_since = now if gate_since is None else gate_since
            if now - gate_since >= 6.0:
                return False
            hits = 0
        elif dungeon_death.is_dead(frame):
            watch.known()
            if result is not None:
                result.deaths += 1
            if not dungeon_death.revive(ctrl, verbose=verbose):
                if result is not None:
                    result.stop_reason = "revive_failed"
                return False
            hits = 0
            gate_since = None
        else:
            gate_since = None
            st, sc = ui_state.detect(frame)
            town = float(sc.get("town", 0) or 0)
            hud = hud_present(frame)
            hp = hp_ratio(frame)
            if st != "town" and town < 0.35 and hud >= HUD_ENTER_MIN and hp > 0:
                watch.known()
                if not hits:
                    first = now
                    if verbose and entering:
                        print(f"  [entry] 首次看到血条 +{now-start:.2f}s "
                              f"hud={hud:.2f} hp={hp:.2f}", flush=True)
                hits += 1
                if hits >= (3 if entering else 2):
                    if entering:
                        # 连续确认的时间计入入场动画，避免叠加固定等待。
                        delay = max(0.0, ANIM_WAIT - (time.monotonic() - first))
                        if verbose:
                            print(f"  [entry] 入场动画再等 {delay:.2f}s，随后复核战斗界面", flush=True)
                        time.sleep(delay)
                    if verbose:
                        tag = "entry" if entering else "buff"
                        print(f"  [{tag}] 画面就绪，耗时 {time.monotonic()-start:.2f}s "
                              f"hp={hp:.2f}", flush=True)
                    return True
            else:
                if st == "town" or town >= 0.5:
                    watch.known()
                else:
                    watch.unknown()
                hits = 0
                if verbose and now - start - last_log >= 10:
                    last_log = now - start
                    print(f"  [entry] 等待 {last_log:.1f}s state={st} town={town:.2f} "
                          f"hud={hud:.2f} hp={hp:.2f}", flush=True)
        time.sleep(0.12)
    watch.timeout()
    if verbose:
        print(f"  [entry] 等 {timeout:.0f}s 画面仍未就绪", flush=True)
    return False


def _wait_buff_ready(ctrl, timeout: float = 12.0, verbose: bool = True, result=None) -> bool:
    return _wait_combat_hud(ctrl, timeout, verbose, result, entering=False)


def start_battle_wait(ctrl, timeout: float = 90.0, verbose=True, result=None) -> bool:
    return _wait_combat_hud(ctrl, timeout, verbose, result, entering=True)


def main():
    ap = argparse.ArgumentParser()
    import skill_groups as SG
    ap.add_argument("--character", required=True, choices=list(SG.CLASS_BY_NAME))
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--fight-seconds", type=float, default=180)
    ap.add_argument("--test", action="store_true", help="只测战斗循环，不动进本流程")
    ap.add_argument("--stuck-debug", action="store_true",
                    help="每轮打印卡墙判据的读数，用来调阈值")
    args = ap.parse_args()
    SG.CONFIG = Path(__file__).resolve().parent / "skills" / f"{args.character}.json"
    if not load_config().get("loop", {}).get("attack_cycle"):
        print(f"{args.character} 未配置输出循环，请先在技能组中设置")
        return 1

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    # 告诉 keys.py 游戏窗口是谁，之后每次发键前会自动确保它在前面
    KB.set_target(win.hwnd)
    SHOTS.mkdir(parents=True, exist_ok=True)

    results = []
    with bg.ForegroundController(win.hwnd, recover=True) as fg:
        for i in range(args.runs):
            print(f"\n########## 第 {i+1} 趟 ##########", flush=True)
            if args.stuck_debug:
                STUCK_DEBUG[0] = True
            if args.test:
                r = fight(fg._ctrl, max_seconds=args.fight_seconds)
            else:
                r = run_once(fg._ctrl, args.fight_seconds)
            print(f"  结果：{r}", flush=True)
            if r.notes:
                print(f"  备注：{r.notes}", flush=True)
            results.append(r)
            time.sleep(2)

    path = OUT / f"farm_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(
        [{"ok": r.ok, "entered": r.entered, "exited": r.exited,
          "rounds": r.rounds, "keys": r.keys, "breaks": r.area_breaks,
          "direction": r.direction, "duration_s": r.duration_s,
          "stuck_turns": r.stuck_turns, "stuck_diff": r.stuck_diff,
          "notes": r.notes} for r in results],
        ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for r in results if r.ok)
    print(f"\n=== 合计 {ok}/{len(results)} 趟成功 ===")
    print(f"写入 {path}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
