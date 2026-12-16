"""回城切号回归。仅模拟控制器，所有点击及按键均被拦截。"""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import dungeon_gate as gate
import farm_rotate as rotate
import panel_reader as reader
import scene


def frame_with(path, x, y):
    f = np.zeros((720, 1280, 3), np.uint8)
    t = scene._imread(path)
    h, w = t.shape[:2]
    f[y:y+h, x:x+w] = t
    return f


class ReturnToTown(unittest.TestCase):
    def setUp(self):
        self.ctrl = Mock()
        self.capture = self.ctrl.post_screencap.return_value.wait.return_value.get
        self.result = frame_with(scene.RESULT_MOVE_TPL, 1107, 478)
        self.capture.return_value = self.result
        self.tap = self.enterContext(patch.object(reader.KB, "tap", return_value=True))
        self.click = self.enterContext(patch.object(reader.ui_coords, "click"))
        self.enterContext(patch.object(reader.time, "sleep"))
        self.enterContext(patch.dict(scene._town_ocr_cache, t=0, value=None, key=None))

    def test_f3_alone_identifies_result(self):
        self.assertEqual(scene.where(self.result), "result")
        self.assertEqual(scene.result_move_xy(self.result), (1169, 491))
        self.assertFalse(scene.is_free_town(self.result))

    def test_missed_click_retries_f3_only_while_visible(self):
        with patch.object(scene, "where", side_effect=[
            "gate", "result", "result", "other", "other", "town", "town"
        ]):
            self.assertTrue(rotate.back_to_town(self.ctrl, verbose=False))
        self.assertEqual(self.tap.call_args_list, [call("ESC"), call("F3")])
        self.click.assert_called_once()
        self.assertEqual(self.click.call_args.args[1], (1169, 491))

    def test_normal_transition_never_presses_f3_or_esc_during_loading(self):
        with patch.object(scene, "where", side_effect=[
            "gate", "result", "other", "other", "town", "town"
        ]):
            self.assertTrue(rotate.back_to_town(self.ctrl, verbose=False))
        self.tap.assert_called_once_with("ESC")
        self.click.assert_called_once()

    def test_title_only_uses_f3(self):
        f = frame_with(scene.RESULT_TITLE_TPL, 1094, 403)
        self.assertEqual(scene.where(f), "result")
        self.assertTrue(gate.click_move_to_town(self.ctrl, f, verbose=False))
        self.tap.assert_called_once_with("F3")
        self.click.assert_not_called()

    def test_stuck_result_never_opens_panel(self):
        with patch.object(reader.time, "monotonic", side_effect=[0, 1, 5, 9, 46]):
            rows, geom, error = reader.read_panel(self.ctrl, verbose=False)
        self.assertFalse(rows)
        self.assertIsNone(geom)
        self.assertIn("result", error)
        self.click.assert_called_once()
        self.assertEqual(self.click.call_args.args[1], (1169, 491))
        self.tap.assert_called_once_with("F3")

    def test_menu_over_town_after_single_town_frame(self):
        menu = frame_with(scene.MENU_TEXT, 590, 93)
        with patch.object(scene, "is_town_by_title", return_value=True):
            self.assertEqual(scene.where(menu), "quickmenu")
            self.assertFalse(scene.is_free_town(menu))
        with patch.object(scene, "where", side_effect=["town", "quickmenu", "town", "town"]):
            self.assertTrue(rotate.back_to_town(self.ctrl, verbose=False))
        self.tap.assert_called_once_with("ESC")
        self.click.assert_not_called()

    def test_city_substring_and_stale_cache(self):
        f = self.result.copy()
        for i, (texts, expected) in enumerate([
            (["诺亚的博物馆"], True),
            (["归来的九老地铁站-凶兽联盟", "进攻（普通）"], False),
            (["归来的九老地铁站"], False),
            (["九老", "进攻（普通）"], False),
            (["ch69. 第3季"], True),
        ]):
            f[5, 1150] = i
            with patch.object(scene, "town_title_text", return_value=texts):
                self.assertIs(scene.is_town_by_title(f, now=20), expected)

    def test_panel_opens_only_after_late_result_disappears(self):
        with patch.object(scene, "where", side_effect=[
            "result", "result", "other", "town", "town"
        ]), patch.object(reader, "wait_stable", return_value=object()), \
                patch.object(reader.PG, "locate", return_value="geometry"):
            _, geom = reader.open_panel(self.ctrl, verbose=False)
        self.assertEqual(geom, "geometry")
        self.assertEqual([c.args[1] for c in self.click.call_args_list],
                         [(1169, 491), reader.PS.PANEL_ICON])
        self.tap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
