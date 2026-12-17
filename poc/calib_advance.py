"""校准「前进」判定区：必须避开左侧聊天框的白字。

问题：聊天框在 x 0~330, y 280~560，里面全是白色文字，
       面积能到 800+，完全盖住「前进」的信号。

「前进」标识的实际位置：y 约 320~400，
  在左侧时 x 约 60~200，在右侧时 x 约 1120~1260。

这个脚本在多个已知帧上试不同判定区，挑出最稳的一组。
"""

import sys
from pathlib import Path

from image_io import read_image
import cv2
import numpy as np

R = Path(r"C:\DSH\AIWORK")

FRAMES = [
    # (名称, 路径, 期望方向)
    ("after_run  右", R / "poc/out/m3/after_run.png", "right"),
    ("revived    右", R / "poc/out/m3/revived.png", "right"),
    ("run1_003   左", R / "poc/out/m3/run/run1_003.png", "left"),
    ("run1_009   左", R / "poc/out/m3/run/run1_009.png", "left"),
    ("run1_013   左", R / "poc/out/m3/run/run1_013.png", "left"),
    ("now_1437  无", R / "poc/out/m3/now_1437.png", "none"),
    ("settle    无", R / "poc/out/m3/settle_01.png", "none"),
]

CANDIDATES = {
    "A 白 窄": dict(kind="white", left=(30, 315, 200, 95), right=(1050, 315, 210, 95),
                    min_px=300),
    "B 白 更窄": dict(kind="white", left=(40, 320, 170, 85), right=(1070, 320, 180, 85),
                      min_px=280),
    "C 青 窄": dict(kind="cyan", left=(30, 315, 200, 95), right=(1050, 315, 210, 95),
                    min_px=200),
    "D 青 更窄": dict(kind="cyan", left=(40, 320, 170, 85), right=(1070, 320, 180, 85),
                      min_px=180),
}


def mask_of(img, kind):
    if kind == "white":
        f = img[..., :3].astype(np.int16)
        b, g, r = f[..., 0], f[..., 1], f[..., 2]
        m = ((r >= 195) & (g >= 195) & (b >= 195))
        return (m.astype(np.uint8) * 255)
    hsv = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (85, 90, 150), (110, 255, 255))


def max_blob(mask, zone):
    x, y, w, h = zone
    sub = mask[y:y + h, x:x + w]
    if sub.size == 0:
        return 0
    n, _l, stats, _c = cv2.connectedComponentsWithStats(sub, 8)
    if n <= 1:
        return 0
    return int(max(s[4] for s in stats[1:]))


def decide(lp, rp, min_px):
    if lp >= min_px and lp >= rp * 1.4:
        return "left"
    if rp >= min_px and rp >= lp * 1.4:
        return "right"
    return "none"


for name, cfg in CANDIDATES.items():
    print(f"\n=== {name} (min_px={cfg['min_px']}) ===")
    good = 0
    for label, path, expect in FRAMES:
        if not path.exists():
            print(f"  {label:16} 缺文件")
            continue
        img = read_image(str(path), cv2.IMREAD_COLOR)
        m = mask_of(img, cfg["kind"])
        lp = max_blob(m, cfg["left"])
        rp = max_blob(m, cfg["right"])
        got = decide(lp, rp, cfg["min_px"])
        ok = "OK" if got == expect else "MISMATCH"
        good += got == expect
        print(f"  {label:16} L={lp:4d} R={rp:4d} -> {got:5} 期望 {expect:5} {ok}")
    print(f"  => {good}/{len(FRAMES)} 正确")
