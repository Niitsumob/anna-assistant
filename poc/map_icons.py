"""建立快捷菜单的图标坐标表。

做法：从城镇开始，打开快捷菜单，点一个图标，看界面变成什么状态，
然后回城。逐个图标验证。

只测**确认无害**的图标：背包、技能、任务、成就、宠物、时装、设置、整合入场系统。
**绝不点**：结束游戏、切换频道（可能断线）、角色变更（可能登出）、商城相关。

结果写到 poc/out/menu/icon_map.json，并打印表格。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR / "menu"
SHOTS = Path(__file__).resolve().parent.parent / "closers-maa" / "tests" / "screens" / "Menu"

COL_X = [387, 511, 635, 759, 883]
ROWS = {"r1": 208, "r2": 293, "r3": 383}
BOTTOM_Y = 527
BOTTOM_X = {"settings": 375, "entry": 479, "waiting": 583, "charswitch": 683,
            "channel": 784, "quit": 900}

# (标签, 坐标, 是否安全可测)
CANDIDATES = [
    ("character", (COL_X[0], ROWS["r1"]), True),
    ("bag", (COL_X[1], ROWS["r1"]), True),
    ("skill", (COL_X[2], ROWS["r1"]), True),
    ("pna", (COL_X[3], ROWS["r1"]), True),
    ("chip", (COL_X[4], ROWS["r1"]), True),
    ("quest", (COL_X[0], ROWS["r2"]), True),
    ("chat", (COL_X[1], ROWS["r2"]), True),
    ("guild", (COL_X[2], ROWS["r2"]), False),
    ("party", (COL_X[3], ROWS["r2"]), False),
    ("rank", (COL_X[4], ROWS["r2"]), True),
    ("achieve", (COL_X[0], ROWS["r3"]), True),
    ("pet", (COL_X[1], ROWS["r3"]), True),
    ("costume", (COL_X[2], ROWS["r3"]), True),
    ("wardrobe", (COL_X[3], ROWS["r3"]), True),
    ("wardrobe_book", (COL_X[4], ROWS["r3"]), True),
    ("settings", (BOTTOM_X["settings"], BOTTOM_Y), True),
    ("entry", (BOTTOM_X["entry"], BOTTOM_Y), True),
    ("waiting", (BOTTOM_X["waiting"], BOTTOM_Y), False),
]


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)

    results = []
    with bg.ForegroundController(hwnd) as fg:
        ui_state.to_town(fg)
        for label, xy, safe in CANDIDATES:
            if not safe:
                results.append({"label": label, "xy": xy, "state": "SKIPPED",
                                "note": "可能断线或登出，未测"})
                print(f"  SKIP {label:15} {xy}", flush=True)
                continue
            # 回到城镇
            rep = ui_state.to_town(fg)
            if not rep.reached:
                print(f"  !! 回不了城，中止（{rep}）", flush=True)
                break
            # 打开菜单
            rep = ui_state.to_menu_open(fg)
            if not rep.reached:
                print(f"  !! 打不开菜单，中止（{rep}）", flush=True)
                break
            before = fg.shot()
            fg.click(xy)
            time.sleep(1.8)
            after = fg.shot()
            state, scores = ui_state.detect(after)
            d = L.diff_ratio(before, after)
            L.save_png(after, SHOTS / f"menu_{label}.png")
            results.append({
                "label": label, "xy": list(xy), "state": state,
                "diff": round(d, 4),
                "scores": {k: round(v, 3) for k, v in scores.items()},
            })
            print(f"  {label:15} {xy} -> state={state:10} diff={d:.3f}", flush=True)

            # 如果是未知界面，按一次 ESC 退出，避免卡住
            if state == "unknown":
                fg.esc(1.0)
                st2, _ = ui_state.detect(fg.shot())
                if st2 == "unknown":
                    print("    仍在未知界面，再按一次 ESC", flush=True)
                    fg.esc(1.0)

    (OUT / "icon_map.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 结果 ===")
    for r in results:
        print(f"{r['label']:15} {str(r['xy']):14} -> {r['state']}")
    print(f"\n写入 {OUT / 'icon_map.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
