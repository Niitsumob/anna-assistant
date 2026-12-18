"""采集波动门奖励库里「颜色 → 奖励」的真名。

## 原理（2026-12-12 实机验证）

波动门的奖励图标是**引擎实时渲染**的（客户端里是 `DROP_ITEM_*.X` 3D 模型，
没有对应的二维 PNG），所以素材池怎么都对不上。但游戏本身会给答案：
**鼠标悬停在奖励格上会弹出提示框，上面写着道具名**。

实测有效组合：
    post_touch_move 分几步挪进格子（一步不动）→ 等 1.5 秒 → 截图 → OCR

OCR 用 `rapidocr_onnxruntime`（离线、带中文模型）。

## 用法

    python poc/collect_rewards.py --rounds 10          # 刷 10 轮
    python poc/collect_rewards.py --rounds 1 --dry-run # 只看这一轮认到什么

每轮：选节点 → 逐格悬停读名字 → 记下该节点的颜色 → 点刷新（会弹确认框）→ 下一轮。

输出 `poc/wavegate_rewards_by_color.json`：
    {
      "_meta": {...},
      "blue": {"试验型觉醒材料胶囊": 3, ...},
      "green": {...}, ...
    }
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bg  # noqa: E402
import char_detect as CD  # noqa: E402
from image_io import write_image
import cv2  # noqa: E402
import gate_scan as GS  # noqa: E402
import harness as H  # noqa: E402
import ui_coords  # noqa: E402
from learn_reward_tiers import ensure_gate  # noqa: E402

WORKSPACE = Path(__file__).resolve().parent.parent
OUT_JSON = WORKSPACE / "poc" / "wavegate_rewards_by_color.json"
CROP_DIR = WORKSPACE / "poc" / "assets" / "reward_icons"

#: 提示框里第一行是名字，第二行开始是说明。命中这些词的优先当名字。
NAME_HINTS = ("零件", "胶囊", "箱子", "宝箱", "芯片", "结晶", "碎片", "材料",
              "药水", "卷轴", "徽章", "核心", "染料", "钥匙", "裂痕", "自选箱")

#: 这些是界面文字，不是道具名（提示框判定跑偏时会混进来）
UI_NOISE = {"触发器", "装备宠物", "菜单", "快速更换", "保养", "领取奖励", "通关奖励",
            "刷新", "开始战斗", "操作员变更", "固定单人", "推荐综合战斗力"}

#: 名字前面常粘上的杂字（提示框左边有个箭头/竖条，OCR 会读成「前」「|」之类）
LEAD_NOISE = "前丨|、·:： "


def clean_name(text: str) -> str | None:
    """把 OCR 出来的一行清洗成道具名；不像道具名就返回 None。"""
    if not text:
        return None
    t = text.strip()
    t = t.lstrip(LEAD_NOISE)
    # 提示框上方那行「当前超能装备等级280」会被当成第一行 OCR 进来，
    # 于是名字变成「当前原始芯片」。把前缀去掉。
    for pre in ("当前", "丨", "|", "I", "，", ",", "、", "。", ":"):
        while t.startswith(pre):
            t = t[len(pre):].lstrip(LEAD_NOISE)
    # 去掉「×30」「x300」这种数量尾巴
    for sep in ("×", "x", "X"):
        if sep in t:
            head, _tail = t.split(sep, 1)
            if head.strip():
                t = head.strip()
            break
    # 去掉末尾粘上的 2~4 位数字（来自旁边的「装备等级280」，OCR 会连成一行）。
    # 名字里本来带「Lv.95」或「级」结尾的不动。
    if "Lv" not in t and "lv" not in t:
        t = re.sub(r"(?<=[\u4e00-\u9fff])\d{2,4}$", "", t).strip()
    # 「灿烂重铸零件（Lv.95100）」这种括号尾巴去掉
    t = re.sub(r"[（(][^）)]*[）)]\s*$", "", t).strip()
    if not t:
        return None
    if t in UI_NOISE:
        return None
    if sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff") < 2:
        return None
    if t.isdigit():
        return None
    return t


def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def tooltip_crop(before, after, near=None):
    """悬停前后做差，找**新出现的那块**（提示框）。找不到返回 None。

    为什么要限制范围：聊天栏一直在刷「XX（封印者名YY）已登录」，全屏做差会把
    聊天行当成提示框（实测认出一堆「…已登录」）。所以：
      1. 只在鼠标附近 ±320×260 里找
      2. 排除左下角聊天区
      3. 取**最大连通块**而不是整体包围盒（聊天和提示框会各成一块）
    """
    if before is None or after is None or before.shape != after.shape:
        return None
    b = CD.normalize(before)
    a = CD.normalize(after)
    if b is None or a is None:
        return None
    h, w = b.shape[:2]
    diff = np.abs(b.astype(np.int16) - a.astype(np.int16)).max(axis=2)
    mask = (diff > 28).astype(np.uint8)
    keep = np.zeros_like(mask)
    if near is not None:
        cx, cy = near
        x0, x1 = max(0, cx - 320), min(w, cx + 320)
        y0, y1 = max(0, cy - 260), min(h, cy + 260)
        keep[y0:y1, x0:x1] = 1
    else:
        keep[:] = 1
    keep[max(0, h - 200):, :int(w * 0.62)] = 0      # 聊天区
    mask = np.ascontiguousarray(mask * keep)
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8), 1)
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(mask, 8)
    if n <= 1:
        return None
    # 最大连通块（跳过背景 0）
    idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, ww, hh, area = (int(stats[idx, cv2.CC_STAT_LEFT]), int(stats[idx, cv2.CC_STAT_TOP]),
                          int(stats[idx, cv2.CC_STAT_WIDTH]), int(stats[idx, cv2.CC_STAT_HEIGHT]),
                          int(stats[idx, cv2.CC_STAT_AREA]))
    if area < 1500 or ww < 70 or hh < 26 or ww / max(1, hh) > 7:
        return None
    pad = 8
    return a[max(0, y - pad):y + hh + pad, max(0, x - pad):x + ww + pad]


def read_tooltip_text(ocr, crop):
    """OCR 提示框：第一行当名字，其余当说明。返回 (名字, 说明) 或 (None, None)。"""
    if crop is None or crop.size == 0:
        return None, None
    try:
        results, _ = ocr(crop)
    except Exception:  # noqa: BLE001
        return None, None
    lines = []
    for box, text, score in (results or []):
        if not text or score is None or score < 0.55:
            continue
        text = text.strip()
        if len(text) < 2:
            continue
        ys = [p[1] for p in box]
        lines.append((min(ys), text))
    if not lines:
        return None, None
    lines.sort()
    name = clean_name(lines[0][1])
    desc = " ".join(t for _y, t in lines[1:])
    return name, desc


def read_quantity(ocr, slot_bgr):
    """读格子右下角那个数字（数量）。读不到返回 None。"""
    if slot_bgr is None or slot_bgr.size == 0:
        return None
    h, w = slot_bgr.shape[:2]
    corner = slot_bgr[int(h * 0.60):, int(w * 0.52):]
    if corner.size == 0:
        return None
    big = cv2.resize(corner, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    try:
        results, _ = ocr(big)
    except Exception:  # noqa: BLE001
        return None
    for _box, text, _score in (results or []):
        digits = "".join(ch for ch in (text or "") if ch.isdigit())
        if digits and len(digits) <= 5:
            return int(digits)
    return None


def hover_slot(ctrl, xy, settle: float = 1.8) -> None:
    """分几步把鼠标挪进格子 —— 一步直接跳过去不会触发提示框（实测）。"""
    x, y = xy
    for dx, dy in ((-36, -11), (-16, -5), (0, 0), (2, 2)):
        ctrl.post_touch_move(int(x + dx), int(y + dy))
        time.sleep(0.25)
    time.sleep(settle)


def _save_slot_icon(color: str, name: str, frame, xy, half: int = 30) -> str:
    """把奖励格截图存下来（界面直接显示这张图，比名字靠谱）。返回文件名。

    **裁剪方式必须和运行时一致**：用 `gate_scan.slot_patches()` 切出来的基准窗，
    而不是自己在鼠标位置画个方框 —— 否则运行时同一格裁出来会错位，匹配分数
    从 1.00 掉到 0.5（实测）。
    """
    img = None
    try:
        patches = GS.slot_patches(frame)
        if patches:
            img = patches[0][1]          # (格号, 51×51 基准窗)
    except Exception:  # noqa: BLE001
        img = None
    if img is None:
        img = _slot_image(frame, xy, half)
    if img is None or img.size == 0:
        return ""
    safe = "".join(ch for ch in name if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")[:24] or "x"
    fname = f"{color}_{safe}.png"
    try:
        if write_image(CROP_DIR / fname, cv2.cvtColor(img, cv2.COLOR_RGB2BGR)):
            return fname
    except Exception:  # noqa: BLE001
        pass
    return ""


def _slot_image(frame, xy, half: int = 30):
    """截出鼠标所在格子的画面（用来读右下角的数量）。"""
    if frame is None:
        return None
    x, y = xy
    h, w = frame.shape[:2]
    x0, y0 = max(0, x - half), max(0, y - half)
    x1, y1 = min(w, x + half), min(h, y + half)
    return cv2.cvtColor(np.ascontiguousarray(frame[y0:y1, x0:x1]), cv2.COLOR_BGR2RGB)


def slot_centers(geom) -> list[tuple[int, int]]:
    """五个奖励格的中心（规范坐标，几何变化时跟着走）。"""
    out = []
    for i in range(GS.SLOT_COUNT):
        cx = GS.CANON_SLOT0[0] + i * GS.SLOT_PITCH + GS.SLOT_W / 2.0
        cy = GS.CANON_SLOT0[1] + GS.SLOT_H / 2.0
        out.append(geom.point((cx, cy)) if hasattr(geom, "point") else (int(cx), int(cy)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--out", default=str(OUT_JSON))
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件、不刷新")
    ap.add_argument("--colors", default="",
                    help="只采这些颜色（逗号分隔，例如 yellow,red,purple,rainbow）；"
                         "空 = 全采。蓝绿样本够了就跳过，省时间。")
    args = ap.parse_args()

    wanted_colors = {c.strip() for c in (args.colors or '').split(',') if c.strip()}
    if wanted_colors:
        print('只采这些颜色:', '、'.join(sorted(wanted_colors)), flush=True)

    ocr = ocr_engine()
    print("OCR 就绪", flush=True)

    win = H.find_game()
    if not win:
        print("没找到游戏窗口")
        return 1

    stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    #: (颜色, 名字) -> 数量投票（同一个道具每局数量可能不同，取出现最多的）
    qty_votes: dict[tuple[str, str], dict[int, int]] = defaultdict(lambda: defaultdict(int))
    #: (颜色, 名字) -> 图标截图文件名
    icon_file: dict[tuple[str, str], str] = {}
    CROP_DIR.mkdir(parents=True, exist_ok=True)
    samples = 0

    with bg.ForegroundController(win.hwnd) as fg:
        c = fg._ctrl
        frame = c.post_screencap().wait().get()
        if not GS.is_gate(frame):
            print("导航到波动门选图界面…", flush=True)
            if not ensure_gate(c):
                print("导航失败")
                return 1

        for r in range(1, args.rounds + 1):
            frame = c.post_screencap().wait().get()
            res = GS.scan(frame, dry_run=True)
            nodes = res.get("nodes") or []
            if len(nodes) < 3:
                print(f"第 {r} 轮：只找到 {len(nodes)} 个节点，停")
                break
            print(f"\n=== 第 {r}/{args.rounds} 轮：{len(nodes)} 个节点 ===", flush=True)

            for n in nodes:
                color = n.get("color") or "?"
                if color == "?":
                    continue
                if wanted_colors and color not in wanted_colors:
                    continue          # 这档样本够了，跳过（省时间）
                ui_coords.click(c, (n["x"], n["y"]), settle=0.9)
                f = c.post_screencap().wait().get()
                geom = GS.locate_reward_panel(f)
                centers = slot_centers(geom) if geom is not None else \
                    [(876 + i * 62, 341) for i in range(GS.SLOT_COUNT)]
                # 用户 2026-12-12：奖励**只会出现在第一格**，后面几格永远是空的，
                # 所以只看第一格 —— 速度直接快 5 倍。
                centers = centers[:1]
                got = []
                for i, xy in enumerate(centers):
                    # 先把鼠标挪开（拿一张干净底图），再悬停，做差找提示框
                    # 停靠到左上角空地图区（不是聊天区、也不是立绘上），
                    # 这样上一个提示框一定会消失，底图才是干净的
                    c.post_touch_move(180, 90)
                    time.sleep(0.7)
                    base = c.post_screencap().wait().get()
                    hover_slot(c, xy)
                    after = c.post_screencap().wait().get()
                    crop = tooltip_crop(base, after, near=xy)
                    name, _desc = read_tooltip_text(ocr, crop)
                    if not name:
                        continue
                    qty = read_quantity(ocr, _slot_image(after, xy))
                    stats[color][name] += 1
                    if qty:
                        qty_votes[(color, name)][qty] += 1
                    # 把格子本身也存一张，之后界面上直接显示图（比对名字更可靠）
                    save_key = (color, name)
                    if save_key not in icon_file:
                        icon_file[save_key] = _save_slot_icon(color, name, after, xy)
                    got.append(f"{name}×{qty}" if qty else name)
                samples += 1
                print(f"  {color:<8} {len(got)} 个：{got}", flush=True)

            if r < args.rounds and not args.dry_run:
                print("  刷新…", flush=True)
                if not GS.click_refresh(c):
                    print("刷新未确认，停止采样")
                    break
                time.sleep(1.8)

    print(f"\n=== 汇总（{samples} 个节点）===")
    for color, d in sorted(stats.items()):
        print(f"  {color:<8} {len(d)} 种：")
        for k, v in sorted(d.items(), key=lambda kv: -kv[1]):
            print(f"      {v:>2}× {k}")

    if args.dry_run or not stats:
        print("\n（dry-run，没写文件）")
        return 0

    # 累加：之前采过的结果要合进来（换号重跑时不能把上一份冲掉）
    if Path(args.out).exists():
        try:
            old = json.loads(Path(args.out).read_text(encoding="utf-8"))
            for color, items in old.items():
                if color.startswith("_") or not isinstance(items, list):
                    continue
                for it in items:
                    nm = it.get("name")
                    if not nm:
                        continue
                    stats[color][nm] += int(it.get("count", 0) or 0)
                    if it.get("qty"):
                        qty_votes[(color, nm)][int(it["qty"])] += int(it.get("count", 1) or 1)
                    if it.get("icon") and (color, nm) not in icon_file:
                        icon_file[(color, nm)] = it["icon"]
            print(f"（已并入上次的 {len(old) - 1} 个颜色档）", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"（合并旧结果失败，忽略：{e}）")

    out = {"_meta": {"rounds": args.rounds, "samples": samples, "ts": time.time()}}
    for color, d in stats.items():
        items = []
        for name, cnt in sorted(d.items(), key=lambda kv: -kv[1]):
            votes = qty_votes.get((color, name)) or {}
            qty = max(votes, key=votes.get) if votes else None
            items.append({"name": name, "count": cnt, "qty": qty,
                          "icon": icon_file.get((color, name), "")})
        out[color] = items
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    print(f"\n已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
