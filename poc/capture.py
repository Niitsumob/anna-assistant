"""场景采集与标注工具。

用途：把「手动走一遍游戏、截一堆图、裁模板、量 ROI」这件事压缩成一条命令。

三种模式：

  capture   从游戏窗口连续抓图（只在用户自己操作时按回车截一张）
      python poc/capture.py capture --out tests/screens/Daily

  label     在一张图上框选 ROI，输出可直接粘进 pipeline 的 JSON
      python poc/capture.py label --img tests/screens/Daily/mail.png

  replay    把一批截图按 pipeline 节点跑一遍，看哪个命中
      python poc/capture.py replay --dir tests/screens/Daily --node Scene_Town

本工具不发送任何输入，只读截图。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

BASE_W, BASE_H = 1280, 720


# ---------------------------------------------------------------- 截图


def grab_game_client(hwnd: int) -> np.ndarray:
    """用 GDI 抓游戏客户区（BGR）。不依赖控制器，用来给标注工具供图。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        raise RuntimeError(f"客户区尺寸异常：{w}x{h}")

    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        src = user32.GetDC(wintypes.HWND(hwnd))
        gdi32.BitBlt(mem, 0, 0, w, h, src, 0, 0, 0x00CC0020)
        user32.ReleaseDC(wintypes.HWND(hwnd), src)

        class BMIH(ctypes.Structure):
            _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                        ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                        ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                        ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                        ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                        ("biClrImportant", ctypes.c_uint32)]

        bi = BMIH()
        bi.biSize = ctypes.sizeof(BMIH)
        bi.biWidth = w
        bi.biHeight = -h
        bi.biPlanes = 1
        bi.biBitCount = 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
        return np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, w, 4)[..., :3].copy()
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


def to_base(img: np.ndarray) -> np.ndarray:
    """把任意客户区尺寸的图缩放到 1280x720 基准（按短边等比 + 居中裁/补）。"""
    h, w = img.shape[:2]
    if (w, h) == (BASE_W, BASE_H):
        return img
    scale = BASE_H / h
    nw = int(round(w * scale))
    im = Image.fromarray(img[..., ::-1]).resize((nw, BASE_H), Image.LANCZOS)
    arr = np.asarray(im)[..., ::-1]
    if nw >= BASE_W:
        x0 = (nw - BASE_W) // 2
        return arr[:, x0:x0 + BASE_W, :]
    out = np.zeros((BASE_H, BASE_W, 3), dtype=arr.dtype)
    x0 = (BASE_W - nw) // 2
    out[:, x0:x0 + nw, :] = arr
    return out


def find_game_window(cls="Direct3DWindowClass", title="CLOSERS"):
    from maa.toolkit import Toolkit
    for w in Toolkit.find_desktop_windows():
        if cls.lower() in (w.class_name or "").lower() \
                and title.lower() in (w.window_name or "").lower():
            return w
    return None


def cmd_capture(args):
    win = find_game_window()
    if not win:
        print("没找到游戏窗口")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"游戏窗口 hwnd={win.hwnd}")
    print("在游戏里操作到目标界面，然后在终端按回车截图；输入 q 回车退出。")
    n = 0
    while True:
        name = input(f"[{n + 1}] 名称（留空自动命名）> ").strip()
        if name.lower() == "q":
            break
        img = to_base(grab_game_client(win.hwnd))
        fname = f"{name or f'shot{n + 1:03d}'}.png"
        Image.fromarray(img[..., ::-1]).save(out / fname)
        print(f"   已保存 {out / fname}")
        n += 1
    print(f"共 {n} 张")
    return 0


# ---------------------------------------------------------------- 标注


def cmd_label(args):
    img_path = Path(args.img)
    img = np.asarray(Image.open(img_path).convert("RGB"))
    print(f"{img_path}  {img.shape[1]}x{img.shape[0]}")
    print("交互式框选需要图形界面；没有的话直接用 --box x y w h 指定。")

    if args.box:
        x, y, w, h = args.box
        out = {
            "roi": [x, y, w, h],
            "sample_bgr_mean": img[y:y + h, x:x + w][..., ::-1]
            .reshape(-1, 3).mean(axis=0).round(1).tolist(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        if args.save_template:
            tpl = img[y:y + h, x:x + w]
            tp = Path(args.save_template)
            tp.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(tpl).save(tp)
            print(f"模板已保存 {tp}")
        return 0

    # 没有 --box 时给一个交互式窗口（需要 cv2）
    try:
        import cv2
    except ImportError:
        print("没有 opencv，无法交互框选。请用 --box 指定。")
        return 2

    bgr = img[..., ::-1].copy()
    rect = cv2.selectROI("select ROI (enter=confirm, c=cancel)", bgr, showCrosshair=True)
    cv2.destroyAllWindows()
    x, y, w, h = (int(v) for v in rect)
    if w == 0 or h == 0:
        print("未选择区域")
        return 1
    print(json.dumps({"roi": [x, y, w, h]}, ensure_ascii=False))
    if args.save_template:
        tp = Path(args.save_template)
        tp.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(img[y:y + h, x:x + w]).save(tp)
        print(f"模板已保存 {tp}")
    return 0


def cmd_replay(args):
    """把目录里的截图按指定节点跑一遍，看命中情况。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "closers-maa" / "tools"))
    from maa.resource import Resource
    from maa.tasker import Tasker
    from stub_controller import StubController
    import maa.pipeline as P

    res = Resource()
    if not res.post_bundle(args.resource).wait().succeeded:
        print("资源包加载失败")
        return 2

    first = next(Path(args.dir).glob("*.png"), None)
    if first is None:
        print("目录里没有 png")
        return 2
    ctrl = StubController(first)
    ctrl.post_connection().wait()
    tasker = Tasker()
    tasker.bind(res, ctrl)

    node = res.get_node_data(args.node)
    reco = node["recognition"]
    param = getattr(P, "J" + reco["type"])(**reco["param"])

    files = sorted(Path(args.dir).glob("*.png"))
    for f in files:
        img = np.asarray(Image.open(f).convert("RGB"))[..., ::-1].copy()
        detail = tasker.post_recognition(reco["type"], param, img).wait().get()
        nd = tasker.get_node_detail(detail.node_id_list[0])
        hit = bool(nd.recognition.hit) if nd and nd.recognition else False
        print(f"{'HIT ' if hit else 'miss'}  {f.name}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("capture", help="从游戏窗口连续抓图")
    c.add_argument("--out", required=True)
    c.set_defaults(func=cmd_capture)

    l = sub.add_parser("label", help="量 ROI / 裁模板")
    l.add_argument("--img", required=True)
    l.add_argument("--box", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    l.add_argument("--save-template", default=None)
    l.set_defaults(func=cmd_label)

    r = sub.add_parser("replay", help="批量跑节点看命中")
    r.add_argument("--dir", required=True)
    r.add_argument("--node", required=True)
    r.add_argument("--resource", default="closers-maa/assets/resource")
    r.set_defaults(func=cmd_replay)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
