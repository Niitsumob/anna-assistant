"""自动强普：银河的两颗星星都亮了，就按方向键加普通攻击，打出那一下强的，星星清零（用户 2026-12-24 要的，技能页上有开关）。

一位玩家的银河录像里，第二颗星亮起来以后 0.3 到 0.6 秒就打出去了，四分钟打了四十来次。第二颗星亮的时候特殊技的动作往往还没做完，
这时按的会被吃掉，所以一直按到星星灭了为止；按了好一会儿都没灭（被怪控住了、飞着）就先接着放技能，过一会儿再来。

星星灭了以后那一下还没打完，马上放技能会把它打断，所以要再等一会儿（用户 2026-12-24 实测，说 0.5 秒左右）。等不等、等多久玩家自己调。
"""

from __future__ import annotations

from anna.vision import moon

#: 有这个机制的职业
CODE = "KNIVES"
#: 技能配置里的开关
SWITCH = "_auto_strong"
#: 技能配置里的后摇：`{"on": 真假, "seconds": 秒}`，没有这一项就是开着、等 0.5 秒。后面是能填的范围
AFTER = "_strong_after"
AFTER_SECONDS, AFTER_LOW, AFTER_HIGH = 0.5, 0.1, 5.0
#: 连着几次看到两颗都亮才算
NEEDED = 2
#: 按一下以后看多久（秒），最多按多久；没成的话隔多久再来
AGAIN, LONGEST, REST = 0.22, 1.6, 2.5
#: 没找到指示器时隔多久再找（秒）；找到过、又这么久看不清了，就当作被拖走了，重新找
SEARCH, MOVED = 1.0, 6.0


def after(cfg: dict) -> tuple[bool, float]:
    """打完强普以后等不等、等几秒。认不出的数当作没填。"""
    mine = cfg.get(AFTER)
    mine = mine if isinstance(mine, dict) else {}
    seconds = mine.get("seconds")
    good = type(seconds) in (int, float) and AFTER_LOW <= seconds <= AFTER_HIGH
    return mine.get("on") is not False, float(seconds) if good else AFTER_SECONDS


class Strong:
    """一场战斗用一个。每读一次技能栏给它一帧，执行器在每个技能前后问一声要不要打。"""

    def __init__(self, runner) -> None:
        self.runner = runner
        self.on = runner.cfg.get("_class_code") == CODE and bool(runner.cfg.get(SWITCH))
        wait, seconds = after(runner.cfg)
        self.after = seconds if wait else 0.0       # 打完等多久
        self.cleared = float("-inf")                # 星星从两颗都亮变成不是的时刻
        self.at: tuple[int, int] | None = None      # 指示器的左上角
        self.count = 0                              # 连着几次看到两颗都亮
        self.searched = self.clear = self.rest = float("-inf")      # 上次找的时刻、上次看清的时刻、这个时刻之前不打
        self.told = False
        self.times = 0

    def look(self, frame, now: float) -> None:
        if not self.on:
            return
        if self.at is None or now - self.clear > MOVED:
            if now - self.searched < SEARCH:
                return
            self.searched = now
            self.at = moon.find(frame) or self.at
            if self.at is None:
                return
        sign = moon.look(frame, self.at)
        if sign is None:                            # 被特效盖住了：前面数的先留着
            return
        self.clear = now
        if self.full and not sign.full:
            self.cleared = now
        self.count = self.count + 1 if sign.full else 0

    @property
    def full(self) -> bool:
        return self.count >= NEEDED

    def _key(self) -> str:
        key = self.runner.layout.attack_key
        if not key and not self.told:
            self.told = True
            if self.runner.log:
                self.runner.log("  [强普] 还没有填普通攻击键，两颗星亮了也打不了。去「设置」页的键位里补上")
        return key

    def _until(self, end: float) -> None:
        """按了一下以后看着，星星一灭就不用再等。"""
        while self.full and self.runner.clock() < end - 0.01:
            self.runner.wait(min(0.06, end - self.runner.clock()))

    def strike(self) -> bool:
        """两颗星都亮着就打。返回打了没有。走位、挨连击的时候不打。"""
        runner = self.runner
        wall, now = runner.wall, runner.clock()
        if not (self.on and self.full) or wall is None or wall.hold_fire or now < self.rest or runner.stagger.caught(now):
            return False
        key = self._key()
        if not key:
            return False
        direction = wall.direction
        mine = runner.running() != direction        # 本来就按着的不重复按
        if mine:
            runner.stop_walk()
            runner.kb.down(direction)
            runner.sleep(0.03)
        taps = 0
        try:
            while self.full and runner.clock() - now < LONGEST:
                if runner.before_key:
                    runner.before_key()
                runner.kb.tap(key)
                taps += 1
                runner.cast_at = runner.clock()
                self._until(runner.clock() + AGAIN)
            if not self.full and self.after:
                runner.wait(max(0.0, self.cleared + self.after - runner.clock()))
        finally:
            if mine:
                runner.kb.up(direction)
        if self.full:
            self.rest = runner.clock() + REST
        else:
            self.times += 1
        if runner.log:
            runner.log(f"  [强普] 两颗星亮了，方向键 + 普攻（{key}）" + (f"按了 {taps} 下星星还没清，先放技能" if self.full else "，星星清零" + (f"，等 {self.after:g} 秒再放技能" if self.after else "")))
        return True
