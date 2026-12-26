"""开战前确认技能栏翻在放着预设技能的那一页。

游戏的技能栏有两页，按 Shift 换页；切出来的角色可能停在放药水的那一页。预设里写的技能要是都在另一页上，
这一场就一个技能也放不出来。所以开战前看一眼：这一页的技能不够用，就按一次 Shift 看另一页；另一页确实更好就留在
那边，否则翻回来并报告失败。

「够用」的标准：认出的技能里至少有两个是预设要用的（预设总共只有一个时一个就够），或者一共认出了四个以上本职业
的技能。

光是够用还不能说明这就是主技能页：有的玩家在另一页放满了表情，还放着超能爆发、强制打断，表情又会被认成技能，凑一凑就
够用了，于是停在那一页不翻回来（2026-12-25 用户转来的截图）。认出预设里的三成以上（`PLENTY`）才直接放行；不到的按 Shift
看看另一页，哪边认出的多留在哪边，一样多就留在原来那页。技能大半在冷却时本来就认不全，够用就放行。

按 Shift 有代价：万一是看错了，就从主技能页翻到了药水页（2026-12-23 用户反馈）。所以：

- 看得清才算数：技能栏画出来了、没有被压暗、调用方认可这个画面、也不是一片灰。角色在冷却或者暂时不能出招时整排
  图标变灰，实机录像里能从二十个认成零个，但那正说明这一页放的是技能，不是药水。
- 连着看好几次都不够，才按 Shift。
- 按完用技能栏左边的「A槽」「B槽」标签确认真的换了页。没有留在另一页的理由，就一定翻回原来那页，并用标签核对；
  哪一页是主技能页因人而异，所以只记原来是哪一页。标签认不出时，看格子变没变。

看不清的画面不做结论，等一会儿还是看不清就放行。

半透明的空技能栏上的键位字样有时也会和灰色的技能图案对上高分，所以认出来的格子还要求中间
那块有足够的明暗起伏。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from anna.combat.groups import is_group, steps_of
from anna.vision import skillbar
from anna.vision.frame import normalize
from anna.vision.skills import icons

#: 图标至少要这么像才算认出来
MIN_SCORE = 0.60
#: 格子中间那块的明暗起伏（标准差）至少要这么大，才不是空格上的字样
TEXTURE_MIN = 28
#: 认出预设要用的技能这么多（比例）才直接当成主技能页；一共认出这么多个本职业的技能也行
PLENTY, MANY = 0.3, 8
#: 连着几次都不够用才按 Shift，两次之间等多久（秒）
LOOKS = 5
LOOK_EVERY = 0.4
#: 画面一直看不清时最多等多久（秒）
LOOK_SECONDS = 4.0
#: 有这么多格是变灰的技能，就不下结论
GREY_CELLS = 4
#: Shift 被游戏吃掉时，一共按几次
SHIFT_TRIES = 2
#: 按了 Shift 以后等多久再看，之后每隔多久看一次，最多看多久（秒）
AFTER_SHIFT = 0.45
RECHECK = 0.16
TURN_SECONDS = 3.0
#: 翻回原来那页时，画面看不清最多等多久（秒）；最多按几次
RETURN_SECONDS = 10.0
RETURN_TRIES = 3
#: 两帧的技能格区域平均差多少算「技能栏确实变了」
CHANGED = 10


def wanted(cfg: dict) -> set[str]:
    """预设里用到的本职业技能。直接写键的步骤、宠物、药水这些不算。"""
    known = set(icons(cfg.get("_class_code")))
    return {step["key"] for name, group in cfg.items() if is_group(name, group) for step in steps_of(group)} & known


def visible(frame, code: str, layout: skillbar.Layout = skillbar.Layout()) -> set[str]:
    """这一帧的技能栏上认得出的本职业技能。`frame` 是 1280×720。"""
    known = set(icons(code))
    bar = skillbar.recognize(frame, code, layout)
    found = set()
    for row in ("top", "bottom"):
        for slot in bar[row]:
            if slot.score < MIN_SCORE or slot.name not in known:
                continue
            tile = skillbar.crop_slot(frame, slot.col, row == "top")
            if tile[10:32, 6:34].std() >= TEXTURE_MIN:
                found.add(slot.name)
    return found


def _cells(frame):
    """技能格所在的那一块。`frame` 是 1280×720。"""
    return frame[612:700, 565:1065, :3]


@dataclass(frozen=True)
class Look:
    """看清楚了的一眼。"""

    frame: np.ndarray               # 1280×720
    page: str | None                # 标签写的是哪一页，认不出是 None
    found: frozenset
    grey: bool = False              # 够用，只是大半技能正在冷却，认不全

    def turned(self, frame) -> bool | None:
        """后来的这个画面是不是翻到另一页了，说不准是 None。`frame` 上要有技能栏。

        原来认出过标签就只看标签；没认出过才看格子变没变，那要亮度正常才能比。
        """
        if self.page:
            page = skillbar.page(frame)
            return None if page is None else page != self.page
        if not skillbar.lit(frame):
            return None
        return bool(cv2.absdiff(_cells(frame), _cells(self.frame)).mean() > CHANGED)


class _Checker:
    def __init__(self, capture, keyboard, cfg, scene_ok, layout, save, log, sleep, clock) -> None:
        self._capture, self._keyboard, self._scene_ok = capture, keyboard, scene_ok
        self._code, self._layout = cfg.get("_class_code"), layout
        self._save, self._log, self._sleep, self._clock = save, log, sleep, clock
        self.requested = wanted(cfg)

    # -------------------------------------------------------- 看

    def _frame(self):
        """截一帧，要看得到技能栏。截不到、看不到是 None。"""
        try:
            frame = self._capture()
        except Exception:  # noqa: BLE001  截图偶尔失败不能中断检查：Shift 可能已经按出去了，还要翻回来
            return None
        return normalize(frame) if skillbar.shift_visible(frame) else None

    def look(self) -> Look | None:
        """看一眼。看不清、说明不了问题时是 None。"""
        frame = self._frame()
        if frame is None or not skillbar.lit(frame) or not self._scene_ok(frame):
            return None
        found = frozenset(visible(frame, self._code, self._layout))
        grey = not self.plenty(found) and skillbar.grey_skills(frame, self._layout) >= GREY_CELLS
        if grey and not self.enough(found):
            return None
        return Look(frame, skillbar.page(frame), found, grey)

    def enough(self, found) -> bool:
        return len(found & self.requested) >= min(2, len(self.requested)) or len(found) >= 4

    def plenty(self, found) -> bool:
        """认出来的多到不用再看另一页了。"""
        total = len(self.requested)
        return len(found & self.requested) >= min(total, max(2, math.ceil(PLENTY * total))) or len(found) >= MANY

    def first(self) -> Look | None:
        """这一页连着几次都不够用，返回最后一眼；够用、或者一直看不清是 None。"""
        started = self._clock()
        last, bad, total = None, 0, 0
        while True:
            seen = self.look()
            if seen is not None and (self.plenty(seen.found) or seen.grey):
                return None
            if seen is None:
                bad = 0
            else:
                same = last is not None and last.found == seen.found and last.turned(seen.frame) is False
                bad = bad + 1 if same else 1                    # 图标还在一个个画出来，就重新数
                total += 1
                if bad >= LOOKS:
                    return seen
            last = seen or last
            # 看清过、又一直不够用，就多看一会儿：放行等于带着药水页去打
            if self._clock() - started >= LOOK_SECONDS * (2 if total else 1):
                if total >= LOOKS:
                    return last
                self._log("[技能栏] 一直看不清技能栏（被挡住、变暗或者技能都在冷却），这次不检查")
                return None
            self._sleep(LOOK_EVERY)

    def after_turn(self, before: Look) -> Look | None:
        """按了 Shift 以后连着两眼都看清、又确实是另一页，返回两眼都认出的技能；不然是 None。"""
        deadline = self._clock() + TURN_SECONDS
        self._sleep(AFTER_SHIFT)
        last = None
        while True:
            seen = self.look()
            if seen is not None and not before.turned(seen.frame):
                seen = None
            if seen is not None and last is not None:
                return Look(seen.frame, seen.page or last.page, seen.found & last.found)
            last = seen
            if self._clock() >= deadline:
                return None
            self._sleep(RECHECK)

    # -------------------------------------------------------- 翻页

    def go_back(self, before: Look) -> bool:
        """翻回原来那一页，并核对真的回去了。这里只看技能栏本身，不管现在是什么场景。"""
        deadline = self._clock() + RETURN_SECONDS
        presses = 0
        last = known = None
        while True:
            frame = self._frame()
            away = None if frame is None else before.turned(frame)
            known = known if away is None else away
            if away is False and last is False:
                self._log(f"[技能栏] 现在是{name(before.page)}，和检查之前一样")
                return True
            if away and last and presses < RETURN_TRIES:
                presses += 1
                self._keyboard.tap("SHIFT")
                self._sleep(AFTER_SHIFT)
                away = None
            last = away
            if self._clock() >= deadline:
                break
            self._sleep(RECHECK)
        if not presses and known is not False:
            # 从头到尾没看清过。Shift 一般都会生效，按翻走了算
            self._keyboard.tap("SHIFT")
            self._sleep(AFTER_SHIFT)
        self._log(f"[技能栏] 没能确认有没有翻回{name(before.page)}")
        return False

    def run(self) -> bool:
        if not self.requested:
            return True                 # 认不出职业、或者预设里只有直接写键的步骤：没什么可检查的
        before = self.first()
        if before is None:
            return True
        usable = self.enough(before.found)
        self._log(f"[技能栏] {name(before.page)}只认出 {self._count(before.found)}，按 Shift 看另一页")
        for _ in range(SHIFT_TRIES):
            if not self._keyboard.tap("SHIFT"):
                self._keep(before.frame, "Shift 发送失败")
                return usable
            after = self.after_turn(before)
            frame = None if after or not before.page else self._frame()
            if frame is None or skillbar.page(frame) != before.page:
                break                   # 换过去了，或者说不准。标签写着还是原来那页才再按
        if after is None:
            self._log("[技能栏] 按了 Shift 以后没看到另一页")
        else:
            self._log(f"[技能栏] 按 Shift 之后是{name(after.page)}，认出 {self._count(after.found)}")
            if self.enough(after.found) and len(after.found & self.requested) > len(before.found & self.requested):
                self._log(f"[技能栏] 留在{name(after.page)}")
                return True
        self.go_back(before)
        if usable:
            self._log(f"[技能栏] 另一页没有更多，就用{name(before.page)}")
            return True
        self._keep(before.frame, "原技能栏匹配不足")
        if after is not None:
            self._keep(after.frame, "另一页的技能也不够")
        return False

    def _count(self, found) -> str:
        return f"{len(found)} 个技能（预设要用的 {len(found & self.requested)} 个）"

    def _keep(self, frame, reason: str) -> None:
        if self._save is not None:
            self._save("skillbar", frame, reason)


def name(page: str | None) -> str:
    """写给人看的页名。"""
    return f" {page} 槽" if page else "这一页"


def ensure(capture: Callable[[], object], keyboard, cfg: dict, scene_ok: Callable[[object], bool], *,
           layout: skillbar.Layout = skillbar.Layout(), save: Callable[[str, object, str], object] | None = None,
           log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic) -> bool:
    """确认（必要时翻页）技能栏上有预设要用的技能。返回假表示两页都不行，技能栏已经翻回原来那页。

    `scene_ok(画面)` 由调用方给：这一帧是不是该做这项检查的画面。`save(阶段, 画面, 原因)` 用来留下
    失败时的截图。
    """
    return _Checker(capture, keyboard, cfg, scene_ok, layout, save, log, sleep, clock).run()


def go_back(before: Look, capture: Callable[[], object], keyboard, *, layout: skillbar.Layout, log: Callable[[str], None],
            sleep: Callable[[float], None], clock: Callable[[], float]) -> bool:
    """别处自己按过 Shift 以后，翻回 `before` 那一页并核对。返回是不是确认翻回来了。"""
    return _Checker(capture, keyboard, {}, lambda frame: True, layout, None, log, sleep, clock).go_back(before)
