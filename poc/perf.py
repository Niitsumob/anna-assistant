"""性能测量：实际界面任务的端到端耗时。

M3 会需要这些数字来定战斗循环的频率。这里是界面任务的基线：

  screenshot   单帧截图（FramePool / DXGI）
  detect       单次界面状态识别（4 个模板 + 面板面积）
  click        单次点击（含 60ms 按下）
  esc          单次 ESC（含等待）
  to_town      从面板状态回城的完整耗时

跑法：
    python poc\perf.py
"""

from __future__ import annotations

import gc
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR / "perf"


def measure(fn, n=20, warmup=3):
    for _ in range(warmup):
        fn()
    times = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t) * 1000)
    return {
        "n": n,
        "median_ms": round(statistics.median(times), 2),
        "mean_ms": round(statistics.mean(times), 2),
        "min_ms": round(min(times), 2),
        "max_ms": round(max(times), 2),
        "p95_ms": round(sorted(times)[int(len(times) * 0.95) - 1], 2),
    }


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    OUT.mkdir(parents=True, exist_ok=True)

    results = {}
    frames = {}

    print("=== 截图 ===", flush=True)
    for sc in ("FramePool", "DXGI_DesktopDup_Window"):
        try:
            c = H.make_ctrl(hwnd, "Seize", "Seize", sc)
            r = measure(lambda: c.post_screencap().wait().get(), n=30)
            results[f"screencap_{sc}"] = r
            frames[sc] = c.post_screencap().wait().get()
            print(f"  {sc:26} median={r['median_ms']}ms  p95={r['p95_ms']}ms", flush=True)
            c.post_inactive().wait()
            del c
            gc.collect()
            time.sleep(0.3)
        except Exception as exc:  # noqa: BLE001
            print(f"  {sc}: {exc}", flush=True)

    print("\n=== 界面识别 ===", flush=True)
    frame = frames.get("FramePool")
    if frame is None:
        frame = frames.get("DXGI_DesktopDup_Window")
    if frame is not None:
        r = measure(lambda: ui_state.detect(frame), n=50)
        results["detect"] = r
        print(f"  detect（4 模板 + 面板面积）  median={r['median_ms']}ms  "
              f"p95={r['p95_ms']}ms", flush=True)

        r = measure(lambda: ui_state.panel_mass(frame), n=50)
        results["panel_mass"] = r
        print(f"  panel_mass 单独             median={r['median_ms']}ms", flush=True)

        r = measure(lambda: ui_state.scores(frame), n=50)
        results["scores"] = r
        print(f"  scores（仅模板）            median={r['median_ms']}ms", flush=True)

    print("\n=== 动作 ===", flush=True)
    with bg.ForegroundController(hwnd) as fg:
        ui_state.to_clean_town(fg, verbose=False)

        r = measure(lambda: fg.click((640, 400)), n=10, warmup=1)
        results["click"] = r
        print(f"  click（含 60ms 按下）       median={r['median_ms']}ms", flush=True)

        r = measure(lambda: fg.esc(0.0), n=10, warmup=1)
        results["esc_no_wait"] = r
        print(f"  esc（不等）                 median={r['median_ms']}ms", flush=True)

        # 回城：从打开面板的状态恢复
        def _cycle():
            ui_state.to_menu_open(fg, verbose=False)
            ui_state.to_clean_town(fg, verbose=False)

        r = measure(_cycle, n=5, warmup=0)
        results["menu_open_and_close"] = r
        print(f"  开菜单+关菜单               median={r['median_ms']}ms", flush=True)

        ui_state.to_clean_town(fg, verbose=False)

    path = OUT / "perf.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
