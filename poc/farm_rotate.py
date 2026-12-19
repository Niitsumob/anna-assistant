"""按角色轮换刷波动门。

用法：
    python poc/farm_rotate.py --characters 3 --fight-seconds 200
    python poc/farm_rotate.py --characters 3 --dry-run     # 只看会怎么做，不真刷

    # 只刷 / 跳过指定角色（名字用游戏角色名，逗号分隔；界面就是这么传的）
    python poc/farm_rotate.py --only 塞特,缇娜
    python poc/farm_rotate.py --skip 白,VR

流程：
    1. 回到城镇 → 打开副本状态面板 → 认出「当前角色」→ 选它对应的技能组
    2. 进波动门选图界面
         右下角显示「次数已全部用完」→ 回城镇 → 面板里挑下一个有次数的角色 → 切过去 → 回 1
         还有次数                     → 刷一趟
    3. 直到刷满 --characters 个角色，或者面板里没有可切的角色

    --only / --skip 对当前角色和后续角色都生效。

为什么「角色」要在城镇认：
    副本状态面板**只能在城镇打开**（选图界面上点那个图标没反应，实测）。

每个角色的技能组放 `poc/skills/<角色名>.json`；
未配置角色不借用其他角色的技能。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import dungeon_farm as F  # noqa: E402
import dungeon_gate as gate  # noqa: E402
import gate_filter as GF  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import panel_reader as PR  # noqa: E402
import skill_groups as SG  # noqa: E402
from capture_recovery import CaptureWatch

WORKSPACE = Path(__file__).resolve().parent.parent
SKILLS_DIR = WORKSPACE / "poc" / "skills"

#: 界面按 ANSI 颜色显示；控制台（Windows PowerShell）默认也认这几个 90~97 码
_COLOR_ANSI = {
    "blue": "94", "green": "92", "yellow": "93",
    "red": "91", "purple": "95", "rainbow": "96",
}
_COLOR_NAMES = {"blue": "蓝", "green": "绿", "yellow": "黄",
                "red": "橙", "purple": "紫", "rainbow": "彩"}
RESET = "\x1b[0m"


def colorize(text: str, color: str) -> str:
    code = _COLOR_ANSI.get(color)
    return f"\x1b[{code}m{text}{RESET}" if code and _ansi_ok() else text


def _ansi_ok() -> bool:
    """控制台/管道都输出 ANSI：界面 `LogView` 自己解析，控制台 Win10 也支持。"""
    return True


def format_run_rewards(records: list[dict]) -> str:
    """一趟的领奖记录 → 一行彩色汇总：「蓝 宠物核心×20 / 绿 …」。

    每项按门颜色着色（蓝门蓝色字、绿门绿色字…），界面的「运行日志」直接显示这一行。
    """
    if not records:
        return "  [奖励] 这一趟没领到（或没认出）奖励"
    parts = []
    unknown = 0
    for rec in records:
        color = str(rec.get("color") or "")
        name = str(rec.get("reward") or "")
        qty = rec.get("qty")
        if not name:
            unknown += 1
            continue
        if color:
            text = f"{_COLOR_NAMES.get(color, color)}门 {name}" + (f"×{qty}" if qty else "")
            parts.append(colorize(text, color))
        else:
            parts.append(f"奖励 {name}")
    if unknown:
        parts.append(f"另有 {unknown} 个未识别")
    return "  [奖励] " + "  ".join(parts)


def name_list(raw: str | None) -> list[str]:
    """把 `--only/--skip` 的逗号分隔串拆成名字列表（中英文逗号都认）。"""
    if not raw:
        return []
    text = str(raw).replace("，", ",")
    return [t.strip() for t in text.split(",") if t.strip()]


def pick_allowed(name: str | None, only: list[str], skip: list[str]) -> bool:
    """面板里的这一行能不能切过去。

    - 在 skip 里 → 不行
    - only 非空时，不在 only 里 → 不行
    """
    if not name:
        return False
    if name in skip:
        return False
    return not only or name in only


def align_used(rows, used, current_id, previous=None):
    """按切号前后的整段职业顺序验证移动，保留同职业不同角色的已用位置。"""
    positions = [(r.get("page", 1), r["row"]) for r in rows]
    active = [i for i, row in enumerate(rows) if row["current"]]
    if (len(active) != 1 or rows[active[0]]["name"] != current_id[2]
            or current_id[:2] not in positions or len(set(positions)) != len(positions)):
        return None
    old = positions.index(current_id[:2])
    new = active[0]
    order = positions.copy()
    order.insert(new, order.pop(old))
    moved = dict(zip(order, positions))
    observed = dict(zip(positions, (r["name"] for r in rows)))
    if previous is not None:
        if [(r.get("page", 1), r["row"]) for r in previous] != positions:
            return None
        lo, hi = sorted((old, new))
        for i in range(lo, hi + 1):
            name = previous[i]["name"]
            if not name or observed[moved[positions[i]]] != name:
                return None
    elif old != new and new != 0:
        return None
    if any((p, r) not in moved or observed[moved[p, r]] != name for p, r, name in used):
        return None
    return {(*moved[p, r], name) for p, r, name in used}


def next_role(rows, used, only, skip, limit):
    """按面板顺序选择。used 仅记录实际参与的页面、行和角色。"""
    from collections import Counter
    counts = Counter(name for _, _, name in used)
    for row in rows:
        name = row["name"]
        if (row["current"] or not row["attempts"] or row.get("blocked")
                or not pick_allowed(name, only, skip)
                or (row.get("page", 1), row["row"], name) in used
                or (limit and counts[name] >= limit)):
            continue
        return row
    return None


def use_skills_for(name: str | None, verbose: bool = True) -> str:
    """未识别或未配置时也清掉上一个角色的选择。"""
    path = SKILLS_DIR / f"{name}.json" if name in SG.CLASS_BY_NAME else None
    SG.CONFIG = path
    filename = path.name if path and path.is_file() else ""
    if verbose:
        print(f"  技能组：{name or '未识别'} → {filename or '未配置'}", flush=True)
    return filename


def back_to_town(ctrl, tries: int = 6, verbose: bool = True) -> bool:
    """回城逻辑与面板读取保持一致，结算未消失时不能开始切号。"""
    ok, _ = PR.ensure_town(ctrl, verbose=verbose, tries=tries, timeout=45,
                           load_timeout=60, prefix="back")
    if ok and verbose:
        print("  已在城镇", flush=True)
    return ok


def identify_current(ctrl, verbose: bool = True, keep_open: bool = False):
    """在城镇打开面板，返回 (当前行, 当前角色名, 全部行, 几何)。

    几何要一起返回：后面「切到下一个角色」点的是面板里的行，
    必须按这次实测的几何算坐标（面板会漂 10~30px，写死会点到隔壁行）。

    `keep_open=True`：读完**不关面板**，方便紧接着点行切角色
    （2026-12-13：以前读完就关，切角色时对着已关闭的面板点，实际没切）。
    """
    # **翻到最后一页**：同名角色可能分布在后几页（用户 2026-12-15），
    # 只看第一页会把「还有可切换的角色」误判成「没人可切了」。
    rows, geom, err = PR.read_panel(ctrl, pages=-1, verbose=verbose,
                                    keep_open=keep_open)
    if err:
        if verbose:
            print(f"  [panel] 读面板失败：{err.replace(chr(10), ' ')}", flush=True)
        return None, None, [], None
    if verbose:
        print(f"  [panel] 共读取 {len(rows)} 行，有次数 {sum(bool(r['attempts']) for r in rows)} 行，"
              f"状态受限 {sum(bool(r.get('blocked')) for r in rows)} 行", flush=True)
    active = [r for r in rows if r["current"]]
    cur = active[0] if len(active) == 1 else None
    cur_row = cur["row"] if cur else None
    cur_name = cur["name"] if cur else None
    if verbose:
        print(f"  当前角色：{cur_name or '(认不出来)'}，第 {cur['page'] if cur else '?'} 页"
              f"（第 {cur_row + 1 if cur_row is not None else '?'} 行）", flush=True)
    return cur_row, cur_name, rows, geom


def _reward_event(kind, **data):
    if os.environ.get("ANNA_REWARD_EVENTS") == "1":
        print("@anna-reward " + json.dumps({"kind": kind, **data}, ensure_ascii=False),
              flush=True)


def burn_attempts(c, target: int = 3, fight_seconds: float = 200.0,
                  max_runs: int = 6, verbose: bool = True, run_one=None) -> int | None:
    """按保底策略把「奖励可获得次数」耗到 <= target。

    为什么（用户 2026-12-12）：波动门每天恢复 3 次、上限 6。次数还剩 4~6 的时候
    换号会白白亏掉这几次，所以刷不到满意的副本时，先把次数打下去再换号。

    返回打了几把。无法确认战斗状态时返回 None，禁止继续切号。
    """
    runs = 0
    previous = None
    for _ in range(max_runs):
        frame = c.post_screencap().wait().get()
        cur, _mx = GS.read_attempts(frame)
        if cur is None or _mx != 6 or not 0 <= cur <= _mx:
            if verbose:
                print("  读不到奖励次数，放弃消耗", flush=True)
            return runs
        if previous is not None and cur >= previous:
            if verbose:
                print("  奖励次数没有下降，停止额外消耗", flush=True)
            return runs
        previous = cur
        if cur <= target:
            if verbose:
                print(f"  奖励次数已降到 {cur}，不用再打了", flush=True)
            return runs
        if verbose:
            print(f"  奖励次数 {cur} > {target}，保底选图（第 {runs + 1} 把）",
                  flush=True)
        r = run_one() if run_one else F.run_once(c, fight_seconds)     # 不带筛选：哪个本都能进
        if r.stop_reason in ("revive_failed", "entry_unconfirmed", "filter_error", "claim_pending") or not r.ok:
            return None
        runs += 1
        if verbose:
            print(f"   {r}", flush=True)
        time.sleep(1.5)
    return runs


def training(fg, role, seconds):
    """独立训练入口。开始时识别标题，之后在发键前核对同一标题。"""
    import cv2
    import scene
    import hud_probe
    from role_skills import POTIONS

    if not use_skills_for(role):
        return 1
    cfg = SG.load_config()
    cycle = cfg.get("loop", {}).get("attack_cycle", [])
    if not cycle:
        print("[训练场] 请先配置释放顺序", flush=True)
        return 1
    first = fg.shot()
    if first is None or "训练场" not in scene.town_title_text(first):
        print("[训练场] 未确认训练场标题，停止，不执行其他任务", flush=True)
        return 1

    def title(frame):
        roi = scene._norm(frame)[2:23, 1226:1279]
        return cv2.inRange(roi, (158, 158, 158), (255, 255, 255))

    reference = title(first)
    if cv2.countNonZero(reference) < 15:
        print("[训练场] 标题不清晰，停止", flush=True)
        return 1
    end = time.monotonic() + seconds

    class LeftTraining(Exception):
        pass

    def checked():
        if time.monotonic() >= end:
            raise LeftTraining("已达到时长上限")
        frame = fg.shot()
        if (frame is None or hud_probe.hp_ratio(frame) <= 0 or hud_probe.hud_present(frame) < 0.08
                or cv2.matchTemplate(title(frame), reference, cv2.TM_CCORR_NORMED)[0, 0] < 0.70):
            raise LeftTraining("训练场标题或技能栏消失")
        return frame

    runner = SG.GroupRunner(fg._ctrl, cfg, verbose=True, skillbar_provider=fg.shot)
    runner.before_key = checked
    for group in runner.groups.values():
        group["steps"] = [st for st in SG._steps(group)
                          if st["key"] not in POTIONS and st["key"] not in SG.VK]
    print(f"[训练场] {role} · {' → '.join(cycle)} · 跳过药水和直接按键", flush=True)
    sent = 0
    try:
        checked()
        sent += runner.run_open_buff()
        while True:
            for name in cycle:
                checked()
                if runner.priority_due():
                    sent += runner.run_priority()
                for rule in runner.matching_rules(checked(), checked):
                    sent += runner.run_triggered(rule)
                    if runner.sent and runner.priority_due():
                        sent += runner.run_priority()
                sent += runner.run(name)
            runner.wait(0.1)
    except LeftTraining as exc:
        print(f"[训练场] {exc}，共发出 {sent} 个键", flush=True)
        return 0 if sent else 1


def save_progress(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


def same_nickname(a, b):
    # 同名职业按昵称笔画核验，允许面板对齐偏差一列。
    import numpy as np
    x, y = (np.asarray(r.get("signature", []), dtype=float) for r in (a, b))
    if x.size < 10 or x.shape != y.shape or min(x.sum(), y.sum()) < 5:
        return False
    similarity = np.correlate(np.pad(x, 1), y, "valid").max()
    return similarity >= .88 * np.linalg.norm(x) * np.linalg.norm(y)


def confirm_moved_role(previous, rows, target):
    """无高亮时，仅接受已知目标从非首行移到首行且受影响昵称逐一吻合的情况。"""
    if not rows or len(rows) != len(previous) or any(r["current"] for r in rows):
        return False
    first = rows[0]
    if (first["page"], first["row"]) != (1, 0) or first["name"] != target[2]:
        return False
    old = next((i for i, r in enumerate(previous)
                if (r["page"], r["row"], r["name"]) == tuple(target)), None)
    if not old or same_nickname(previous[0], first):
        return False
    order = list(previous)
    order.insert(0, order.pop(old))
    if any(a["name"] != b["name"] for a, b in zip(order, rows)):
        return False
    if any(not same_nickname(order[i], rows[i]) for i in range(old + 1)):
        return False
    if sum(same_nickname(r, first) for r in previous if r["name"] == target[2]) != 1:
        return False
    first["current"] = True
    print(f"  [panel] 未检测到高亮，已核对 {old+1} 行昵称和职业顺序，确认目标移到首行", flush=True)
    return True


def restore_positions(state, rows):
    """切号期间中断时，既可能仍在原角色，也可能已经移到新角色。"""
    previous = state["rows"]
    active = next(i for i, r in enumerate(rows) if r["current"])
    used = {tuple(item) for item in state["used"]}
    matches = []
    for field in ("current", "pending"):
        if not state.get(field):
            continue
        expected = tuple(state[field])
        mapped = align_used(rows, used, expected, previous)
        if mapped is None:
            continue
        old = next(i for i, r in enumerate(previous) if (r["page"], r["row"]) == expected[:2])
        order = list(previous)
        order.insert(active, order.pop(old))
        if any(a["name"] != b["name"] for a, b in zip(order, rows)):
            continue
        if not same_nickname(order[active], rows[active]):
            continue
        if any(not same_nickname(a, b) for a, b in zip(order, rows)
               if (a["page"], a["row"], a["name"]) in used):
            continue
        matches.append((mapped, field == "pending"))
    return matches[0] if len(matches) == 1 else None


def recover_scene(c):
    """暂停期间游戏仍在运行。只在连续确认战斗界面后尝试退出。"""
    import scene
    watch = CaptureWatch(c, "resume")
    hits = 0
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        frame = watch.read()
        if frame is None or not frame.size:
            watch.unknown()
            hits = 0
            time.sleep(.4)
            continue
        if GS.has_refresh_dialog(frame):
            watch.known()
            KB.tap("ESC")
            time.sleep(.6)
            continue
        if F.dungeon_death.is_dead(frame):
            watch.known()
            if not F.dungeon_death.revive(c):
                return False
            hits = 0
            continue
        if scene.where(frame) != "other":
            watch.known()
            return True
        if F.hud_present(frame) >= F.HUD_ENTER_MIN and F.hp_ratio(frame) > 0:
            watch.known()
            hits += 1
            if hits >= 3:
                return gate.exit_dungeon(c)
        else:
            watch.unknown()
            hits = 0
        time.sleep(.35)
    watch.timeout()
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-role-limit", type=int, default=0, choices=range(31), metavar="0..30")
    ap.add_argument("--characters", type=int, default=1, help="最多刷几个角色")
    ap.add_argument("--fight-seconds", type=float, default=200)
    ap.add_argument("--dry-run", action="store_true", help="只看会怎么做，不真刷")
    ap.add_argument("--only", default=None,
                    help="只刷这些角色（逗号分隔，空=不限）")
    ap.add_argument("--skip", default=None,
                    help="跳过这些角色（逗号分隔）")
    ap.add_argument("--training-role", choices=sorted(SG.CLASS_BY_NAME))
    args = ap.parse_args()
    if args.dry_run:
        print("[dry-run] 仅检查参数，未操作游戏。实测请使用 --training-role 角色名")
        return 0

    path = Path(os.environ["ANNA_PROGRESS"]) if os.environ.get("ANNA_PROGRESS") else None
    saved = None
    if path and not args.training_role and os.environ.get("ANNA_RESUME") == "1":
        try:
            saved = json.loads(path.read_text(encoding="utf8"))
            previous = saved["args"]
            if previous != vars(args):
                print("[恢复] 轮换参数已改变，请恢复上次设置或选择重新开始。上次参数", previous)
                return 1
        except (ValueError, OSError, KeyError, TypeError) as exc:
            print(f"[恢复] 无法读取进度，未操作游戏：{exc}")
            return 1

    only = name_list(args.only)
    skip = name_list(args.skip)
    if only or skip:
        print(f"  角色过滤：only={only or '不限'} / skip={skip or '无'}", flush=True)

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)
    if args.training_role:
        with bg.ForegroundController(win.hwnd) as fg:
            return training(fg, args.training_role, args.fight_seconds)

    # 窗口必须完整落在屏幕内，否则按窗口裁剪的截图会越界、整条流程都判错
    try:
        import fix_window
        fix_window.main()
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] 检查窗口位置失败：{exc}")

    # 分辨率预检：界面启动前查过一次，直接跑脚本时这里再查一次
    # （用户 2026-12-13：分辨率不对时界面坐标会全错，事先提醒）
    try:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(win.hwnd), ctypes.byref(r))
        cw, ch = r.right - r.left, r.bottom - r.top
        print(f"  [窗口] 游戏客户区 {cw}×{ch}", flush=True)
        if cw > 0 and ch > 0 and (cw < 1280 or ch < 720
                                  or abs(cw / ch - 16 / 9) > 0.01):
            print(f"  [警告] 游戏客户区 {cw}×{ch}，不是 16:9 或小于 1280×720 —— "
                  f"界面坐标和识别会出错。请把游戏改成 1280×720 或 2560×1440，"
                  f"改完重开游戏最可靠。", flush=True)
    except Exception:  # noqa: BLE001
        pass

    switches = 0
    total_ok = 0
    run_no = 0
    #: **按面板行号**记录已经打过的角色，不是按名字 ——
    #: 同一个名字可以有好几个号（用户 2026-12-15：第一页有两个「塞特」），
    #: 按名字去重会把第二个塞特直接跳过，看起来就是「不换人」。
    used: set[tuple[int, int, str]] = set()
    #: 角色级刷新计数（用户 2026-12-14）：每个角色总共最多刷 max_refresh 次，
    #: **进本不重置、换角色才重置**。字典以便传引用给 filter_gate 累加。
    refresh_counter: dict = {"used": 0}

    with bg.ForegroundController(win.hwnd, recover=True) as fg:
        c = fg._ctrl

        if saved and not recover_scene(c):
            print("[恢复] 无法确认游戏界面，已保留断点，请回城后继续")
            return 1
        if not back_to_town(c):
            print("回不到城镇，停")
            return 1
        cur_row, cur_name, rows, geom = identify_current(c)
        if saved and not cur_name and confirm_moved_role(saved["rows"], rows, saved["pending"] or saved["current"]):
            cur_row, cur_name = rows[0]["row"], rows[0]["name"]
        current = next((row for row in rows if row["current"]), None)
        if current is None or not cur_name:
            print("[中止] 无法确认当前角色", flush=True)
            return 1
        current_id = (current.get("page", 1), cur_row, cur_name)
        skip_current = (not current["attempts"] or current.get("blocked")
                        or not pick_allowed(cur_name, only, skip))
        use_skills_for(cur_name)

        # 波动门筛选：挑本、刷新、优先级都在这里（配置在 poc/wavegate_filter.json）
        fcfg = saved["filter"] if saved else GF.load_config()
        print(f"  波动门筛选：接受 {len(fcfg.get('accept_colors') or [])} 档颜色，"
              f"最多刷新 {fcfg.get('max_refresh')} 次，"
              f"保留奖励次数 {fcfg['burn_target'] if fcfg.get('burn_to_three') else '关闭'}", flush=True)

        pending = None
        events = []
        after_switch = bool(saved)
        if saved:
            restored = restore_positions(saved, rows)
            if restored is None:
                print("[恢复] 账号、角色或面板顺序无法核对，保留断点，停止操作")
                return 1
            used, switched = restored
            switches = saved["switches"] + int(switched)
            total_ok, run_no = saved["total"], saved["run"]
            events = saved["events"]
            if not switched:
                skip_current = skip_current or saved["done"]
                refresh_counter["used"] = saved["refresh"]
            for event in events:
                _reward_event(**event)
            print(f"[恢复] 已参与 {len(used)} 个角色，成功 {total_ok} 趟，当前 {cur_name}")

        last_progress = None

        def checkpoint(reason=""):
            nonlocal last_progress
            if not path:
                return
            done = len(used) - int(current_id in used and not skip_current)
            state = dict(args=vars(args), filter=fcfg, current=current_id, pending=pending, used=sorted(used),
                         rows=[{k: r.get(k) for k in ("page", "row", "name", "signature")}
                               for r in rows], done=skip_current, completed=done,
                         switches=switches, total=total_ok, run=run_no, events=events,
                         refresh=refresh_counter["used"], reason=reason)
            save_progress(path, state)
            progress = f"{done}/{args.characters} · {cur_name} · {total_ok} 趟"
            if progress != last_progress:
                print(f"@anna-progress {progress}", flush=True)
                last_progress = progress

        def record(kind, **data):
            events.append(dict(kind=kind, **data))
            checkpoint()
            _reward_event(kind, **data)

        refresh_counter["save"] = checkpoint
        checkpoint()

        def run_one(**kwargs):
            nonlocal run_no, total_ok
            run_no += 1
            role = cur_name or "未识别"
            identity = {"role": role, "slot": len(used), "run": run_no}
            record("start", **identity)
            claims = []

            def on_claim(rec):
                claims.append(rec)
                record("claim", **identity, item=rec)

            GS.claim_listener = on_claim
            try:
                result = F.run_once(c, args.fight_seconds, run_no=run_no,
                                    char_name=role, **kwargs)
            finally:
                GS.claim_listener = None
            print(f"  结果：{result}", flush=True)
            if result.notes:
                print(f"  备注：{result.notes}", flush=True)
            print(format_run_rewards(claims), flush=True)
            total_ok += int(result.ok)
            if result.cleared:
                record("clear", **identity)
            else:
                checkpoint()
            return result

        abort_reason = ""
        while True:
            if not skip_current:
                if after_switch and not F.open_after_switch(c):
                    abort_reason = "切号后未确认剧本快速入口响应，已保留进度"
                    break
                after_switch = False
                if not F.enter_wavegate(c, verbose=True):
                    abort_reason = "进不了波动门（选图界面走不到）"
                    break
                frame = c.post_screencap().wait().get()
                skip_current = gate.is_gate(frame) and gate.no_attempts_left(frame)

            if skip_current:
                checkpoint()
                if not back_to_town(c):
                    abort_reason = "换角色前回不到城镇"
                    break
                if len(used) >= args.characters:
                    break
                previous = rows
                for attempt in range(2):
                    _, _, rows, geom = identify_current(c, keep_open=True)
                    if geom and attempt and switches:
                        confirm_moved_role(previous, rows, current_id)
                    aligned = align_used(rows, used, current_id, previous) if geom else None
                    if aligned is not None:
                        break
                    actual = [(r.get("page", 1), r["row"]+1, r["name"]) for r in rows if r["current"]]
                    print(f"  [panel] 预期切号前第 {current_id[0]} 页第 {current_id[1]+1} 行"
                          f" {current_id[2]}，现高亮 {actual}，行数 {len(previous)} → {len(rows)}"
                          + ("，重新读取一次" if not attempt else ""), flush=True)
                    if geom:
                        PR.close_panel(c, geom)
                if aligned is None:
                    rows = previous
                    abort_reason = "面板当前角色或位置与预期不符，暂停轮换"
                    break
                used = aligned
                active = next(r for r in rows if r["current"])
                current_id = (active["page"], active["row"], cur_name)
                nxt = next_role(rows, used, only, skip, args.per_role_limit)
                if nxt is None:
                    print("没有更多符合条件的角色，结束轮换", flush=True)
                    KB.tap("ESC")
                    break
                pending = (nxt.get("page", 1), nxt["row"], nxt["name"])
                checkpoint()
                if not PR.switch_to(c, geom, pending[1], page=pending[0]):
                    abort_reason = f"切换到「{nxt['name']}」失败"
                    break
                switches += 1
                current_id, pending = pending, None
                after_switch = True
                refresh_counter = {"used": 0, "save": checkpoint}
                cur_name = nxt["name"]
                use_skills_for(cur_name)
                skip_current = False
                checkpoint()
                continue

            used.add(current_id)
            checkpoint()
            print(f"\n########## 角色 {cur_name} 第 {len(used)} 段 ##########", flush=True)
            if not SG.load_config().get("loop", {}).get("attack_cycle"):
                abort_reason = f"{cur_name} 未配置输出循环，请先在技能组中设置"
                break
            r = run_one(filter_cfg=fcfg, refresh_counter=refresh_counter)
            if r.stop_reason in ("revive_failed", "entry_unconfirmed"):
                abort_reason = "未确认复活或副本状态，暂停回城和切号"
                break
            if r.stop_reason == "claim_pending":
                abort_reason = "宝箱仍未领取，请检查选图界面和领奖日志"
                break
            if r.stop_reason == "filter_error":
                abort_reason = "无法确认筛选结果，未额外消耗奖励次数"
                break
            if r.filter_failed:
                if fcfg.get("burn_to_three"):
                    fallback = GF.fallback_config(fcfg)
                    print("[保底] " + ("按完整优先级选取，包含未勾选项" if fallback else "快速进入任意副本"), flush=True)
                    extra = burn_attempts(c, target=fcfg["burn_target"],
                                          fight_seconds=args.fight_seconds,
                                          run_one=lambda: run_one(filter_cfg=fallback,
                                                                  refresh_counter=refresh_counter))
                    if extra is None:
                        abort_reason = "保底选图或战斗状态异常，暂停后续操作"
                        break
                skip_current = True
                continue
            time.sleep(1.5)

    print(f"\n=== 结束：成功 {total_ok} 趟，切换过 {switches} 次角色 ===")
    if abort_reason:
        checkpoint(abort_reason)
        print(f"=== 中止原因：{abort_reason} ===")
    else:
        if path:
            path.unlink(missing_ok=True)
        print("=== 正常完成===")
    return 0 if not abort_reason else 1


if __name__ == "__main__":
    raise SystemExit(main())
