"""技能识别阶段二：训练场闭环 —— 识别技能栏 → 看 CD → **按对应按键**放技能。

## 为什么按键（用户 2026-12-14 澄清两次，实测确认）

**点技能格不会释放技能**（点击测试：亮度无变化，未见 CD；之前误把一次
按键测试当成了点击测试）。真正释放靠按键。技能栏是用户自定义的，
按键可重绑 —— 所以让用户在软件「技能栏」页自己填每格绑什么键
（`poc/skillbar.json`，键位全局一份、不按角色分），运行时按技能名找到
格子、读出该格的键、按键释放。每个角色不同的只是技能图标和释放顺序/CD。

## 流程

    校准偏移 → 识别整条技能栏 → 记录每格可用基准
    循环：
      截图 → 对每个技能名找格子（按 SKILL_ORDER 优先级）
      → 该格不在 CD（亮度比 ≥0.7）→ 读出键位 → 按键释放
      → 0.3s 后截图，确认该格变暗（真的进了 CD = 键位对、技能放出来了）

## 用法

    python poc/skill_loop.py --once            # 抓一帧：校准+识别+决策，不按键
    python poc/skill_loop.py --once --press    # 真的按一下（提权）
    python poc/skill_loop.py --live            # 实时闭环 60 秒（会抢键盘，需提权）
    python poc/skill_loop.py --live --seconds 120
    python poc/skill_loop.py --live --no-press # 只识别只打印，观察用

## 验收（交接文档 4.2）

    - 训练场连续 60 秒，技能释放频率/顺序符合预期；
    - 不在 CD 中按键（每次按键后都验证该格亮度下降）；
    - 4 个截图模板（APOPHIS/ISIS/MEDJED/BASTET）跨帧稳定识别。
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import skill_recognizer as SR  # noqa: E402

#: 释放优先级（按技能**名**）。排在前面的先放。
#: 塞特（BEAST）实测识别的技能；其他职业后续按职业模板补。
#: 释放优先级：**技能中文名**（用户命名模板，`poc/assets/skillbar_named/`）。
#: 名字由用户在技能面板核对过，位置/按键怎么变都能按名字找到。
SKILL_ORDER = [
    "必杀：奥西里斯的死亡",
    "必杀：九柱神的安慰",
    "必杀：崛起的方尖塔",
    "必杀：阿蒙瑞的愤怒",
    "EX荷鲁斯的猛袭",
    "EX奈芙西斯的恩宠",
    "EX阿努比斯的审判",
    "凯布利的荣誉",
    "释放野性",
    "阿图姆的记忆",
    "终结技：拉的光辉",
    "塞尔凯特的烙印",
    "托特的徽收",
    "涅伊特的裁决",
    "阿波菲斯的羁绊",
    "伊西斯的行进",
    "梅杰德的视线",
    "巴斯特的慈悲",
    "联合机：红心女王：C-紧急投入",
    "超能爆发",
]

#: 按键后等多久再截图验证（CD 遮罩出得很快；训练场实测 0.1s 内就出现）
VERIFY_DELAY = 0.3
#: 两次释放之间 / 全 CD 空转时的最小间隔
PRESS_GAP = 0.25
#: 认出格子数比初始少这么多就重校准（进出副本/换角色会让栏变化）
RELEARN_DROP = 4
#: 有二段的技能：第一段放完后格子保持亮着（二段窗口），固定多按几次。
#: 2026-12-14 用户说明：这几个技能放完一段后还能再按一次放二段，
#: 期间格子不显示 CD 遮罩 —— 不是「没进 CD」，而是二段可用。
MULTI_CAST_SKILLS = {
    "伊西斯的行进",
    "凯布利的荣誉",
    "联合机：红心女王：C-紧急投入",
    "阿波菲斯的羁绊",
    "阿图姆的记忆",
    "梅杰德的视线",
}
#: 二段技能额外按几次（写死）
MULTI_CAST_EXTRA = 2

#: 「未见 CD」的技能（格子不显示 CD 遮罩，亮度判不出）改按时间记忆。
#: 实测（2026-12-14）：D/A/C 按下后亮度完全不变；S/SPACE 的遮罩约 2s 就恢复。
#: 所以这类格子统一按 2 秒冷却处理，到点再放。
NO_CD_INTERVAL = 2.0


@dataclass
class Stats:
    seconds: float = 0.0
    rounds: int = 0
    presses: int = 0
    verified: int = 0            # 按键后确认该格进了 CD
    unverified: int = 0          # 按了但没看到 CD（无 CD 技能 / 按键没生效）
    skipped_cd: int = 0          # 本轮所有识别到的技能都在 CD
    unknown_slots: int = 0       # 认不出的格子数（最后一次采样）
    per_skill: dict[str, int] = field(default_factory=dict)
    verified_skills: dict[str, int] = field(default_factory=dict)
    recalibrations: int = 0
    baseline_known: int = 0
    #: 连续「认出数偏低」的帧数（防动画帧误触发重校准）
    low_frames: int = 0
    #: 最近一次校准成功的偏移，若重校准反而更差就回退到它
    good_offset: tuple[int, int] = (0, 0)

    def __str__(self) -> str:
        return (f"{self.seconds:.0f}s 轮={self.rounds} 按键={self.presses} "
                f"确认CD={self.verified} 未确认={self.unverified} "
                f"全CD轮={self.skipped_cd} 重校准={self.recalibrations} "
                f"认不出格={self.unknown_slots}")


def _resize(frame):
    if frame.shape[:2] != (720, 1280):
        return cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    return frame


def _bar_top(item, bar) -> bool:
    return any(x is item for x in bar["top"])


def _find_available(bar, frame, baseline):
    """按优先级找第一个识别到、不在 CD、**且标定过键位**的技能。

    返回 (item, name, key)；没绑键的格子跳过（用户还没填标定）。
    """
    for name in SKILL_ORDER:
        item = SR.find_skill(bar, name)
        if item is None:
            continue
        top = _bar_top(item, bar)
        row = "top" if top else "bottom"
        key = SR.slot_key(item["col"], top)     # 用户标定（poc/skillbar.json）
        if not key:
            continue
        if not SR.available(frame, item["col"], top,
                            baseline=baseline[row][item["col"]]):
            continue
        return item, name, key
    return None, None, None


def _press(key: str) -> bool:
    """用 Win32 SendInput 按键（游戏认扫描码 + 扩展键，框架发不了）。"""
    try:
        return KB.tap(key)
    except Exception:  # noqa: BLE001
        return False


#: 用户标定的键优先；没标定过就用默认键位表。
def _key_for(bar, name: str) -> str | None:
    item = SR.find_skill(bar, name)
    if item is None:
        return None
    top = _bar_top(item, bar)
    return SR.slot_key(item["col"], top) or None


def prepare(ctrl, class_code: str, samples: int = 4, timeout: float = 6.0):
    """校准 + 识别 + 记录每格可用基准。**只在开场调用一次**。

    三个坑（全部实测踩过）：
      1. 动画期间技能栏会被特效盖住，校准会选到错位偏移、识别整条栏为空 ——
         所以先等画面稳定；
      2. 基准必须取「技能全部可用」时的亮度。若在 CD 中采样，基准被拉低，
         之后 `available` 永远判「可用」；
      3. 只取单帧不稳：同一格在不同帧能差出 100+ 亮度（实测 73 vs 208）。
    做法：反复采样直到【整条栏亮度向量不再明显变化】或超时，再取多帧最大值。
    """
    t0 = time.time()
    prev = None
    frame = _resize(ctrl.post_screencap().wait().get())
    while time.time() - t0 < timeout:
        cur = SR.measure_baseline(frame)
        vec = cur["top"] + cur["bottom"]
        if prev is not None and max(abs(a - b) for a, b in zip(vec, prev)) < 12:
            break
        prev = vec
        time.sleep(0.3)
        frame = _resize(ctrl.post_screencap().wait().get())
    else:
        print(f"  等画面稳定超时（{timeout:g}s），照常校准", flush=True)

    dx, dy = SR.calibrate_offset(frame, class_code, verbose=True)
    bar = SR.recognize_bar(frame, class_code)
    baseline = SR.measure_baseline(frame)
    for _ in range(max(0, samples - 1)):
        time.sleep(0.3)
        fr = _resize(ctrl.post_screencap().wait().get())
        cur = SR.measure_baseline(fr)
        for row in ("top", "bottom"):
            baseline[row] = [max(a, b) for a, b in zip(baseline[row], cur[row])]
    n = sum(1 for r in ("top", "bottom") for it in bar[r] if it["name"])
    print(f"  校准偏移 ({dx:+d},{dy:+d})，识别 {n} 格，记录 "
          f"{len(baseline['top'])}+{len(baseline['bottom'])} 格基准"
          f"（等稳定 + {samples} 帧取最大）", flush=True)
    return bar, frame, baseline


def describe_bar(bar, frame, baseline) -> None:
    for row in ("top", "bottom"):
        print(f"\n[{row}]")
        for item in bar[row]:
            col = item["col"]
            top = row == "top"
            b = SR.slot_brightness(frame, col, top)
            ref = baseline[row][col]
            ratio = b / max(ref, 1)
            mark = "可用" if ratio >= 0.7 else "CD  "
            key = SR.slot_key(col, top)
            bound = f"[{key or '—'}]"
            if item["name"]:
                star = "★" if item["name"] in SKILL_ORDER else " "
                print(f"  [{col:2}] {bound:9} {star}{item['name']:<28} "
                      f"{item['score']:.2f}  {mark} 亮度 {b:.0f}/{ref:.0f} ({ratio:.2f})")
            else:
                print(f"  [{col:2}] {bound:9} {'—':<28}        {mark} "
                      f"亮度 {b:.0f}/{ref:.0f} ({ratio:.2f})")


def run_once(ctrl, class_code: str = SR.CLASS_CODE, press: bool = False) -> int:
    """抓一帧做完整决策演示，不进入循环。"""
    frame = _resize(ctrl.post_screencap().wait().get())
    SR.calibrate_offset(frame, class_code, verbose=True)
    bar = SR.recognize_bar(frame, class_code)
    baseline = SR.measure_baseline(frame)
    describe_bar(bar, frame, baseline)
    item, name, key = _find_available(bar, frame, baseline)
    if item is None:
        print("\n决策：没有可用的已识别技能（全部 CD / 未标定键位）")
        return 1
    top = _bar_top(item, bar)
    row = "top" if top else "bottom"
    x, y = SR.slot_center(item["col"], top)
    print(f"\n决策：放 {name} —— 格子 {'上' if top else '下'}排第 {item['col']} 格"
          f"（点 ({x},{y})），按 {key} 释放")
    if press:
        ok = _press(key)
        time.sleep(VERIFY_DELAY)
        after = _resize(ctrl.post_screencap().wait().get())
        b = SR.slot_brightness(after, item["col"], top)
        ratio = b / max(baseline[row][item["col"]], 1)
        print(f"  按键 {key} {'发出' if ok else '失败'}；按键后亮度 {b:.0f}"
              f"（{ratio:.2f}）-> {'已进 CD，释放成功' if ratio < 0.7 else '未见 CD'}")
        return 0 if ok else 1
    return 0


def run_live(ctrl, seconds: float = 60.0, class_code: str = SR.CLASS_CODE,
             press: bool = True, verbose: bool = True) -> Stats:
    st = Stats()
    t0 = time.time()
    bar, frame, baseline = prepare(ctrl, class_code)
    st.baseline_known = sum(1 for r in ("top", "bottom") for it in bar[r]
                            if it["name"])
    st.good_offset = SR.get_offset()
    #: 刚放过的技能名 → 时间。放完立刻进 CD，但画面有帧延迟，
    #: 这段时间内不重选同一格，否则会连按。
    recently_used: dict[str, float] = {}
    #: 实测不进 CD 的技能（如某些 buff），按 NO_CD_INTERVAL 限流
    no_cd_skills: set[str] = set()
    print(f"  开始循环 {seconds:.0f}s（{'按键释放' if press else '只观察'}）",
          flush=True)

    while time.time() - t0 < seconds:
        st.rounds += 1
        now = time.time()

        chosen = (None, None, None)
        for name in SKILL_ORDER:
            if name in no_cd_skills and now - recently_used.get(name, 0) < NO_CD_INTERVAL:
                continue
            if name in recently_used and now - recently_used[name] < VERIFY_DELAY + 0.2:
                continue
            item = SR.find_skill(bar, name)
            if item is None:
                continue
            top = _bar_top(item, bar)
            row = "top" if top else "bottom"
            col = item["col"]
            key = SR.slot_key(col, top)
            if not key:                     # 没标定键位的格子跳过
                continue
            if not SR.available(frame, col, top, baseline=baseline[row][col]):
                continue
            chosen = (item, name, key)
            break

        if chosen[0] is None:
            st.skipped_cd += 1
            time.sleep(PRESS_GAP)
            frame = _resize(ctrl.post_screencap().wait().get())
            # bar 不在这里重识别：技能栏布局战斗中不变，且**动画会盖住技能栏**
            # 导致识别为空（2026-12-14 实测：按完 G 0.4s 后整条栏 0 格），
            # 一旦把空 bar 写回去，后面就永远找不到技能 —— 表现就是「按了
            # 一个 G 就没后文」。CD 只看亮度，不需要重新识别。
            continue          # ← 必须留在循环里；删了会掉进下面的 item["col"]

        item, name, key = chosen
        top = _bar_top(item, bar)
        row = "top" if top else "bottom"
        col = item["col"]
        ref = baseline[row][col]

        if not press:
            if verbose:
                avail = [n for n in SKILL_ORDER
                         if _is_available(bar, frame, baseline, n)]
                print(f"  [{time.time()-t0:5.1f}s] 可用：{', '.join(avail) or '（无）'}",
                      flush=True)
            time.sleep(PRESS_GAP)
            frame = _resize(ctrl.post_screencap().wait().get())
            continue

        # 按下前记一个「按下瞬间」的亮度，按下后再比 —— 不依赖开场采的基准，
        # 因为基准会被开场时机（动画/CD）污染。只看「这一按让格子暗了多少」。
        before = SR.slot_brightness(frame, col, top)
        _press(key)
        st.presses += 1
        st.per_skill[name] = st.per_skill.get(name, 0) + 1
        recently_used[name] = now
        # 二段技能：第一段放完格子还亮着（二段窗口），固定再按 2 次把二段放掉，
        # 否则会误判成「没进 CD」，下一轮还会重复选它。
        if press and name in MULTI_CAST_SKILLS:
            for _ in range(MULTI_CAST_EXTRA):
                time.sleep(VERIFY_DELAY)
                _press(key)
                st.presses += 1
        time.sleep(VERIFY_DELAY)
        after = _resize(ctrl.post_screencap().wait().get())
        b = SR.slot_brightness(after, col, top)
        ratio = b / max(before, 1)
        if ratio < 0.7:
            st.verified += 1
            st.verified_skills[name] = st.verified_skills.get(name, 0) + 1
            if verbose:
                print(f"  [{time.time()-t0:5.1f}s] {key:<8} {name:<28} "
                      f"(排{'上下'[not top]}格{col:2}) → CD {b:.0f}/{ref:.0f} OK",
                      flush=True)
        else:
            st.unverified += 1
            no_cd_skills.add(name)
            if verbose:
                print(f"  [{time.time()-t0:5.1f}s] {key:<8} {name:<28} "
                      f"(排{'上下'[not top]}格{col:2}) → 亮度 {b:.0f}/{ref:.0f} 未见 CD"
                      f"（按「无 CD 技能」处理，{NO_CD_INTERVAL:g}s 后再按）",
                      flush=True)
        frame = after

        # 这里**不再做自动重校准**。训练场实测（2026-12-14）：
        #   - 技能动画会盖住技能栏，期间识别结果是 0 格；
        #   - 一旦让「动画帧」参与重校准或覆盖 bar，整条栏就没了身份映射，
        #     之后永远找不到技能 —— 表现就是「按了一个 G 就没后文」。
        # 技能栏布局在一场战斗里不变，所以**只在开场 prepare() 校准+识别一次**。
        # 换图/换角色时重新进本（或重跑本脚本）自然就会重新 prepare。

    st.seconds = round(time.time() - t0, 1)
    print(f"\n=== 闭环结果：{st} ===")
    print(f"  各技能按键次数：{st.per_skill}")
    print(f"  确认进 CD：{st.verified_skills}")
    print(f"  未见 CD：{sorted(no_cd_skills) or '无'}")
    return st


def _is_available(bar, frame, baseline, name) -> bool:
    item = SR.find_skill(bar, name)
    if item is None:
        return False
    top = _bar_top(item, bar)
    row = "top" if top else "bottom"
    return SR.available(frame, item["col"], top,
                        baseline=baseline[row][item["col"]])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="抓一帧演示决策（不循环）")
    ap.add_argument("--press", action="store_true", help="配合 --once：真的按一下验证")
    ap.add_argument("--live", action="store_true", help="实时闭环")
    ap.add_argument("--no-press", action="store_true", help="实时只观察不按键")
    ap.add_argument("--seconds", type=float, default=60.0,
                    help="闭环时长；0 = 只校准+识别+打印整条技能栏（不按键）")
    ap.add_argument("--class-code", default=SR.CLASS_CODE)
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口（需要管理员权限）")
        return 1
    KB.set_target(win.hwnd)
    ctrl = H.make_ctrl(win.hwnd, "Seize", "Seize", "FramePool")
    try:
        if args.once or (args.live and args.seconds <= 0):
            return run_once(ctrl, args.class_code, press=args.press)
        if args.live:
            run_live(ctrl, args.seconds, args.class_code, press=not args.no_press)
            return 0
        ap.print_help()
        return 0
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
