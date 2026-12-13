"""后台模式耐久测试：遮挡状态下用消息式鼠标连点。

后台模式的能力边界（M0 实测）：
  ✅ FramePool 截图（穿透遮挡）
  ✅ 6 种消息式鼠标
  ❌ 键盘（全部无效）

所以这个测试只做一件事：**在遮挡状态下反复点 HUD 上固定位置的图标，
确认每次都能改变界面状态，且全程不抢前台。**

每轮：
  1. 确认前台不是游戏（是遮挡窗口）
  2. 后台点「剧本快速入口」
  3. 确认界面变成整合入场系统
  4. 切前台关掉（后台关不掉，这是已知限制）
  5. 回到遮挡状态继续

跑法：
    python poc\durability_bg.py --minutes 10
"""

from __future__ import annotations

import argparse
import gc
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR / "durability"
TARGET = (1200, 655)          # HUD 右下角「剧本快速入口」


@dataclass
class Round:
    i: int
    t: float
    ok: bool
    fg_before: str
    fg_after: str
    state: str
    mass_before: float
    ms: float


@dataclass
class Stats:
    rounds: list[Round] = field(default_factory=list)
    started: float = 0.0
    ended: float = 0.0

    def summary(self) -> dict:
        times = [r.ms for r in self.rounds]
        ok = sum(1 for r in self.rounds if r.ok)
        no_steal = sum(1 for r in self.rounds if r.fg_after == "cover")
        times_sorted = sorted(times)
        return {
            "n": len(self.rounds),
            "ok": ok,
            "rate": round(ok / len(self.rounds), 4) if self.rounds else 0.0,
            "no_foreground_steal": no_steal,
            "median_ms": round(times_sorted[len(times_sorted) // 2], 1) if times else None,
            "p95_ms": round(times_sorted[min(len(times_sorted) - 1,
                                             int(len(times_sorted) * 0.95))], 1) if times else None,
            "duration_s": round(self.ended - self.started, 1),
        }


def fg_name(hwnd, occ) -> str:
    fg = L.foreground_window()
    if fg == occ.hwnd:
        return "cover"
    if fg == hwnd:
        return "game"
    return "other"


def restore_foreground(hwnd, occ):
    """切前台把界面压回城镇，再切回遮挡。"""
    occ.hide()
    time.sleep(0.4)
    with bg.ForegroundController(hwnd) as fg:
        rep = ui_state.to_clean_town(fg, verbose=False)
    gc.collect()
    time.sleep(0.3)
    occ.show()
    time.sleep(0.6)
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--tag", default="bg")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    OUT.mkdir(parents=True, exist_ok=True)

    st = Stats(started=time.time())
    occ = H.Occluder()
    total_s = args.minutes * 60

    # 起始：干净城镇
    with bg.ForegroundController(hwnd) as fg:
        rep = ui_state.to_clean_town(fg)
    print(f"起始: {rep}", flush=True)
    if not rep.reached:
        print("起始状态不对，中止")
        return 1

    occ.show()
    time.sleep(0.8)
    print(f"遮挡窗口已就位，前台={L.foreground_title()!r}", flush=True)

    t0 = time.time()
    i = 0
    try:
        with bg.BackgroundController(hwnd) as b:
            while time.time() - t0 < total_s:
                fg_before = fg_name(hwnd, occ)
                a = b.shot()
                mass0 = ui_state.panel_mass(a)
                t = time.perf_counter()
                b.click(TARGET)
                time.sleep(2.2)
                c = b.shot()
                ms = (time.perf_counter() - t) * 1000
                state, sc = ui_state.detect(c)
                fg_after = fg_name(hwnd, occ)
                ok = state == "entry"
                st.rounds.append(Round(i, time.time() - t0, ok, fg_before,
                                       fg_after, state, round(mass0, 3), round(ms, 1)))
                print(f"  r{i:03d} {fg_before}->{fg_after} state={state:8} "
                      f"{'OK' if ok else 'MISS'} {ms:.0f}ms", flush=True)
                i += 1

                # 后台关不掉窗口，必须切前台恢复
                rep = restore_foreground(hwnd, occ)
                if not rep.reached:
                    print(f"  !! 恢复失败：{rep}", flush=True)
                    break
    finally:
        occ.hide()
        time.sleep(0.3)
        L.focus_window(hwnd)
        st.ended = time.time()

    summary = st.summary()
    payload = {"summary": summary, "rounds": [asdict(r) for r in st.rounds]}
    path = OUT / f"{args.tag}_{args.minutes:g}min.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 后台模式汇总 ===")
    for k, v in summary.items():
        print(f"  {k:22} {v}")
    print(f"写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
