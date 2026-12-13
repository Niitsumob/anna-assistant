"""采样学习：波动门里「颜色档 → 会掉哪些奖励」的对应关系。

## 为什么需要

客户端资源里**没有**这层对应关系（掉落表在服务端），所以只能从实际画面里统计。
用户 2026-12-12 明确：这是**我们自己用的工具，不要放进界面**（用户不会用），
学完了把结果写进 `poc/wavegate_rewards_by_color.json`，界面直接读这份数据。

## 怎么用

    # 需要游戏在「波动门选图界面」，或者人在城镇（脚本会自己导航过去）
    python poc/learn_reward_tiers.py --rounds 5

    # 只统计不刷新（金币够的话多刷几轮更准）
    python poc/learn_reward_tiers.py --rounds 1 --no-refresh

    # 先看它认出了什么，不写文件
    python poc/learn_reward_tiers.py --rounds 1 --dry-run

每轮：扫描当前这批节点（颜色 + 奖励）→ 累加统计 → 点「刷新」重新随机。
最后按「某颜色下出现过的奖励」汇总，出现次数越多的越可信。

## 输出

    {
      "_meta": {"rounds": 5, "samples": 37, "ts": 1765...},
      "blue":   {"HQ_1001_CHIP": 12, ...},
      "green":  {...}, "yellow": {...}, "red": {...}, "purple": {...}, "rainbow": {...}
    }

`--threshold 0.5` 可以把只出现过一两次的「噪音」滤掉（占比低于阈值的不写）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import entry_ui  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import ui_coords  # noqa: E402
import ui_state  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
DEFAULT_OUT = WORKSPACE / "poc" / "wavegate_tiers.json"
HUD_ENTRY = (1200, 655)      # 城镇右下角「剧本快速入口」


def ensure_gate(c, verbose: bool = True, tries: int = 3) -> bool:
    """从城镇导航到「波动门选图界面」：入口 → 副本分类 → 特殊 → 波动门 → F5。"""
    for _ in range(tries):
        frame = c.post_screencap().wait().get()
        if GS.is_gate(frame):
            return True
        st = ui_state.detect(frame)[0]
        if st == "town" or float((sc or {}).get("town", 0) or 0) >= 0.5:
            if verbose:
                print("  城镇 → 打开剧本快速入口", flush=True)
            ui_coords.click(c, HUD_ENTRY, settle=2.4)
            continue
        if entry_ui.is_entry(frame):
            if verbose:
                print("  入场系统 → 副本分类 → 特殊 → 波动门", flush=True)
            if entry_ui.prepare_wavegate(c, verbose=verbose):
                KB.tap("F5")
                time.sleep(2.6)
                continue
            return False
        # 其它界面（菜单/副本里）：ESC 往回退一步
        KB.tap("ESC")
        time.sleep(1.2)
    return GS.is_gate(c.post_screencap().wait().get())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=3, help="扫几轮（每轮之后刷新一次）")
    ap.add_argument("--no-refresh", action="store_true", help="不点刷新，只扫当前这一批")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件")
    ap.add_argument("--min-count", type=int, default=1,
                    help="出现次数少于这个的奖励不写（默认 1 = 全写）")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)

    stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    seen_per_color: dict[str, int] = defaultdict(int)   # 该颜色一共出现多少次（节点数）
    samples = 0

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        # 不在选图界面就先导航过去（副本分类 → 特殊 → 波动门）
        frame = c.post_screencap().wait().get()
        if not GS.is_gate(frame):
            print("不在波动门选图界面，尝试从城镇导航过去…", flush=True)
            if not ensure_gate(c):
                print("导航失败：请手动站在「波动门选图界面」再跑")
                return 1

        for r in range(1, args.rounds + 1):
            print(f"\n=== 第 {r}/{args.rounds} 轮 ===", flush=True)
            res = GS.scan(c, dry_run=False)     # dry_run=False：会逐个点节点读奖励
            if not res.get("ok"):
                print(f"  扫描失败：{res.get('error') or res}")
                break
            nodes = res["nodes"]
            good = [n for n in nodes if n.get("color") and n.get("rewards")]
            print(f"  认出 {len(nodes)} 个节点，其中 {len(good)} 个读到了奖励", flush=True)
            for n in nodes:
                color = n.get("color") or "?"
                rewards = n.get("rewards") or []
                print(f"    ({n['x']},{n['y']}) {color:<8} "
                      f"{len(rewards)} 个奖励 {' '.join(rewards[:4])}", flush=True)
                if color in ("?", None) or not rewards:
                    continue
                seen_per_color[color] += 1
                samples += 1
                for name in rewards:
                    if name and name != "?":
                        stats[color][name] += 1

            if r < args.rounds and not args.no_refresh:
                print("  刷新…", flush=True)
                if not GS.click_refresh(c):
                    print("  点不到刷新按钮，停")
                    break
                time.sleep(1.6)

    if not samples:
        print("\n一个样本都没采到（可能是奖励图标一个都没认出来，先看 gate_scan.py 的输出）")
        return 1

    out: dict = {"_meta": {"rounds": args.rounds, "samples": samples,
                           "ts": time.time()}}
    for color, rewards in sorted(stats.items()):
        keep = {k: v for k, v in sorted(rewards.items(), key=lambda kv: -kv[1])
                if v >= args.min_count}
        if keep:
            out[color] = keep

    print(f"\n=== 汇总（{samples} 个节点样本）===")
    for color, rewards in out.items():
        if color.startswith("_"):
            continue
        print(f"  {color:<8} {len(rewards)} 种：{list(rewards)[:6]}")
        print(f"           出现次数：{list(rewards.values())[:6]}")

    if args.dry_run:
        print("\n[dry-run] 没写文件")
        return 0
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    print(f"\n已写入 {args.out}")
    print("下一步：把这份数据接进 tools/ui/gate_filter_panel.py，按颜色分组显示")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
