"""按图搜图标：拿一个画面里的图标，在整个图标库里找它是哪张。

## 为什么要这个

波动门奖励里「普通D重铸零件：装备」这种道具，资源名根本猜不到
（`HQ_*` 里没有、中文文本表也没有）。所以改成**按图搜图**：
把奖励格里的图标裁出来，在完整图标库里找最像的那张。

## 和普通模板匹配的区别

游戏里的图标是**画在稀有度渐变底框上**的，还可能带品质角标和数量。
直接用整格去比，分数最高只有 0.63（实测）。

这个工具做了三件事：
1. **归一化亮度**：两边都做 min-max + 直方图均衡，抹掉「不可领取时变暗」
2. **中心裁剪**：只比图标主体，边缘的底框和角标不进比较
3. **形状 + 颜色双通道**：颜色算一路，边缘轮廓算一路，取加权

## 用法

    # 从一张截图 + 格子坐标搜
    python poc/find_reward_icon.py --shot poc/out/gate_lo.png --rect 840,310,72,60

    # 只搜指定目录
    python poc/find_reward_icon.py --shot ... --rect ... --pool poc/assets/extracted/all_icons

    # 输出对比图（top 12 拼在一起，方便人眼确认）
    python poc/find_reward_icon.py --shot ... --rect ... --sheet poc/out/match.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
DEFAULT_POOLS = [
    WORKSPACE / "poc" / "assets" / "extracted" / "rewards",
    WORKSPACE / "poc" / "assets" / "extracted" / "rewards2",
    WORKSPACE / "poc" / "assets" / "extracted" / "all_icons",
]


def imread(path) -> np.ndarray | None:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    except Exception:  # noqa: BLE001
        return None


def to_bgr(img) -> np.ndarray:
    if img.dtype == np.uint16:          # 有 16 位 PNG，转成 8 位再处理
        img = (img // 257).astype(np.uint8)
    elif img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)
    if img.ndim == 3 and img.shape[2] == 4:
        return img[..., :3].copy()
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img


def normalize_light(img) -> np.ndarray:
    """把亮度拉回正常（游戏里「不可领取」时整体会暗一截）。"""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(l)
    return cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2BGR)


def center_crop(img, frac: float = 0.62) -> np.ndarray:
    h, w = img.shape[:2]
    ch, cw = max(8, int(h * frac)), max(8, int(w * frac))
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    return img[y0:y0 + ch, x0:x0 + cw]


def edge_map(img) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    m = cv2.magnitude(gx, gy)
    return cv2.normalize(m, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def describe(img, size=(48, 48)):
    """把一张图变成可比较的描述子（颜色 + 边缘两张小图）。

    空白/透明图返回 None：它们归一化后是全同色，`matchTemplate` 会给 1.000 的
    假满分（实测一堆透明特效图都是 1.000，把真结果全挤掉）。
    """
    if img.ndim == 3 and img.shape[2] == 4:
        if float((img[..., 3] > 40).mean()) < 0.12:
            return None
    c = center_crop(normalize_light(to_bgr(img)))
    if float(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).std()) < 8.0:
        return None
    c = cv2.resize(c, size, interpolation=cv2.INTER_AREA)
    c = cv2.GaussianBlur(c, (3, 3), 0)
    e = cv2.resize(edge_map(c), size, interpolation=cv2.INTER_AREA)
    return c, e


def score_pair(a, b) -> float:
    ca, ea = a
    cb, eb = b
    sc = float(cv2.matchTemplate(ca, cb, cv2.TM_CCOEFF_NORMED).max())
    se = float(cv2.matchTemplate(ea, eb, cv2.TM_CCOEFF_NORMED).max())
    return 0.65 * sc + 0.35 * se, sc, se


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", required=True, help="截图路径")
    ap.add_argument("--rect", required=True, help="格子 x,y,w,h")
    ap.add_argument("--pool", action="append", default=None, help="图标目录（可多次）")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--sheet", default="", help="把 top N 拼成对比图存到这里")
    args = ap.parse_args()

    shot = imread(args.shot)
    if shot is None:
        print("截图读不到:", args.shot)
        return 1
    x, y, w, h = (int(v) for v in args.rect.split(","))
    slot = shot[y:y + h, x:x + w]
    target = describe(slot)

    pools = [Path(p) for p in args.pool] if args.pool else DEFAULT_POOLS
    files: list[Path] = []
    for d in pools:
        if d.exists():
            files.extend(sorted(d.glob("*.PNG")))
    if not files:
        print("图标库是空的，先跑 poc/export_all_icons.py")
        return 1
    print(f"在 {len(files)} 张里找…")

    best = []
    for i, p in enumerate(files, 1):
        img = imread(p)
        if img is None:
            continue
        d = describe(img)
        if d is None:                    # 空白/透明图，跳过（否则假满分）
            continue
        best.append((score_pair(target, d)[0], p))
        if i % 5000 == 0:
            print(f"  {i}/{len(files)}", flush=True)
    best.sort(key=lambda t: -t[0])
    print(f"\n最像的 {args.top} 个：")
    for s, p in best[:args.top]:
        print(f"  {s:.3f}  {p.name}")

    if args.sheet:
        rows = []
        t, _ = describe(slot, (72, 72))
        rows.append(("目标", t))
        for s, p in best[:args.top]:
            img = imread(p)
            c = center_crop(to_bgr(img))
            c = cv2.resize(c, (72, 72), interpolation=cv2.INTER_AREA)
            rows.append((f"{s:.2f}", c))
        cols = 7
        sheet = np.full(((len(rows) + cols - 1) // cols * 96, cols * 96, 3), 25, np.uint8)
        for i, (lab, img) in enumerate(rows):
            r, c = divmod(i, cols)
            sheet[r * 96 + 8:r * 96 + 80, c * 96 + 8:c * 96 + 80] = img
            cv2.putText(sheet, lab.encode("ascii", "replace").decode(),
                        (c * 96 + 8, r * 96 + 92), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                        (90, 230, 120), 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".png", sheet)
        if ok:
            buf.tofile(args.sheet)
            print("对比图:", args.sheet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
