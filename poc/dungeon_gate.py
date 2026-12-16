"""波动门选图界面：识别、领奖、下次进本。

副本打完（或退出）会回到这个界面，特征是：
  - 中间一张地图，若干彩色六边形副本节点
  - 右侧固定有「开始战斗 F5」按钮
  - 通关过的副本节点上会有勾

可以在这里：
  - 点「领取奖励」拿通关奖励
  - 点别的副本节点，再点「开始战斗」进下一次

实测（2026-12-08）：
  - 已通关的绿色节点在右上角，带勾
  - 「领取奖励」在「通关奖励」那一行的右端，约 (1147, 297)
  - 「开始战斗 F5」约 (922, 425)
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
import gate_claimable
import gate_scan
import keys as KB
import ui_coords
import ui_state          # exit_dungeon 里判场景要用（之前漏了，真跑才炸）

PROJECT = Path(__file__).resolve().parent.parent
TPL_DIR = PROJECT / "closers-maa" / "assets" / "resource" / "image" / "Dungeon"

THRESHOLD = 0.90
VK_F5 = 0x74

# 副本节点（1280x720 基准）
#
# 实测：节点的**位置是固定的**，只是「当前选中」那个会被画得更大更亮。
# 所以「选哪个副本」= 点对应坐标。
# 注意每个副本的「装备等级」要求不同（极夜 180 / 棒球场 190），
# 达不到要求时点「开始战斗」不会有反应 —— 所以进不去就换下一个。
NODE_GREEN_TR = (720, 68)     # 右上角（打过极夜时它会被放大，坐标会偏，慎用）
NODE_BLUE_1 = (385, 152)
NODE_GOLD = (640, 240)
NODE_BLUE_2 = (215, 410)
NODE_BLUE_3 = (388, 408)
NODE_GREEN_2 = (468, 408)
NODE_BLUE_4 = (735, 408)

# 依次尝试的顺序：先绿色（极夜，装备 180 能打），再蓝色，最后金色（190）
NODE_TRY_ORDER = [
    NODE_GREEN_2, NODE_BLUE_3, NODE_BLUE_2, NODE_BLUE_4,
    NODE_BLUE_1, NODE_GOLD,
]

SKIP_BTN = (745, 507)          # 「刷新」
CLAIM_BTN = (1147, 297)        # 「领取奖励」

_cache: dict[str, np.ndarray | None] = {}


def _tpl(name: str):
    if name not in _cache:
        p = TPL_DIR / name
        _cache[name] = gate_scan._imread(p)
    return _cache[name]


def find(img_bgr: np.ndarray, name: str, threshold: float = THRESHOLD,
         roi: tuple[int, int, int, int] | None = None):
    """模板查找，返回中心坐标。

    roi（1280x720 基准）用来限制搜索范围 —— 不限制的话
    「脱离作战」会误匹配到城镇菜单里相邻的「角色变更」。
    """
    t = _tpl(name)
    if t is None:
        return None
    frame = img_bgr[..., :3]
    h, w = frame.shape[:2]
    sx, sy = w / 1280.0, h / 720.0

    ox = oy = 0
    search = frame
    if roi is not None:
        x, y, rw, rh = roi
        ox, oy = int(x * sx), int(y * sy)
        search = frame[oy:oy + int(rh * sy), ox:ox + int(rw * sx)]
        if search.shape[0] < t.shape[0] or search.shape[1] < t.shape[1]:
            return None

    if search.shape[0] < t.shape[0] or search.shape[1] < t.shape[1]:
        return None
    res = cv2.matchTemplate(search, t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < threshold:
        return None
    # 返回 **1280x720 基准** 坐标：帧可能是 1317x720 / 2560x1400 等，
    # 统一换算回来，点击时再按实际客户区缩放（见 ui_coords.py）。
    cx = (ox + mxl[0] + t.shape[1] // 2) / max(1e-6, sx)
    cy = (oy + mxl[1] + t.shape[0] // 2) / max(1e-6, sy)
    return (int(round(cx)), int(round(cy)))


def is_gate(img_bgr: np.ndarray) -> bool:
    """快速判定，供领奖、等进本及战斗循环共用。待领奖时开始按钮可能变暗。"""
    frame = gate_scan.normalize(img_bgr)
    if frame is None:
        return False
    return (find(frame, "gate_start_btn.png", roi=(780, 375, 440, 100)) is not None
            or gate_scan.is_gate(frame))


def _claim_screen(frame) -> bool:
    """领奖前后只检查当前帧，避免复用进入读条前缓存的 OCR 结果。"""
    if frame is None:
        return False
    if is_gate(frame):
        return True
    import entry_ui
    return entry_ui.is_gate_by_ocr(frame)


def has_pending(frame) -> bool:
    """仅在选图界面检查按钮和全图徽章，避免把城镇里的白字当作领奖按钮。"""
    return _claim_screen(frame) and (
        gate_claimable.claim_btn_state(frame)["claimable"]
        or any(nd["chest"] for nd in gate_scan.find_nodes(frame)))


def no_attempts_left(img_bgr: np.ndarray) -> bool:
    """今天的进本次数是不是用完了。

    用完后右侧「通关奖励」那一栏会变成绿色文字
    「今天可领取奖励次数 已全部用完。」，
    同时底部「1人前本奖励可获得次数」显示 0 / 6。

    有次数时这个模板匹配分只有 0.25，用完时 1.00，区分很干净。
    """
    return find(img_bgr, "gate_no_attempts.png", threshold=0.85) is not None


def click(ctrl, xy, settle: float = 1.2, focus=None):
    """坐标按实际客户区缩放（1280x720 基准）。"""
    if focus is not None:
        focus()
    ui_coords.click(ctrl, xy, settle=settle, hold_ms=40)


def claim_reward(ctrl, settle: float = 1.5, verbose: bool = True) -> bool:
    """点「领取奖励」。位置优先用模板找，找不到再用固定坐标。"""
    frame = ctrl.post_screencap().wait().get()
    xy = find(frame, "gate_claim_btn.png", roi=(1050, 245, 205, 105))
    if xy is None:
        xy = CLAIM_BTN
    click(ctrl, xy, settle=settle)
    if verbose:
        print(f"  [gate] 领取奖励 @ {xy}", flush=True)
    return True


def claim_pending(ctrl, max_round: int = 6, verbose: bool = True) -> int:
    """把地图上所有「挂了小宝箱的副本」的奖励都领掉。

    用户 2026-12-08 的关键规则：
      - 能领奖的副本，节点下面会多一个**小宝箱图标**
      - **必须先点那个副本节点，再点右边的「领取奖励」**
      - 没领奖就点「开始战斗」，界面完全没反应（也不报错），
        看起来就像「进不去副本」

    先领当前已选中且按钮高亮的奖励，再按徽章定位其他节点。
    没找到徽章时逐个选中检查按钮。只返回复查成功的次数。
    """
    done = 0
    for _ in range(max_round):
        frame = ctrl.post_screencap().wait().get()
        if not _claim_screen(frame):
            if verbose:
                print("  [claim] 未确认选图界面，跳过本次领奖检查", flush=True)
            break
        nodes = gate_scan.find_nodes(frame)
        pending = [nd for nd in nodes if nd.get("chest")]
        # 选中后节点会放大，有时整个节点都被漏掉。按钮已亮就直接领当前关。
        state = gate_claimable.claim_btn_state(frame)
        if verbose:
            print(f"  [claim] 节点={len(nodes)} 宝箱={len(pending)} "
                  f"领取按钮亮点={state['bright']}", flush=True)
        target = None
        if not state["claimable"] and pending:
            nd = pending[0]
            target = (int(nd["x"]), int(nd["y"]))
            if verbose:
                print(f"  [gate] 发现待领奖副本（{nd['color']}），"
                      f"点节点{target}", flush=True)
            click(ctrl, target, settle=1.4)
        elif not state["claimable"]:
            # 宝箱一个都没认出来：兜底逐个点节点，看按钮高亮
            if verbose:
                print("  [gate] 没找到宝箱标记，逐个点节点看「领取奖励」是否高亮",
                      flush=True)
            target = gate_claimable.find_claimable(ctrl, nodes, verbose=verbose)
            if target is None:
                if verbose:
                    print("  [gate] 地图上没有待领奖的副本了", flush=True)
                break

        if target is None:
            sel_frame = frame
            selected = next((n for n in nodes if n["selected"]), None)
        else:
            sel_frame = ctrl.post_screencap().wait().get()
            if not _claim_screen(sel_frame):
                if verbose:
                    print("  [claim] 选中节点后未确认选图界面，暂停领奖", flush=True)
                break
            selected = _node_at(gate_scan.find_nodes(sel_frame), target)
        if not (gate_claimable.claim_btn_state(sel_frame)["claimable"]
                or (selected and selected["selected"] and selected["chest"])):
            if verbose:
                print("  [claim] 未确认选中可领奖的节点，重新检查", flush=True)
            continue

        # 领奖前先读这一关的奖励名（领完面板就切走了，之后读不到）
        claim_color = selected["color"] if selected else ""
        raw_name = ""
        try:
            geom = gate_scan.locate_reward_panel(sel_frame)
            if geom is not None:
                names = gate_scan._node_reward_names(sel_frame, geom)
                if names:
                    raw_name = names[0]
        except Exception:  # noqa: BLE001
            pass

        # 2) 点「领取奖励」
        claim_reward(ctrl, settle=1.8, verbose=verbose)
        # 只有按钮变灰且原节点宝箱已消失才记账。过渡帧、点击无效都不算成功。
        for _check in range(3):
            after = ctrl.post_screencap().wait().get()
            if _claim_screen(after) and not gate_claimable.claim_btn_state(after)["claimable"]:
                remaining = gate_scan.find_nodes(after)
                original = (_node_at(remaining, (selected["x"], selected["y"]))
                            if selected else None)
                if remaining and not (original and original["chest"]):
                    break
            time.sleep(0.4)
        else:
            if verbose:
                print("  [claim] 未确认领奖成功，不记账，重新检查", flush=True)
            continue
        try:
            gate_scan.record_claim(**gate_scan.claim_record(raw_name, claim_color))
        except Exception:  # noqa: BLE001
            pass
        done += 1
        if verbose:
            print(f"  [claim] 已确认领取奖励，本次共 {done} 个", flush=True)
        time.sleep(0.8)

    return done


def pick_dungeon(ctrl, node=NODE_GREEN_TR, settle: float = 1.2) -> None:
    click(ctrl, node, settle=settle)


def start_battle(ctrl, settle: float = 3.0, verbose: bool = True) -> bool:
    """点「开始战斗」。位置优先用模板找。"""
    frame = ctrl.post_screencap().wait().get()
    if has_pending(frame):
        if verbose:
            print("  [gate] 仍有待领取奖励，取消开始战斗", flush=True)
        return False
    xy = find(frame, "gate_start_btn.png")
    if xy is None:
        xy = (922, 425)
    click(ctrl, xy, settle=settle)
    if verbose:
        print(f"  [gate] 开始战斗 @ {xy}", flush=True)
    return True


def enter_any_dungeon(ctrl, settle: float = 2.5, verbose: bool = True) -> bool:
    """选中副本 → **领取该关奖励** → 开始战斗，逐个节点尝试直到进去。

    2026-12-08 用户澄清的关键规则：
      **必须先领取当前这一关的通关奖励，才能进入下一关。**
      不领奖直接点「开始战斗」，界面完全没反应（也不报错），
      看起来就像「进不去」。

    所以每个节点都按「点节点 → 领取奖励 → 开始战斗」的顺序走一遍。

    返回 True 表示已经离开选图界面（进入加载/副本）。
    """
    tried = []
    for node in NODE_TRY_ORDER:
        frame = ctrl.post_screencap().wait().get()
        if not is_gate(frame):
            if verbose:
                print("  [gate] 已不在选图界面", flush=True)
            return True

        # 先看今天的次数还有没有。没有的话点什么都没用，早点收工。
        if no_attempts_left(frame):
            if verbose:
                print("  [gate] 今天的进本次数已用完（0/6），不再尝试",
                      flush=True)
            return False

        # 1) 选中这个副本
        click(ctrl, node, settle=1.2)
        tried.append(node)

        frame = ctrl.post_screencap().wait().get()
        if not is_gate(frame):
            return True

        # 2) 这个副本挂着宝箱就先领掉（不领的话点「开始战斗」不会有反应）。
        #    2026-12-13：原来按「地图上任何地方有宝箱」判，会领错副本；
        #    现在只看**当前选中节点**有没有宝箱标记。
        nd = _node_at(gate_scan.find_nodes(frame), node)
        if nd is not None and nd.get("chest"):
            claim_reward(ctrl, settle=1.8, verbose=verbose)
            time.sleep(0.6)

        # 3) 再开始战斗
        if not start_battle(ctrl, settle=settle, verbose=verbose):
            return False
        if wait_leave_gate(ctrl, timeout=7.0, verbose=False):
            if verbose:
                print(f"  [gate] 用节点 {node} 进本成功", flush=True)
            return True

        if verbose:
            print(f"  [gate] 节点 {node} 还是进不去，换下一个", flush=True)

    if verbose:
        print(f"  [gate] 试过 {len(tried)} 个节点都进不去", flush=True)
    return False


def _node_at(nodes, xy, tol: float = 30.0):
    """node 坐标对应的已识别节点（节点会小幅浮动，给 30px 容差）。"""
    best, best_d = None, tol
    for nd in nodes:
        d = ((nd["x"] - xy[0]) ** 2 + (nd["y"] - xy[1]) ** 2) ** 0.5
        if d < best_d:
            best, best_d = nd, d
    return best


def wait_leave_gate(ctrl, timeout: float = 25.0, verbose: bool = True) -> bool:
    """等离开选图界面（进入加载/副本）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.8)
        frame = ctrl.post_screencap().wait().get()
        if not is_gate(frame):
            if verbose:
                print(f"  [gate] 已离开选图界面（{time.time()-t0:.0f}s）", flush=True)
            return True
    return False


# ---------------------------------------------------------------- 退出副本

LEAVE_BATTLE_FALLBACK = (758, 537)     # 副本内快捷菜单底排「脱离作战」
CONFIRM_FALLBACK = (585, 366)          # 「是否立刻退出」的确认按钮

# 快捷菜单底排那一行，用来限制「脱离作战」的模板搜索范围
# （不限范围会误匹配到「角色变更」等相邻图标）
BOTTOM_ROW_ROI = (300, 500, 660, 80)


def is_leave_confirm(img_bgr: np.ndarray) -> bool:
    """是不是「是否立刻退出正在进行的作战区域？」那个确认框。"""
    return find(img_bgr, "leave_confirm_btn.png") is not None


#: 副本结算浮层的「移动到区域城市 F3」（从实机截图裁的文字模板）
RESULT_MOVE_TPL = PROJECT / "poc" / "assets" / "result_move_town.png"
#: 找不到模板时的兜底坐标（文字中心，1280×720 基准）
RESULT_MOVE_FALLBACK = (1165, 490)


def is_result_menu(frame) -> bool:
    """是不是副本结算浮层（再次战斗 / 移动到区域城市）。

    直接用 `scene.result_menu_open`（标题模板），保证两处判据一致。
    """
    import scene
    return scene.result_menu_open(frame)


def click_move_to_town(ctrl, frame=None, verbose: bool = True) -> bool:
    """在结算浮层里点「移动到区域城市 F3」。"""
    frame = frame if frame is not None else ctrl.post_screencap().wait().get()
    xy = _find_abs(frame, RESULT_MOVE_TPL) or RESULT_MOVE_FALLBACK
    click(ctrl, xy, settle=2.4)
    if verbose:
        print(f"  [exit] 结算浮层：点「移动到区域城市」@ {xy}", flush=True)
    return True


def _find_abs(frame, tpl_path, threshold: float = 0.80):
    """在帧里找任意模板（模板文件不在 Dungeon 目录时用这个）。"""
    data = np.fromfile(str(tpl_path), np.uint8)
    if data.size == 0:
        return None
    tpl = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if tpl is None:
        return None
    f = frame[..., :3]
    h, w = f.shape[:2]
    s = w / 1280.0
    if f.shape[0] < tpl.shape[0] or f.shape[1] < tpl.shape[1]:
        return None
    res = cv2.matchTemplate(f, tpl, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _mnl, mxl = cv2.minMaxLoc(res)
    if mx < threshold:
        return None
    cx = (mxl[0] + tpl.shape[1] // 2) / max(1e-6, s)
    cy = (mxl[1] + tpl.shape[0] // 2) / max(1e-6, s)
    return (int(round(cx)), int(round(cy)))


def exit_dungeon(ctrl, timeout: float = 45.0, verbose: bool = True) -> bool:
    """从副本里退出来，回到城镇或选图界面。

    实测路径（2026-12-08）：
        副本内 → ESC 打开快捷菜单（**副本里的菜单和城镇不一样**，
        底排最后一项变成「脱离作战」）
        → 点「脱离作战」
        → 弹「是否立刻退出正在进行的作战区域？」
        → 点「确认」
        → 加载「正在进入据点区域」→ 城镇

    注意：
      1. 脱离作战会丢掉没捡的掉落。
      2. **城镇的快捷菜单里没有「脱离作战」**。如果已经在城镇，
         只要把菜单关掉就行，不要傻点（否则会卡在死循环里）。
    """
    t0 = time.time()
    while time.time() - t0 < timeout:
        frame = ctrl.post_screencap().wait().get()

        if is_gate(frame):
            if verbose:
                print("  [exit] 已回到选图界面", flush=True)
            return True

        # 副本结算浮层（通关后自动弹出的「再次战斗 / 移动到区域城市」）：
        # 它没有「脱离作战」，ESC 也不会自动关，必须点「移动到区域城市」。
        if is_result_menu(frame):
            click_move_to_town(ctrl, frame, verbose)
            continue

        st, sc = ui_state.detect(frame)

        if st == "town" or float(sc.get("town", 0) or 0) >= 0.5:
            if verbose:
                print("  [exit] 已回到城镇", flush=True)
            return True

        # 城镇 HUD 还看得见（菜单盖在上面）-> 这是城镇菜单，关掉就行。
        # 阈值 0.35：实测城镇菜单 0.71、副本菜单 0.05，差距很大。
        if sc.get("town", 0) >= 0.35:
            for _ in range(3):
                KB.tap("ESC")
                time.sleep(1.2)
                s2, sc2 = ui_state.detect(ctrl.post_screencap().wait().get())
                if s2 == "town" or float((sc2 or {}).get("town", 0) or 0) >= 0.5:
                    if verbose:
                        print("  [exit] 已关闭城镇菜单", flush=True)
                    return True
            continue

        # 确认框：点确认
        if is_leave_confirm(frame):
            xy = find(frame, "leave_confirm_btn.png") or CONFIRM_FALLBACK
            click(ctrl, xy, settle=3.0)
            if verbose:
                print(f"  [exit] 已确认退出 @ {xy}", flush=True)
            continue

        # 快捷菜单开着：只有在**副本菜单**里才点「脱离作战」
        if st == "quickmenu":
            xy = find(frame, "menu_leave_label.png",
                      roi=BOTTOM_ROW_ROI, threshold=0.94)
            if xy is None:
                xy = find(frame, "menu_leave_battle.png",
                          roi=BOTTOM_ROW_ROI, threshold=0.94)
            if xy is not None:
                click(ctrl, xy, settle=2.0)
                if verbose:
                    print(f"  [exit] 点脱离作战 @ {xy}", flush=True)
                continue
            if verbose:
                print("  [exit] 菜单里没有脱离作战（城镇菜单），关掉", flush=True)
            KB.tap("ESC")
            time.sleep(1.3)
            continue

        # 其他情况：开菜单看看
        KB.tap("ESC")
        time.sleep(1.5)

    if verbose:
        print("  [exit] 超时", flush=True)
    return False
