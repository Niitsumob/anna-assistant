"""只读检查：翻遍角色面板，打印每一页的角色名和 attempts 状态。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness as H
import bg
import panel_reader as PR

win = H.find_game()
if not win:
    print("没找到游戏窗口"); raise SystemExit(1)
with bg.ForegroundController(win.hwnd) as fg:
    c = fg._ctrl
    rows, geom, err = PR.read_panel(c, pages=-1, verbose=True)
    if err:
        print("失败:", err); raise SystemExit(1)
    print(f"\n共读到 {len(rows)} 行：")
    for r in rows:
        print(f"  P{r['page']} 行{r['row']:2} {r['name'] or '?':8} "
              f"次数={'有' if r['attempts'] else '无'} "
              f"{'当前' if r.get('current') else ''} "
              f"{'blocked:'+str(r['blocked']) if r.get('blocked') else ''}")
    # 按名字统计
    from collections import Counter
    names = Counter(r['name'] for r in rows if r['name'])
    dup = {n:c2 for n,c2 in names.items() if c2>1}
    print("\n同名角色:", dup or "无")
