"""战斗中临时借用技能栏的另一栏：按 Shift 翻过去，用一个技能或药水，马上翻回来并核对。

五大（`trio.bigfive`）和药水（`potions.Potions`）都从这里走，一场战斗共用一个，所以两边不会各按各的 Shift：

- 同一时间只有一个在用（`busy`），已经翻过去的时候别人借不到。
- 不管里面出了什么事，出来时一定翻回原来那一栏，用「A槽」「B槽」标签核对。
- 真的没能确认翻回来（`lost`），下一次放技能之前先接着翻，翻回来之前什么都不放。
- 打的时候一直看着标签（`watch`）：不管什么原因停在了另一栏，一秒多就发现，翻回来。

进图前的那次检查（`skillpage.ensure`）在开打之前就做完了，也碰不到一起。
"""

from __future__ import annotations

from contextlib import contextmanager

from anna.combat import skillpage
from anna.combat.tracker import BRIGHT_RATIO
from anna.vision import skillbar
from anna.vision.frame import normalize

#: 按了 Shift 以后等技能栏翻过去多久（秒）
TURN_SECONDS = 1.5
#: 翻之前先要看清技能栏，被特效盖住时最多等多久（秒）。以前只看一眼：宠物的闪光正好盖住那一帧，整场的终结技就没放（2026-12-24 录像）
LOOK_SECONDS = 2.0
#: 按一下以后等图标变暗多久（秒），没暗最多按几次
DARKEN_SECONDS, PRESSES = 0.8, 3
#: 多久看一次标签（秒）；连着这么久都写着另一栏才算停错了
WATCH_EVERY, WRONG_SECONDS = 0.4, 1.0
#: 图标认得多像才算；和认主栏的技能一样
MIN_SCORE = 0.60
#: 冷却中的图标是灰的：三个颜色通道平均最多差多少
GREY_MAX = 12


class OtherPage:
    def __init__(self, runner) -> None:
        self.runner = runner
        self.busy = False
        #: 没能确认翻回来：原来那一栏的样子。平时是 None
        self.lost: skillpage.Look | None = None
        #: 主技能栏是「A」还是「B」：开打前查过的那一栏。没认出过标签是 None
        self.home: str | None = None
        #: 真用出来过的技能在另一栏的哪一格。一场里不会换位置，图标灰着认不准的时候照它找
        self.known: dict[str, tuple[str, tuple[str, int]]] = {}
        #: 按了 Shift 等多久没翻过去就再按、最多按几次。平时不改，见 `potions.Potions.rush`
        self.turning = TURN_SECONDS, skillpage.SHIFT_TRIES
        #: 翻栏、找图标的时候怎么等：平时是干等，巴力那边要接着走位
        self.idle = None
        self._watch_at = float("-inf")
        self._wrong: float | None = None                # 从什么时候起写着另一栏

    def watch(self, frame, now: float) -> None:
        """每读一次技能栏都来看一眼标签。停在另一栏了就记进 `lost`，下一次放技能之前翻回来。"""
        if self.busy or self.lost is not None:
            self._wrong = None
            return
        if now < self._watch_at:
            return
        self._watch_at = now + WATCH_EVERY
        page = skillbar.page(frame)
        if page is None:
            return
        self.home = self.home or page
        if page == self.home:
            self._wrong = None
        elif self._wrong is None:
            self._wrong = now
        elif now - self._wrong >= WRONG_SECONDS:
            self._wrong = None
            self._say(f"技能栏停在 {page} 槽，不是平时用的 {self.home} 槽，翻回去")
            self.lost = skillpage.Look(frame, self.home, frozenset())

    # ------------------------------------------------------------ 翻过去、翻回来
    def _frame(self):
        """截一帧，要看得到技能栏。"""
        try:
            frame = self.runner.capture()
        except Exception:  # noqa: BLE001  截图偶尔失败，等下一帧
            return None
        return normalize(frame) if frame is not None and skillbar.shift_visible(frame) else None

    def _rest(self, seconds: float) -> None:
        (self.idle or self.runner.sleep)(seconds)

    def _clear_frame(self):
        until = self.runner.clock() + LOOK_SECONDS
        while (frame := self._frame()) is None and self.runner.clock() < until:
            self._rest(0.1)
        return frame

    def _say(self, text: str) -> None:
        if self.runner.log:
            self.runner.log(f"  [另一栏] {text}")

    def _back(self, before: skillpage.Look) -> bool:
        done = skillpage.go_back(before, self.runner.capture, self.runner.kb, layout=self.runner.layout, log=self.runner.log or (lambda text: None),
                                 sleep=self.runner.sleep, clock=self.runner.clock)
        self.lost = None if done else before
        if self.runner.bar:
            self.runner.bar.sample_at = 0.0         # 刚才那一阵的读数不能用了，马上重新读
        return done

    def recover(self) -> bool:
        """上一次没能确认翻回来的话，接着翻。返回现在是不是在原来那一栏。"""
        return self.lost is None or self._back(self.lost)

    def _turn(self, before: skillpage.Look) -> bool:
        seconds, tries = self.turning
        for _ in range(tries):
            self.runner.kb.tap("SHIFT")
            pressed = self.runner.clock()
            while self.runner.clock() - pressed < seconds:
                self._rest(0.12)
                frame = self._frame()
                if frame is not None and before.turned(frame):
                    return True
        self._say("按了 Shift，没看到另一栏")
        return False

    @contextmanager
    def visit(self):
        """`with other.visit() as there:`，`there` 是真的翻过去了没有。出来时已经翻回来了。"""
        frame = None if self.busy or not self.recover() else self._clear_frame()
        if frame is None:
            if not self.busy:
                self._say("看不清技能栏，这次没有翻过去")
            yield False
            return
        before = skillpage.Look(frame, skillbar.page(frame) or self.home, frozenset())
        self.busy = True
        try:
            yield self._turn(before)
        finally:
            self.busy = False
            self._back(before)

    # ------------------------------------------------------------ 在另一栏上
    def look(self, names) -> dict[str, tuple[str, tuple[str, int]]]:
        """这些技能或药水在现在这一栏的哪一格：名字 → (按哪个键, 格子)。最多看三帧，全找到了就不再看。"""
        spots: dict[str, tuple[str, tuple[str, int]]] = {}
        for _ in range(3):
            frame = self._frame()
            if frame is not None:
                rows = skillbar.recognize(frame, self.runner.bar.code, self.runner.layout)
                for slot in sorted((slot for row in rows.values() for slot in row if slot.name in names and slot.score >= MIN_SCORE), key=lambda slot: -slot.score):
                    key = self.runner.layout.key(slot.col, slot.row == "top")
                    if key:
                        spots.setdefault(slot.name, (key, (slot.row, slot.col)))
            if len(spots) == len(set(names)):
                break
            self._rest(0.12)
        return spots

    def find(self, name: str) -> tuple[str, tuple[str, int]] | None:
        """这个技能在现在这一栏的哪一格：(按哪个键, 格子)。"""
        return self.known.get(name) or self.look((name,)).get(name)

    def cooling(self, slot: tuple[str, int]) -> bool:
        """这一格是不是灰的：还在冷却，按了也没用。"""
        frame = self._frame()
        if frame is None:
            return False
        tile = skillbar.crop_slot(frame, slot[1], slot[0] == "top").astype(int)
        return bool(tile.size) and float((tile.max(axis=2) - tile.min(axis=2)).mean()) < GREY_MAX

    def lights_up(self, slot: tuple[str, int], seconds: float) -> bool:
        """等这一格亮回来，最多等这么久。"""
        until = self.runner.clock() + seconds
        while self.cooling(slot):
            if self.runner.clock() >= until:
                return False
            self.runner.sleep(0.08)
        return True

    def press(self, spot: tuple[str, tuple[str, int]], until: float = 0.0, steady: float = 0.0, most: int = PRESSES,
              darken: float = DARKEN_SECONDS) -> bool:
        """按这一格，看到它暗下来才算放出去了。每次等 `darken` 秒，没暗就补按，最多 `most` 次，`until` 这个时刻之前不限。

        `steady` 是暗下来以后要一直暗这么久才算：药水喝完一个，别的会跟着灰一下，那不是喝到了。
        """
        key, (row, col) = spot

        def look() -> float | None:
            frame = self._frame()
            return None if frame is None else skillbar.brightness(frame, self.runner.layout)[row][col]
        first, tries = look(), 0
        while tries < most or self.runner.clock() < until:
            tries += 1
            self.runner.kb.tap(key)
            pressed = self.runner.clock()
            dark = None                             # 从什么时候起一直暗着
            while self.runner.clock() - (pressed if dark is None else dark) < (darken if dark is None else steady):
                self.runner.sleep(0.08)
                now = look()
                if now is None:
                    continue
                if first is None:
                    first = now
                elif now >= BRIGHT_RATIO * first:
                    dark = None
                elif not steady:
                    return True
                elif dark is None:
                    dark = self.runner.clock()
            if dark is not None:
                return True
        return False
