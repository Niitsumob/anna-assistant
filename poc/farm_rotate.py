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

    --only / --skip 只作用于「挑下一个角色」：当前已经站在副本里的这个角色
    不受限制（人都已经进去了），从它往后挑才过滤。

为什么「角色」要在城镇认：
    副本状态面板**只能在城镇打开**（选图界面上点那个图标没反应，实测）。

每个角色的技能组放 `poc/skills/<角色名>.json`；
没有这个文件就退回 `poc/skill_groups.json`（单角色老配置）。
"""

from __future__ import annotations

import argparse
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
import scene  # noqa: E402
import skill_groups as SG  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
SKILLS_DIR = WORKSPACE / "poc" / "skills"
DEFAULT_SKILLS = WORKSPACE / "poc" / "skill_groups.json"

#: 界面按 ANSI 颜色显示；控制台（Windows PowerShell）默认也认这几个 90~97 码
_COLOR_ANSI = {
    "blue": "94", "green": "92", "yellow": "93",
    "red": "91", "purple": "95", "rainbow": "96",
}
_COLOR_NAMES = {"blue": "蓝", "green": "绿", "yellow": "黄",
                "red": "红", "purple": "紫", "rainbow": "彩"}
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


def use_skills_for(name: str | None, verbose: bool = True) -> str:
    """切到某个角色的技能组配置，返回实际用的文件名。

    通用配置现在**故意是空的**（用户 2026-12-13：每个角色单独配），
    所以没专属配置的角色会「进本不放技能」—— 这里明确警告一句，
    免得下次看到「进本后不动」以为是程序坏了。
    """
    if name:
        path = SKILLS_DIR / f"{name}.json"
        if path.exists():
            SG.CONFIG = path
            if verbose:
                print(f"  技能组：{path.name}（角色 {name}）", flush=True)
            return path.name
    SG.CONFIG = DEFAULT_SKILLS
    cfg = SG.load_config(DEFAULT_SKILLS)
    empty = not (cfg.get("loop") or {}).get("attack_cycle")
    if verbose:
        extra = "（通用配置没有输出循环，这个角色不会放技能！）" if empty else ""
        print(f"  技能组：{DEFAULT_SKILLS.name}（默认，角色 {name or '未识别'}）"
              f"{extra}", flush=True)
    return DEFAULT_SKILLS.name


def back_to_town(ctrl, tries: int = 6, verbose: bool = True) -> bool:
    """回城镇。判据只用 `scene.where()`，不能用城镇 HUD 分数：
    **波动门选图界面是盖在城镇上的浮层，右下角城镇 HUD 依然可见**，
    那里 town 分数一样是 0.98 —— 按分数判会以为「已在城镇」直接返回。

    - `town`     → 到了
    - `result`   → 副本结算浮层：没有「脱离作战」，点「移动到区域城市」
    - 其它       → 按 ESC（快捷菜单/面板/入场系统/选图界面都是按一下关掉）

    每步都打日志（用户 2026-12-13：别的电脑上一直 ESC 却不说明原因，
    排查时只能靠猜）。失败时附上 town 分数，能直接看出是没认出来还是真不在城镇。
    """
    for i in range(tries):
        frame = ctrl.post_screencap().wait().get()
        where = scene.where(frame)
        if verbose:
            print(f"  [back] 第 {i + 1} 次判定：{where}", flush=True)
        if where == "town":
            if verbose:
                print("  已在城镇", flush=True)
            return True
        if where == "result":
            gate.click_move_to_town(ctrl, frame, verbose=verbose)
            time.sleep(2.4)
            continue
        KB.tap("ESC")
        time.sleep(1.6)
    frame = ctrl.post_screencap().wait().get()
    where = scene.where(frame)
    ok = where == "town"
    if verbose:
        msg = f"  回城镇{'成功' if ok else f'失败（{where}）'}"
        if not ok:
            try:
                import ui_state
                _st, sc = ui_state.detect(frame)
                msg += (f"，town 分数 {sc.get('town', 0):.2f}"
                        f"（低于 0.62 就认不出来；"
                        f"确保游戏是 1280×720 且右下角 HUD 没被遮挡）")
            except Exception:  # noqa: BLE001
                pass
        print(msg, flush=True)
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
    cur = next((r for r in rows if r["current"]), None)
    cur_row = cur["row"] if cur else None
    cur_name = cur["name"] if cur else None
    if verbose:
        print(f"  当前角色：{cur_name or '(认不出来)'}"
              f"（第 {cur_row + 1 if cur_row is not None else '?'} 行）", flush=True)
    return cur_row, cur_name, rows, geom


def burn_attempts(c, target: int = 3, fight_seconds: float = 200.0,
                  max_runs: int = 6, verbose: bool = True) -> int:
    """随便打几把，把「奖励可获得次数」耗到 <= target。

    为什么（用户 2026-12-12）：波动门每天恢复 3 次、上限 6。次数还剩 4~6 的时候
    换号会白白亏掉这几次，所以刷不到满意的副本时，先把次数打下去再换号。

    返回打了几把。
    """
    runs = 0
    for _ in range(max_runs):
        frame = c.post_screencap().wait().get()
        cur, _mx = GS.read_attempts(frame)
        if cur is None:
            if verbose:
                print("  读不到奖励次数，放弃消耗", flush=True)
            return runs
        if cur <= target:
            if verbose:
                print(f"  奖励次数已降到 {cur}，不用再打了", flush=True)
            return runs
        if verbose:
            print(f"  奖励次数 {cur} > {target}，随便打一把（第 {runs + 1} 把）",
                  flush=True)
        r = F.run_once(c, fight_seconds)     # 不带筛选：哪个本都能进
        runs += 1
        if verbose:
            print(f"   {r}", flush=True)
        time.sleep(1.5)
    return runs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--characters", type=int, default=1, help="最多刷几个角色")
    ap.add_argument("--fight-seconds", type=float, default=200)
    ap.add_argument("--dry-run", action="store_true", help="只看会怎么做，不真刷")
    ap.add_argument("--only", default=None,
                    help="只刷这些角色（逗号分隔，空=不限）")
    ap.add_argument("--skip", default=None,
                    help="跳过这些角色（逗号分隔）")
    args = ap.parse_args()

    only = name_list(args.only)
    skip = name_list(args.skip)
    if only or skip:
        print(f"  角色过滤：only={only or '不限'} / skip={skip or '无'}", flush=True)

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)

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
        if cw > 0 and ch > 0 and (cw < 1280 or ch < 720
                                  or abs(cw / ch - 16 / 9) > 0.01):
            print(f"  [警告] 游戏客户区 {cw}×{ch}，不是 16:9 或小于 1280×720 —— "
                  f"界面坐标和识别会出错。请把游戏改成 1280×720 或 2560×1440，"
                  f"改完重开游戏最可靠。", flush=True)
    except Exception:  # noqa: BLE001
        pass

    done_chars = 0
    total_ok = 0
    run_no = 0
    #: **按面板行号**记录已经打过的角色，不是按名字 ——
    #: 同一个名字可以有好几个号（用户 2026-12-15：第一页有两个「塞特」），
    #: 按名字去重会把第二个塞特直接跳过，看起来就是「不换人」。
    used: set[tuple[int, int, str]] = set()
    #: 角色级刷新计数（用户 2026-12-14）：每个角色总共最多刷 max_refresh 次，
    #: **进本不重置、换角色才重置**。字典以便传引用给 filter_gate 累加。
    refresh_counter: dict = {"used": 0}

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        if not back_to_town(c):
            print("回不到城镇，停")
            return 1
        cur_row, cur_name, rows, geom = identify_current(c)
        if cur_name and cur_row is not None:
            cur_page = next((rr["page"] for rr in rows
                             if rr.get("current")), 1)
            used.add((cur_page, cur_row, cur_name))
        use_skills_for(cur_name)

        # 波动门筛选：挑本、刷新、优先级都在这里（配置在 poc/wavegate_filter.json）
        fcfg = GF.load_config()
        print(f"  波动门筛选：接受 {len(fcfg.get('accept_colors') or [])} 档颜色，"
              f"最多刷新 {fcfg.get('max_refresh')} 次，"
              f"耗次数开关 {'开' if fcfg.get('burn_to_three') else '关'}", flush=True)

        abort_reason = ""
        while done_chars < args.characters:
            if not F.enter_wavegate(c, verbose=True):
                abort_reason = "进不了波动门（选图界面走不到）"
                print(f"\n[中止] {abort_reason}", flush=True)
                break

            frame = c.post_screencap().wait().get()
            if gate.is_gate(frame) and gate.no_attempts_left(frame):
                print("\n本角色次数已用完，准备切换角色", flush=True)
                if not back_to_town(c):
                    abort_reason = "换角色前回不到城镇"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                # 保持面板开着：后面马上要在面板里点行切角色
                cur_row, cur_name, rows, geom = identify_current(c, keep_open=True)
                nxt = None
                for r in rows:
                    if r["current"] or not r["attempts"] or not r["name"]:
                        continue
                    if (r.get("page", 1), r["row"], r["name"]) in used:
                        continue
                    # 「勘探中 / 露西申请中 / 解雇审核中」这类状态进不了副本（用户 2026-12-11）
                    if r.get("blocked"):
                        print(f"  跳过 {r['name']}（面板状态是"
                              f"{'红字' if r['blocked'] == 'red' else '橙字'}，进不了副本）",
                              flush=True)
                        continue
                    # 界面勾掉的角色（--skip）和没勾的（--only 之外）都不切。
                    # 当前角色（r["current"]）不受限制 —— 它已经站在副本里了。
                    if not pick_allowed(r["name"], only, skip):
                        print(f"  跳过 {r['name']}（不在这次的轮换名单里）", flush=True)
                        continue
                    nxt = r
                    break
                if nxt is None:
                    abort_reason = "面板里没有可切换的角色了（可能都被跳过名单过滤掉）"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                print(f"  切到第 {nxt['row'] + 1} 行：{nxt['name']}", flush=True)
                if args.dry_run:
                    print("  [dry-run] 到这里就停", flush=True)
                    break
                if not PR.switch_to(c, geom, nxt["row"],
                                    page=nxt.get("page", 1)):
                    abort_reason = f"切换到「{nxt['name']}」失败"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                done_chars += 1
                used.add((nxt.get("page", 1), nxt["row"], nxt["name"]))
                refresh_counter["used"] = 0        # 换角色 → 刷新额度重置
                use_skills_for(nxt["name"])
                continue

            # 还有次数：刷一趟
            run_no += 1
            print(f"\n########## 角色 {cur_name or '(未识别)'} 第 {done_chars + 1} 段 ##########",
                  flush=True)
            if args.dry_run:
                print("  [dry-run] 这里本该刷一趟", flush=True)
                break
            r = F.run_once(c, args.fight_seconds, filter_cfg=fcfg,
                           run_no=run_no, char_name=cur_name or "",
                           refresh_counter=refresh_counter)
            print(f"  结果：{r}", flush=True)
            if r.notes:
                print(f"  备注：{r.notes}", flush=True)
            # 这一趟领到了什么：从侧信道文件里捞本趟（run_no 匹配）的记录，
            # 按门颜色着色打在日志里（界面「运行日志」直接显示）
            try:
                claims = [rec for rec in GS.read_claims()
                          if int(rec.get("run") or 0) == run_no]
            except Exception:  # noqa: BLE001
                claims = []
            print(format_run_rewards(claims), flush=True)

            if r.stop_reason == "claim_pending":
                abort_reason = "宝箱仍未领取，请检查选图界面和领奖日志"
                break

            if r.filter_failed:
                # 筛选把刷新次数用完了也没挑到满意的：
                # 开了「耗次数」就把次数打到 3 再换号，否则直接换号
                if fcfg.get("burn_to_three"):
                    burn_attempts(c, target=3, fight_seconds=args.fight_seconds,
                                  verbose=True)
                print("\n筛选用尽，准备换角色", flush=True)
                if not back_to_town(c):
                    abort_reason = "换角色前回不到城镇"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                cur_row, cur_name, rows, geom = identify_current(c, keep_open=True)
                nxt = next((r2 for r2 in rows
                            if not r2["current"] and r2["attempts"] and r2["name"]
                            and (r2.get("page", 1), r2["row"], r2["name"]) not in used
                            and not r2.get("blocked")
                            and pick_allowed(r2["name"], only, skip)), None)
                if nxt is None:
                    abort_reason = "没有可切换的角色了"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                if args.dry_run:
                    print(f"  [dry-run] 本该切到 {nxt['name']}", flush=True)
                    break
                if not PR.switch_to(c, geom, nxt["row"],
                                    page=nxt.get("page", 1)):
                    abort_reason = f"切换到「{nxt['name']}」失败"
                    print(f"\n[中止] {abort_reason}", flush=True)
                    break
                done_chars += 1
                used.add((nxt.get("page", 1), nxt["row"], nxt["name"]))
                refresh_counter["used"] = 0        # 换角色 → 刷新额度重置
                use_skills_for(nxt["name"])
                continue

            total_ok += 1 if r.ok else 0
            time.sleep(1.5)

    print(f"\n=== 结束：成功 {total_ok} 趟，切换过 {done_chars} 次角色 ===")
    if abort_reason:
        print(f"=== 中止原因：{abort_reason} ===")
    else:
        print("=== 正常完成（达到设定的角色数）===")
    return 0 if not abort_reason else 1


if __name__ == "__main__":
    raise SystemExit(main())
