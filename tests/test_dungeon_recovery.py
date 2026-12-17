"""进图和复活回归。所有输入均模拟。"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import dungeon_death as death
import dungeon_farm as farm


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.ctrl = Mock()
        self.frame = self.ctrl.post_screencap.return_value.wait.return_value.get
        self.tap = self.enterContext(patch.object(death.KB, "tap", return_value=True))
        self.enterContext(patch.object(death.time, "sleep"))
        self.town = self.enterContext(patch.object(death.ui_state, "scores", return_value={}))
        self.enterContext(patch.object(death.gate_scan, "is_gate", return_value=False))

    def test_chinese_install_path(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "安娜小助手"
        folder.mkdir()
        name = "dead_revive_btn.png"
        shutil.copy(death.TPL_DIR / name, folder)
        with patch.object(death, "TPL_DIR", folder), patch.object(death, "_cache", {}):
            frame = np.zeros((720, 1280, 3), np.uint8)
            self.assertFalse(death.is_dead(frame))
            button = death._tpl(name)
            h, w = button.shape[:2]
            frame[238:238+h, 488:488+w] = button
            self.assertTrue(death.is_dead(frame))
            self.assertTrue(death.is_dead(cv2.resize(frame, (2560, 1440),
                                                    interpolation=cv2.INTER_NEAREST)))

    def test_auto_and_manual_revival(self):
        for still_dead in (True, False):
            self.tap.reset_mock()
            with patch.object(death, "is_dead", side_effect=[still_dead, False, False]), \
                 patch.object(death, "hud_present", return_value=.4), \
                 patch.object(death, "hp_ratio", side_effect=[0, .8]) as hp:
                self.assertTrue(death.revive(self.ctrl, verbose=False))
                self.assertEqual(hp.call_count, 2)
            if still_dead:
                self.tap.assert_called_once_with("F5")
            else:
                self.tap.assert_not_called()

    def test_stuck_dialog_stops_after_one_key(self):
        with patch.object(death, "is_dead", return_value=True), \
             patch.object(death.time, "monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(death.revive(self.ctrl, verbose=False))
        self.tap.assert_called_once_with("F5")

    def test_town_is_not_revived_combat(self):
        self.town.return_value = {"town": .97}
        with patch.object(death, "is_dead", return_value=False), \
             patch.object(death, "hud_present", return_value=.4), \
             patch.object(death, "hp_ratio", return_value=1), \
             patch.object(death.time, "monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(death.revive(self.ctrl, verbose=False))
        self.tap.assert_not_called()

    def test_fight_resumes_after_manual_f5(self):
        runner = Mock()
        runner.stuck_config.return_value = {}
        self.frame.side_effect = ["dead", "manual", "alive", "gate"]
        with patch.object(farm.gate, "is_gate", side_effect=lambda f: f == "gate"), \
             patch.object(death, "is_dead", side_effect=lambda f: f == "dead"), \
             patch.object(death, "hud_present", return_value=.4), \
             patch.object(death, "hp_ratio", return_value=1):
            result = farm.fight(self.ctrl, verbose=False, runner=runner)
        self.assertTrue(result.cleared)
        self.assertEqual(result.deaths, 1)
        self.tap.assert_not_called()

    def test_single_entry_and_no_exit_on_failed_revive(self):
        with patch.object(farm, "enter_wavegate", return_value=True), \
             patch.object(farm, "in_gate", return_value=True), \
             patch.object(farm.gate, "claim_pending", return_value=0) as claim, \
             patch.object(farm.gate, "has_pending", return_value=False), \
             patch("gate_filter.filter_gate", return_value=(True, None, {})), \
             patch.object(farm.gate, "start_battle", return_value=True), \
             patch.object(farm, "start_battle_wait", return_value=True) as wait, \
             patch.object(farm, "_wait_buff_ready", return_value=True), \
             patch.object(farm, "load_config", return_value={}), \
             patch.object(farm, "GroupRunner") as runner, \
             patch.object(farm, "exit_dungeon") as leave, \
             patch.object(farm, "fight", return_value=farm.FarmResult(stop_reason="revive_failed")):
            runner.return_value.open_buff_name.return_value = None
            result = farm.run_once(self.ctrl, verbose=False, filter_cfg={"max_refresh": 1})
        self.assertEqual(result.stop_reason, "revive_failed")
        wait.assert_called_once()
        claim.assert_called_once()
        leave.assert_not_called()
