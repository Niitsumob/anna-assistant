import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.combat import tracker as T  # noqa: E402
from anna.vision import skillbar as B  # noqa: E402
from anna.vision import skills as K  # noqa: E402
from test_vision_skillbar import CLASSES, bar_frame, blotched, tile  # noqa: E402

STRIKER = K.icons("STRIKER")
NAMES = list(STRIKER)[:8]                   # 这八个技能依次放在上排的前八格
PET = next(iter(K.PETS))
OTHER_PET = list(K.PETS)[1]


def dimmed(alpha):
    return lambda image: cv2.convertScaleAbs(image, alpha=alpha)


def bar(dark=(), alpha=0.35, names=NAMES, icons=STRIKER, hud=True, extra=()):
    """一条技能栏。`dark` 里的技能在冷却（变暗）。`extra` 是接在后面的别的图标文件。"""
    tiles = [tile(icons[name], dimmed(alpha) if name in dark else None) for name in names]
    frame = bar_frame(tiles + [tile(path) for path in extra])
    if hud:
        frame[700:712, 486:921] = F.hsv(140, 220, 200)          # 技能栏区域里别的彩色东西，占比 0.15
    return frame


class Clock:
    def __init__(self, now=100.0):
        self.now = now
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class Screen:
    """假的截图：一直给 `frame`，可以随时换。记下截了几次。"""

    def __init__(self, frame):
        self.frame, self.shots, self.error = frame, 0, None

    def __call__(self):
        self.shots += 1
        if self.error:
            raise self.error
        return self.frame


def worn(image):
    """有点褪色：还认得出，但分数比干净的低。"""
    return cv2.addWeighted(image, 0.8, np.full(image.shape, 128, np.uint8), 0.2, 0)


def tracker(frame=None, code="STRIKER", layout=B.Layout()):
    screen = Screen(bar() if frame is None else frame)
    clock = Clock()
    return T.BarTracker(screen, code, layout, clock=clock, sleep=clock.sleep), screen, clock


class Guard(unittest.TestCase):
    def test_usual_cooldown(self):
        guard = T.CastGuard(10.0)
        self.assertFalse(guard.recovered(10.0, False))
        self.assertFalse(guard.recovered(10.5, False))                        # 暗了 0.35 秒以上：确实在冷却
        self.assertTrue(guard.cooling)
        self.assertFalse(guard.recovered(10.75, True))                        # 刚亮
        self.assertTrue(guard.recovered(10.8125, True))                       # 亮了 0.04 秒以上

    def test_not_before_075_seconds_after_the_cast(self):
        guard = T.CastGuard(10.0)
        guard.recovered(10.0, False)
        guard.recovered(10.375, False)
        self.assertTrue(guard.cooling)
        self.assertFalse(guard.recovered(10.5, True))
        self.assertFalse(guard.recovered(10.625, True))                       # 亮够了，但离放出去才 0.625 秒
        self.assertTrue(guard.recovered(10.75, True))

    def test_dark_must_last_035_to_count_as_cooling(self):
        guard = T.CastGuard(10.0)
        guard.recovered(10.0, False)
        guard.recovered(10.25, False)
        self.assertFalse(guard.cooling)
        self.assertFalse(guard.recovered(10.5, True))
        self.assertFalse(guard.recovered(12.0, True))                         # 见过暗，但没暗够：只剩亮满 5 秒这一条路
        self.assertFalse(guard.recovered(15.25, True))
        self.assertTrue(guard.recovered(15.5, True))

    def test_dark_time_restarts_after_a_bright_reading(self):
        guard = T.CastGuard(10.0)
        guard.recovered(10.0, False)
        guard.recovered(10.25, True)                                          # 中间亮了一下：追加输入的窗口
        guard.recovered(10.375, False)
        guard.recovered(10.625, False)                                        # 从 10.375 起才 0.25 秒
        self.assertFalse(guard.cooling)
        guard.recovered(10.75, False)
        self.assertTrue(guard.cooling)

    def test_bright_time_restarts_after_a_dark_reading(self):
        guard = T.CastGuard(10.0)
        guard.recovered(10.0, False)
        guard.recovered(10.5, False)
        self.assertFalse(guard.recovered(11.0, True))
        self.assertFalse(guard.recovered(11.03125, False))
        self.assertFalse(guard.recovered(11.0625, True))                      # 重新开始数亮了多久
        self.assertFalse(guard.recovered(11.09375, True))                     # 才 0.03 秒
        self.assertTrue(guard.recovered(11.125, True))

    def test_never_seen_dark_needs_one_second_of_bright(self):
        guard = T.CastGuard(10.0)                                             # 冷却太短，整个被漏过去了
        self.assertFalse(guard.recovered(10.125, True))
        self.assertFalse(guard.recovered(11.0, True))
        self.assertTrue(guard.recovered(11.125, True))
        self.assertFalse(guard.saw_dark)


class Locating(unittest.TestCase):
    def test_finds_the_key_of_a_skill(self):
        track, screen, _clock = tracker()
        self.assertEqual(track.resolve(NAMES[0]), "Q")
        self.assertEqual(track.resolve(NAMES[3]), "R")
        self.assertEqual(track.slots[NAMES[3]], ("top", 3))
        self.assertEqual(set(NAMES) <= set(track.slots), True)
        self.assertTrue(track.valid)

    def test_bottom_row(self):
        frame = bar_frame([None] * 11 + [tile(STRIKER[NAMES[0]]), tile(STRIKER[NAMES[1]])])
        track, _screen, _clock = tracker(frame)
        self.assertEqual((track.resolve(NAMES[0]), track.resolve(NAMES[1])), ("SPACE", "A"))
        self.assertEqual(track.slots[NAMES[1]], ("bottom", 1))

    def test_layout_decides_the_key(self):
        layout = B.Layout(("NUM7", "") + B.TOP_KEYS[2:], B.BOTTOM_KEYS)
        track, _screen, _clock = tracker(layout=layout)
        self.assertEqual(track.resolve(NAMES[0]), "NUMPAD_7")                  # 换成发键用的键名
        self.assertIsNone(track.resolve(NAMES[1]))                            # 这一格没绑键
        self.assertEqual(track.resolve(NAMES[2]), "E")

    def test_one_skill_with_two_icons(self):
        """莫娅的 V 按住以后换一个图标：不管先认出哪个，两个名字都是这一格，冷却也共用（2026-12-26 反馈包，长按一次都没发出去）。"""
        icons, twins = K.icons("GATEKEEPER"), T.TWINS[0]
        others = [name for name in icons if name not in twins][:4]
        for shown in twins:
            clock = Clock()
            tracker = T.BarTracker(Screen(bar(names=[*others, shown], icons=icons)), "GATEKEEPER", clock=clock, sleep=clock.sleep)
            self.assertEqual([tracker.resolve(name) for name in twins], [tracker.layout.key(4, True)] * 2)
            tracker.guards[tracker.slots[shown]] = T.CastGuard(clock.now)
            self.assertEqual([tracker.resolve(name, ready=True) for name in twins], [None, None])
        clock = Clock()                                                 # 两个图标都在栏上：各是各的
        tracker = T.BarTracker(Screen(bar(names=[*others, *twins], icons=icons)), "GATEKEEPER", clock=clock, sleep=clock.sleep)
        self.assertEqual([tracker.resolve(name) for name in twins], [tracker.layout.key(4, True), tracker.layout.key(5, True)])

    def test_unknown_skill(self):
        track, _screen, _clock = tracker()
        self.assertIsNone(track.resolve("不存在的技能"))
        self.assertIsNone(track.resolve(list(STRIKER)[20]))                   # 技能栏上没有

    def test_whole_bar_is_recognised_once(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = bar(names=NAMES[::-1])                                 # 技能栏换了顺序
        clock.now += 1.0
        self.assertEqual(track.resolve(NAMES[0]), "Q")                         # 位置一场只认一次
        self.assertEqual(track.slots[NAMES[0]], ("top", 0))

    def test_missing_skill_is_looked_for_again_after_two_seconds(self):
        late = list(STRIKER)[20]
        track, screen, clock = tracker()
        self.assertIsNone(track.resolve(late))
        self.assertEqual(track.scan_at, 102.0)
        screen.frame = bar(names=NAMES + [late])                              # 现在有了，在第九格
        clock.now = 101.9
        self.assertIsNone(track.resolve(late))                                # 还没到重认的时间
        clock.now = 102.0
        self.assertEqual(track.resolve(late), "3")
        self.assertEqual(track.slots[NAMES[0]], ("top", 0))                    # 已经知道的不动

    def test_known_cell_is_not_given_to_another_skill(self):
        late = list(STRIKER)[20]
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = bar(names=[late] + NAMES[1:])                          # 第一格换成了别的技能
        clock.now += 3.0
        self.assertIsNone(track.resolve(late))
        self.assertNotIn(late, track.slots)

    def test_weak_match_is_not_recorded(self):
        frame = bar_frame([blotched(tile(STRIKER[NAMES[0]]), 0.6)] + [tile(STRIKER[name]) for name in NAMES[1:]])
        found = B.recognize(frame, "STRIKER")["top"][0]
        self.assertEqual(found.name, NAMES[0])
        self.assertTrue(0.50 <= found.score < 0.60, found.score)
        track, _screen, _clock = tracker(frame)
        self.assertIsNone(track.resolve(NAMES[0]))
        self.assertEqual(track.resolve(NAMES[1]), "W")
        fair = bar_frame([blotched(tile(STRIKER[NAMES[0]]), 0.5)] + [tile(STRIKER[name]) for name in NAMES[1:]])
        self.assertTrue(0.60 <= B.recognize(fair, "STRIKER")["top"][0].score < 0.75)
        track, _screen, _clock = tracker(fair)
        self.assertEqual(track.resolve(NAMES[0]), "Q")                         # 0.72 分：记

    def test_same_icon_twice_uses_the_better_one(self):
        clean, other = tile(STRIKER[NAMES[0]]), tile(STRIKER[NAMES[1]])
        track, _screen, _clock = tracker(bar_frame([worn(clean), other, clean]))
        track.resolve(NAMES[0])
        self.assertEqual(track.slots[NAMES[0]], ("top", 2))
        track, _screen, _clock = tracker(bar_frame([clean, other, worn(clean)]))
        track.resolve(NAMES[0])
        self.assertEqual(track.slots[NAMES[0]], ("top", 0))

    def test_known_skill_stays_where_it_was_first_seen(self):
        late = list(STRIKER)[20]
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = bar(names=[late] + NAMES[1:] + [NAMES[0]])              # 它挪到了空着的第九格
        clock.now += 3.0
        track.resolve("再认一遍")
        self.assertEqual(track.slots[NAMES[0]], ("top", 0))

    def test_only_cells_of_the_layout_are_looked_at(self):
        layout = B.Layout(B.TOP_KEYS[:3], B.BOTTOM_KEYS[:1])
        track, _screen, _clock = tracker(layout=layout)
        self.assertEqual(track.resolve(NAMES[2]), "E")
        self.assertEqual(set(track.slots), set(NAMES[:3]))

    def test_unknown_skill_is_looked_for_at_once(self):
        track, screen, clock = tracker()
        track.sample()                                                        # 刚读过亮度，下一次在 0.05 秒后
        self.assertEqual(track.slots, {})
        self.assertEqual(track.resolve(NAMES[0]), "Q")                         # 要找还不知道的技能：不等
        self.assertEqual(screen.shots, 2)

    def test_known_skill_never_triggers_another_look(self):
        track, _screen, clock = tracker()
        track.resolve(NAMES[0])
        clock.now += 5.0
        track.resolve(NAMES[1])
        self.assertEqual(track.scan_at, 102.0)

    def test_brightness_when_usable_is_remembered(self):
        track, _screen, _clock = tracker()
        track.resolve(NAMES[0])
        values = B.brightness(bar())["top"]
        self.assertEqual(track.base[("top", 0)], values[0])
        self.assertEqual(len(track.base), 8)

    def test_base_brightness_is_at_least_one(self):
        track, _screen, _clock = tracker()
        track._locate(bar(), {"top": [0.0] * 11, "bottom": [0.0] * 12})
        self.assertEqual(set(track.base.values()), {1})


class Pets(unittest.TestCase):
    def test_any_pet_name_points_to_the_pet_on_the_bar(self):
        track, _screen, _clock = tracker(bar(extra=[K.PETS[PET]]))
        self.assertEqual(track.resolve(PET), "3")                              # 第九格
        self.assertEqual(track.resolve(K.CURRENT_PET), "3")
        self.assertEqual(track.resolve(OTHER_PET), "3")                        # 旧预设里写的是别的宠物
        self.assertEqual({track.slots[name] for name in K.PETS}, {("top", 8)})

    def test_best_looking_pet_is_the_current_one(self):
        first, second = tile(K.PETS[PET]), tile(K.PETS[OTHER_PET])
        frame = bar_frame([worn(first), second])
        scores = [slot.score for slot in B.recognize(frame, "STRIKER")["top"][:2]]
        self.assertLess(scores[0], scores[1])
        track, _screen, _clock = tracker(frame)
        track.resolve(K.CURRENT_PET)
        self.assertEqual(track.slots[K.CURRENT_PET], ("top", 1))
        self.assertEqual((track.slots[PET], track.slots[OTHER_PET]), (("top", 0), ("top", 1)))   # 各自认出来的各记各的
        self.assertEqual(track.slots[list(K.PETS)[2]], ("top", 1))                             # 别的名字跟着当前宠物

    def test_current_pet_is_not_moved_later(self):
        first, second = tile(K.PETS[PET]), tile(K.PETS[OTHER_PET])
        track, screen, clock = tracker(bar_frame([first, worn(second)]))
        track.resolve(K.CURRENT_PET)
        self.assertEqual(track.slots[K.CURRENT_PET], ("top", 0))
        screen.frame = bar_frame([worn(first), second])                       # 后来另一只看上去更清楚
        clock.now += 3.0
        track.resolve("再认一遍")
        self.assertEqual(track.slots[K.CURRENT_PET], ("top", 0))

    def test_pet_in_a_cell_that_belongs_to_a_skill_is_ignored(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        tiles = [tile(STRIKER[name]) for name in NAMES]
        tiles[3] = tile(K.PETS[PET])                                          # 第四格原来是技能，现在看着像宠物
        screen.frame = bar_frame(tiles)
        clock.now += 3.0
        self.assertIsNone(track.resolve(K.CURRENT_PET))
        self.assertNotIn(K.CURRENT_PET, track.slots)

    def test_no_pet_on_the_bar(self):
        track, _screen, _clock = tracker()
        self.assertIsNone(track.resolve(K.CURRENT_PET))
        self.assertNotIn(PET, track.slots)

    def test_current_pet_keeps_its_first_cell(self):
        track, screen, clock = tracker(bar(extra=[K.PETS[PET]]))
        track.resolve(K.CURRENT_PET)
        screen.frame = bar(names=NAMES[:4], extra=[K.PETS[OTHER_PET]])        # 另一只宠物出现在第五格
        clock.now += 3.0
        track.resolve("再认一遍")
        self.assertEqual(track.slots[K.CURRENT_PET], ("top", 8))
        self.assertEqual(track.slots[OTHER_PET], ("top", 8))


class Readiness(unittest.TestCase):
    def test_dark_skill_is_not_ready(self):
        track, screen, clock = tracker()
        self.assertEqual(track.resolve(NAMES[0], ready=True), "Q")
        screen.frame = bar(dark=[NAMES[0]])
        clock.now += 0.05
        self.assertIsNone(track.resolve(NAMES[0], ready=True))
        self.assertEqual(track.resolve(NAMES[1], ready=True), "W")
        self.assertEqual(track.resolve(NAMES[0]), "Q")                         # 只问键位时不管亮不亮

    def test_seventy_percent_of_the_usable_brightness(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        base = track.base[("top", 0)]
        for alpha, expected in ((0.75, "Q"), (0.65, None)):
            screen.frame = bar(dark=[NAMES[0]], alpha=alpha)
            clock.now += 0.05
            value = B.brightness(screen.frame)["top"][0]
            self.assertEqual(value >= base * 0.70, expected is not None, (alpha, value, base))
            self.assertEqual(track.resolve(NAMES[0], ready=True), expected, alpha)

    def test_few_icons_with_a_coloured_bar_is_still_a_battle_screen(self):
        track, _screen, _clock = tracker(bar(names=NAMES[:2]))                 # 占比 0.17
        self.assertEqual(track.resolve(NAMES[0], ready=True), "Q")

    def test_just_cast_skill_is_not_ready(self):
        track, _screen, clock = tracker()
        track.resolve(NAMES[0])
        track.guards[("top", 0)] = T.CastGuard(clock.now)
        clock.now += 0.05
        self.assertIsNone(track.resolve(NAMES[0], ready=True))
        self.assertEqual(track.resolve(NAMES[1], ready=True), "W")

    def test_guard_is_lifted_when_the_cooldown_is_over(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        track.guards[("top", 0)] = T.CastGuard(clock.now)
        screen.frame = bar(dark=[NAMES[0]])
        for _ in range(8):                                                    # 暗了 0.5 秒
            clock.now += 0.0625
            track.sample()
        self.assertTrue(track.guards[("top", 0)].cooling)
        screen.frame = bar()
        clock.now += 0.5
        self.assertIsNone(track.resolve(NAMES[0], ready=True))                 # 刚亮
        clock.now += 0.0625
        self.assertEqual(track.resolve(NAMES[0], ready=True), "Q")
        self.assertEqual(track.guards, {})

    def test_cell_darker_at_first_sight_is_judged_against_that(self):
        track, screen, clock = tracker(bar(dark=[NAMES[0]], alpha=0.75))       # 认位置时它就偏暗
        track.resolve(NAMES[0])
        screen.frame = bar()
        clock.now += 0.05
        self.assertEqual(track.resolve(NAMES[0], ready=True), "Q")


class Reading(unittest.TestCase):
    def test_readings_are_at_least_005_apart(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        self.assertEqual((screen.shots, track.sample_at), (1, 100.05))
        track.resolve(NAMES[1], ready=True)
        self.assertIsNone(track.sample())
        self.assertEqual(screen.shots, 1)
        clock.now = 100.05
        self.assertIsNotNone(track.sample())
        self.assertEqual(screen.shots, 2)

    def test_whole_bar_is_looked_over_at_most_every_two_seconds(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])                                               # 认了一遍
        self.assertEqual(track.scan_at, 102.0)
        track.resolve("不存在的技能")                                          # 刚认过：不为它再截图
        self.assertEqual(screen.shots, 1)
        clock.now = 101.9
        track.resolve("不存在的技能")                                          # 到了读亮度的时间，但不重认
        self.assertEqual((screen.shots, track.scan_at), (2, 102.0))
        clock.now = 102.0
        track.resolve("不存在的技能")
        self.assertEqual(track.scan_at, 104.0)
        clock.now = 102.01
        track.resolve(NAMES[1])                                               # 已经知道的技能不触发重认，也不用马上读
        self.assertEqual((screen.shots, track.scan_at), (3, 104.0))

    def test_sample_returns_the_frame_at_base_size(self):
        big = cv2.resize(bar(), (1920, 1080), interpolation=cv2.INTER_AREA)
        track, _screen, _clock = tracker(big)
        self.assertEqual(track.sample().shape, (720, 1280, 3))
        self.assertTrue(track.valid)

    def test_failed_capture(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        for broken in (RuntimeError("截图失败"), None):
            clock.now += 0.05
            screen.error = broken
            if broken is None:
                screen.frame = None
            self.assertIsNone(track.resolve(NAMES[0]))
            self.assertFalse(track.valid)
        screen.frame = bar()
        clock.now += 0.05
        self.assertEqual(track.resolve(NAMES[0]), "Q")

    def test_not_a_battle_screen(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = bar(hud=False, names=NAMES[:4])                         # 彩色图标占比 0.03
        clock.now += 0.05
        self.assertIsNone(track.resolve(NAMES[0], ready=True))                 # 要放技能时必须是战斗画面
        self.assertFalse(track.valid)
        clock.now += 0.05
        self.assertEqual(track.resolve(NAMES[0]), "Q")                         # 只问键位时不要求

    def test_invalid_reading_keeps_the_last_brightness(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = None
        clock.now += 0.05
        track.sample()
        self.assertTrue(track.bright[("top", 0)])


class Echo(unittest.TestCase):
    def setUp(self):
        self.lit = sorted((CLASSES / "KNIVES/echo").glob("*.PNG"))[0]
        self.plain = CLASSES / "KNIVES" / (self.lit.stem.removesuffix("_STACK") + ".PNG")
        self.others = list(K.icons("KNIVES").values())[:8]

    def frame(self, lit):
        # 回响灭了以后格子里是普通图标。这里把它调得和亮着的回响一样亮，只有颜色不同
        first = tile(self.lit) if lit else cv2.convertScaleAbs(tile(self.plain), alpha=1.6)
        frame = bar_frame([first] + [tile(path) for path in self.others])
        frame[700:712, 486:921] = F.hsv(140, 220, 200)
        return frame

    def test_echo_is_ready_only_while_it_is_lit(self):
        track, screen, clock = tracker(self.frame(True), code="KNIVES")
        self.assertEqual(track.resolve(B.ECHO, ready=True), "Q")
        screen.frame = self.frame(False)
        self.assertGreater(B.brightness(screen.frame)["top"][0], 0.9 * track.base[("top", 0)])
        self.assertIsNone(track.resolve(B.ECHO, ready=True))
        screen.frame = self.frame(True)
        self.assertEqual(track.resolve(B.ECHO, ready=True), "Q")

    def test_echo_is_read_every_time(self):
        track, screen, _clock = tracker(self.frame(True), code="KNIVES")
        for _ in range(3):
            track.resolve(B.ECHO, ready=True)
        self.assertEqual(screen.shots, 3)                                     # 不受 0.05 秒的限制

    def test_other_classes_use_brightness(self):
        track, screen, _clock = tracker(self.frame(True), code="STRIKER")
        track.sample(B.ECHO)
        track.sample(B.ECHO)
        self.assertEqual(screen.shots, 1)


class Waiting(unittest.TestCase):
    def test_reads_every_005_while_waiting(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        clock.sleeps.clear()
        track.wait(0.20)
        self.assertAlmostEqual(clock.now, 100.20, places=9)
        self.assertEqual(screen.shots, 1 + 3)                                 # 100.05、100.10、100.15
        self.assertEqual([round(s, 3) for s in clock.sleeps], [0.05, 0.05, 0.05, 0.05])

    def test_short_wait_does_not_read(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        track.wait(0.03)
        self.assertEqual((screen.shots, round(clock.now, 3)), (1, 100.03))

    def test_no_reading_just_before_the_end(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])                                               # 下一次读在 100.05
        track.wait(0.06)                                                      # 到 100.06 结束：差 0.01 秒，不读了
        self.assertEqual((screen.shots, round(clock.now, 3)), (1, 100.06))

    def test_reading_due_at_the_start_of_a_wait(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        clock.now = 100.05                                                    # 到了读亮度的时间
        track.wait(0.02)                                                      # 太短：不读
        self.assertEqual(screen.shots, 1)
        track.wait(0.03)                                                      # 够读一次
        self.assertEqual(screen.shots, 2)
        self.assertAlmostEqual(clock.now, 100.10, places=9)

    def test_reading_three_hundredths_before_the_end(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])                                               # 下一次读在 100.05
        track.wait(0.08)                                                      # 到 100.08 结束：还差 0.03 秒，读
        self.assertEqual(screen.shots, 2)
        self.assertAlmostEqual(clock.now, 100.08, places=9)

    def test_observer_sees_every_frame(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        seen = []
        track.wait(0.20, seen.append)
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[0].shape, (720, 1280, 3))

    def test_observer_can_stop_the_wait(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        seen = []

        def observe(frame):
            seen.append(frame)
            return False if len(seen) == 2 else None

        track.wait(1.0, observe)
        self.assertEqual(len(seen), 2)
        self.assertAlmostEqual(clock.now, 100.10, places=9)

    def test_observer_is_not_called_without_a_frame(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        screen.frame = None
        seen = []
        track.wait(0.20, seen.append)
        self.assertEqual(seen, [])
        self.assertAlmostEqual(clock.now, 100.20, places=9)


class ComboReset(unittest.TestCase):
    def ready(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        guard = track.guards[("top", 0)] = T.CastGuard(clock.now)
        return track, screen, clock, guard

    def test_lifts_the_guard_once_it_has_been_bright_for_004(self):
        track, screen, clock, guard = self.ready()
        screen.frame = bar(dark=[NAMES[0]])
        clock.now += 0.05
        track.sample()                                                        # 见过它变暗
        screen.frame = bar()                                                  # 别的技能把它的冷却重置了
        clock.now += 0.05
        track.sample()
        start = clock.now
        track.allow_combo_reset(NAMES[0])                                     # 刚亮，等 0.06 秒再看
        self.assertEqual(track.guards, {})
        self.assertAlmostEqual(clock.now - start, 0.06, places=9)
        clock.now += 0.05
        self.assertEqual(track.resolve(NAMES[0], ready=True), "Q")

    def test_gives_up_after_016(self):
        track, screen, clock, guard = self.ready()
        screen.frame = bar(dark=[NAMES[0]])
        clock.now += 0.05
        track.sample()
        start = clock.now
        track.allow_combo_reset(NAMES[0])                                     # 一直是暗的
        self.assertIs(track.guards[("top", 0)], guard)
        self.assertTrue(0.16 <= clock.now - start <= 0.19, clock.now - start)

    def test_skill_that_never_went_dark_is_left_alone(self):
        track, screen, clock, guard = self.ready()
        clock.now += 0.05
        track.sample()
        shots, now = screen.shots, clock.now
        track.allow_combo_reset(NAMES[0])
        self.assertIs(track.guards[("top", 0)], guard)
        self.assertEqual((screen.shots, clock.now), (shots, now))

    def test_nothing_to_do(self):
        track, screen, clock = tracker()
        track.resolve(NAMES[0])
        now = clock.now
        track.allow_combo_reset(NAMES[0])                                     # 没放过
        track.allow_combo_reset("不存在的技能")
        self.assertEqual(clock.now, now)

    def test_stops_when_the_reading_fails(self):
        track, screen, clock, guard = self.ready()
        screen.frame = bar(dark=[NAMES[0]])
        clock.now += 0.05
        track.sample()
        screen.frame = None
        start = clock.now
        track.allow_combo_reset(NAMES[0])
        self.assertLess(clock.now - start, 0.16)                              # 读不成就不再等下去


if __name__ == "__main__":
    unittest.main()
