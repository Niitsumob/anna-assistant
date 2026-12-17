"""从一张「副本状态面板」的原分辨率截图里，批量生成角色头像模板。

用法：
    python poc/build_char_templates.py <面板截图> 名字1 名字2 ...

截图必须是 **1280x720 的原分辨率游戏画面**（不是缩放过的截图），
这样裁出来的 36x33 头像和运行时截到的完全一致。

行顺序 = 名字参数顺序；名字传空字符串表示这行先跳过。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from image_io import read_image
import cv2  # noqa: E402

import char_detect as CD  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    shot = Path(sys.argv[1])
    names = sys.argv[2:]

    frame = read_image(str(shot))
    if frame is None:
        print(f"读不到 {shot}")
        return 1
    if frame.shape[1] != 1280:
        print(f"WARN 这张图是 {frame.shape[1]}x{frame.shape[0]}，不是 1280x720，"
              f"裁出来的模板会和运行时对不上")

    made = 0
    for i, name in enumerate(names):
        if not name or name == "-":
            continue
        patch = CD.row_portrait(frame, i)
        if patch is None:
            print(f"  第{i+1}行 裁不到")
            continue
        path = CD.save_template(name, patch)
        print(f"  第{i+1}行 -> {name}  {path}")
        made += 1

    print(f"\n生成 {made} 个模板，现在有：{CD.list_templates()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
