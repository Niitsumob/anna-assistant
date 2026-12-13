"""离线识别回归运行器（原型）。

不需要游戏、不需要 DbgController。做法：
  1) 用 Win32 的 Null 截图方式创建一个「空控制器」——其实只要有一个 Tasker 即可，
     这里改用更稳的方式：直接 Tasker + Resource，不绑定控制器，用
     tasker.post_recognition(type, param, image) 对指定图片跑识别。
  2) 用例文件是一个 JSON：每条形如 {"image": ..., "node": ..., "should_hit": true}。
     目前先用 Python 内置的识别参数直接跑，稍后再接 pipeline 节点。

跑法：
    python tools/offline_reco.py --cases tests/cases/smoke.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import maa.pipeline as P
from maa.resource import Resource
from maa.tasker import Tasker


def load_image(path: Path) -> np.ndarray:
    """读图并返回 BGR ndarray（maafw 用的就是 BGR）。"""
    img = Image.open(path).convert("RGB")
    return np.asarray(img)[..., ::-1].copy()


def make_tasker() -> Tasker:
    res = Resource()
    res.post_bundle(str(Path("assets/resource").resolve())).wait()
    tasker = Tasker()
    tasker.bind(res, None)
    return tasker


def run_color_match(tasker: Tasker, img: np.ndarray, case: dict) -> dict:
    """用 subunits 里的 hsv 区间跑 ColorMatch。"""
    lower = case["lower"]
    upper = case["upper"]
    roi = tuple(case.get("roi", (0, 0, 0, 0)))
    job = tasker.post_recognition(
        "ColorMatch",
        P.JColorMatch(lower=lower, upper=upper, roi=roi,
                      method=case.get("method", 40),
                      count=case.get("count", 1)),
        img,
    )
    detail = job.wait().get()
    return {
        "hit": bool(detail.hit),
        "box": list(detail.box) if detail.box else None,
        "score": detail.score,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", required=True)
    args = ap.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8-sig"))
    tasker = make_tasker()
    print(f"tasker inited: {tasker.inited}")

    passed = failed = 0
    for case in cases:
        img_path = Path(case["image"])
        if not img_path.exists():
            print(f"SKIP missing image: {img_path}")
            continue
        img = load_image(img_path)
        kind = case.get("kind", "color_match")
        if kind == "color_match":
            result = run_color_match(tasker, img, case)
        else:
            print(f"SKIP unknown kind {kind}")
            continue
        expect = case.get("should_hit", True)
        ok = result["hit"] == expect
        passed += ok
        failed += (not ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {img_path.name} / {case.get('name')} "
              f"hit={result['hit']} expect={expect} box={result['box']}")

    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
