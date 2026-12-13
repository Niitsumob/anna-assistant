"""离线识别回归运行器。

不碰游戏、不碰键鼠。思路：
  - 用 StubController 提供一张固定图片当作「屏幕」，绑到 Tasker 上让它可用；
  - 但不走 post_task（那样会跑整条流水线并按 timeout 反复重试，一条要 20 秒）；
  - 改为从 Resource 里取出目标节点的识别参数，直接 post_recognition 对这张图跑一次，
    再用 get_node_detail 读识别结果。单条用例约 3 毫秒。

用例格式（tests/cases/<name>.json）：

    [
      {
        "entry": "Scene_QuickMenu",         // pipeline 节点名
        "image": "closers-maa/tests/screens/Common/town_01__normal.png",
        "expect": false,                    // 期望识别是否命中
        "note": "菜单关闭时不应命中"
      }
    ]

image 相对仓库根（closers-maa 的上一级）。

跑法：
    python tools/offline_reco.py
    python tools/offline_reco.py --cases tests/cases/common.json -v
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent       # closers-maa/
WORKSPACE = ROOT.parent                             # 截图所在目录的上一级
sys.path.insert(0, str(ROOT / "tools"))

from stub_controller import StubController  # noqa: E402

import maa.pipeline as P  # noqa: E402
from maa.resource import Resource  # noqa: E402
from maa.tasker import Tasker  # noqa: E402

RESOURCE_PATH = ROOT / "assets" / "resource"


def load_cases(paths: list[Path]) -> list[dict]:
    cases = []
    for p in paths:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        for c in data:
            c["_file"] = p.name
            cases.append(c)
    return cases


def load_bgr(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))[..., ::-1].copy()


class RecoRunner:
    def __init__(self):
        self.res = Resource()
        if not self.res.post_bundle(str(RESOURCE_PATH)).wait().succeeded:
            raise SystemExit("resource bundle failed to load")
        self._ctrl = StubController(
            ROOT / "tests" / "screens" / "Common" / "town_01__normal.png")
        self._ctrl.post_connection().wait()
        self.tasker = Tasker()
        self.tasker.bind(self.res, self._ctrl)
        self._cache: dict[str, object] = {}

    def param_for(self, node: str):
        if node not in self._cache:
            data = self.res.get_node_data(node)
            reco = data["recognition"]
            cls = getattr(P, "J" + reco["type"])
            self._cache[node] = (reco["type"], cls(**reco["param"]), data)
        return self._cache[node]

    def run(self, node: str, img: np.ndarray) -> dict:
        reco_type, param, _ = self.param_for(node)
        detail = self.tasker.post_recognition(reco_type, param, img).wait().get()
        node_detail = self.tasker.get_node_detail(detail.node_id_list[0])
        reco = node_detail.recognition if node_detail else None
        out = {"hit": bool(reco.hit) if reco else False, "box": None,
               "score": None, "count": None}
        if reco and reco.box:
            out["box"] = [reco.box.x, reco.box.y, reco.box.w, reco.box.h]
        if reco and reco.best_result is not None:
            best = reco.best_result
            for attr in ("score", "count"):
                if hasattr(best, attr):
                    out[attr] = getattr(best, attr)
        out["algorithm"] = str(reco.algorithm) if reco else None
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="*", default=None,
                    help="case json files; default = every json under tests/cases")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    paths = ([Path(p) for p in args.cases] if args.cases
             else sorted((ROOT / "tests" / "cases").glob("*.json")))
    if not paths:
        print("no case files found")
        return 2

    runner = RecoRunner()
    print(f"resource loaded, {len(list(runner.res.node_list))} nodes\n")

    passed = failed = skipped = 0
    failures = []
    t_start = time.time()
    for c in load_cases(paths):
        raw = Path(c["image"])
        img_path = raw if raw.is_absolute() else (WORKSPACE / raw)
        if not img_path.exists():
            skipped += 1
            print(f"SKIP  {c['_file']}: missing {img_path}")
            continue
        img = load_bgr(img_path)
        try:
            r = runner.run(c["entry"], img)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            failures.append({**c, "error": str(exc)})
            print(f"FAIL  {c['entry']:<18} {img_path.name:<32} ERROR {exc}")
            continue

        ok = r["hit"] == c["expect"]
        passed += ok
        failed += not ok
        if not ok:
            failures.append({**c, **r})
        extra = " ".join(f"{k}={r[k]}" for k in ("score", "count", "box") if r[k] is not None)
        print(f"{'PASS' if ok else 'FAIL'}  {c['entry']:<18} {img_path.name:<32} "
              f"hit={str(r['hit']):<5} expect={str(c['expect']):<5} {extra}  {c.get('note','')}")

    dt = time.time() - t_start
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped in {dt:.2f}s")
    if failures:
        print("\nfailures:")
        for f in failures:
            print(f"  {f['entry']} @ {Path(f['image']).name}  expect {f['expect']}"
                  f"  {f.get('error') or f'hit={f.get(chr(104)+chr(105)+chr(116))}'}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
