"""读一次「副本状态面板」，结果导出成 JSON —— **调试/排查用**，正常刷图不需要它。

用户 2026-12-11 明确：不要做成「让用户点按钮读面板」的东西。
正常流程是勾任务 → 开始 → 程序自己在轮换时开面板读角色（见 `poc/farm_rotate.py`
和 `poc/panel_reader.py`），用户只需要设「哪些角色不进副本」。
这个脚本留着是为了单独验证面板读取好不好用。

用法：
    python poc/panel_scan.py                 # 读全部页，写 poc/out/panel_now.json
    python poc/panel_scan.py --pages 1       # 只读当前页
    python poc/panel_scan.py --no-json       # 只打印

输出：
    {"ok": true, "ts": ..., "geometry": {...},
     "current_page": 1, "current_row": 0, "current_name": "塞特",
     "rows": [{"page":1,"row":0,"name":"塞特","score":1.0,
               "attempts":true,"blocked":false,"status":"","current":true}, ...]}
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import harness as H  # noqa: E402
import keys as KB  # noqa: E402
import panel_reader as PR  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
DEFAULT_OUT = WORKSPACE / "poc" / "out" / "panel_now.json"


def _dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--no-json", action="store_true", help="只打印，不写文件")
    ap.add_argument("--pages", type=int, default=4, help="最多读几页（默认全部）")
    ap.add_argument("--save-frames", default="", help="把每页截图存到这个前缀下")
    args = ap.parse_args()
    out = Path(args.out)

    def fail(msg: str) -> int:
        print(f"[scan] 失败：{msg}", flush=True)
        if not args.no_json:
            _dump(out, {"ok": False, "error": msg, "ts": time.time()})
        return 1

    win = H.find_game()
    if not win:
        return fail("没找到游戏窗口")
    KB.set_target(win.hwnd)

    with bg.ForegroundController(win.hwnd) as fg:
        rows, geom, err = PR.read_panel(fg._ctrl, pages=max(1, args.pages),
                                        save_prefix=args.save_frames)
    if err:
        return fail(err)
    if not rows:
        return fail("面板里一行都没读到")

    cur = next((r for r in rows if r["current"]), None)
    payload = {
        "ok": True,
        "ts": time.time(),
        "geometry": None if geom is None else {
            "scale": round(geom.scale, 4), "tx": round(geom.tx, 1),
            "ty": round(geom.ty, 1), "score": round(geom.score, 3)},
        "current_page": cur["page"] if cur else -1,
        "current_row": cur["row"] if cur else -1,
        "current_name": (cur or {}).get("name"),
        "rows": rows,
    }
    if not args.no_json:
        _dump(out, payload)
        print(f"[scan] 已写入 {out}", flush=True)

    known = [r for r in rows if r["name"]]
    usable = [r for r in known if not r["blocked"]]
    print(f"[scan] 共 {len(rows)} 行，认出 {len(known)} 个"
          f"（其中 {len(known) - len(usable)} 个不可用：勘探中/审核中）"
          f"；当前角色 {payload['current_name'] or '(未认出)'}"
          f"（P{payload['current_page']}R{payload['current_row'] + 1}）", flush=True)
    for r in rows:
        mark = " <<< 当前" if r["current"] else ""
        if r["blocked"]:
            state = "不可用（勘探中/审核中）"
        elif r["attempts"]:
            state = "有次数"
        else:
            state = "次数用完"
        print(f"  P{r['page']}R{r['row'] + 1:02d}  {str(r['name'] or '(未认出)'):<6} "
              f"{r['score']:.3f}  {state}{mark}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
