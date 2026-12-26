"""被怪连着打：技能按了放不出来，用「强制打断」挣脱，马上接着打。

游戏的规则（用户 2026-12-24 说明）：角色被连击时用不了技能，要等连击结束、被打倒后爬起来，或者用「强制打断」。

画面上没有专门的标志，所以看两件事同时成立：

- **按了没出**：放出去的技能图标马上变暗。连着按了几下（`MISSES`），图标都一直亮着。
  单独一下不算：前一个技能的动作没做完时，后面按的也会被吃掉。角色自己放技能的那一阵整排图标都是灰的，本来就不会去按。
- **在掉血**：这段时间里血条往下走过。站着没事的时候按键被吃掉，不该白白用掉强制打断。

2026-12-24 诊断记录里，塞特被几只大机器人围着打，1504 到 1509 秒连按八下都没出，血一直在掉。
"""

from __future__ import annotations

from collections import deque

from anna.vision import hud

BREAK = "强制打断"
#: 按下去这么久图标还亮着，才算没放出来（秒）；连着几下没出来；这几下最多跨多久（秒）
DARKEN, MISSES, SPAN = 0.4, 2, 3.0
#: 血条往下走了这么多（占满血的比例）才算掉血：读数本身会差一点。最近多久之内掉的才算（秒）
HURT, HURT_LAST = 0.015, 1.5
#: 没按技能也算：这么久之内掉了这么多血、分了几次掉，也是在挨连击（秒，比例，次数）
BEATEN_SPAN, BEATEN, BLOWS = 1.2, 0.12, 3
#: 挣脱一次以后多久之内不再试（秒）
REST = 1.5


class Stagger:
    """一场战斗用一个。执行器按一下技能告诉它一声，每读一次技能栏给它一帧。"""

    def __init__(self) -> None:
        self.waiting: dict[tuple[str, int], float] = {}     # 按了、还没看到变暗的：格子 → 什么时候按的
        self.misses: deque[float] = deque(maxlen=6)         # 没放出来的那几下各是什么时候按的
        self.blows: deque[tuple[float, float]] = deque(maxlen=12)       # 掉血：(时刻, 掉了多少)
        self.hp: float | None = None
        self.rest = float("-inf")

    def pressed(self, slot: tuple[str, int], now: float) -> None:
        self.waiting.setdefault(slot, now)

    def look(self, frame, bright: dict[tuple[str, int], bool], now: float) -> None:
        """看一帧。`bright` 是现在各格亮不亮。"""
        hp = hud.hp_ratio(frame)
        if self.hp is not None and hp > 0 and self.hp - hp >= HURT:
            self.blows.append((now, self.hp - hp))
        if hp > 0 and (self.hp is None or abs(hp - self.hp) >= HURT):
            self.hp = hp                                    # 慢慢掉的也要攒到够了才算一次
        for slot, since in list(self.waiting.items()):
            if not bright.get(slot, True):
                self.reset()                                # 放出去了：没有被控住
                return
            if now - since >= DARKEN:
                del self.waiting[slot]
                self.misses.append(since)

    def caught(self, now: float) -> bool:
        """现在是不是正被连击、放不出技能。"""
        if now < self.rest:
            return False
        recent = [lost for stamp, lost in self.blows if now - stamp <= BEATEN_SPAN]
        if len(recent) >= BLOWS and sum(recent) >= BEATEN and self.misses and now - self.misses[-1] <= SPAN:
            return True
        hurt = any(now - stamp <= HURT_LAST for stamp, _lost in self.blows)
        return hurt and sum(now - stamp <= SPAN for stamp in self.misses) >= MISSES

    def reset(self) -> None:
        self.waiting.clear()
        self.misses.clear()

    def tried(self, now: float) -> None:
        """刚用过强制打断（或者想用没用成）。"""
        self.reset()
        self.blows.clear()
        self.rest = now + REST
