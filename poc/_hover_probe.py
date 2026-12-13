"""探针：把鼠标悬停到波动门奖励格上，看提示框长什么样、在哪、OCR 能不能读。

只悬停不点击（除了点节点选中），跑完截图存 `poc/out/_hover_probe.png`。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import char_detect as CD  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
import ui_coords  # noqa: E402
from learn_reward_tiers import ensure_gate  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"


def main() -> int:
    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1
    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = c.post_screencap().wait().get()
        if not GS.is_gate(frame):
            print("不在选图界面，导航过去…")
            if not ensure_gate(c):
                print("导航失败")
                return 1
            frame = c.post_screencap().wait().get()
        res = GS.scan(frame, dry_run=True)
        nodes = res.get("nodes") or []
        print(f"节点 {len(nodes)} 个：", [(n["x"], n["y"], n["color"]) for n in nodes])
        if not nodes:
            return 1

        # 选一个节点（点它，右侧才显示这一关的奖励）
        node = nodes[0]
        print("点节点", (node["x"], node["y"]))
        ui_coords.click(c, (node["x"], node["y"]), settle=1.0)

        # 奖励格子的位置：用 gate_scan 的锚点推
        f = c.post_screencap().wait().get()
        slots = GS.slot_patches(f) if hasattr(GS, "slot_patches") else None
        print("奖励格数:", 0 if slots is None else len(slots))
        if slots:
            # 第 1 格的中心（基准窗是 51×51，按槽位公式换算成画面坐标）
            cx = int(GS.CANON_SLOT0[0] + GS.SLOT_W / 2.0)
            cy = int(GS.CANON_SLOT0[1] + GS.SLOT_H / 2.0)
        else:
            cx, cy = 876, 341
        print("悬停到", (cx, cy))
        c.post_touch_move(cx, cy)
        time.sleep(1.0)
        f2 = c.post_screencap().wait().get()
        CD._imwrite(OUT / "_hover_probe.png", f2)
        print("截图已存 _hover_probe.png")

        try:
            from rapidocr_onnxruntime import RapidOCR
            ocr = RapidOCR()
            results, _ = ocr(f2)
            print("整屏 OCR 结果：")
            for box, text, score in (results or []):
                if score and score > 0.5 and len(text.strip()) >= 2:
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    print(f"  ({min(xs):.0f},{min(ys):.0f}) {text}  {score:.2f}")
        except Exception as e:  # noqa: BLE001
            print("OCR 不可用:", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
