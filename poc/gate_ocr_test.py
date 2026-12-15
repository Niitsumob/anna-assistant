"""实测：强制只用 OCR 判「选图界面」，走一遍进本流程但不真打本。

用法（需提权）：
    python poc/gate_ocr_test.py            # 只判当前画面
    python poc/gate_ocr_test.py --walk     # 走完整进本流程（点开始战斗前停）

用户 2026-12-16：换 OCR 前先在实机上验证它单独能不能判准。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2
import dungeon_farm as F
import entry_ui
import gate_scan as GS
import harness as H
import keys as KB
import scene


def shot(ctrl):
    f = ctrl.post_screencap().wait().get()
    return cv2.resize(f, (1280, 720), interpolation=cv2.INTER_AREA) \
        if f.shape[:2] != (720, 1280) else f


def ocr_items(frame):
    return entry_ui._ocr_all(frame)


def report(tag, frame):
    items = ocr_items(frame)
    texts = [t for _x, _y, t, _s in items]
    anchors = [a for a in entry_ui.GATE_ANCHORS
               if any(a in t for t in texts)]
    tpl = GS.is_gate(frame)
    ocr = entry_ui.is_gate_by_ocr(frame)
    print(f"\n=== {tag} ===", flush=True)
    print(f"  模板判定 is_gate : {tpl}", flush=True)
    print(f"  OCR  判定        : {ocr}   锚点命中 {anchors}", flush=True)
    print(f"  where()          : {scene.where(frame)}", flush=True)
    print(f"  OCR 读到 {len(texts)} 条：{texts[:14]}", flush=True)
    return tpl, ocr, texts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--walk", action="store_true", help="走完整进本流程")
    args = ap.parse_args()

    win = H.find_game()
    if not win:
        print("没找到游戏窗口"); return 1
    KB.set_target(win.hwnd)
    ctrl = H.make_ctrl(win.hwnd, "Seize", "Seize", "FramePool")

    # **强制 OCR 模式**
    F._GATE_OCR_ONLY[0] = True
    print("[测试] 已强制只用 OCR 判选图界面（模板判定被跳过）", flush=True)

    try:
        frame = shot(ctrl)
        report("当前画面", frame)
        if not args.walk:
            return 0

        print("\n[测试] 开始走 enter_wavegate（会自动开面板、点分类、找波动门）",
              flush=True)
        ok = F.enter_wavegate(ctrl, verbose=True)
        print(f"\n[测试] enter_wavegate -> {ok}", flush=True)
        if not ok:
            return 1

        frame = shot(ctrl)
        report("走完后", frame)
        print("\n[测试] 到这一步就是「已经站在波动门选图界面」，"
              "没点开始战斗（不消耗次数）", flush=True)
        return 0
    finally:
        try:
            ctrl.post_inactive().wait()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
