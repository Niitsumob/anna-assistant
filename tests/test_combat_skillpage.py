import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from anna.combat import skillpage as P  # noqa: E402
from anna.vision import skillbar as B  # noqa: E402
from anna.vision import skills as K  # noqa: E402
from anna.vision.templates import template  # noqa: E402
from test_vision_skillbar import bar_frame, tile, write_page  # noqa: E402

STRIKER = K.icons("STRIKER")
NAMES = list(STRIKER)[:12]
PET = next(iter(K.PETS))


def page(names, label=True, letter=None):
    """一页技能栏：这些技能从上排左边起依次放。`label` 是左边的 SHIFT 标记画不画，`letter` 是写「A槽」还是「B槽」。"""
    frame = bar_frame([tile(STRIKER[name]) for name in names])
    if label:
        mark = template("ui/skillbar_shift.png")
        frame[636:636 + mark.shape[0], 515:515 + mark.shape[1]] = mark
    if letter:
        write_page(frame, letter)
    return frame


def dimmed(frame, level=0.35):
    return cv2.convertScaleAbs(frame, alpha=level)


def cooling(names, letter=None):
    """同一页，但是所有技能都变灰了，底部留着等级字。"""
    frame = page(names, letter=letter)
    text = template("ui/skillbar_level.png")
    for col in range(len(names)):
        x = B.slot_x(col, True)
        cell = cv2.cvtColor(frame[612:652, x:x + 40], cv2.COLOR_BGR2GRAY) // 4
        frame[612:652, x:x + 40] = cv2.cvtColor(cell, cv2.COLOR_GRAY2BGR)
        frame[639:649, x + 6:x + 18] = text
    return frame


class Game:
    """假的游戏：两页技能栏，按 Shift 换页。默认主技能页是 A 还是 B 由 `letters` 定，给 None 就是认不出标签。"""

    def __init__(self, first, second=(), letters="AB"):
        self.letters = letters or (None, None)
        self.pages = [page(first, letter=self.letters[0]), page(second, letter=self.letters[1])]
        self.current = 0
        self.swallow = 0                # 游戏把前几下 Shift 吞掉
        self.send_ok = True
        self.now = 50.0
        self.shots, self.taps, self.saved, self.lines = 0, [], [], []
        self.cover = lambda game: None  # 现在有没有别的东西盖着：返回画面或者异常，没有是 None

    def capture(self):
        self.shots += 1
        covered = self.cover(self)
        if isinstance(covered, Exception):
            raise covered
        return self.pages[self.current] if covered is None else covered

    def tap(self, key):
        self.taps.append(key)
        if self.send_ok and self.swallow <= 0:
            self.current = 1 - self.current
        self.swallow -= 1
        return self.send_ok

    def sleep(self, seconds):
        self.now += seconds

    def save(self, stage, frame, reason):
        self.saved.append((stage, reason, None if frame is None else int(frame.sum())))

    def ensure(self, cfg, scene_ok=lambda frame: True, **options):
        return P.ensure(self.capture, self, cfg, scene_ok, save=self.save, log=self.lines.append,
                        sleep=self.sleep, clock=lambda: self.now, **options)


def between(start, end, what):
    """这段时间里画面被盖住。"""
    return lambda game: what if start <= game.now - 50 < end else None


def after_shift(what, seconds=99.0):
    """按了第一下 Shift 以后的这段时间里画面被盖住。"""
    pressed = []

    def cover(game):
        if not game.taps:
            return None
        pressed.append(game.now)
        return what if game.now - pressed[0] < seconds else None
    return cover


def config(*skills, code="STRIKER"):
    return {"_class_code": code, "连招": {"steps": [{"key": name} for name in skills]}, "loop": {}}


class Wanted(unittest.TestCase):
    def test_class_skills_used_by_the_groups(self):
        cfg = {"_class_code": "STRIKER", "a": {"steps": [{"key": NAMES[0]}, "A", {"key": PET}]},
               "b": {"keys": [NAMES[1], NAMES[0]]}, "_说明": {"steps": [NAMES[2]]}, "loop": {"attack_cycle": [NAMES[3]]},
               "c": {"steps": "乱写"}}
        self.assertEqual(P.wanted(cfg), {NAMES[0], NAMES[1]})

    def test_nothing_without_a_class(self):
        self.assertEqual(P.wanted({"a": {"steps": [{"key": NAMES[0]}]}}), set())
        self.assertEqual(P.wanted({"_class_code": "", "a": {"steps": [{"key": NAMES[0]}]}}), set())
        self.assertEqual(P.wanted({"_class_code": "ARMS", "a": {"steps": [{"key": NAMES[0]}]}}), set())


class Visible(unittest.TestCase):
    def test_class_skills_on_the_bar(self):
        frame = bar_frame([tile(STRIKER[NAMES[0]]), None, tile(STRIKER[NAMES[1]]), tile(K.PETS[PET])])
        self.assertEqual(P.visible(frame, "STRIKER"), {NAMES[0], NAMES[1]})     # 宠物不是本职业技能
        self.assertEqual(P.visible(page([]), "STRIKER"), set())

    def test_bottom_row(self):
        frame = bar_frame([None] * 11 + [tile(STRIKER[NAMES[0]])])
        self.assertEqual(P.visible(frame, "STRIKER"), {NAMES[0]})

    def test_weak_match_does_not_count(self):
        from test_vision_skillbar import blotched
        for strength, expected in ((0.5, {NAMES[0]}), (0.6, set())):          # 0.72 分算，0.58 分不算
            frame = bar_frame([blotched(tile(STRIKER[NAMES[0]]), strength)])
            self.assertEqual(P.visible(frame, "STRIKER"), expected, strength)

    def test_flat_cell_that_happens_to_match_does_not_count(self):
        faint = cv2.addWeighted(tile(STRIKER[NAMES[0]]), 0.25, np.full((40, 40, 3), 110, np.uint8), 0.75, 0)
        frame = bar_frame([faint])
        slot = B.recognize(frame, "STRIKER")["top"][0]
        self.assertEqual(slot.name, NAMES[0])
        self.assertGreaterEqual(slot.score, 0.60)
        self.assertLess(faint[10:32, 6:34].std(), 28)
        self.assertEqual(P.visible(frame, "STRIKER"), set())

    def test_layout_limits_the_cells(self):
        frame = page(NAMES[:3])
        self.assertEqual(P.visible(frame, "STRIKER", B.Layout(B.TOP_KEYS[:2], ())), set(NAMES[:2]))


class NothingToCheck(unittest.TestCase):
    def test_no_class_or_no_class_skills(self):
        for cfg in (config(NAMES[0], code=""), config("A", PET), {"_class_code": "STRIKER"}, config(NAMES[0], code=None)):
            game = Game([])
            self.assertTrue(game.ensure(cfg))
            self.assertEqual((game.shots, game.taps), (0, []))


POTIONS = []                            # 放药水的那一页：没有本职业的技能
THREE = config(*NAMES[:3])


class GoodPage(unittest.TestCase):
    def test_two_wanted_skills_are_enough(self):
        game = Game(NAMES[:2])
        self.assertTrue(game.ensure(config(*NAMES[:5])))
        self.assertEqual((game.shots, game.taps, game.now, game.lines), (1, [], 50.0, []))

    def test_one_is_enough_when_only_one_is_wanted(self):
        game = Game(NAMES[:1])
        self.assertTrue(game.ensure(config(NAMES[0])))
        self.assertEqual(game.taps, [])

    def test_one_of_several_is_not_enough(self):
        self.assertFalse(Game(NAMES[:1]).ensure(THREE))

    def test_four_class_skills_are_enough_whatever_they_are(self):
        game = Game(NAMES[4:8])
        self.assertTrue(game.ensure(THREE))
        self.assertEqual((game.taps, game.current, game.saved), (["SHIFT"] * 2, 0, []))         # 看过另一页，没有更好的，回来照打
        self.assertFalse(Game(NAMES[4:7]).ensure(THREE))

    def test_page_that_fills_up_slowly(self):
        """换完角色，图标一个个画出来。旧做法隔 0.16 秒看两眼就按 Shift 了。"""
        game = Game(NAMES[:3])
        game.cover = lambda g: page(NAMES[3:3 + int((g.now - 50) / 0.9)], letter="A") if g.now < 52.5 else None
        self.assertTrue(game.ensure(THREE))
        self.assertEqual(game.taps, [])

    def test_unclear_frames_do_not_count(self):
        """暗、灰、被挡住的画面里认不出技能，不等于翻错了页。"""
        good = NAMES[:8]
        unclear = {"变暗": dimmed(page(good, letter="A")), "全在冷却": cooling(good, "A"), "没有技能栏": page([], label=False),
                   "截图失败": RuntimeError("截图失败")}
        for what, cover in unclear.items():
            for seconds in (2.5, 99):
                game = Game(good)
                game.cover = between(0, seconds, cover)
                self.assertTrue(game.ensure(THREE), what)
                self.assertEqual(game.taps, [], what)
                self.assertLess(game.now, 55, what)
                self.assertEqual(any("看不清" in line for line in game.lines), seconds == 99)

    def test_no_conclusion_when_the_caller_rejects_the_frame(self):
        game = Game([])
        seen = []
        self.assertTrue(game.ensure(THREE, scene_ok=lambda frame: seen.append(frame.shape) or False))
        self.assertEqual((game.taps, set(seen)), ([], {(720, 1280, 3)}))

    def test_caller_is_not_asked_when_the_mark_is_missing(self):
        game = Game([])
        game.pages[0] = page([], label=False)
        seen = []
        game.ensure(THREE, scene_ok=lambda frame: seen.append(1) or True)
        self.assertEqual(seen, [])

    def test_fullscreen(self):
        game = Game(NAMES[:2])
        game.pages[0] = cv2.resize(game.pages[0], (1920, 1080), interpolation=cv2.INTER_CUBIC)
        self.assertTrue(game.ensure(THREE))
        self.assertEqual(game.shots, 1)


class OtherPage(unittest.TestCase):
    def test_switches_to_the_page_with_the_skills(self):
        for letters in ("AB", "BA", None):                                    # 哪一页是主技能页因人而异
            game = Game(POTIONS, NAMES[:5], letters)
            pressed = []
            tap = game.tap
            game.tap = lambda key: pressed.append(game.now - 50) or tap(key)
            self.assertTrue(game.ensure(THREE))
            self.assertEqual((game.taps, game.current, game.saved), (["SHIFT"], 1, []))
            self.assertTrue(1.5 <= pressed[0] <= 2.0, pressed)                # 看够了时间才按
        game = Game(POTIONS, NAMES[:5], "BA")
        game.ensure(THREE)
        self.assertEqual(game.lines, ["[技能栏]  B 槽只认出 0 个技能（预设要用的 0 个），按 Shift 看另一页",
                                      "[技能栏] 按 Shift 之后是 A 槽，认出 5 个技能（预设要用的 3 个）", "[技能栏] 留在 A 槽"])

    def test_both_pages_bad(self):
        for letters in ("AB", "BA", None):
            game = Game(NAMES[6:8], NAMES[8:10], letters)
            game.pages[1][658:698, 575:775] = 250                             # 另一页还有一排认不出的东西
            self.assertFalse(game.ensure(THREE))
            self.assertEqual((game.taps, game.current), (["SHIFT", "SHIFT"], 0))
            self.assertEqual(game.saved, [("skillbar", "原技能栏匹配不足", int(game.pages[0].sum())),
                                          ("skillbar", "另一页的技能也不够", int(game.pages[1].sum()))])
            self.assertIn("和检查之前一样", game.lines[-1])

    def test_a_page_full_of_emotes(self):
        """停在另一页：上面有两个预设里的技能（超能爆发、强制打断），表情又认成了别的技能。以前这就算够用，不翻回来（2026-12-25 用户截图）。"""
        cfg = config(*NAMES[:10])
        for letters in ("AB", "BA", None):
            game = Game([NAMES[8], NAMES[9], NAMES[11]], NAMES[:10], letters)
            self.assertTrue(game.ensure(cfg))
            self.assertEqual((game.taps, game.current), (["SHIFT"], 1))
            game = Game(NAMES[:10], [NAMES[8], NAMES[9], NAMES[11]], letters)
            self.assertTrue(game.ensure(cfg))
            self.assertEqual(game.taps, [])                                  # 本来就在主技能页：一次都不按

    def test_few_of_them_but_nothing_better(self):
        """认出来的少，另一页更少：翻回来照打。大半技能在冷却时认不全，不用翻。"""
        cfg = config(*NAMES[:10])
        game = Game(NAMES[:2], NAMES[2:3])
        self.assertTrue(game.ensure(cfg))
        self.assertEqual((game.taps, game.current, game.saved), (["SHIFT"] * 2, 0, []))
        game = Game(NAMES[:2])
        game.pages[0] = cooling(NAMES[:8], "A")
        with mock.patch.object(P, "visible", lambda frame, code, layout: set(NAMES[:2])):
            self.assertTrue(game.ensure(cfg))
        self.assertEqual(game.taps, [])

    def test_other_page_must_be_better_not_just_usable(self):
        game = Game(NAMES[:1], [NAMES[1], *NAMES[4:8]])                       # 两页各有一个要用的；另一页技能多
        self.assertFalse(game.ensure(THREE))
        self.assertEqual(game.current, 0)

    def test_other_page_better_but_still_not_enough(self):
        game = Game([], NAMES[:1])
        self.assertFalse(game.ensure(THREE))
        self.assertEqual(game.current, 0)

    def test_other_page_must_show_the_skills_in_both_looks(self):
        for order in ((NAMES[:1], NAMES[:3]), (NAMES[:3], NAMES[:1])):
            game = Game(POTIONS, [])
            looks = [page(names, letter="B") for names in order]
            game.cover = lambda g: (looks.pop(0) if looks else None) if g.current else None
            self.assertFalse(game.ensure(THREE))
            self.assertEqual(game.current, 0)

    def test_always_comes_back_when_the_screen_cannot_be_judged(self):
        """用户反馈的情况：主技能页误按了 Shift，之后弹出提示框、淡入淡出或者截图失败，就留在了药水页。"""
        blocked = {"看不到技能栏": page([], label=False), "变暗": dimmed(page(POTIONS, letter="B")), "截图失败": RuntimeError("截图失败"),
                   "只看得到标记": page(POTIONS)}
        for what, cover in blocked.items():
            for seconds in (4.0, 7.0, 99.0):
                game = Game(NAMES[6:8], POTIONS)
                game.cover = after_shift(cover, seconds)
                self.assertFalse(game.ensure(THREE))
                self.assertEqual(game.current, 0, (what, seconds))

    def test_comes_back_when_the_scene_is_no_longer_accepted(self):
        for letters in ("AB", None):
            game = Game(NAMES[6:8], POTIONS, letters)
            game.pages[1][658:698, 575:775] = 250
            self.assertFalse(game.ensure(THREE, scene_ok=lambda frame: not game.taps))
            self.assertEqual((game.current, len(game.taps)), (0, 2))

    def test_shift_back_is_pressed_again_until_it_works(self):
        game = Game(NAMES[6:8], POTIONS)
        tap = game.tap

        def drop_the_second(key):
            game.swallow = 1 if len(game.taps) == 1 else 0
            return tap(key)
        game.tap = drop_the_second
        self.assertFalse(game.ensure(THREE))
        self.assertEqual((game.current, len(game.taps)), (0, 3))

    def test_gives_up_after_a_few_presses(self):
        game = Game(NAMES[6:8], POTIONS)
        tap = game.tap

        def stuck(key):
            game.swallow = 1 if game.taps else 0
            return tap(key)
        game.tap = stuck
        self.assertFalse(game.ensure(THREE))
        self.assertEqual(len(game.taps), 4)
        self.assertIn("没能确认", game.lines[-1])

    def test_swallowed_shift(self):
        game = Game(POTIONS, NAMES[:3])
        game.swallow = 1
        self.assertTrue(game.ensure(THREE))                                    # 标签还是原来那页：知道没按上，再按一次
        self.assertEqual((game.taps, game.current), (["SHIFT", "SHIFT"], 1))
        game = Game(POTIONS, NAMES[:3], None)
        game.swallow = 1
        self.assertFalse(game.ensure(THREE))
        self.assertEqual((game.taps, game.current), (["SHIFT"], 0))            # 没有标签，格子没变：再按一次反而翻走了

    def test_without_labels_the_cells_tell(self):
        game = Game(NAMES[6:8], NAMES[6:8], None)
        bright = np.full((40, 40, 3), 250, np.uint8)                          # 另一页多了一排认不出的亮格子
        for col in range(2, 5):
            x = B.slot_x(col, True)
            game.pages[1][612:652, x:x + 40] = bright
        self.assertFalse(game.ensure(THREE))
        self.assertEqual((game.taps, game.current), (["SHIFT", "SHIFT"], 0))

    def test_shift_cannot_be_sent(self):
        game = Game(NAMES[6:8], NAMES[:3])
        game.send_ok = False
        self.assertFalse(game.ensure(THREE))
        self.assertEqual((game.taps, game.current), (["SHIFT"], 0))
        self.assertEqual([reason for _stage, reason, _frame in game.saved], ["Shift 发送失败"])

    def test_fullscreen_pages(self):
        for second, answer in ((NAMES[:3], True), (NAMES[8:10], False)):
            game = Game(NAMES[6:8], second)
            game.pages = [cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_CUBIC) for frame in game.pages]
            self.assertEqual(game.ensure(THREE), answer)
            self.assertEqual(game.current, int(answer))

    def test_works_without_a_place_to_save(self):
        game = Game(NAMES[6:8], NAMES[8:10])
        self.assertFalse(P.ensure(game.capture, game, THREE, lambda frame: True, log=game.lines.append, sleep=game.sleep, clock=lambda: game.now))

    def test_layout_is_used(self):
        game = Game(NAMES[:3], NAMES[6:8])
        layout = B.Layout(B.TOP_KEYS[:1], ())                                 # 只看第一格
        self.assertFalse(game.ensure(THREE, layout=layout))


if __name__ == "__main__":
    unittest.main()
