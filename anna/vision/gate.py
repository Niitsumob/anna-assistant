"""波动门的选门界面：地图上的节点、右边的通关奖励区、刷新按钮和刷新确认框。

界面的样子（1280×720）：左边是地图，上面有 5~7 个六边形的副本节点，位置每批都不一样；点中
一个节点，右边「通关奖励」那一行显示这一关的奖励；地图右下角是「刷新」，点一次把这一批节点
整批重排，要花金币，所以点之前会弹确认框，框的左下角写着「刷新次数 N」。

下面的做法和数字都来自旧项目在实机上的校准：

- 节点是又浓又亮的色块（饱和度 > 90、亮度 > 150）。地图底纹和发光的线最亮只到 100 左右，
  左下角的操作员立绘亮度 60~120，都过不了这一关。再用大小、实心程度筛掉碎片。
- 节点的颜色看色相落在哪个色带：一个色带占到 45% 就是它；两个色带都超过 25% 是「彩」；
  主色带不够、但三个以上色带各超过 12% 也是「彩」。客户端里没有单独的彩色图案，只能这样判。
- 节点下面带宝箱徽章时会和徽章连成一块，变得又高又瘦。从这一块的下半部分往下找明显变窄的
  那一行，把徽章切掉再判。又高又瘦、下面却没有徽章的，不是节点。
- 徽章只比金色的图案：它贴在绿色节点的边上时，整块比只有 0.68 分。
- 当前选中的节点画得更大（面积约 1.65 倍），外面有一圈光晕。先看面积，分不出来再看光晕。
- 奖励区不写死坐标：先找「通关奖励」四个字，得到界面的缩放和位置，再换算。
- 节点只会出现在固定的格子上（`COLUMNS`、`ROWS`）：三十四份日志里八千六百多个，全在格子中心 5 像素以内。不在格子上的不是节点：有一位
  玩家的歌姬每一批都在 (144,424) 多认出一个蓝的，十七次都在（2026-12-26 反馈包）。整张地图都对不上格子时不筛，免得界面挪了就一个都认不出。
- 一批节点少于 3 个就不是选门界面：别的画面喂进来会误认出一两个（彩色按钮、角色头像）。
- 城镇的 NPC 图标也可能被认成三个节点，所以认选门界面不能只数节点：要么有刷新按钮，要么
  「通关奖励」在它该在的位置上、同时有三个以上节点。日常任务页也有「通关奖励」，但偏右
  约 230 像素。
- 选中的节点能不能领奖，看右上角「领取奖励」按钮亮不亮。宝箱徽章是主要的判据（快，不用点），
  徽章没认出来时逐个点节点看这个按钮。
- 刷新次数只读确认框左下角那一小条。数字从第 46 列开始，每个字约 6 像素宽；先量出数字的
  宽度，放大 3 倍和 5 倍各认一次，两次读数、位数都对得上才算数。读不清一律当作没读到，
  绝不当成零次。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from anna.vision import button, ocr
from anna.vision.frame import BASE_H, BASE_W, to_bgr
from anna.vision.templates import template

# ---------------------------------------------------------------- 节点

#: 地图的范围 (x, y, 宽, 高)。左边留出 30 像素挡住操作员立绘。
MAP_ROI = (30, 55, 780, 570)
NODE_S_MIN = 90
NODE_V_MIN = 150
NODE_W = (24, 56)
NODE_H = (26, 60)
NODE_MIN_AREA = 500
#: 面积 / 外接矩形面积
NODE_MIN_SOLIDITY = 0.55
#: 宽 / 高
NODE_ASPECT = (0.75, 1.35)
MIN_NODES = 3
#: 节点的中心在哪些列、哪些行上，差多少以内算在格子上（像素）。选中的会放大，中心会动几个像素
COLUMNS, ROWS, OFF_GRID = (220, 305, 390, 475, 560, 645, 730), (72, 154, 239, 324, 409), 12

#: 六种门色，从差到好。也是界面上的展示顺序。
COLORS = ("blue", "green", "yellow", "red", "purple", "rainbow")
COLOR_LABELS = {"blue": "蓝", "green": "绿", "yellow": "黄", "red": "橙", "purple": "紫", "rainbow": "彩"}
#: 色相（0~180）的分段。红色跨过 0 度，分成两段。
COLOR_BANDS: dict[str, tuple[tuple[int, int], ...]] = {
    "red": ((0, 12), (165, 180)),
    "yellow": ((13, 35),),
    "green": ((36, 80),),
    "blue": ((85, 125),),
    "purple": ((126, 164),),
}
BAND_MIN_SHARE = 0.45
BAND_MIX_SHARE = 0.25
BAND_FAINT_SHARE = 0.12
BAND_FAINT_COUNT = 3
SELECTED_AREA_RATIO = 1.25
SELECTED_GLOW_RATIO = 1.6

BADGE = "ui/gate_chest_badge.png"
BADGE_SCORE = 0.55

# ---------------------------------------------------------------- 奖励区、刷新

TITLE = "ui/gate_reward_title.png"
REFRESH = "ui/gate_refresh.png"
CONFIRM = "ui/gate_confirm.png"
START = "ui/gate_start_btn.png"
START_REGION = (780, 375, 440, 100)
CLAIM = "ui/gate_claim_btn.png"
CLAIM_REGION = (1050, 245, 205, 105)
NO_ATTEMPTS = "ui/gate_no_attempts.png"
#: 「通关奖励」模板的左上角在 1280×720 里的位置
CANON_TITLE = (838, 286)
#: 五个奖励格
CANON_SLOT0 = (846, 315)
SLOT_W, SLOT_H = 49, 47
SLOT_PITCH = 62.5
SLOT_COUNT = 5
#: 找模板的范围，按画面的比例写
TITLE_REGION = (0.60, 0.35, 0.96, 0.53)
REFRESH_REGION = (0.46, 0.62, 0.70, 0.84)
TITLE_MIN_SCORE = 0.70
REFRESH_MIN_SCORE = 0.72
#: 界面没有缩放时的匹配分一般是 1.00，到这个分数就不再试别的大小
UNSCALED_ACCEPT = 0.86
#: 没有刷新按钮、只靠「通关奖励」四个字认选门界面时要多像。真的界面 0.999；战斗里的伤害数字碰巧能到 0.74（2026-12-24 反馈：
#: 人还在副本里就当成打完了）
TITLE_ALONE_MIN = 0.86
CONFIRM_MIN_SCORE = 0.85
#: 「奖励可获得次数 N / 6」那一行
ATTEMPTS_ROI = (900, 480, 1060, 540)
#: 右上角的「领取奖励」按钮 (x, y, 宽, 高)。多张实机截图里位置完全一样。
CLAIM_BUTTON = (1115, 286, 65, 22)
#: 按钮亮着时字是发白的：又亮又没有颜色的像素。实测亮着时约 89 个，灰着时 0 个。
CLAIM_V_MIN = 170
CLAIM_S_MAX = 80
CLAIM_MIN_PIXELS = 20


@dataclass
class Node:
    """地图上的一个副本节点。"""

    x: int
    y: int
    color: str                  # COLORS 之一，认不出是 "?"
    share: float                # 主色带占多少
    shares: dict[str, float]
    w: int
    h: int
    area: int
    glow: float                 # 外面一圈的平均亮度
    chest: bool                 # 下面有没有宝箱徽章
    selected: bool = False
    rewards: list[str] = field(default_factory=list)
    rewards_known: bool = False
    skipped: bool = False       # 筛选时没去读它的奖励：已经有更好的，或者这种颜色没有勾选奖励


@dataclass(frozen=True)
class Geom:
    """奖励区的缩放和位置：找到锚点模板的左上角 (tx, ty) 和缩放之后，把 1280×720 里的位置换算到实际画面。"""

    scale: float
    tx: float
    ty: float
    score: float = 0.0
    canon: tuple[int, int] = CANON_TITLE

    def point(self, xy) -> tuple[int, int]:
        return (int(round(self.tx + self.scale * (xy[0] - self.canon[0]))),
                int(round(self.ty + self.scale * (xy[1] - self.canon[1]))))

    def rect(self, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        x0, y0 = self.point((x, y))
        return x0, y0, max(1, int(round(w * self.scale))), max(1, int(round(h * self.scale)))

    def crop(self, frame, x, y, w, h, out_size: tuple[int, int] | None = None) -> np.ndarray | None:
        """裁一块，可以顺便缩到指定大小。出了画面的部分贴着边裁，完全在画面外返回 None。"""
        frame = to_bgr(frame)
        if frame is None:
            return None
        x0, y0, width, height = self.rect(x, y, w, h)
        if x0 >= BASE_W or y0 >= BASE_H or x0 + width <= 0 or y0 + height <= 0:
            return None
        x0, y0 = max(0, x0), max(0, y0)
        width, height = min(width, BASE_W - x0), min(height, BASE_H - y0)
        if width <= 2 or height <= 2:
            return None
        patch = frame[y0:y0 + height, x0:x0 + width]
        if out_size is not None and (width, height) != out_size:
            patch = cv2.resize(patch, out_size, interpolation=cv2.INTER_AREA)
        return patch.copy()


# ---------------------------------------------------------------- 找模板

def _sweep(image, pattern, low, high, step, best, origin=(0, 0), unit=1.0, shrink=1.0):
    """从 low 到 high 逐个缩放去比，返回最好的 (分数, 缩放, x, y)。

    `shrink` 是 image 相对原画面缩了多少：画面缩了一半，模板也得跟着缩一半。`unit` 把找到的
    位置换回原画面的像素。
    """
    height, width = image.shape
    scale = low
    while scale <= high + 1e-9:
        factor = scale * shrink
        scaled = cv2.resize(pattern, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        if 2 <= scaled.shape[0] <= height and 2 <= scaled.shape[1] <= width:
            _low, score, _at, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(image, scaled, cv2.TM_CCOEFF_NORMED))
            if best is None or score > best[0]:
                best = (float(score), float(scale), int(round(x * unit)) + origin[0], int(round(y * unit)) + origin[1])
        scale += step
    return best


def _find(frame, name: str, region, scales: tuple[float, float], min_score: float, confirm: bool):
    """在画面的一块里找模板，返回 (分数, 缩放, x, y)，x、y 是模板的左上角。

    先按不缩放比一次：界面通常没有缩放，这一次就能中。不中再在缩小一半的画面上每 0.02 试一个
    大小（快 16 倍）。缩小一半后模板太小，定出的缩放会偏 5%~10%，所以 `confirm` 为真时还要在
    附近细扫，再回到原画面上确认；位置差一两个像素无所谓的（刷新按钮）就不用。
    """
    pattern = template(name, gray=True)
    if frame is None or pattern is None:
        return None
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    origin = (int(BASE_W * region[0]), int(BASE_H * region[1]))
    area = gray[origin[1]:int(BASE_H * region[3]), origin[0]:int(BASE_W * region[2])]
    low, high = scales
    hit = _sweep(area, pattern, 1.0, 1.0, 1.0, None, origin)
    if hit is not None and hit[0] >= max(min_score, UNSCALED_ACCEPT):
        return hit
    small = cv2.resize(area, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    best = coarse = _sweep(small, pattern, low, high, 0.02, None, origin, 2.0, 0.5)
    if confirm:
        best = None
        candidates = []
        if coarse is not None:
            fine = _sweep(small, pattern, max(low, coarse[1] - 0.02), min(high, coarse[1] + 0.02), 0.005,
                          None, origin, 2.0, 0.5)
            candidates = [coarse[1]] + ([fine[1]] if fine is not None else [])
        for scale in candidates:
            got = _sweep(area, pattern, scale, scale, 1.0, None, origin)
            if got is not None and (best is None or got[0] > best[0]):
                best = got
    if best is None or best[0] < min_score:
        return None
    return best


def locate_reward_panel(frame) -> Geom | None:
    """找「通关奖励」四个字，得到奖励区的缩放和位置。"""
    hit = _find(to_bgr(frame), TITLE, TITLE_REGION, (0.85, 1.15), TITLE_MIN_SCORE, confirm=True)
    return None if hit is None else Geom(hit[1], hit[2], hit[3], hit[0])


def locate_refresh(frame) -> tuple[int, int] | None:
    """找「刷新」按钮，返回按钮的中心。"""
    hit = _find(to_bgr(frame), REFRESH, REFRESH_REGION, (0.90, 1.10), REFRESH_MIN_SCORE, confirm=False)
    if hit is None:
        return None
    _score, scale, x, y = hit
    height, width = template(REFRESH).shape[:2]
    return int(round(x + width * scale / 2.0)), int(round(y + height * scale / 2.0))


# ---------------------------------------------------------------- 节点

def color_shares(hues: np.ndarray) -> dict[str, float]:
    """每个色带占多少。"""
    total = float(max(1, hues.size))
    return {name: sum(int(((hues >= low) & (hues <= high)).sum()) for low, high in spans) / total
            for name, spans in COLOR_BANDS.items()}


def classify(shares: dict[str, float]) -> tuple[str, float]:
    """色带占比 → (门色, 主色带的占比)。认不出是 "?"。"""
    ranked = sorted(shares.items(), key=lambda pair: -pair[1])
    best, share = ranked[0]
    if share >= BAND_MIN_SHARE:
        return ("rainbow" if sum(value >= BAND_MIX_SHARE for _name, value in ranked) >= 2 else best), share
    if sum(value >= BAND_FAINT_SHARE for _name, value in ranked) >= BAND_FAINT_COUNT:
        return "rainbow", share
    return "?", share


def _gold(image: np.ndarray) -> np.ndarray:
    """只留下金色的像素，其余置 0。这样徽章贴在什么底色上都一样。"""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    gold = ((hue >= 8) & (hue <= 38) & (saturation > 80) & (value > 90)).astype(np.float32)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32) * gold


def _has_badge(frame: np.ndarray, cx: int, cy: int, width: int, height: int) -> bool:
    """节点下面有没有宝箱徽章。(cx, cy) 是节点的中心。"""
    badge = template(BADGE)
    if badge is None:
        return False
    y0, y1 = max(0, int(cy - height // 2)), min(BASE_H, int(cy + height // 2 + 40))
    x0, x1 = max(0, int(cx - width)), min(BASE_W, int(cx + width))
    area = frame[y0:y1, x0:x1]
    if area.shape[0] < badge.shape[0] or area.shape[1] < badge.shape[1]:
        return False
    return float(cv2.matchTemplate(_gold(area), _gold(badge), cv2.TM_CCOEFF_NORMED).max()) >= BADGE_SCORE


def _own_height(solid_rows: np.ndarray, height: int) -> int:
    """去掉下面连着的徽章后，节点自己有多高：从中间往下，第一行明显变窄（不到最宽处的六成）的位置。"""
    peak = max(1, int(solid_rows.max()))
    for row in range(int(height * 0.5), height):
        if solid_rows[row] <= peak * 0.60:
            return max(1, row)
    return max(1, height)


def _mark_selected(nodes: list[Node]) -> None:
    """标出当前选中的那一个：先看面积，分不出来再看光晕。"""
    for node in nodes:
        node.selected = False
    if not nodes:
        return
    if len(nodes) == 1:
        nodes[0].selected = True
        return
    median_area = sorted(node.area for node in nodes)[len(nodes) // 2] or 1
    biggest = max(nodes, key=lambda node: node.area)
    if biggest.area >= SELECTED_AREA_RATIO * median_area:
        biggest.selected = True
        return
    median_glow = sorted(node.glow for node in nodes)[len(nodes) // 2] or 1.0
    brightest = max(nodes, key=lambda node: node.glow)
    if brightest.glow >= SELECTED_GLOW_RATIO * median_glow:
        brightest.selected = True


def _on_grid(node: Node) -> bool:
    return min(abs(node.x - x) for x in COLUMNS) <= OFF_GRID and min(abs(node.y - y) for y in ROWS) <= OFF_GRID


def find_nodes(frame) -> list[Node]:
    """找出地图上所有的节点，从上到下、从左到右排好。"""
    frame = to_bgr(frame)
    if frame is None:
        return []
    x0, y0, map_width, map_height = MAP_ROI
    area = frame[y0:y0 + map_height, x0:x0 + map_width]
    hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
    hue, saturation, value = (hsv[..., channel].astype(np.int32) for channel in range(3))
    gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
    mask = ((saturation > NODE_S_MIN) & (value > NODE_V_MIN)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(mask, 8)
    nodes: list[Node] = []
    for index in range(1, count):
        bx, by, width, height, pixels = (int(value) for value in stats[index][:5])
        if not (NODE_W[0] <= width <= NODE_W[1] and NODE_H[0] <= height <= NODE_H[1]):
            continue
        if pixels < NODE_MIN_AREA or pixels / float(width * height) < NODE_MIN_SOLIDITY:
            continue
        inside = labels[by:by + height, bx:bx + width] == index
        own_height = height
        merged = width / float(height) < NODE_ASPECT[0]
        if merged:
            solid = (inside & (saturation[by:by + height, bx:bx + width] > NODE_S_MIN)).sum(axis=1)
            own_height = _own_height(solid, height)
            if not (NODE_ASPECT[0] <= width / float(own_height) <= NODE_ASPECT[1]):
                continue
        cx, cy = x0 + bx + width // 2, y0 + by + own_height // 2
        chest = _has_badge(frame, cx, cy, width, own_height)
        if merged and not chest:
            continue
        inside = inside[:own_height]
        hues = hue[by:by + own_height, bx:bx + width][inside]
        hues = hues[saturation[by:by + own_height, bx:bx + width][inside] > NODE_S_MIN]
        shares = color_shares(hues)
        color, share = classify(shares)
        # 光晕：外接矩形往外 6 像素那一圈的平均亮度
        top, bottom = max(0, by - 6), min(map_height, by + height + 6)
        left, right = max(0, bx - 6), min(map_width, bx + width + 6)
        ring = np.ones((bottom - top, right - left), dtype=bool)
        ring[by - top:by - top + height, bx - left:bx - left + width] = False
        glow = float(gray[top:bottom, left:right][ring].mean()) if ring.any() else 0.0
        nodes.append(Node(cx, cy, color, round(float(share), 3), {name: round(v, 3) for name, v in shares.items()},
                          width, own_height, pixels, round(glow, 1), chest))
    placed = [node for node in nodes if _on_grid(node)]
    if len(placed) >= MIN_NODES:
        nodes = placed
    _mark_selected(nodes)
    nodes.sort(key=lambda node: (node.y // 40, node.x))
    return nodes


def is_gate(frame) -> bool:
    """这一帧是不是选门界面：有刷新按钮，或者「通关奖励」在该在的位置上、同时有三个以上节点。"""
    frame = to_bgr(frame)
    if frame is None:
        return False
    if locate_refresh(frame) is not None:
        return True
    panel = locate_reward_panel(frame)
    return (panel is not None and panel.score >= TITLE_ALONE_MIN and abs(panel.tx - CANON_TITLE[0]) <= 60 and abs(panel.ty - CANON_TITLE[1]) <= 35
            and len(find_nodes(frame)) >= MIN_NODES)


def start_button(frame, region=None) -> tuple[int, int] | None:
    """「开始战斗」按钮的中心。没有返回 None。"""
    return button.find(frame, START, region)


def on_screen(frame) -> bool:
    """选门界面开着没有。比 `is_gate` 多认一个「开始战斗」按钮，战斗、领奖、进门都用这个。

    单独留着 `is_gate`：判断场景和确认复活时旧项目只看刷新按钮和节点。
    """
    return start_button(frame, START_REGION) is not None or is_gate(frame)


def claim_button(frame) -> tuple[int, int] | None:
    """「领取奖励」按钮的中心。没有返回 None。"""
    return button.find(frame, CLAIM, CLAIM_REGION)


def no_attempts_left(frame) -> bool:
    """右边写着「今天可领取奖励次数已全部用完」。有次数时这块的分数只有 0.25。"""
    return button.find(frame, NO_ATTEMPTS, min_score=0.85) is not None


def claim_brightness(frame) -> int:
    """「领取奖励」按钮上有多少又亮又没有颜色的像素。"""
    frame = to_bgr(frame)
    if frame is None:
        return 0
    x, y, width, height = CLAIM_BUTTON
    hsv = cv2.cvtColor(frame[y:y + height, x:x + width], cv2.COLOR_BGR2HSV)
    return int(((hsv[..., 2] > CLAIM_V_MIN) & (hsv[..., 1] < CLAIM_S_MAX)).sum())


def claimable(frame) -> bool:
    """当前选中的节点能不能领奖。"""
    return claim_brightness(frame) >= CLAIM_MIN_PIXELS


# ---------------------------------------------------------------- 次数

def read_attempts(frame, reader: ocr.Reader | None = None) -> tuple[int | None, int | None]:
    """读「奖励可获得次数 N / 6」，返回 (当前, 上限)。读不到是 (None, None)。"""
    frame = to_bgr(frame)
    if frame is None:
        return None, None
    x0, y0, x1, y1 = ATTEMPTS_ROI
    for item in (reader or ocr.shared()).read(frame[y0:y1, x0:x1], 3):
        digits = [int(number) for number in re.findall(r"\d+", item.text.replace(" ", ""))[:2]]
        if len(digits) == 2:
            return digits[0], digits[1]
    return None, None


def refresh_anchor(frame) -> tuple[int, int] | None:
    """刷新确认框上「确认」按钮的中心。这个按钮别的弹窗也有，不能单凭它就确认付款。"""
    frame = to_bgr(frame)
    confirm = template(CONFIRM, gray=True)
    if frame is None or confirm is None:
        return None
    area = cv2.cvtColor(frame[331:432, 435:870], cv2.COLOR_BGR2GRAY)
    _low, score, _at, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, confirm, cv2.TM_CCOEFF_NORMED))
    if score < CONFIRM_MIN_SCORE:
        return None
    return x + 435 + confirm.shape[1] // 2, y + 331 + confirm.shape[0] // 2


def has_refresh_dialog(frame) -> bool:
    return refresh_anchor(frame) is not None


def _count_text(reader: ocr.Reader, crop: np.ndarray, width: int, alternate: np.ndarray | None = None) -> int | None:
    """把「刷新次数N」放大 3 倍和 5 倍各认一次，两次一样、位数也对才返回。"""
    digits = None
    for scale in (3, 5):
        line = reader.read_line(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        if line is None:
            return None
        match = re.fullmatch(r"刷新次数(0|[1-9][0-9]{0,2})", "".join(line[0].split()))
        if not match or not 0.85 <= line[1] <= 1.0:
            if digits is None and alternate is not None:
                return _count_text(reader, alternate, width)
            return None
        if (digits is not None and digits != match[1]) or len(match[1]) != width:
            return None
        digits = match[1]
    return int(digits)


def read_refresh_count(frame, anchor: tuple[int, int] | None = None, reader: ocr.Reader | None = None) -> int | None:
    """读刷新确认框左下角的「刷新次数 N」。读不清返回 None，绝不当成 0。"""
    anchor = anchor or refresh_anchor(frame)
    if not anchor:
        return None
    x, y = anchor
    crop = to_bgr(frame)[y - 44:y - 26, x - 113:x - 32]
    # 数字从第 46 列开始，每个字约 6 像素宽。先量宽度，防止 10 被读成 0。
    ink = np.flatnonzero((crop[:, 46:].min(axis=2) > 110).sum(axis=0) >= 2)
    if not ink.size or ink[0] > 3:
        return None
    reader = reader or ocr.shared()
    if ink[-1] < 7:
        # 一位数右边留白太多时，识别引擎会把 7 读成问号，所以把右边裁紧
        return _count_text(reader, crop[2:-1, 1:60], 1, crop[1:-1, 1:60])
    width = 2 if ink[-1] < 13 else 3
    if abs(int(ink[-1]) - (6 * width - 2)) > 2:
        return None
    return _count_text(reader, crop, width)
