"""M0 耐久测试 v2（用固定位置的 HUD 图标做鼠标载荷）。

第一版用「快捷菜单里的背包图标」当鼠标载荷，两个问题：
  1. 快捷菜单可以被拖动、被翻页，图标位置跟着变 -> 点击落空
  2. 菜单一旦被拖动，`to_clean_town` 也要多花几步才恢复

第二版换成**右下角「剧本快速入口」图标**（1200, 655）：
  - 位置固定在 HUD 上，不随任何面板移动
  - 点击后果单一（打开整合入场系统），可逆（ESC 关闭）
  - 打开后有模板可以确认（Scene_EntrySystem）

三个载荷：
  KeyTap     ESC 切换快捷菜单，判定 = 面板面积增加
  ClickEntry 点右下角剧本入口，判定 = 状态变成 entry
  KeyHold    按住 → 1.5 秒，判定 = 世界画面变化

跑法：
    python poc\durability.py --minutes 30 --tag full
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_actions  # noqa: E402
import ui_state  # noqa: E402

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

OUT = L.OUT_DIR / "durability"


@dataclass
class Sample:
    t: float
    kind: str
    ok: bool
    ms: float
    state_before: str
    state_after: str
    note: str = ""


@dataclass
class Stats:
    samples: list[Sample] = field(default_factory=list)
    mem_start_mb: float = 0.0
    mem_end_mb: float = 0.0
    mem_peak_mb: float = 0.0
    started: float = 0.0
    ended: float = 0.0
    recovery_failures: int = 0

    def add(self, s: Sample):
        self.samples.append(s)

    def by_kind(self) -> dict[str, dict]:
        groups: dict[str, list[Sample]] = {}
        for s in self.samples:
            groups.setdefault(s.kind, []).append(s)
        out = {}
        for k, v in groups.items():
            times = [x.ms for x in v]
            ok = sum(1 for x in v if x.ok)
            out[k] = {
                "n": len(v),
                "ok": ok,
                "rate": round(ok / len(v), 4) if v else 0.0,
                "median_ms": round(statistics.median(times), 1) if times else None,
                "p95_ms": (round(sorted(times)[min(len(times) - 1, int(len(times) * 0.95))], 1)
                           if len(times) >= 2 else None),
            }
        return out


def find_pid(exe="CW.exe") -> int | None:
    if psutil is None:
        return None
    for p in psutil.process_iter(["pid", "name"]):
        if (p.info.get("name") or "").lower() == exe.lower():
            return p.info["pid"]
    return None


def proc_mb(pid: int | None) -> float:
    if not pid or psutil is None:
        return 0.0
    try:
        return psutil.Process(pid).memory_info().rss / (1024 * 1024)
    except Exception:  # noqa: BLE001
        return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--tag", default="full")
    ap.add_argument("--cycle-s", type=float, default=10.0)
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    hwnd = win.hwnd
    pid = find_pid()
    OUT.mkdir(parents=True, exist_ok=True)

    total_s = args.minutes * 60
    st = Stats(started=time.time())
    st.mem_start_mb = proc_mb(pid)
    st.mem_peak_mb = st.mem_start_mb

    print(f"目标 {args.minutes} 分钟，PID={pid}，起始内存 {st.mem_start_mb:.0f} MB",
          flush=True)

    with bg.ForegroundController(hwnd) as fg:
        rep = ui_state.to_clean_town(fg)
        print(f"起始: {rep}", flush=True)
        if not rep.reached:
            print("无法进入干净城镇，中止")
            return 1

        t0 = time.time()
        cycle = 0
        next_report = t0 + 60

        while time.time() - t0 < total_s:
            cycle += 1
            cyc_start = time.time()

            # ---------- KeyTap：ESC 打开快捷菜单
            before_frame = fg.shot()
            before, sc0 = ui_state.detect(before_frame)
            m0 = sc0.get("_mass", 0.0)
            t = time.perf_counter()
            fg.esc(1.0)
            after_frame = fg.shot()
            after, sc1 = ui_state.detect(after_frame)
            m1 = sc1.get("_mass", 0.0)
            opened = (m1 - m0) > 0.08
            st.add(Sample(time.time() - t0, "KeyTap", opened,
                          (time.perf_counter() - t) * 1000, before, after,
                          f"mass {m0:.2f}->{m1:.2f}"))

            # 收尾：不管开没开，压回干净城镇
            rec = ui_state.to_clean_town(fg, verbose=False)
            if not rec.reached:
                st.recovery_failures += 1
                print(f"  !! 第 {cycle} 轮恢复失败：{rec}", flush=True)

            # ---------- ClickEntry：点右下角剧本快速入口
            before_frame = fg.shot()
            before, _ = ui_state.detect(before_frame)
            t = time.perf_counter()
            fg.click(ui_actions.TOWN_ICON_DUNGEON)
            time.sleep(2.2)
            after_frame = fg.shot()
            after, sc2 = ui_state.detect(after_frame)
            entry_ok = after == "entry"
            st.add(Sample(time.time() - t0, "ClickEntry", entry_ok,
                          (time.perf_counter() - t) * 1000, before, after,
                          f"mass={sc2.get('_mass', 0):.2f}"))

            rec = ui_state.to_clean_town(fg, verbose=False)
            if not rec.reached:
                st.recovery_failures += 1
                print(f"  !! 第 {cycle} 轮恢复失败：{rec}", flush=True)

            # ---------- KeyHold：按住 → 1.5 秒
            before_frame = fg.shot()
            before, _ = ui_state.detect(before_frame)
            t = time.perf_counter()
            fg._ctrl.post_key_down(0x27).wait()
            time.sleep(1.5)
            fg._ctrl.post_key_up(0x27).wait()
            time.sleep(0.5)
            after_frame = fg.shot()
            d = L.diff_ratio(before_frame, after_frame)
            st.add(Sample(time.time() - t0, "KeyHold", d > 0.03,
                          (time.perf_counter() - t) * 1000, before, before,
                          f"diff={d:.3f}"))

            if pid:
                st.mem_peak_mb = max(st.mem_peak_mb, proc_mb(pid))

            now = time.time()
            if now >= next_report:
                elapsed = now - t0
                print(f"[{elapsed/60:5.1f} min] 循环 {cycle}，样本 {len(st.samples)}，"
                      f"内存 {proc_mb(pid):.0f} MB，恢复失败 {st.recovery_failures}",
                      flush=True)
                next_report = now + 60

            remain = args.cycle_s - (time.time() - cyc_start)
            if remain > 0:
                time.sleep(remain)

        st.ended = time.time()
        st.mem_end_mb = proc_mb(pid)
        ui_state.to_clean_town(fg)

    summary = {
        "minutes": args.minutes,
        "cycles": cycle,
        "duration_s": round(st.ended - st.started, 1),
        "mem_start_mb": round(st.mem_start_mb, 1),
        "mem_end_mb": round(st.mem_end_mb, 1),
        "mem_peak_mb": round(st.mem_peak_mb, 1),
        "recovery_failures": st.recovery_failures,
        "by_kind": st.by_kind(),
        "samples": [asdict(s) for s in st.samples],
    }
    path = OUT / f"{args.tag}.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 汇总 ===", flush=True)
    for kind, v in summary["by_kind"].items():
        print(f"{kind:12} n={v['n']:4} ok={v['ok']:4} rate={v['rate']:.1%} "
              f"median={v['median_ms']}ms p95={v['p95_ms']}ms", flush=True)
    print(f"内存 {summary['mem_start_mb']:.0f} -> {summary['mem_end_mb']:.0f} MB "
          f"(峰值 {summary['mem_peak_mb']:.0f})", flush=True)
    print(f"恢复失败 {summary['recovery_failures']} 次", flush=True)
    print(f"写入 {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
