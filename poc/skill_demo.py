"""技能栏识别演示：给一张截图，打印每格识别出的技能名和分数。

用法（在项目根目录）：
    python poc/skill_demo.py                      # 用默认回归截图
    python poc/skill_demo.py path/to/shot.png     # 指定截图
    python poc/skill_demo.py --live               # 从游戏窗口实时截一张再识别（需提权）

输出带颜色：≥0.9 绿、0.7~0.9 黄、<0.5 红（认不出）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))

import skill_recognizer as SR  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent


def _color(score: float) -> str:
    if score >= 0.90:
        return "\x1b[92m"      # 绿
    if score >= 0.70:
        return "\x1b[93m"      # 黄
    return "\x1b[90m"          # 灰（低置信）
RESET = "\x1b[0m"


def show(frame, title: str = "") -> None:
    frame = cv2.resize(frame, (1280, 720)) if frame.shape[:2] != (720, 1280) else frame
    res = SR.recognize_bar(frame)
    base = SR.measure_baseline(frame)
    if title:
        print(f"\n== {title} ==")
    for row, keys in (("top", SR.TOP_KEYS), ("bottom", SR.BOT_KEYS)):
        print(f"\n[{row}]")
        for col, key in enumerate(keys):
            item = res[row][key]
            bright = SR.slot_brightness(frame, col, row == "top")
            cd = SR.slot_cooldown_text(frame, col, row == "top")
            ref = base[row][col]
            mark = "CD?" if cd else ("变暗" if bright < ref * 0.65 else "   ")
            if item is None:
                print(f"  {key:8} {'—':<32} {mark} 亮度 {bright:.0f}/{ref:.0f}")
            else:
                c = _color(item["score"])
                print(f"  {key:8} {c}{item['name']:<28} {item['score']:.2f}{RESET} "
                      f"{mark} 亮度 {bright:.0f}/{ref:.0f}")


def main() -> int:
    args = [a for a in sys.argv[1:]]
    if "--live" in args:
        try:
            import preview
            import harness
            win = harness.find_game()
            if not win:
                print("没找到游戏窗口（需要管理员权限）")
                return 1
            frame = preview.capture_once(win.hwnd)
            if frame is None:
                print("抓图失败")
                return 1
            show(frame, "实时截图")
        except Exception as exc:  # noqa: BLE001
            print(f"实时截图失败：{exc}")
            return 1
        return 0
    path = Path(args[0]) if args else WORKSPACE / "poc" / "out" / "full_town_skillbar.png"
    frame = cv2.imread(str(path))
    if frame is None:
        print(f"读不到截图：{path}")
        return 1
    show(frame, str(path.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
