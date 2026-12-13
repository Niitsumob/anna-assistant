"""每日任务调度：串起邮件 / 签到 / 日常奖励。

这是 M2 的第一个可运行整体。设计上刻意保持简单：
每个子任务都自己负责「回城 → 打开 → 操作 → 关闭」，
失败不会影响后面的任务，最后统一回城。

跑法：
    python poc\\run_daily.py            # 全套
    python poc\\run_daily.py --only mail
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import m0_lib as L  # noqa: E402
import task_mail  # noqa: E402
import task_reward  # noqa: E402
import task_signin  # noqa: E402
import ui_state  # noqa: E402

OUT = L.OUT_DIR / "daily_runs"


@dataclass
class RunReport:
    started: str = ""
    finished: str = ""
    tasks: dict = field(default_factory=dict)
    final_state: str = ""
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return all(v.get("ok") for v in self.tasks.values())


def ensure_clean(ctrl, label: str, max_esc: int = 6) -> bool:
    """压回干净城镇。失败返回 False。"""
    for _ in range(max_esc):
        frame = ctrl.post_screencap().wait().get()
        st, sc = ui_state.detect(frame)
        if st == "town" and sc.get("_mass", 1) <= ui_state.TOWN_MASS_MAX:
            return True
        ctrl.post_click_key(0x1B).wait()
        time.sleep(1.3)
    frame = ctrl.post_screencap().wait().get()
    st, sc = ui_state.detect(frame)
    print(f"  [warn] {label}: 无法回到干净城镇（{st}, mass={sc.get('_mass', 0):.2f}）",
          flush=True)
    return False


def run_daily(only: list[str] | None = None) -> RunReport:
    win = H.find_game()
    if not win:
        raise SystemExit("没找到游戏窗口")
    hwnd = win.hwnd

    rep = RunReport()
    t0 = time.time()
    rep.started = time.strftime("%Y-%m-%d %H:%M:%S")

    order = ["mail", "signin", "reward"]
    if only:
        order = [x for x in order if x in only]

    with bg.ForegroundController(hwnd) as fg:
        for name in order:
            print(f"\n=== {name} ===", flush=True)
            if not ensure_clean(fg._ctrl, name):
                rep.tasks[name] = {"ok": False, "detail": "无法回到城镇"}
                continue
            try:
                if name == "mail":
                    r = task_mail.run(fg._ctrl)
                elif name == "signin":
                    r = task_signin.run(fg._ctrl)
                else:
                    r = task_reward.run(fg._ctrl)
                print(f"  {r}", flush=True)
                rep.tasks[name] = {"ok": r.ok, "detail": str(r)}
            except Exception as exc:  # noqa: BLE001
                print(f"  [error] {name}: {exc}", flush=True)
                rep.tasks[name] = {"ok": False, "detail": f"exception: {exc}"}
            time.sleep(0.8)

        ensure_clean(fg._ctrl, "final")
        rep.final_state = ui_state.detect(fg.shot())[0]

    rep.duration_s = round(time.time() - t0, 1)
    rep.finished = time.strftime("%Y-%m-%d %H:%M:%S")

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(asdict(rep), ensure_ascii=False, indent=2),
                    encoding="utf-8")

    print("\n=== 汇总 ===")
    for k, v in rep.tasks.items():
        print(f"  {k:8} {'OK' if v['ok'] else 'FAIL'}  {v['detail'][:110]}")
    print(f"  总耗时 {rep.duration_s}s，终态 {rep.final_state}")
    print(f"  写入 {path}")
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None,
                    help="只跑指定的任务：mail / signin / reward")
    args = ap.parse_args()
    rep = run_daily(args.only)
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
