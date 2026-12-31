"""战斗中自己喝药。喝哪几种由设置里的开关定（`settings` 的 `potions`），和角色的技能预设无关。

- PNA 药、经验药、掉落药吃一次管整场，一瓶一场只喝一次。复活以后图标会再亮起来，这时再喝没有额外效果，是浪费，所以喝过就记着
  （2026-12-24 用户说明）。
- 经验药和掉落药各有普通、星光两瓶，效果各算各的：摆了两瓶就都喝。以前喝到一瓶就当这一种喝过了，用户的录像里星光那瓶还亮着就翻走了。
  两瓶要在同一栏：这一栏有了其中一瓶，就不专门翻去另一栏找它的另一瓶。
- 回血胶囊血量不到一半就喝，冷却好了可以一直喝。喝它不会打断技能（用户 2026-12-25），所以在这一栏上时不用停手：每看一次技能栏都顺手
  看一眼血，低了当场按，见 `sip`。以前一轮技能放完才问一次，隔三四秒，巴力常常两秒就把人打死了。
- 图标暗下来才算喝到了；按了没反应的隔一会儿再试，越试隔得越久。只管一场的那几种试过几次就算了。
- 这一栏上没有的，借用另一栏（`otherpage`）。翻一次要停手将近一秒，所以要稳稳确认这一栏没有才去，去一次把缺的一起找了；
  两次都没找到的，这一场不再找。开打之前就看过、没有的，那一次就算数：以前打到一半又翻过去找一次，每一趟都白停手（2026-12-30 录像）。
- 管一场的那几种，开打之前就先喝了（`early`，用户 2026-12-29：所有药、所有副本）。以前要在这一栏上连着 2.5 秒没认出来、又等一轮技能放完才翻过去，
  密室的首领六秒就死，录像里五把只有一把喝到了 PNA 药。
- 自己放大招的立绘会挡住半边技能栏，图标一两秒认不出来（2026-12-29 录像：三次第二个首领出来都是这样，看了半秒就当成没有这种药）。这一场见过它在
  另一栏的，没认出来就是被挡住了，接着看、接着试，不算没有。
- 喝完一个，别的药会有一小会儿喝不了（用户 2026-12-24）。以前第二个灰着就当它在冷却，或者把灰的那一下当成喝到了，马上按 Shift 翻回去，
  其实没喝到。现在等它亮回来再按，图标一直暗着才算喝到，都弄完了才翻回来。

一场战斗一个，跟着 `GroupRunner`。
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Callable

from anna.combat.tracker import CastGuard
from anna.vision import hud, skillbar
from anna.vision.skills import POTION_KINDS

#: 不停手喝的：按下去这么久图标没暗就是没喝到，马上再按；连着这么多次都没喝到，歇一会儿（秒，次数，秒）
SIP_SECONDS, SIPS, SIP_REST = 0.5, 4, 3.0
#: 冷却好了可以一直喝的；别的一场一次
HEAL = "heal"
#: 血量低于它才喝回血胶囊
HEAL_BELOW = 0.5
#: 在这一栏连着多久没认出来，才算真的不在（秒）：图标可能正被特效盖着
MISSING_SECONDS = 2.5
#: 在另一栏喝过回血胶囊以后隔多久、没喝成隔多久再试（秒）。连着没喝成，每次多等一倍，最多等 RETRY_MAX
DRUNK_SECONDS, RETRY_SECONDS, RETRY_MAX = 12.0, 8.0, 60.0
#: 没能翻过去、按了没反应的，隔这么久就再试（秒），连着不成也是每次多等一倍：多半是正好被打断，不是没有或者在冷却
MISSED_SECONDS = 1.0
#: 图标被挡住了的，隔这么久再去（秒）：立绘一两秒就退了，去早了白翻一次
COVERED_SECONDS = 2.5
#: 另一栏也没找到几次以后，这一场不再去；一场一次的药试几次还没喝成就算了
NOT_THERE_LIMIT, ONCE_TRIES = 2, 6
#: 在这一栏上按一次以后等图标变暗多久（秒），没暗最多按几次
DARKEN_SECONDS, PRESSES = 0.5, 2
#: 这一栏上只认出两瓶里的一瓶时，再认几次技能栏：另一瓶可能正被特效盖着
SECOND_LOOKS = 3
#: 喝完一个以后，下一个最多等它多久能喝（秒）；图标要一直暗这么久才算喝到了（秒）
LOCKED, STEADY = 4.0, 0.5
#: 在这一栏上喝完一个，隔多久才喝下一个（秒）
BETWEEN = 1.5
#: 按了 Shift 等多久没翻过去就再按、最多按几次：平时、抢着喝的时候。抢着喝的时候按药等多久没暗就再按（秒）
TURN, RUSH_TURN, RUSH_DARKEN = (0.6, 4), (0.5, 10), 0.3
#: 开打之前最多花多久喝药（秒）：有的副本开场动画还没放完，这时按了不一定算数，要一直按到算数为止
EARLY_SECONDS = 6.0
NOWHERE, COLD, COVERED = "另一栏也没有", "还在冷却", "图标被挡住了"
#: 抢着喝的时候，第一瓶暗下来这么久就算喝到了（秒）：这时没有刚喝完别的药，不会是跟着灰一下
RUSH_STEADY = 0.25
#: 抢着喝、不知道摆了几瓶、只认出一瓶的，提前这么久就不再等另一瓶了（秒）
ONE_SEEN = 1.0


class Potions:
    """`wanted` 是哪几种开着：`{"pna": 真假, "exp": …, "drop": …, "heal": …}`。`runner` 是这一场的技能组执行器。"""

    def __init__(self, runner, wanted: dict | None = None):
        self.runner = runner
        self.kinds = [kind for kind in POTION_KINDS if (wanted or {}).get(kind) is True]
        #: 这一场喝过的、一场一次的药，按瓶记
        self.taken: set[str] = set()
        #: 先不喝的那几种：在哪一栏照样记着，等外面拿掉了再喝
        self.held: set[str] = set()
        #: 现在能不能动。被怪连击的时候按什么都没反应；`GroupRunner` 换成照 `stagger` 判断
        self.able: Callable[[], bool] = lambda: True
        # 下面两个按瓶记；没能翻过去、另一栏也没找到时，还不知道是哪一瓶，记在哪种上
        self._again: dict[str, float] = {}      # 这个时刻之前不再试
        self._failed: dict[str, int] = {}       # 连着几次没喝成
        self._missing: dict[str, float] = {}    # 哪种 → 从什么时候起在这一栏找不到
        self._absent: dict[str, int] = {}       # 哪种 → 在另一栏也没找到过几次
        self._there: dict[str, list[str]] = {}  # 哪种 → 知道放在另一栏的是哪几瓶
        self._looks: dict[str, int] = {}        # 哪瓶 → 又认过几次技能栏来找它
        self._sipped: tuple[tuple[str, int], float, str] | None = None     # 刚按过回血胶囊，在等它变暗：(哪一格, 什么时候按的, 按的键)
        self._missed, self._sip_at = 0, float("-inf")   # 连着几次没喝到；这个时刻之前不按
        self._next = float("-inf")              # 刚喝完一个：这个时刻之前别的也喝不了
        self._opening = False                   # 正在开打之前喝药
        self._rush: tuple[tuple[str, ...], float, float] | None = None     # 正抢着喝的：(哪几种, 到什么时候为止, 图标是灰的也接着试到什么时候)，见 `rush`

    @contextmanager
    def rush(self, kinds: tuple[str, ...], until: float, grey: float = float("-inf")):
        """这期间抢着喝 `kinds`：没翻过去、没喝到都不歇，接着按，到 `until` 为止。

        图标是灰的多半真的在冷却，不试了；`grey` 是在这个时刻之前灰的也接着试：可能只是首领的出场动画里不让用。在这之前图标没认出来，也接着看。
        """
        self._rush = kinds, until, grey
        try:
            yield
        finally:
            self._rush = None

    def _rushing(self, kind: str) -> bool:
        return self._rush is not None and kind in self._rush[0] and self.runner.clock() < self._rush[1]

    def early(self, over: Callable[[object], bool] = lambda frame: False) -> None:
        """开打之前把管一场的药都喝了，一瓶一场只喝一次的都在里面；先按住不喝的（`held`）和回血的不算。`over(画面)` 说不在战斗了就不喝了。"""
        runner = self.runner
        kinds = tuple(kind for kind in self.kinds if kind != HEAL and kind not in self.held)
        if not kinds or runner.bar is None:
            return
        until = runner.clock() + EARLY_SECONDS
        self._opening = True
        try:
            self._early(kinds, until, over)
        finally:
            self._opening = False

    def _early(self, kinds: tuple[str, ...], until: float, over: Callable[[object], bool]) -> None:
        runner = self.runner
        with self.rush(kinds, until):
            while runner.clock() < until and any(self.waiting(kind) for kind in kinds):
                try:
                    frame = runner.capture()
                except Exception:  # noqa: BLE001  截图偶尔失败，等下一帧
                    frame = None
                if frame is not None and over(frame):
                    return
                # 技能栏还在淡入的时候认不准，会当成这一栏没有
                if frame is None or not skillbar.lit(frame) or not self.drink(frame):
                    runner.sleep(0.05)

    # ------------------------------------------------------------ 该不该喝
    def _wants(self, what: str, kind: str, hp: float) -> bool:
        """`what` 是一瓶药，还不知道有哪几瓶的时候就是这一种。"""
        if kind in self.held or self.runner.clock() < self._again.get(what, 0.0):
            return False
        if kind == HEAL:
            return hp < HEAL_BELOW
        return what not in self.taken and self._failed.get(what, 0) < ONCE_TRIES

    def _here(self, kind: str) -> list[str]:
        """这种药在这一栏上的有哪几瓶。"""
        return [name for name in POTION_KINDS[kind].icons if name in self.runner.bar.slots]

    def _wants_away(self, kind: str, hp: float) -> list[str]:
        """这种药要去另一栏喝哪几瓶。还不知道那边有哪几瓶的时候是这一种，不用去是空的。"""
        if self._here(kind) or self._absent.get(kind, 0) >= NOT_THERE_LIMIT:
            return []
        return [what for what in self._there.get(kind) or [kind] if self._wants(what, kind, hp)]

    def waiting(self, kind: str) -> bool:
        """这种药现在该喝、还没喝成。刚试过没喝成、要歇一会儿的不算。"""
        return kind in self.kinds and bool(any(self._wants(name, kind, 1.0) for name in self._here(kind)) or self._wants_away(kind, 1.0))

    def _second(self) -> str | None:
        """这一栏上还没认出来的另一瓶。没有、找过几次了就是 None。"""
        for kind in self.kinds:
            here = self._here(kind)
            for name in POTION_KINDS[kind].icons if here else ():
                if name not in here and self._looks.get(name, 0) < SECOND_LOOKS:
                    return name
        return None

    def drink(self, frame) -> bool:
        """看这一帧该不该喝，该喝就当场喝。花了时间就返回真，调用方要重新截图。"""
        runner = self.runner
        bar, other = runner.bar, runner.other
        if not self.kinds or bar is None or other.busy or other.lost is not None:
            return False
        hp = hud.hp_ratio(frame)
        if hp <= 0:                                         # 倒下了，或者血条被盖住看不清
            return False
        for kind in self.kinds if bar.valid and bar.slots else ():
            if not self._here(kind):
                self._gone(kind)                            # 从现在起记着这一栏没有它，要喝的时候就不用再等
        if not self.able() or runner.clock() < self._next:
            return False
        bar.sample()                                        # 读一次技能栏，血低了 `sip` 当场就喝
        order = list(reversed(self.kinds))                  # 回血的最先
        away = [kind for kind in order if self._wants_away(kind, hp)]
        missing = [kind for kind in away if kind not in self._there]
        second = self._second()
        if not away and not second and not any(self._wants(name, kind, hp) for kind in order if kind != HEAL for name in self._here(kind)):
            return False
        look = POTION_KINDS[missing[0]].icons[0] if missing else second             # 还没找到的顺便再认一遍技能栏
        if second and look == second and runner.clock() >= bar.scan_at:
            self._looks[second] = self._looks.get(second, 0) + 1
        bar.sample(look)
        if not bar.valid:
            return False
        for kind in order:
            for name in self._here(kind) if kind != HEAL else ():       # 回血的在这一栏上时归 `sip` 管
                key = bar.resolve(name, ready=True) if self._wants(name, kind, hp) else None
                if key:
                    self._drink_here(kind, name, key)
                    return True
        away = [kind for kind in away if not self._here(kind) and self._gone(kind)]
        if not away:
            return False
        self._drink_there(away, hp)
        return True

    def sip(self, frame, bright: dict, now: float) -> None:
        """每读一次技能栏都来问：血低了，回血胶囊又在这一栏上，当场按一下，不停手等结果，下一次来的时候再看喝到没有。"""
        runner = self.runner
        if HEAL not in self.kinds or runner.other.busy or runner.other.lost is not None:
            self._sipped = None
            return
        hp = hud.hp_ratio(frame)
        if hp <= 0:                                         # 倒下了：图标变暗不是喝到了
            self._sipped = None
            return
        if self._sipped is not None:
            slot, pressed, key = self._sipped
            if not bright.get(slot):
                self._sipped, self._missed, self._sip_at = None, 0, now + SIP_SECONDS
                self._next = now + BETWEEN                  # 别的药跟着灰一小会儿
                runner.bar.guards.setdefault(slot, CastGuard(pressed))
                if runner.log:
                    runner.log(f"  [药水] {POTION_KINDS[HEAL].name}喝了：按 {key}，现在血 {hp:.0%}")
                return
            if now - pressed < SIP_SECONDS:
                return
            self._sipped, self._missed = None, self._missed + 1
            if self._missed >= SIPS:
                self._missed, self._sip_at = 0, now + SIP_REST
        if now < self._sip_at or hp >= HEAL_BELOW or not self.able():
            return
        for name in self._here(HEAL):
            slot = runner.bar.slots[name]
            key = runner.layout.key(slot[1], slot[0] == "top")
            if key and bright.get(slot) and slot not in runner.bar.guards:
                self._sipped, self._next = (slot, now, key), now + SIP_SECONDS
                self._tap(key)
                return

    def _gone(self, kind: str) -> bool:
        """稳稳地确认了不在这一栏吗。"""
        now = self.runner.clock()
        return kind in self._there or self._rushing(kind) or now - self._missing.setdefault(kind, now) >= MISSING_SECONDS

    # ------------------------------------------------------------ 喝
    def _tap(self, key: str) -> None:
        self.runner.lean(None)                              # 按着上下按出去的可能是另一种东西
        if self.runner.before_key:
            self.runner.before_key()
        self.runner.kb.tap(key)

    def _drink_here(self, kind: str, name: str, key: str) -> None:
        bar, clock = self.runner.bar, self.runner.clock
        slot = bar.slots[name]
        others = [one for one, bright in bar.bright.items() if bright and one != slot]
        for _ in range(PRESSES):
            self._tap(key)
            pressed = clock()
            dark = None                                     # 从什么时候起一直暗着
            while clock() - (pressed if dark is None else dark) < (DARKEN_SECONDS if dark is None else STEADY):
                self.runner.sleep(0.06)
                bar.sample()
                if not bar.valid:
                    continue
                if bar.bright.get(slot):
                    dark = None
                    continue
                if len(others) > 1 and not any(bar.bright.get(one) for one in others):
                    dark = None                             # 整条都暗下来是倒下了、被定住了，不是喝到了
                    continue
                dark = clock() if dark is None else dark
            if dark is not None:
                bar.guards[slot] = CastGuard(dark)
                self._next = dark + BETWEEN
                self._done(kind, name, True, f"按 {key}")
                return
        self._done(kind, name, False, "按了没喝成")

    def _drink_there(self, kinds: list[str], hp: float) -> None:
        """去另一栏一次，把 `kinds` 都喝了，一种有两瓶的两瓶都喝。"""
        other = self.runner.other
        results: list[tuple[str, str, str]] = []            # (哪种, 哪瓶, 没喝成的原因)
        ask = [kind for kind in self.kinds if not self._here(kind) and (kind == HEAL or kind not in self._there or set(self._there[kind]) - self.taken)]
        self.runner.lean(None)
        rush = any(self._rushing(kind) for kind in kinds)
        with other.visit(RUSH_TURN if rush else TURN) as there:
            spots = self._find([name for kind in ask for name in POTION_KINDS[kind].icons], kinds) if there else {}
            first = {spot[1]: name for name, spot in reversed(spots.items())}
            spots = {name: spot for name, spot in spots.items() if first[spot[1]] == name}      # 同一格先后认成了两瓶的，只算一瓶
            cold = {name for name, spot in spots.items() if other.cooling(spot[1])}     # 刚翻过来就灰着的才是真的在冷却
            drunk = False
            for kind in ask if there else ():
                due = self._wants_away(kind, hp) if kind in kinds else []
                names = [name for name in POTION_KINDS[kind].icons if name in spots]
                if names:
                    self._there[kind] = list(dict.fromkeys(self._there.get(kind, []) + names))
                elif kind not in self._there:
                    # 开打之前没有大招的立绘挡着，看清了就是没有
                    self._absent[kind] = NOT_THERE_LIMIT if self._opening else self._absent.get(kind, 0) + 1
                if kind not in kinds:
                    continue
                results += [(kind, what, COVERED if kind in self._there else NOWHERE) for what in due if not names or what != kind and what not in names]
                for name in names:
                    if not self._wants(name, kind, hp):
                        continue
                    if name in cold:
                        results.append((kind, name, COLD))
                        continue
                    if drunk:                               # 刚喝完上一个：等这一个能喝了再按
                        other.lights_up(spots[name][1], LOCKED)
                    rush = self._rushing(kind)
                    until = self.runner.clock() + LOCKED if drunk else self._rush[1] if rush else 0.0
                    if other.press(spots[name], until, STEADY if drunk or not rush else RUSH_STEADY, **({"darken": RUSH_DARKEN} if rush else {})):
                        drunk = True
                        results.append((kind, name, ""))
                    else:
                        results.append((kind, name, "按了没喝成"))
        if not there:
            results = [(kind, what, "没能翻过去") for kind in kinds for what in self._wants_away(kind, hp)]
        for kind, what, note in results:
            self._done(kind, what, not note, note or "在另一栏喝的", away=True)

    def _find(self, names: list[str], kinds: list[str]) -> dict:
        """这些药在现在这一栏的哪一格。抢着喝的时候没认全就接着看：要喝的那几瓶以前见过的都要认出来；没见过的不知道摆了几瓶，
        只认出一瓶时多看一阵，另一瓶可能还被挡着。"""
        other, spots = self.runner.other, {}
        want = {name for kind in kinds for name in self._there.get(kind, ()) if name not in self.taken}
        icons = {name for kind in kinds for name in POTION_KINDS[kind].icons}
        while True:
            spots = other.look(names)
            seen = icons & spots.keys()
            if self._rush is None or (want <= seen if want else seen == icons):
                return spots
            if self.runner.clock() >= self._rush[2] - (ONE_SEEN if seen and not want else 0):
                return spots
            self.runner.sleep(0.05)

    def _done(self, kind: str, what: str, drunk: bool, note: str, away: bool = False) -> None:
        failed = self._failed.get(what, 0)
        self._failed[what] = 0 if drunk else failed + 1
        if not drunk and self._rushing(kind) and note != NOWHERE and (note != COLD or self.runner.clock() < self._rush[2]):
            self._failed[what] = failed                     # 抢着喝：不歇，马上再试
        elif not drunk:
            self._again[what] = self.runner.clock() + min(RETRY_MAX, {NOWHERE: RETRY_SECONDS, COLD: RETRY_SECONDS, COVERED: COVERED_SECONDS}.get(note, MISSED_SECONDS) * 2 ** failed)
        elif kind != HEAL:
            self.taken.add(what)
        elif away:                                          # 在这一栏上的看图标亮没亮就知道，另一栏的看不到
            self._again[what] = self.runner.clock() + DRUNK_SECONDS
        if self.runner.log:
            name = POTION_KINDS[kind].name + ("（星光）" if "星光" in what else "")
            self.runner.log(f"  [药水] {name}{'喝了' if drunk else '没喝到'}：{note}" + ("，这一场不再喝" if drunk and kind != HEAL else ""))
