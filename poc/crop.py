"""把控制器截图按 1280x720 基准坐标裁剪出来，方便量 ROI / 做模板。

用法：
    python poc/crop.py --img <png> --box X Y W H --out out.png [--scale 3]
    python poc/crop.py --img <png> --list 320,120,1000,520    # 多个框，一次裁一堆
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

BASE_W, BASE_H = 1280, 720


def center_pad_16_9(img: np.ndarray) -> np.ndarray:
    """游戏客户区是 2560x1400（不是 16:9），框架等比缩到短边 720 得到 1317x720。
    这里把画面居中放进 1280x720 的 16:9 画布，得到请求者要的基准坐标系。

    也就是说：x_new = x_old * (720/1400) ... 实际上框架已经按短边 720 缩过，
    旧图 1317x720 -> 按高度铺满，宽度 1317 > 1280，两侧各裁掉 18.5 像素。
    """
    h, w = img.shape[:2]
    if (w, h) == (BASE_W, BASE_H):
        return img
    scale = BASE_H / h
    nw = int(round(w * scale))
    im = Image.fromarray(img[..., ::-1])
    im = im.resize((nw, BASE_H), Image.LANCZOS)
    arr = np.asarray(im)[..., ::-1]
    if nw >= BASE_W:
        x0 = (nw - BASE_W) // 2
        return arr[:, x0:x0 + BASE_W, :]
    out = np.zeros((BASE_H, BASE_W, 3), dtype=arr.dtype)
    x0 = (BASE_W - nw) // 2
    out[:, x0:x0 + nw, :] = arr
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--img", required=True)
    ap.add_argument("--box", type=int, nargs=4, default=None, metavar=("X", "Y", "W", "H"))
    ap.add_argument("--list", default=None, help="逗号分隔的 x,y,w,h;x,y,w,h")
    ap.add_argument("--out", default=None)
    ap.add_argument("--scale", type=int, default=1)
    ap.add_argument("--pad", action="store_true", default=True)
    args = ap.parse_args()

    img = np.asarray(Image.open(args.img))[..., ::-1]
    if args.pad:
        img = center_pad_16_9(img)
    Image.fromarray(img[..., ::-1]).save(str(Path(args.out or "poc/out/base.png").with_suffix(".full.png")))

    boxes = []
    if args.box:
        boxes.append(args.box)
    if args.list:
        for part in args.list.split(";"):
            boxes.append(tuple(int(v) for v in part.split(",")))

    for i, (x, y, w, h) in enumerate(boxes):
        crop = img[y:y + h, x:x + w]
        if args.scale > 1:
            im = Image.fromarray(crop[..., ::-1]).resize(
                (w * args.scale, h * args.scale), Image.NEAREST)
        else:
            im = Image.fromarray(crop[..., ::-1])
        out = Path(args.out or f"poc/out/crop_{i}.png")
        if i and args.out:
            out = out.with_name(f"{out.stem}_{i}{out.suffix}")
        im.save(out)
        print(f"{out}  box=({x},{y},{w},{h})  -> {im.size}")


if __name__ == "__main__":
    main()
