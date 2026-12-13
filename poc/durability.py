"""M0 耐久测试：30 分钟循环，记录成功率、耗时、内存。

三个 PoC 动作（对应方案 2.5 的三个节点）：

  KeyTap   : ESC 切换快捷菜单（界面快捷键）
  Click    : 点快捷菜单的 X 关闭（鼠标点击）
  KeyHold  : 按住方向键 1.5 秒（扩展键 / 长按）

每轮先确认状态、再动作、再校验，失败也记录下来继续。
全程不进入副本、不消费、不点危险图标。

每 60 秒打印一次进度和游戏进程内存，最后输出汇总并写 JSON。

跑法：
    python poc\durability.py --minutes 30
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

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import ui_actions  # noqa: E402
import ui_state  # noqa: E402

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

    def add(self, s: Sample):
        self.samples.append(s)

    def by_kind(self) -> dict[str, dict]:
        out = {}
        kind = {}
        for s in self.samples:
            kind.setdefault(s.kind, []).append(s)
        for k, v in kind.items():
            times = [x.ms for x in v]
            ok = sum(1 for x in v if x.ok)
            out[k] = {
                "n": len(v),
                "ok": ok,
                "rate": round(ok / len(v), 4) if v else 0.0,
                "median_ms": round(statistics.median(times), 1) if times else None,
                "p95_ms": (round(sorted(times)[int(len(times) * 0.95) - 1], 1)
                           if len(times) >= 2 else None),
            }
        return out


def find_pid(exe="CW.exe") -> int | None:
    for p in psutil.process_iter(["pid", "name"]):
        if (p.info.get("name") or "").lower() == exe.lower():
            return p.info["pid"]
    return None


def proc_mb(pid: int) -> float:
    try:
        return psutil.Process(pid).memory_info().rss / (1024 * 1024)
    except Exception:  # noqa: BLE001
        return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--tag", default="run1")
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
    st.mem_start_mb = proc_mb(pid) if pid else 0.0
    st.mem_peak_mb = st.mem_start_mb

    print(f"目标 {args.minutes} 分钟，PID={pid}，起始内存 {st.mem_start_mb:.0f} MB",
          flush=True)

    with bg.ForegroundController(hwnd) as fg:
        # 起始状态必须是干净城镇
        rep = ui_state.to_town(fg)
        print(f"起始: {rep}", flush=True)
        if not rep.reached:
            print("无法进入城镇，中止")
            return 1

        t0 = time.time()
        cycle = 0
        next_report = t0 + 60

        while time.time() - t0 < total_s:
            cycle += 1
            cyc_start = time.time()

            # --- KeyTap：ESC 打开菜单
            # 判定用「面板面积显著增加」而不是模板命中：快捷菜单可以被拖动、
            # 可以翻页，位置和布局都不固定，但「多出一大片深蓝面板」是稳定的信号。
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

            # --- Click：鼠标点快捷菜单里的「背包」图标
            # 实测：菜单里的图标位置在面板未拖动时是固定的，(513, 201)。
            # 面板一旦被拖动过，图标会跟着走，这时本项会失败——这是真实约束，
            # 记下来而不是掩盖它。
            if opened:
                t = time.perf_counter()
                fg.click(ui_actions.MENU_ICON_BAG)
                time.sleep(1.7)
                s2_frame = fg.shot()
                s2, sc2 = ui_state.detect(s2_frame)
                m2 = sc2.get("_mass", 0.0)
                st.add(Sample(time.time() - t0, "ClickBag", s2 == "bag",
                              (time.perf_counter() - t) * 1000, after, s2,
                              f"mass {m1:.2f}->{m2:.2f}"))
            # 无论如何压回干净城镇，下一步从同一个状态开始
            ui_state.to_clean_town(fg, verbose=False)

            # --- KeyHold：按住方向键 1.5 秒
            before, _ = ui_state.detect(fg.shot())
            if before == "town":
                t = time.perf_counter()
                a = fg.shot()
                fg._ctrl.post_key_down(0x27).wait()
                time.sleep(1.5)
                fg._ctrl.post_key_up(0x27).wait()
                time.sleep(0.5)
                b = fg.shot()
                d = L.diff_ratio(a, b)
                # 世界画面变化 > 3% 认为角色被移动了
                st.add(Sample(time.time() - t0, "KeyHold", d > 0.03,
                              (time.perf_counter() - t) * 1000, before, before,
                              f"diff={d:.3f}"))

            # --- 每 10 轮做一次「打开背包再关掉」的复合动作
            if cycle % 10 == 0:
                rep = ui_state.to_town(fg)
                if rep.reached:
                    menu = ui_state.to_menu_open(fg)
                    if menu.reached:
                        t = time.perf_counter()
                        a = fg.shot()
                        fg.click(ui_actions.MENU_ICON_BAG)
                        time.sleep(1.6)
                        b = fg.shot()
                        s, _ = ui_state.detect(b)
                        st.add(Sample(time.time() - t0, "OpenBag", s == "bag",
                                      (time.perf_counter() - t) * 1000,
                                      menu.final_state, s))
                        if s == "bag":
                            fg.esc(1.2)
                    ui_state.to_town(fg)
                    ui_state.to_menu_open(fg)
                    ui_state.to_town(fg)

            # --- 内存
            if pid:
                m = proc_mb(pid)
                st.mem_peak_mb = max(st.mem_peak_mb, m)

            # --- 每分钟报告
            now = time.time()
            if now >= next_report:
                elapsed = now - t0
                mem = proc_mb(pid) if pid else 0
                print(f"[{elapsed/60:5.1f} min] 循环 {cycle} 次，样本 {len(st.samples)} 条，"
                      f"内存 {mem:.0f} MB", flush=True)
                next_report = now + 60

            # 让出一点时间，别把机器打满
            remain = 10.0 - (time.time() - cyc_start)
            if remain > 0:
                time.sleep(remain)

        st.ended = time.time()
        st.mem_end_mb = proc_mb(pid) if pid else 0.0

        # 结束时确保回到干净城镇
        ui_state.to_town(fg)

    summary = {
        "minutes": args.minutes,
        "cycles": cycle,
        "duration_s": round(st.ended - st.started, 1),
        "mem_start_mb": round(st.mem_start_mb, 1),
        "mem_end_mb": round(st.mem_end_mb, 1),
        "mem_peak_mb": round(st.mem_peak_mb, 1),
        "by_kind": st.by_kind(),
        "samples": [asdict(s) for s in st.samples],
    }
    path = OUT / f"{args.tag}.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 汇总 ===", flush=True)
    for kind, v in summary["by_kind"].items():
        print(f"{kind:10} n={v['n']:4} ok={v['ok']:4} rate={v['rate']:.1%} "
              f"median={v['median_ms']}ms p95={v['p95_ms']}ms", flush=True)
    print(f"内存 {summary['mem_start_mb']:.0f} -> {summary['mem_end_mb']:.0f} MB "
          f"(峰值 {summary['mem_peak_mb']:.0f})", flush=True)
    print(f"写入 {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
