"""战斗中盯着技能栏：每个技能在哪一格、现在亮不亮、是不是刚放过。

技能组里写的是技能的名字。放之前先认一遍技能栏，找到它在哪一格，再按那一格绑的键。一场战斗
里位置只认一次，之后每隔 0.05 秒读一次各格的亮度：冷却中的格子明显变暗，亮度不到可用时的
七成就算没好。读亮度借用按键之间等待的那点时间，不和战斗循环抢截图。

刚放过的技能要等它真的转完冷却才能再放（`CastGuard`）。不能看见它亮了就算好：

- 有的技能放出去后会短暂地亮一下，那是追加输入的窗口，不是冷却好了；
- 亮度是隔一会儿读一次的，短的冷却可能整个被漏过去，一直没见过它变暗。

所以判断「好了」有三条路：见过它持续变暗（0.35 秒以上），并且离放出去已经过了 0.75 秒，现在
亮着；或者稳定地亮了 5 秒（读数漏掉了整段冷却时不至于永远锁住）；或者从头到尾没见过它变暗，
并且亮了 1 秒。亮起来不到 0.04 秒的不算。

银河的回响格是灰色的特殊技，亮度比不出联动和普通两种图标，另外用颜色判断。

莫娅的特殊技能按住以后换成另一个图标，还是同一个技能（`TWINS`）：认出哪个图标，两个名字都指到那一格。以前先认出一个，
另一个就一直说不在技能栏上，编在组里的长按从来没发出去过（2026-12-26 反馈包）。

宠物技能：旧的预设里写的可能是别的宠物的名字。技能栏上认出宠物图标时，把「当前宠物」和所有
宠物的名字都指到那一格，共用它的冷却。
"""

from __future__ import annotations

import time
from typing import Callable

from anna.vision import hud, skillbar
from anna.vision.frame import normalize
from anna.vision.skills import CURRENT_PET, PETS

#: 认出的图标至少要这么像，才记它的位置
MIN_SCORE = 0.60
#: 技能栏的彩色图标占比不到它，就不是战斗画面，这一次不读
HUD_MIN = 0.08
#: 亮度不到可用时的这个比例算没好
BRIGHT_RATIO = 0.70
#: 同一个技能的几个图标：按住、放出去以后会换。莫娅的 V：平时是光束，按住一秒左右变成「警戒圆舞」（用户 2026-12-28，2026-12-28 反馈包）
TWINS = (("GATEKEEPER_COMMON_ATTACK", "GATEKEEPER_COMMON"),)
#: 找不到要的技能时，隔多久才重新认一遍整条技能栏
RESCAN_AFTER = 2.0


class CastGuard:
    """一个刚放过的技能。连按的步骤只登记一次。"""

    def __init__(self, now: float):
        self.start = now
        self.dark_since: float | None = None
        self.cooling = False
        self.saw_dark = False
        self.bright_since: float | None = None

    def recovered(self, now: float, bright: bool) -> bool:
        """又读到一次亮度。返回真表示冷却转完了。"""
        if not bright:
            self.saw_dark = True
            self.bright_since = None
            if self.dark_since is None:
                self.dark_since = now
            if now - self.dark_since >= 0.35:
                self.cooling = True
            return False
        self.dark_since = None
        if self.bright_since is None:
            self.bright_since = now
        if now - self.bright_since < 0.04:
            return False
        return ((self.cooling and now - self.start >= 0.75)
                or now - self.bright_since >= 5.0
                or (not self.saw_dark and now - self.bright_since >= 1.0))


class BarTracker:
    """一场战斗用一个。位置和可用时的亮度认一次就一直用。"""

    #: 多久读一次亮度
    PERIOD = 0.05

    def __init__(self, capture: Callable[[], object], code: str, layout: skillbar.Layout = skillbar.Layout(),
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._capture = capture
        self.code = code
        self.layout = layout
        self._clock = clock
        self._sleep = sleep
        #: 技能名 → (哪一排, 第几格)
        self.slots: dict[str, tuple[str, int]] = {}
        #: 格子 → 可用时的亮度
        self.base: dict[tuple[str, int], float] = {}
        #: 格子 → 现在亮不亮
        self.bright: dict[tuple[str, int], bool] = {}
        #: 格子 → [这一场读到几次是亮的, 一共读到几次]
        self.lit: dict[tuple[str, int], list[int]] = {}
        #: 格子 → 刚放过、还没转完冷却
        self.guards: dict[tuple[str, int], CastGuard] = {}
        self.sample_at = self.scan_at = 0.0
        #: 最近一次读数成不成。截不到图、不在战斗画面时是假，这时不能按技能
        self.valid = False
        #: 每读成一次就给它看：(那一帧, 各格亮不亮, 时刻)
        self.watcher: Callable[[object, dict, float], None] | None = None
        #: 现在先不许用的技能：留着等合适的时候再放
        self.reserved: set[str] = set()

    def sample(self, key: str | None = None, require_hud: bool = True):
        """读一次技能栏。`key` 是正要找的技能：还不知道它在哪一格时顺便认一遍整条技能栏。

        读成了返回那一帧（1280×720），没到时间或者读不成返回 None。
        """
        now = self._clock()
        scan = key is not None and key not in self.slots and now >= self.scan_at
        checking_echo = self.code == "KNIVES" and key == skillbar.ECHO
        if now < self.sample_at and not scan and not checking_echo:
            return None
        self.sample_at = now + self.PERIOD
        self.valid = False
        try:
            frame = self._capture()
        except Exception:  # noqa: BLE001  截图失败不该打断战斗，这一次当作没读到
            return None
        if frame is None or (require_hud and hud.hud_present(frame) < HUD_MIN):
            return None
        frame = normalize(frame)
        values = skillbar.brightness(frame, self.layout)
        if scan:
            self.scan_at = now + RESCAN_AFTER
            self._locate(frame, values)
        for slot, baseline in self.base.items():
            row, col = slot
            if self.code == "KNIVES" and slot == self.slots.get(skillbar.ECHO):
                bright = skillbar.echo_ready(skillbar.crop_slot(frame, col, row == "top"))
            else:
                bright = values[row][col] >= baseline * BRIGHT_RATIO
            self.bright[slot] = bright
            seen = self.lit.setdefault(slot, [0, 0])
            seen[0] += bool(bright)
            seen[1] += 1
            guard = self.guards.get(slot)
            if guard and guard.recovered(now, bright):
                del self.guards[slot]
        self.valid = True
        if self.watcher is not None:
            self.watcher(frame, self.bright, now)
        return frame

    def _locate(self, frame, values) -> None:
        """认一遍整条技能栏，记下新认出的技能在哪一格。已经知道的位置不动。"""
        bar = skillbar.recognize(frame, self.code, self.layout)
        # 同一个名字只取最像的那一格。冷却时认不出来的不会盖掉这一场已经知道的位置。
        found: dict[str, tuple[float, tuple[str, int]]] = {}
        for row in ("top", "bottom"):
            for item in bar[row]:
                if item.name and item.score > found.get(item.name, (0,))[0]:
                    found[item.name] = (item.score, (row, item.col))
        pets = sorted((entry for name, entry in found.items() if name in PETS and entry[0] >= MIN_SCORE), reverse=True)
        occupied = set(self.slots.values())
        for name, (score, slot) in found.items():
            if name in self.slots or slot in occupied or score < MIN_SCORE:
                continue
            self.slots[name] = slot
            self.base[slot] = max(1, values[slot[0]][slot[1]])
        for twins in TWINS:
            slot = next((self.slots[name] for name in twins if name in self.slots), None)
            if slot is not None:
                for name in twins:
                    self.slots.setdefault(name, slot)
        if pets and CURRENT_PET not in self.slots:
            slot = pets[0][1]
            if any(self.slots.get(name) == slot for name in PETS):
                self.slots[CURRENT_PET] = slot
                for alias in PETS:
                    self.slots.setdefault(alias, slot)

    def allow_combo_reset(self, key: str) -> None:
        """同一组里又要放一次这个技能，中间已经成功放过别的技能时调用。

        有的技能会重置别的技能的冷却，冷却可能提前结束：最多等 0.16 秒，看到它亮了 0.04 秒就放行。
        """
        slot = self.slots.get(key)
        guard = self.guards.get(slot)
        if not guard or not guard.saw_dark:
            return
        end = self._clock() + 0.16
        while self.valid and self.guards.get(slot) is guard:
            if guard.bright_since is not None and self._clock() - guard.bright_since >= 0.04:
                del self.guards[slot]
                return
            if self._clock() >= end:
                return
            self.wait(0.06)

    def resolve(self, key: str, ready: bool = False) -> str | None:
        """这个技能该按哪个键。不知道在哪一格、读数不成、那一格没绑键时返回 None。

        `ready` 为真时还要求它现在能放：亮着，并且不是刚放过。
        """
        self.sample(key, require_hud=ready)
        slot = self.slots.get(key)
        if not self.valid or not slot or key in self.reserved:
            return None
        if ready and (slot in self.guards or not self.bright.get(slot)):
            return None
        return self.layout.key(slot[1], slot[0] == "top") or None

    def wait(self, seconds: float, observe: Callable[[object], object] | None = None) -> None:
        """等这么久，其间到时间就读亮度。读到的每一帧交给 `observe`；它返回 False 就不等了。"""
        end = self._clock() + seconds
        while True:
            now = self._clock()
            if end - now <= 0.02 or self.sample_at >= end - 0.015:
                self._sleep(max(0, end - now))
                return
            if self.sample_at > now:
                self._sleep(self.sample_at - now)
            frame = self.sample()
            if observe is not None and frame is not None and observe(frame) is False:
                return
