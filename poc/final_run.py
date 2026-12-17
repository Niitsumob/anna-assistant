"""最后一次验收：完整跑一趟 + 把领奖每一步都截图存下来。

目的：
  1. 确认整趟能通关
  2. 把「领取奖励」点击前后的画面都存下来，
     等用户发正确的点击位置截图后，对比就知道差在哪

注意：进本次数只剩 1 次，所以只跑一趟，中间不做多余的进出。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from image_io import write_image
import bg  # noqa: E402
import dungeon_farm as F  # noqa: E402
import dungeon_gate as gate  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import m0_lib as L  # noqa: E402

OUT = L.OUT_DIR / "final"


def snap(ctrl, tag: str):
    frame = ctrl.post_screencap().wait().get()
    OUT.mkdir(parents=True, exist_ok=True)
    L.save_png(frame, OUT / f"{tag}.png")
    return frame


def main():
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    KB.set_target(win.hwnd)
    OUT.mkdir(parents=True, exist_ok=True)

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl

        print("=== 1. 回选图界面 ===", flush=True)
        if not F.enter_wavegate(c, verbose=True):
            print("到不了选图界面，中止")
            return 1
        frame = snap(c, "01_gate")

        print("=== 2. 领奖（详细记录）===", flush=True)
        xy = gate.find(frame, "gate_claim_btn.png")
        print(f"  模板找到领取奖励：{xy}", flush=True)
        snap(c, "02_before_claim")
        gate.claim_reward(c, settle=2.0, verbose=True)
        snap(c, "03_after_claim")
        time.sleep(1.5)
        snap(c, "04_after_claim_1p5s")
        # 顺便存一下奖励那一块的放大图
        try:
            import cv2
            f = c.post_screencap().wait().get()
            crop = f[270:330, 1060:1230]
            if crop.size:
                write_image(str(OUT / "05_reward_zone.png"), crop)
                big = cv2.resize(crop, None, fx=4, fy=4,
                                 interpolation=cv2.INTER_NEAREST)
                write_image(str(OUT / "06_reward_zone_big.png"), big)
        except Exception as exc:  # noqa: BLE001
            print(f"  存奖励区截图失败：{exc}", flush=True)

        print("=== 3. 进本 + 刷图 ===", flush=True)
        if not gate.enter_any_dungeon(c, verbose=True):
            print("进不去副本，中止")
            return 1

        runner_ok = F.start_battle_wait(c, verbose=True)
        if not runner_ok:
            print("没等到进副本")
            return 1

        from skill_groups import GroupRunner, load_config
        r = GroupRunner(c, load_config())
        ob = r.open_buff_name()
        if ob:
            r.run(ob, force=True)
            time.sleep(0.8)
            print(f"  已放开局 BUFF（{ob}）", flush=True)

        out = F.fight(c, max_seconds=240, verbose=True)
        print(f"  战斗结果：{out}", flush=True)
        snap(c, "10_after_fight")

        print("=== 4. 通关后领奖 ===", flush=True)
        frame = c.post_screencap().wait().get()
        if gate.is_gate(frame):
            print("  回到选图界面", flush=True)
            snap(c, "11_gate_after_clear")
            gate.claim_reward(c, settle=2.0, verbose=True)
            snap(c, "12_after_clear_claim")
            time.sleep(1.5)
            snap(c, "13_after_clear_claim_1p5s")
        else:
            print(f"  不在选图界面（{frame is not None}），尝试退出", flush=True)
            gate.exit_dungeon(c, verbose=True)
            snap(c, "11_after_exit")

    print(f"\n截图都在 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
