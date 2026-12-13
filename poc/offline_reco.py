"""离线识别验证：用 DbgController 喂图片，验证 pipeline 节点能不能命中。

这是 M1「识别回归运行器」的原型。不碰游戏、不碰键鼠，任何时候都能跑。

用法：
    python poc/offline_reco.py --images tmp/dbgtest --pipeline poc/offline_pipeline.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from maa.controller import DbgController  # noqa: E402
from maa.resource import Resource  # noqa: E402
from maa.tasker import Tasker  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", default="tmp/dbgtest")
    ap.add_argument("--pipeline", default=None)
    args = ap.parse_args()

    img_dir = Path(args.images).resolve()
    imgs = sorted(p for p in img_dir.iterdir() if p.suffix.lower() in (".png", ".jpg"))
    print(f"images: {len(imgs)}")
    for p in imgs:
        print("  ", p.name)

    ctrl = DbgController(img_dir)
    print("dbg controller created")
    ok = ctrl.post_connection().wait().succeeded
    print("connected:", ok)
    print("resolution:", ctrl.resolution)
    frame = ctrl.post_screencap().wait().get()
    print("frame shape:", frame.shape, "dtype:", frame.dtype)

    res = Resource()
    print("resource created")
    if args.pipeline:
        pi = Path(args.pipeline).resolve()
        job = res.post_bundle(str(pi.parent))
        print("post_bundle:", job.wait().succeeded)
    print("resource loaded:", res.loaded)

    tasker = Tasker()
    tasker.bind(res, ctrl)
    print("tasker inited:", tasker.inited)
    print("node list:", list(res.node_list)[:20])

    tasker.set_save_draw(True)
    tid = tasker.post_task("TestEntry")
    print("posted task", tid)
    detail = tid.wait().get()
    print("result:", detail)
    print("nodes:", [(n.name, n.completed) for n in (detail.nodes or [])])


if __name__ == "__main__":
    main()
