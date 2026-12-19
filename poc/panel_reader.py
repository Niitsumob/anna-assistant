"""面板读取的公共逻辑：给「轮换刷图」和调试脚本共用。

为什么单独抽出来（用户 2026-12-11 明确）：
    **别让用户去点「读面板」**。目标是勾任务直接开始、全程放手不管，
    所以面板是程序自己开、自己读、自己关；用户只需要设「哪些角色不进副本」。

这里提供：
    ensure_town(c)              确保在城镇（面板只能在城镇开）
    open_panel(c)               点图标开面板，用标题模板确认真的开了
    scan_page(frame, geom)      读当前页（谁、有没有次数、能不能刷、是不是当前）
    read_panel(c, pages=1)      上面三步串起来，返回 (rows, geom, error)
    switch_to(c, geom, row)     点某一行切角色（坐标按几何算，面板漂了也能点对）
    geometry_hint()             对不上时给人看的处理办法

几何一律走 `panel_geom`（用标题锚点现算），不写死 x/行距 —— 实测面板会漂 10~30px，
写死坐标时同一份代码今天 12/12、明天 0/12。
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

import char_detect as CD
import keys as KB
import panel_geom as PG
import panel_status as PS
import ui_coords
import ui_state
from capture_recovery import CaptureWatch

# 面板底部分页 / 退出按钮（1280×720 规范坐标，实际位置靠 geom 映射）
PREV_BTN = (569, 665)
NEXT_BTN = (706, 665)
#: 「退出」实际是右下角的红色图标，中心实测 (1259,697)（2026-12-13 修正）
EXIT_BTN = (1259, 697)
ROWS = PG.ROWS_PER_PAGE

#: 裁头像时留的搜索余量（规范像素）：面板内部行距本身也会变（38.5~39）
PORTRAIT_PAD = 6
#: 高亮行阈值放宽到 0.68：黄色高亮 + 粒子特效盖在头像上，分会低 0.2
HIGHLIGHT_THRESHOLD = 0.68


def geometry_hint() -> str:
    """面板对不上时给人看的处理办法（也是用户要求的提示词）。"""
    return ("面板对不上。常见原因有两个：\n"
            "       ① 游戏切过分辨率后 **界面 UI 没有重新排版**"
            "（UI 会显得特别大、位置偏移）；\n"
            "       ② 面板里还开着「是否要以所选角色进入？」之类的模态框，背景被压暗缩小。\n"
            "       处理办法：**结束游戏进程（CW.exe）**，确认游戏以 "
            "**1280×720（16:9）窗口**启动后再试。\n"
            "       只切分辨率有时不会重排，结束进程重开最可靠。")


# ---------------------------------------------------------------- 基础工具


def same(a, b) -> float:
    """两张同尺寸图的相关性（0~1）。"""
    if a is None or b is None or a.size == 0 or b.size == 0:
        return 0.0
    if a.shape[:2] != b.shape[:2]:
        return 0.0
    ga = np.ascontiguousarray(a if a.ndim == 2 else cv2.cvtColor(a, cv2.COLOR_BGR2GRAY))
    gb = np.ascontiguousarray(b if b.ndim == 2 else cv2.cvtColor(b, cv2.COLOR_BGR2GRAY))
    return float(cv2.matchTemplate(ga, gb, cv2.TM_CCOEFF_NORMED).max())


def wait_stable(c, timeout: float = 4.0, eps: float = 0.995):
    """等画面稳定再截：面板有淡入 + 滑动动画，动画中间抓图整块都是偏的。"""
    t0 = time.time()
    prev = None
    frame = c.post_screencap().wait().get()
    while time.time() - t0 < timeout:
        if prev is not None and same(prev, frame) > eps:
            return frame
        prev = frame
        time.sleep(0.15)
        frame = c.post_screencap().wait().get()
    return frame


def is_blank(frame, geom: "PG.Geom", row: int) -> bool:
    """空行 = 深蓝纯色，头像区几乎没有亮像素（第 4 页只有 4 行，剩下都是空位）。"""
    p = geom.portrait(frame, row, pad=0)
    if p is None or p.size == 0:
        return True
    g = cv2.cvtColor(np.ascontiguousarray(p), cv2.COLOR_BGR2GRAY)
    return float((g > 90).mean()) < 0.10


# ---------------------------------------------------------------- 开面板


def town_notice_button(frame):
    """要求已知公告标题与单个确认按钮相对位置匹配，避免误点普通对话框。"""
    import task_common as T
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or not frame.size:
        return None
    if frame.shape[:2] != (720, 1280):
        frame = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    title = T.find(frame, "town_notice_title.png", (450, 0, 420, 160), threshold=0.9)
    if title:
        x, y = title
        return T.find(frame, "town_notice_ok.png", (x-90, y+432, 180, 54), threshold=0.9)
    snow = T.find(frame, "town_snow_title.png", (550, 95, 460, 205), threshold=0.9)
    if snow:
        x, y = snow
        return T.find(frame, "town_notice_ok.png", (x-190, y+259, 180, 54), threshold=0.9)
    return None


def close_town_notice(c, frame, verbose):
    button = town_notice_button(frame)
    if not button:
        return False
    if verbose:
        print(f"  [panel] 关闭城镇公告 {button}", flush=True)
    ui_coords.click(c, button, settle=1.2)
    return True


def ensure_town(c, verbose: bool = True, tries: int = 2, *,
                timeout: float = 45.0, load_timeout: float | None = None,
                prefix: str = "panel") -> tuple[bool, str]:
    """切号与开面板共用。加载不消耗操作次数，连续两帧城镇才放行。"""
    import dungeon_gate as gate
    import scene

    start = time.monotonic()
    deadline = start + timeout
    # 给末帧才出现的城镇一次独立复核机会，绝不靠一帧放行。
    grace_used = False
    last_report = start
    watch = CaptureWatch(c, "town")
    previous = None
    state = "other"
    actions = moves = town_hits = checks = 0
    notices = 0
    while (now := time.monotonic()) < deadline:
        frame = watch.read()
        if notices < 3 and close_town_notice(c, frame, verbose):
            watch.known()
            notices += 1
            town_hits = 0
            continue
        details = []
        state = scene.where(frame, details=details)
        checks += 1
        if state == "other":
            watch.unknown()
        else:
            watch.known()
        if verbose and (state != previous or (state == "result" and moves == 1)
                        or now - last_report >= 10):
            last_report = now
            if state == "other":
                if watch.loading:
                    details.append("加载过渡")
                elif frame is None or not frame.size:
                    if watch.enabled:
                        details.append(watch.reason)
                    else:
                        details.append("截图为空")
                else:
                    small = frame[::12, ::12, :3]
                    details.append(f"亮度 {small.mean():.0f}±{small.std():.0f}，"
                                   f"角色栏 {'可见' if scene_town_hud(frame) else '不可见'}")
            print(f"  [{prefix}] +{now-start:.1f}s 第 {checks} 次判定 {state} "
                  f"({'，'.join(details)})", flush=True)
        previous = state
        if state == "town":
            town_hits += 1
            if town_hits >= 2:
                return True, state
            confirmed_at = time.monotonic()
            if not grace_used and deadline - confirmed_at < 10:
                deadline = confirmed_at + 10
                grace_used = True
            time.sleep(0.4)
            continue
        town_hits = 0
        if state == "other":
            # 结算消失后可能仍在读条。此时按 ESC 会在城镇弹出快捷菜单。
            time.sleep(0.8)
            continue
        if state == "result":
            if moves >= 2:
                # 慢机器上 F3 后结算界面可能停留数秒，等到超时也不重复发键。
                time.sleep(0.8)
                continue
            if verbose and moves:
                print(f"  [{prefix}] 仍停在结算页，改用 F3 键重试", flush=True)
            sent = gate.click_move_to_town(c, frame, verbose=verbose, retry=moves > 0)
            if verbose and not sent:
                print(f"  [{prefix}] 未能发出回城操作", flush=True)
            moves += 1
            # 回城后留出独立加载时间。只在首次发出回城操作时计算。
            if sent and load_timeout is not None:
                watch.transition()
                deadline = time.monotonic() + load_timeout
                load_timeout = None  # F3 重试不再延长等待
            time.sleep(1.2)
            continue
        if state not in ("gate", "quickmenu", "entry", "panel") or actions >= tries:
            break
        actions += 1
        if verbose:
            print(f"  [{prefix}] 按 ESC 关闭 {state}", flush=True)
        KB.tap("ESC")
        time.sleep(1.6)
    watch.timeout()
    if verbose:
        print(f"  [{prefix}] 未确认回城，最后场景 {state}，检查 {checks} 次，"
              f"回城操作 {moves} 次，ESC {actions} 次，停止打开面板", flush=True)
    return False, state


def open_panel(c, verbose: bool = True, timeout: float = 12.0):
    """点面板图标，用标题模板确认真的打开了。返回 (frame, geom) 或 (None, None)。"""
    t0 = time.time()
    attempt = 0
    import scene
    while time.time() - t0 < timeout:
        # 重试前重看当前画面。上一次点击可能已经生效，也可能刚弹出菜单。
        before = c.post_screencap().wait().get()
        details = []
        state = scene.where(before, details=details)
        if verbose and (attempt or state != "town"):
            print(f"  [panel] 点击前复查 {state} ({'，'.join(details)})", flush=True)
        if state == "panel":
            return before, PG.locate(before)
        if state != "town":
            ok, _ = ensure_town(c, verbose=verbose)
            if not ok:
                return None, None
        attempt += 1
        ui_coords.click(c, PS.PANEL_ICON, settle=1.2)
        frame = wait_stable(c, timeout=1.6)
        geom = PG.locate(frame)
        if geom is not None:
            if verbose:
                print(f"  [panel] 副本状态面板已打开（第 {attempt} 次点击）{geom}",
                      flush=True)
            return frame, geom
        if verbose:
            print(f"  [panel] 第 {attempt} 次点击 {PS.PANEL_ICON} 后未找到面板标题，"
                  f"已等 {time.time()-t0:.1f}s", flush=True)
        time.sleep(0.6)
    return None, None


def close_panel(c, geom: "PG.Geom | None" = None, verbose: bool = False) -> None:
    """关面板：先点「退出」，确认关不掉再按 ESC。

    要做校验：退出按钮点歪一次就会把面板留在屏幕上，后面所有截图都带面板。
    """
    if geom is not None:
        ui_coords.click(c, geom.point(EXIT_BTN), settle=1.0)
    for _ in range(2):
        frame = c.post_screencap().wait().get()
        if PG.locate(frame) is None and not CD.is_panel(frame):
            if verbose:
                print("  [panel] 面板已关闭", flush=True)
            return
        KB.tap("ESC")           # 面板开着时 ESC 是关它（城镇里才会开菜单）
        time.sleep(1.2)
    if verbose:
        print("  [panel] 面板可能没关掉", flush=True)


# ---------------------------------------------------------------- 读


def scan_page(frame, geom: "PG.Geom", page: int = 1, names=None) -> list[dict]:
    """读当前这一帧的 12 行。

    每行：page / row / name / score / attempts / blocked / status / current
    `blocked` = 勘探中、露西申请中、解雇审核中之类**进不了副本**的状态。
    """
    cur_row = geom.current_row(frame)
    # 「还剩几次」那列不写死位置：先在表头里找「逆战波动」（用户 2026-12-12）
    canon = geom.to_canonical(frame)
    span = geom.attempts_span(canon)
    out: list[dict] = []
    for r in range(ROWS):
        if is_blank(frame, geom, r):
            continue
        patch = geom.portrait(frame, r, pad=PORTRAIT_PAD)
        if patch is None:
            continue
        thr = HIGHLIGHT_THRESHOLD if r == cur_row else None
        name, score = CD.identify_patch(patch, names, threshold=thr)
        status = geom.row_status(frame, r)
        # 只保存昵称笔画的列分布，用于断点恢复时核对同职业角色。
        y = PG.FIRST_ROW_Y + r * PG.ROW_PITCH
        text = canon[y+14:y+32, 61:195]
        # 昵称为白字。单看绿色通道会把当前行金色粒子一起记入，切号后就对不上。
        signature = (text[:, :, :3].min(axis=2) > 110).sum(axis=0).tolist()
        out.append({"page": page, "row": r, "name": name, "signature": signature,
                    "score": round(float(score), 3),
                    "attempts": bool(geom.has_attempts(frame, r, span=span,
                                                       canon=canon)),
                    "blocked": bool(status), "status": status,
                    "current": r == cur_row})
    return out


#: 面板最多翻多少页（防御性上限，防止翻页按钮识别错时无限点）
MAX_PAGES = 10


def same_page(before, after, geom):
    """同名号可能连续跨页，不能仅比较第一行头像。"""
    matches = total = 0
    for row in range(ROWS):
        blank = is_blank(before, geom, row)
        if blank != is_blank(after, geom, row):
            return False
        if not blank:
            total += 1
            matches += same(geom.portrait(before, row, pad=0),
                            geom.portrait(after, row, pad=0)) > 0.9
    return matches >= max(1, total - 1)


def read_panel(c, pages: int = 1, verbose: bool = True,
               save_prefix: str = "", keep_open: bool = False):
    """开面板 → 读 pages 页 → 关面板。返回 (rows, geom, error)。

    `pages=-1` = **一直翻到最后一页**（用户 2026-12-15：同名角色可能分布在
    后面几页，只看第一页会漏掉；翻到翻不动/空页/达到 MAX_PAGES 才停）。

    `keep_open=True` 时**读完后不关**（调用方马上要在面板里点行切角色；
    以前读完就关，`switch_to` 用的是旧几何、对着已经关掉的面板点，
    点击全落在城镇画面上 —— 2026-12-13 用户观察到「切角色其实没切」）。

    安全原则：**几何没确认之前，绝不点翻页** —— 位置对不上时翻页坐标会落到
    角色行上，弹出「是否要以所选角色进入？」的模态框，之后全乱。
    """
    ok_town, state = ensure_town(c, verbose=verbose)
    if not ok_town:
        return [], None, (f"未确认城镇（{state}），面板只能在城镇读取。"
                          f"回到城镇再试")

    frame, geom = open_panel(c, verbose=verbose)
    if frame is None or geom is None:
        return [], None, "打不开副本状态面板。" + geometry_hint()

    if not PG.is_canonical(geom) and verbose:
        print(f"  [panel] 注意：面板几何不是规范的（{geom}），已按实测几何换算",
              flush=True)

    rows: list[dict] = []
    cur = None
    try:
        frame = wait_stable(c)
        geom = PG.locate(frame) or geom
        probe = scan_page(frame, geom, 0)
        got0 = [x for x in probe if x["name"]]
        if not probe:
            return [], geom, "面板里一行都没读到。" + geometry_hint()
        if len(got0) <= len(probe) * 0.3:
            return [], geom, (f"只认出 {len(got0)}/{len(probe)} 行，位置对不上，"
                              f"为避免误点击已经停止。" + geometry_hint())

        # pages>0：先退回到第 1 页（老行为）。
        # pages=-1：**不动当前页**，直接从这一页开始往后翻 —— 硬点 10 次
        # 「上一页」在已经停在第 1 页时会点在翻页按钮以外的位置，风险太大。
        back = pages - 1 if pages > 0 else 0
        for _ in range(back):
            ui_coords.click(c, geom.point(PREV_BTN), settle=0.7)
        frame = wait_stable(c)

        for page in range(1, MAX_PAGES + 1):
            if pages > 0 and page > pages:
                break
            page_rows = scan_page(frame, geom, page)
            if page_rows and not any(x["name"] for x in page_rows):
                if verbose:
                    print(f"  [panel] 第 {page} 页一个都没认出，等稳定后重扫",
                          flush=True)
                time.sleep(0.8)
                frame = wait_stable(c)
                page_rows = scan_page(frame, geom, page)
            got = [x for x in page_rows if x["name"]]

            if save_prefix:
                try:
                    CD._imwrite(Path(f"{save_prefix}{page}.png"), frame)
                except Exception:  # noqa: BLE001
                    pass
            if verbose:
                print(f"  [panel] 第 {page} 页：{len(got)} 个角色", flush=True)
            rows.extend(page_rows)
            for item in page_rows:
                if item["current"] and cur is None:
                    cur = item

            # 末页未满且空位都集中在末尾，不能再点下一页并重复计数。
            if len(page_rows) < ROWS and all(r["row"] == i for i, r in enumerate(page_rows)):
                break
            # pages>0：翻够指定页数就停（老行为）。
            if pages > 0 and page >= pages:
                break
            if not got and page > 1:
                if verbose:
                    print(f"  [panel] 第 {page} 页是空的，停", flush=True)
                break
            ui_coords.click(c, geom.point(NEXT_BTN), settle=0.9)
            nxt = wait_stable(c)
            if same_page(frame, nxt, geom):
                if verbose:
                    print("  [panel] 点了翻页但页面没变，停（不再多点，避免误触）",
                          flush=True)
                break
            frame = nxt
    finally:
        if not keep_open:
            close_panel(c, geom)

    return rows, geom, ""


# ---------------------------------------------------------------- 切角色


def _goto_page(c, geom: "PG.Geom", page: int, verbose: bool = True) -> bool:
    """把面板翻到第 page 页（1 基）。

    不知道当前在第几页，所以先尽量往前翻（PREV 点到翻不动），再往后翻。
    每一跳都验「画面确实变了」，没变就停，避免误触别的按钮。
    """
    for _ in range(MAX_PAGES):
        before = wait_stable(c)
        ui_coords.click(c, geom.point(PREV_BTN), settle=0.7)
        after = wait_stable(c)
        if same_page(before, after, geom):
            break
    for _ in range(max(0, page - 1)):
        before = wait_stable(c)
        ui_coords.click(c, geom.point(NEXT_BTN), settle=0.7)
        after = wait_stable(c)
        if same_page(before, after, geom):
            if verbose:
                print(f"  [panel] 翻不到第 {page} 页（已经到底了）", flush=True)
            return False
    if verbose:
        print(f"  [panel] 已翻到第 {page} 页", flush=True)
    return True


def switch_to(c, geom: "PG.Geom", row: int, verbose: bool = True,
              timeout: float = 90.0, page: int | None = None) -> bool:
    """点第 page 页的第 row 行（0 基）→ 等确认框 → 点确认 → 等离开面板。

    `page`：目标行在哪一页。`read_panel(pages=-1)` 读完后面板停在**最后一页**，
    直接按 row 点会点错位置，所以要先翻回目标页（用户 2026-12-15 的问题）。
    None 表示不改页（老调用方式）。

    坐标按几何算，所以面板漂了也能点对（写死的话会点到隔壁行）。

    2026-12-13 修的三处（用户观察到「面板没成功切到下一个角色」）：
      1. **调用前必须保证面板还开着**（`read_panel(keep_open=True)`）——
         以前读完就关，这里对着已经关掉的面板点，点击全落在城镇画面上；
      2. 确认框用**画面特征**判（`PS.confirm_dialog_open`），不能只判
         `is_panel`（面板一直开着，恒真，等于没判）；
      3. 切完不能看「城镇分数」（面板/读条都会让它成立），
         确认面板消失、城镇特征和角色 HUD 同时稳定。
    """
    frame = c.post_screencap().wait().get()
    if PG.locate(frame) is None:
        if verbose:
            print("  [panel] 面板没开着，先打开再切", flush=True)
        frame, geom2 = open_panel(c, verbose=verbose)
        if frame is None or geom2 is None:
            return False
        geom = geom2

    if page is not None and not _goto_page(c, geom, page, verbose=verbose):
        return False

    xy = geom.point(CD.row_center(row))
    if verbose:
        print(f"  [panel] 切换到第 {page or '?'} 页第 {row + 1} 行（{xy}）",
              flush=True)
    ui_coords.click(c, xy, settle=1.2)

    popped = False
    for _ in range(10):
        f = c.post_screencap().wait().get()
        if PS.confirm_dialog_open(f):
            popped = True
            break
        time.sleep(0.4)
    if not popped:
        if verbose:
            print("  [panel] 没弹出确认框（这一行可能不能切，或点歪了）", flush=True)
        return False
    ui_coords.click(c, geom.point(PS.CONFIRM_YES), settle=1.2)

    return wait_switched(c, timeout, verbose)


def town_ready(frame):
    import scene
    if not scene_town_hud(frame):
        return False
    _, scores = ui_state.detect(frame)
    return (float(scores.get("town", 0) or 0) >= 0.5
            or scene.town_buttons(frame) or scene.is_town_by_title(frame) is True)


def wait_switched(c, timeout, verbose):
    start = time.monotonic()
    watch = CaptureWatch(c, "switch")
    watch.transition()
    hits = notices = 0
    last = None
    while time.monotonic() - start < timeout:
        f = watch.read()
        ready = False
        if f is None or not f.size:
            watch.unknown()
            stage = "等待截图"
        elif PG.locate(f) is not None:
            watch.known()
            stage = "等待面板关闭"
        elif notices < 3 and close_town_notice(c, f, verbose):
            watch.known()
            notices += 1
            stage = "关闭城镇公告"
        elif town_ready(f):
            watch.known()
            ready = True
            stage = "城镇和角色界面已出现"
        else:
            watch.unknown()
            stage = "等待加载"
        hits = hits + 1 if ready else 0
        if verbose and last != stage:
            print(f"  [panel] 切号 +{time.monotonic()-start:.1f}s {stage}", flush=True)
        last = stage
        if hits >= 3:
            return True
        time.sleep(0.4)
    watch.timeout()
    if verbose:
        print(f"  [panel] 切号超时，最后状态 {last}", flush=True)
    return False


def scene_town_hud(frame) -> bool:
    """城镇 HUD 是否可见（不依赖整场景判定，防读条帧误判）。"""
    try:
        import hud_probe
        return hud_probe.hud_present(frame) > 0.15
    except Exception:  # noqa: BLE001
        return False
