import sys
import types
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames as F  # noqa: E402
from anna.vision import button as B  # noqa: E402
from anna.vision import gate as G  # noqa: E402
from anna.vision import notice as N  # noqa: E402
from anna.vision.templates import template  # noqa: E402


def noisy(name, strength):
    """模板掺进一部分杂色，匹配分随之降低。"""
    image = template(name)
    noise = np.random.default_rng(3).integers(0, 256, image.shape, dtype=np.uint8)
    return cv2.addWeighted(image, 1 - strength, noise, strength, 0)


GROUND = F.plain(1)


def paste(*items):
    frame = GROUND.copy()
    for name, x, y, *strength in items:
        F.paste(frame, noisy(name, *strength) if strength else template(name), x, y)
    return frame


OK = "ui/leave_confirm_btn.png"             # 66×32


class Find(unittest.TestCase):
    def test_centre(self):
        self.assertEqual(B.find(paste((OK, 552, 350)), OK), (585, 366))
        self.assertIsNone(B.find(F.plain(1), OK))
        self.assertIsNone(B.find(None, OK))

    def test_region(self):
        frame = paste((OK, 552, 350))
        self.assertEqual(B.find(frame, OK, (552, 350, 66, 32)), (585, 366))
        self.assertIsNone(B.find(frame, OK, (553, 350, 90, 60)))
        self.assertIsNone(B.find(frame, OK, (500, 300, 117, 82)))

    def test_score(self):
        frame = paste((OK, 552, 350, 0.2))
        score = cv2.matchTemplate(frame, template(OK), cv2.TM_CCOEFF_NORMED).max()
        self.assertIsNotNone(B.find(frame, OK, min_score=score - 0.01))
        self.assertIsNone(B.find(frame, OK, min_score=score + 0.01))

    def test_default_score_is_090(self):
        for strength, found in ((0.2, True), (0.35, False)):
            frame = paste((OK, 552, 350, strength))
            score = cv2.matchTemplate(frame, template(OK), cv2.TM_CCOEFF_NORMED).max()
            self.assertEqual((B.find(frame, OK) is not None, score > 0.9), (found, found))

    def test_other_sizes_give_base_coordinates(self):
        frame = cv2.resize(paste((OK, 552, 350)), (2560, 1440), interpolation=cv2.INTER_NEAREST)
        self.assertEqual(B.find(frame, OK), (585, 366))


class GateButtons(unittest.TestCase):
    def test_start_button_alone_is_the_gate(self):
        frame = paste(("ui/gate_start_btn.png", 819, 407))
        self.assertEqual(G.start_button(frame), (921, 424))
        self.assertTrue(G.on_screen(frame))
        self.assertFalse(G.is_gate(frame))                                    # 判断场景时不看这个按钮

    def test_start_button_elsewhere_is_not(self):
        frame = paste(("ui/gate_start_btn.png", 300, 100))
        self.assertIsNotNone(G.start_button(frame))
        self.assertFalse(G.on_screen(frame))

    def test_refresh_button_is_enough(self):
        self.assertTrue(G.on_screen(F.gate_canvas(F.FIVE_NODES)))
        self.assertFalse(G.on_screen(F.battle(seed=1)))
        self.assertFalse(G.on_screen(None))

    def test_claim_button(self):
        self.assertEqual(G.claim_button(paste(("ui/gate_claim_btn.png", 1115, 286))), (1147, 297))
        self.assertIsNone(G.claim_button(paste(("ui/gate_claim_btn.png", 900, 286))))

    def test_no_attempts(self):
        self.assertTrue(G.no_attempts_left(paste(("ui/gate_no_attempts.png", 900, 330))))
        self.assertFalse(G.no_attempts_left(F.gate_canvas(F.FIVE_NODES)))
        for strength in (0.2, 0.25, 0.3, 0.35, 0.4):
            frame = paste(("ui/gate_no_attempts.png", 900, 330, strength))
            score = cv2.matchTemplate(frame, template("ui/gate_no_attempts.png"), cv2.TM_CCOEFF_NORMED).max()
            self.assertEqual(G.no_attempts_left(frame), bool(score >= 0.85), score)


TITLE, SNOW, TOWN_OK = "ui/town_notice_title.png", "ui/town_snow_title.png", "ui/town_notice_ok.png"
HINT, EXPIRY_OK, BOX = "ui/expiry_today.png", "ui/expiry_ok.png", "ui/expiry_unchecked.png"


class TownNotice(unittest.TestCase):
    def test_both_layouts(self):
        # 标题中心 (637,52)，按钮范围从 (547,484) 起；雪景版标题中心 (749,183)，按钮范围从 (559,442) 起
        self.assertEqual(N.town_notice(paste((TITLE, 560, 30), (TOWN_OK, 562, 495))), (637, 510))
        self.assertEqual(N.town_notice(paste((SNOW, 650, 150), (TOWN_OK, 574, 453))), (649, 468))

    def test_edges_of_the_button_area(self):
        for x, y, found in ((547, 484, True), (577, 507, True), (546, 484, False), (547, 483, False), (578, 507, False), (577, 508, False)):
            self.assertEqual(N.town_notice(paste((TITLE, 560, 30), (TOWN_OK, x, y))) is not None, found, (x, y))
        for x, y, found in ((559, 442, True), (589, 465, True), (558, 442, False), (559, 441, False), (590, 465, False), (589, 466, False)):
            self.assertEqual(N.town_notice(paste((SNOW, 650, 150), (TOWN_OK, x, y))) is not None, found, (x, y))

    def test_title_and_button_both_needed(self):
        self.assertIsNone(N.town_notice(paste((TITLE, 560, 30))))
        self.assertIsNone(N.town_notice(paste((TOWN_OK, 562, 495))))
        self.assertIsNone(N.town_notice(paste((TITLE, 100, 30), (TOWN_OK, 102, 495))))
        self.assertIsNone(N.town_notice(None))


EVENT, EVENT_OK = "ui/event_training_title.png", "ui/event_training_ok.png"


class EventNotice(unittest.TestCase):
    # 截图上标题贴在 (708,214)，「确认」贴在 (655,474)
    def test_title_and_button(self):
        self.assertEqual(N.town_notice(paste((EVENT, 708, 214), (EVENT_OK, 655, 474))), (681, 483))
        self.assertEqual(N.town_notice(paste((EVENT, 728, 204), (EVENT_OK, 675, 464))), (701, 473))
        self.assertIsNone(N.town_notice(paste((EVENT, 708, 214))))
        self.assertIsNone(N.town_notice(paste((EVENT_OK, 655, 474))))
        self.assertIsNone(N.town_notice(paste((EVENT, 708, 214), (EVENT_OK, 655, 560))))        # 按钮离标题的位置不对

    def test_full_screen(self):
        """全屏的画面缩小回来，字会错开一点。"""
        big = cv2.resize(paste((EVENT, 708, 214), (EVENT_OK, 655, 474)), (1920, 1080), interpolation=cv2.INTER_CUBIC)
        self.assertEqual(N.town_notice(cv2.resize(big, (1280, 720), interpolation=cv2.INTER_AREA)), (681, 483))

    def test_other_pictures(self):
        for picture in (GROUND, F.battle(seed=1), paste((TITLE, 560, 30))):
            self.assertIsNone(N.event_notice(picture))
        self.assertIsNone(N.event_notice(None))


class ExpiryNotice(unittest.TestCase):
    # 提示文字贴在 (600,600)，中心 (645,607)：按钮范围从 (589,532) 起，空框范围从 (571,594) 起
    def test_box_and_button(self):
        self.assertEqual(N.expiry_notice(paste((HINT, 600, 600), (EXPIRY_OK, 612, 547), (BOX, 576, 599))), ((635, 557), (584, 607)))
        self.assertEqual(N.expiry_notice(paste((HINT, 600, 600), (EXPIRY_OK, 612, 547))), ((635, 557), None))

    def test_edges(self):
        for x, y, found in ((589, 532, True), (635, 562, True), (588, 532, False), (589, 531, False), (636, 562, False), (635, 563, False)):
            self.assertEqual(N.expiry_notice(paste((HINT, 600, 600), (EXPIRY_OK, x, y))) is not None, found, (x, y))
        for x, y, found in ((571, 594, True), (582, 605, True), (570, 594, False), (571, 593, False), (583, 605, False), (582, 606, False)):
            self.assertEqual(N.expiry_notice(paste((HINT, 600, 600), (EXPIRY_OK, 612, 547), (BOX, x, y)))[1] is not None, found, (x, y))

    def test_text_and_button_both_needed(self):
        self.assertIsNone(N.expiry_notice(paste((EXPIRY_OK, 612, 547), (BOX, 576, 599))))
        self.assertIsNone(N.expiry_notice(paste((HINT, 600, 600))))
        self.assertIsNone(N.expiry_notice(paste((HINT, 100, 600), (EXPIRY_OK, 112, 547))))

    def test_scores(self):
        for name, x, y, line in ((HINT, 600, 600, 0.84), (EXPIRY_OK, 612, 547, 0.88), (BOX, 576, 599, 0.90)):
            seen = set()
            for step in range(12, 48, 2):
                items = [(n, *at) for n, *at in ((HINT, 600, 600), (EXPIRY_OK, 612, 547), (BOX, 576, 599)) if n != name]
                frame = paste(*items, (name, x, y, step / 100))
                height, width = template(name).shape[:2]
                score = cv2.matchTemplate(frame[y:y + height, x:x + width], template(name), cv2.TM_CCOEFF_NORMED).max()
                if abs(score - line) < 0.005:
                    continue
                result = N.expiry_notice(frame)
                self.assertEqual(result is not None and (name != BOX or result[1] is not None), bool(score > line), (name, score))
                seen.add(bool(score > line))
            self.assertEqual(seen, {True, False}, name)


class DailyReset(unittest.TestCase):
    """「每日作战区域入场限制已初始化」：字的左上角在 (543, 357) 时，按钮中心是 (643, 419)。"""

    TEXT, OK = "ui/daily_reset_text.png", "ui/leave_confirm_btn.png"

    def test_found(self):
        self.assertEqual(N.daily_reset(paste((self.TEXT, 543, 357), (self.OK, 610, 403))), (643, 419))
        self.assertEqual(N.daily_reset(paste((self.TEXT, 543, 200), (self.OK, 612, 243))), (645, 259))

    def test_half_a_pixel_off(self):
        """1440 线的全屏画面缩小以后，字会错开半个像素。"""
        frame = paste((self.TEXT, 543, 357), (self.OK, 610, 403))
        big = cv2.resize(frame, (2560, 1440), interpolation=cv2.INTER_CUBIC)
        self.assertIsNotNone(N.daily_reset(np.roll(big, (1, 1), (0, 1))))

    def test_both_are_needed(self):
        self.assertIsNone(N.daily_reset(paste((self.TEXT, 543, 357))))
        self.assertIsNone(N.daily_reset(paste((self.OK, 610, 403))))                # 退出副本、花钱刷新的确认框也有这个按钮
        self.assertIsNone(N.daily_reset(paste((self.TEXT, 543, 357), (self.OK, 640, 403))))
        self.assertIsNone(N.daily_reset(paste((self.TEXT, 543, 357), (self.OK, 610, 430))))
        self.assertIsNone(N.daily_reset(None))

    def test_same_button_with_other_words(self):
        frame = paste((self.TEXT, 543, 357), (self.OK, 610, 403))
        words = frame[357:374, 543:734].copy()
        frame[357:374, 543:734] = np.roll(words, 60, axis=1)                        # 同样的笔画，次序不对
        self.assertIsNone(N.daily_reset(frame))


class OneButton(unittest.TestCase):
    """周六凌晨多弹一个每周重置的提示，没见过画面，按字认；别的只有一个确认按钮的提示，在城镇里也点得掉（用户 2027-01-02）。"""

    def said(self, words, x=610, look=N.reset_prompt):
        reader = types.SimpleNamespace(read=lambda image, scale=1.0: [types.SimpleNamespace(text=words, y=10)])
        return look(paste(("ui/leave_confirm_btn.png", x, 403)), reader)

    def test_weekly(self):
        for words in ("每周作战区域入场限制已初始化。", "周副本已刷新", "每日作战区域入场限制已初始化", "本周入场次数已重置"):
            self.assertEqual(self.said(words), (643, 419), words)
        for words in ("是否花费金币刷新次数？", "本周次数已用完", "刷新次数 3", "疲劳度不足", ""):
            self.assertIsNone(self.said(words), words)
        self.assertIsNone(self.said("每周作战区域入场限制已初始化", x=550))          # 还有别的按钮
        self.assertIsNone(N.reset_prompt(None))

    def test_just_telling(self):
        for words, plain in (("活动已经开始。", True), ("", True), ("要强行入场吗", False), ("需要 100 金币", False), ("某某的疲劳度不足", False), ("没有作战区域入场道具", False),
                             ("请先获得所有的掉落道具", False), ("时间结束，无法再次战斗", False)):
            self.assertEqual(self.said(words, look=N.plain) is not None, plain, words)
        self.assertIsNone(self.said("活动已经开始。", x=550, look=N.plain))


if __name__ == "__main__":
    unittest.main()
