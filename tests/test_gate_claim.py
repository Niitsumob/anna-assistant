"""波动门离线回归。全程模拟控制器，不发真实按键或点击。"""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import dungeon_farm as farm
import dungeon_gate as gate
import gate_scan as scan


def screen(bright=False):
    frame = np.zeros((720, 1280, 3), np.uint8)
    x, y = scan.CANON_REFRESH
    refresh = scan._tpl(scan.REFRESH_TPL_NAME)
    h, w = refresh.shape[:2]
    frame[y:y+h, x:x+w] = refresh
    for cx in (220, 390, 560):
        frame[210:246, cx-16:cx+16] = (255, 140, 0)
    if bright:
        frame[291:300, 1125:1160] = 255
    return frame


class GateClaimTest(unittest.TestCase):
    def setUp(self):
        self.before = screen(True)
        self.after = screen(False)
        self.ctrl = Mock()
        self.get = self.ctrl.post_screencap.return_value.wait.return_value.get
        self.get.return_value = self.before
        self.click = self.enterContext(patch.object(gate.ui_coords, "click"))
        self.record = self.enterContext(patch.object(scan, "record_claim"))
        self.enterContext(patch.object(gate.time, "sleep"))
        self.enterContext(patch.object(farm.entry_ui, "is_gate_by_ocr", return_value=False))

    def test_missing_start_template_and_badge(self):
        with patch.object(gate, "_tpl", return_value=None):
            self.assertTrue(gate.is_gate(self.before))
            self.assertTrue(farm.in_gate(self.before))
            self.get.side_effect = [self.before, self.before, self.after]
            self.assertEqual(gate.claim_pending(self.ctrl, max_round=1), 1)
        self.click.assert_called_once()
        self.assertEqual(self.click.call_args.args[1], gate.CLAIM_BTN)
        self.record.assert_called_once()

    def test_failed_click_blocks_filter_and_combat(self):
        with patch.object(farm, "fight") as fight, patch("gate_filter.filter_gate") as choose:
            result = farm.run_once(self.ctrl, filter_cfg={"max_refresh": 1}, verbose=False)
        self.assertEqual(result.stop_reason, "claim_pending")
        self.assertFalse(result.claimed)
        self.assertFalse(result.entered)
        self.record.assert_not_called()
        choose.assert_not_called()
        fight.assert_not_called()
        self.assertFalse(gate.start_battle(self.ctrl))
        self.assertTrue(all(call.args[1] == gate.CLAIM_BTN for call in self.click.call_args_list))

    def test_badge_still_present_despite_dim_button(self):
        nd = dict(x=475, y=74, color="green", chest=True, selected=True)
        self.get.side_effect = [self.before, self.before] + [self.after] * 3
        with patch.object(scan, "find_nodes", return_value=[nd]):
            self.assertEqual(gate.claim_pending(self.ctrl, max_round=1), 0)
        self.record.assert_not_called()

    def test_other_node_is_selected_before_claim(self):
        nd = dict(x=475, y=74, color="green", chest=True, selected=False)
        self.get.side_effect = [self.after, self.before, self.before, self.after]
        with patch.object(scan, "find_nodes", side_effect=[
            [nd], [dict(nd, selected=True)], [dict(nd, chest=False)]
        ]):
            self.assertEqual(gate.claim_pending(self.ctrl, max_round=1), 1)
        self.assertEqual([c.args[1] for c in self.click.call_args_list],
                         [(475, 74), gate.CLAIM_BTN])
        self.record.assert_called_once()

    def test_town_white_text_and_three_icons_do_not_trigger_claim(self):
        self.before[480:540] = 0
        self.assertEqual(len(scan.find_nodes(self.before)), 3)
        self.assertFalse(gate.is_gate(self.before))
        self.assertEqual(gate.claim_pending(self.ctrl), 0)
        self.click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
