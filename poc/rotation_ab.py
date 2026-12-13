"""轮转方案对比：在训练场召怪，比较几套技能顺序的 25 秒伤害。

训练场右侧「战斗测定」会自动累计总伤害，所以只要：
  1. 状态重置 → 总伤害归零
  2. 开始测定
  3. 跑一套轮转
  4. 截图，人工读「总伤害」

因为读数需要 OCR，这里改成**间接指标**：怪物血量条 / 怪物是否消失。
但更简单的是——直接多跑几套，截图存档，人工比一眼。

实用做法：
  每套方案跑 20 秒，跑完立刻截图存盘。
  四个方案跑完再一起看，肉眼比对总伤害数字。

跑法：
    python poc\\rotation_ab.py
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

OUT = L.OUT_DIR / "m3" / "ab"

SUMMON_BTN = (1045, 315)
REMOVE_BTN = (1192, 315)
START_MEASURE = (1113, 505)
RESET_BTN = (1210, 552)

VK = {
    "A": 0x41, "S": 0x53, "D": 0x44, "F": 0x46, "G": 0x47,
    "C": 0x43, "V": 0x56, "6": 0x36, "5": 0x35,
    "Q": 0x51, "W": 0x57, "E": 0x45, "R": 0x52, "T": 0x54,
    "SPACE": 0x20,
}

# 四套方案
PLANS = {
    "p1_main_only": ["A", "S", "D", "F", "V", "6"],
    "p2_main_plus_chain": ["A", "S", "D", "F", "V", "6", "Q", "W", "E", "R", "T"],
    "p3_with_C": ["A", "S", "D", "F", "C", "V", "6", "Q", "W", "E", "R", "T"],
    "p4_with_burst5": ["A", "S", "D", "F", "V", "6", "5", "Q", "W", "E", "R", "T"],
}

SECONDS = 20.0
KEY_GAP = 0.16


def click(ctrl, xy, settle=1.2):
    ctrl.post_touch_move(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.22)
    ctrl.post_touch_down(int(xy[0]), int(xy[1])).wait()
    time.sleep(0.04)
    ctrl.post_touch_up().wait()
    time.sleep(settle)


def run_plan(ctrl, name: str, keys: list[str]) -> dict:
    # 清场
    click(ctrl, REMOVE_BTN, 1.0)
    click(ctrl, RESET_BTN, 1.2)
    # 召怪
    click(ctrl, SUMMON_BTN, 2.0)
    # 开始测定
    click(ctrl, START_MEASURE, 1.4)

    t0 = time.time()
    rounds = 0
    while time.time() - t0 < SECONDS:
        rounds += 1
        for k in keys:
            ctrl.post_click_key(VK[k]).wait()
            time.sleep(KEY_GAP)
        if rounds % 3 == 0:
            ctrl.post_click_key(VK["SPACE"]).wait()
            time.sleep(0.1)

    time.sleep(0.6)
    frame = ctrl.post_screencap().wait().get()
    L.save_png(frame, OUT / f"{name}.png")
    return {"plan": name, "keys": keys, "rounds": rounds,
            "duration": round(time.time() - t0, 1)}


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    results = []
    with bg.ForegroundController(win.hwnd) as fg:
        for name, keys in PLANS.items():
            print(f"\n=== {name} ===", flush=True)
            r = run_plan(fg._ctrl, name, keys)
            results.append(r)
            print(f"  {r['rounds']} 轮 / {r['duration']}s，截图已存", flush=True)
        # 收尾
        click(fg._ctrl, REMOVE_BTN, 1.0)
        click(fg._ctrl, RESET_BTN, 1.0)

    path = OUT / "rotation_ab.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print(f"\n写入 {path}")
    print("请对比 ab 目录下四张截图右侧的「总伤害」数字")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
