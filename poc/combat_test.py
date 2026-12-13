"""战斗循环实测：训练场召怪 → 轮转技能 → 看怪物是否掉血/死亡。

判据设计：
  - 训练场右侧有「战斗测定 / 总伤害」计数器，但读它需要 OCR。
  - 更简单可靠的信号：**召唤出来的怪物所在的画面区域**。
    怪物活着时会动，被打会闪白，死了会消失。
  - 所以用「怪物区域的平均亮度 + diff」来判断有没有在打。

这个脚本只负责「收集数据」，用来确定：
  1. 哪些键真的能打出伤害
  2. 一轮技能要多久
  3. 怪物多久死

跑法：
    python poc\\combat_test.py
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

OUT = L.OUT_DIR / "m3"

# 训练场 UI 位置（1280x720）
SUMMON_BTN = (1045, 315)      # 召唤怪物
REMOVE_BTN = (1192, 315)      # 移除怪物
START_MEASURE = (1113, 505)   # 开始测定
RESET_BTN = (1210, 552)       # 状态重置

# 已验证会触发技能的键（顺序即轮转顺序）
ROTATION = [
    ("A", 0x41), ("S", 0x53), ("D", 0x44), ("F", 0x46),
    ("G", 0x47), ("H", 0x48), ("V", 0x56), ("E", 0x45),
    ("5", 0x35), ("6", 0x36),
]
DODGE_VK = 0x20               # SPACE

# 怪物可能出现的区域（屏幕中部，角色前方）
ARENA = (380, 250, 560, 380)


def region_stats(img):
    x, y, w, h = ARENA
    r = img[y:y + h, x:x + w].astype("float32")
    return {
        "mean": round(float(r.mean()), 2),
        "std": round(float(r.std()), 2),
    }


def diff(a, b, box=ARENA) -> float:
    x, y, w, h = box
    ra, rb = a[y:y + h, x:x + w], b[y:y + h, x:x + w]
    if ra.shape != rb.shape or ra.size == 0:
        return 0.0
    d = (abs(ra.astype("int16") - rb.astype("int16")).max(axis=2) > 20)
    return float(d.mean())


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    log = {"steps": [], "rotation": [n for n, _ in ROTATION]}

    with bg.ForegroundController(win.hwnd) as fg:
        # 1) 状态重置，保证干净
        fg.click(RESET_BTN); time.sleep(1.2)
        fg.click(REMOVE_BTN); time.sleep(1.0)
        base = fg.shot()
        L.save_png(base, OUT / "c0_empty.png")
        print(f"空场：{region_stats(base)}", flush=True)

        # 2) 召唤怪物
        fg.click(SUMMON_BTN); time.sleep(2.0)
        mob = fg.shot()
        L.save_png(mob, OUT / "c1_mob.png")
        print(f"召怪后：{region_stats(mob)}  diff={diff(base, mob):.3f}", flush=True)
        log["steps"].append({"step": "summon", "stats": region_stats(mob),
                             "diff": round(diff(base, mob), 4)})

        # 3) 开始测定
        fg.click(START_MEASURE); time.sleep(1.5)
        t_started = fg.shot()
        L.save_png(t_started, OUT / "c2_measure.png")

        # 4) 轮转技能，边打边采样
        print("\n=== 轮转开始 ===", flush=True)
        prev = fg.shot()
        t0 = time.time()
        round_no = 0
        while time.time() - t0 < 25:
            round_no += 1
            for name, vk in ROTATION:
                fg._ctrl.post_click_key(vk).wait()
                time.sleep(0.22)
                cur = fg.shot()
                d = diff(prev, cur)
                prev = cur
                log["steps"].append({
                    "t": round(time.time() - t0, 2),
                    "round": round_no,
                    "key": name,
                    "diff": round(d, 4),
                    "stats": region_stats(cur),
                })
            # 每隔两轮闪避一次
            if round_no % 2 == 0:
                fg._ctrl.post_click_key(DODGE_VK).wait()
                time.sleep(0.3)
            print(f"  第 {round_no} 轮结束  t={time.time()-t0:.1f}s  "
                  f"stats={region_stats(prev)}", flush=True)
            if round_no >= 8:
                break

        end = fg.shot()
        L.save_png(end, OUT / "c3_after.png")
        print(f"\n结束：{region_stats(end)}  diff(空场,结束)={diff(base, end):.3f}",
              flush=True)

        # 5) 收尾：移怪 + 重置
        fg.click(REMOVE_BTN); time.sleep(1.0)
        fg.click(RESET_BTN); time.sleep(1.0)

    path = OUT / "combat_test.json"
    path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
