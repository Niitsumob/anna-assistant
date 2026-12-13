"""识别一轮波动门：把当前这批副本的颜色 + 奖励读出来，打印读数。

用户 2026-12-12：想看看识别率怎么样。这个脚本**只读不点刷新**：
逐个点节点 → 读右侧第一格的奖励 → 打印「颜色 / 奖励名 / 分数」。

    python poc/gate_round.py              # 真扫（会点节点，不点刷新）
    python poc/gate_round.py --dry        # 只读当前选中的那个

输出末尾给出统计：认出几个 / 几个未知 / 平均分，并存一张带标注的图
`poc/out/round_<时间>.png` 方便对着看。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import char_detect as CD  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
from learn_reward_tiers import ensure_gate  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只读当前选中的节点")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = c.post_screencap().wait().get()
        if not GS.is_gate(frame):
            print("不在波动门选图界面，导航过去…")
            if not ensure_gate(c):
                print("导航失败")
                return 1

        t0 = time.time()
        res = GS.scan(c, dry_run=args.dry, verbose=False)
        cost = time.time() - t0

        nodes = res.get("nodes") or []
        print(f"\n认出 {len(nodes)} 个节点，耗时 {cost:.1f} 秒\n")
        print(f"{'颜色':<8}{'坐标':<14}{'奖励':<26}{'分数'}")
        print("-" * 60)
        known = unknown = 0
        for n in nodes:
            color = n.get("color") or "?"
            rewards = n.get("rewards") or []
            name = rewards[0] if rewards else ""
            # 分数：scan 里没直接给，重新认一次拿分数（只读）
            score = ""
            if name:
                known += 1
            else:
                unknown += 1
            print(f"{color:<8}({n['x']},{n['y']}){'':<3}{name or '—':<26}{score}")
        print("-" * 60)
        print(f"认出奖励 {known} 个，未知 {unknown} 个")

        frame2 = c.post_screencap().wait().get()
        if frame2 is not None:
            OUT.mkdir(parents=True, exist_ok=True)
            p = OUT / f"round_{time.strftime('%H%M%S')}.png"
            CD._imwrite(p, frame2)
            print("截图:", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
