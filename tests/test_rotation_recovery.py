"""波动门换号、预设迁移、暂停及本地进度。所有游戏输入均替换为模拟对象。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import farm_rotate as farm
import panel_reader as panel
import skill_presets as presets
import skill_groups as sg
from tools.ui.runner import Job, QueueRunner


class RotationRecovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "progress.json"

    def test_backup_and_migrate(self):
        data = {"_skill_schema": 1, "g": {"steps": [
            {"key": "A", "dir": "LEFT", "casts": 3}, {"key": "B", "dir": "UP"},
            {"key": "C", "dir": "DOWN"}, {"key": "D", "dir": "RIGHT", "hold_seconds": .4}]}}
        path = self.root / "skills" / "塞特.json"
        path.parent.mkdir()
        path.write_text(json.dumps(data), encoding="utf8")
        for _ in range(2):
            presets.migrate_directions(self.root, ["塞特"])
        self.assertEqual(json.loads(next(path.parent.glob("*.bak")).read_text()), data)
        out = json.loads(path.read_text(encoding="utf8"))
        self.assertEqual(out["g"]["steps"], [{"key": "A", "casts": 3}, {"key": "B", "dir": "UP"},
                                             {"key": "C", "dir": "DOWN"}, {"key": "D", "hold_seconds": .4}])
        self.assertEqual(presets.unpack(data)["g"], out["g"])

    def test_legacy_step_cannot_override_movement(self):
        runner = sg.GroupRunner(None, {"g": {"steps": [{"key": "G", "dir": "RIGHT"}], "hold_dir": True}})
        with patch.object(sg.KB, "down") as down, patch.object(sg.KB, "up"), patch.object(sg.KB, "tap"):
            runner.run("g", "LEFT")
        down.assert_called_once_with("LEFT")

    def test_loading_and_lost_click(self):
        f = farm.F
        self.now = 0.
        ctrl = Mock()
        ctrl.post_screencap.return_value.wait.return_value.get.return_value = np.ones((2, 2, 3))
        def sleep(t):
            self.now += t
        with patch.object(time, "monotonic", lambda: self.now), patch.object(time, "sleep", sleep), \
             patch.object(panel, "close_town_notice", return_value=False), \
             patch.object(panel.PG, "locate", return_value=None), \
             patch.object(panel, "town_ready", side_effect=lambda _: self.now < .6 or self.now > 25), \
             patch.object(f.gate, "is_gate", return_value=False), patch.object(f.scene, "quickmenu_open", return_value=False), \
             patch.object(f, "click") as click, patch.object(f.KB, "tap") as key, \
             patch.object(f.entry_ui, "is_entry", side_effect=lambda _: click.call_count >= 2):
            self.assertTrue(panel.wait_switched(ctrl, 60, False))
            self.assertGreater(self.now, 25)
            self.assertTrue(f.open_after_switch(ctrl, verbose=False))
            self.assertEqual(click.call_count, 2)
            key.assert_not_called()

    def test_pending_same_class_move_and_account_mismatch(self):
        def rows(order):
            return [dict(page=1, row=i, name="塞特", current=i == 0,
                         signature=[6 if k == pos else 0 for k in range(20)]) for i, pos in enumerate(order)]
        state = dict(rows=rows([3, 8, 14]), current=[1, 0, "塞特"], pending=[1, 2, "塞特"],
                     used=[[1, 0, "塞特"]])
        farm.save_progress(self.path, state)
        saved = json.loads(self.path.read_text(encoding="utf8"))
        self.assertEqual(farm.restore_positions(saved, rows([14, 3, 8])), ({(1, 1, "塞特")}, True))
        self.assertEqual(farm.restore_positions(saved, rows([3, 8, 14])), ({(1, 0, "塞特")}, False))
        self.assertIsNone(farm.restore_positions(saved, rows([18, 3, 8])))

    def test_pause_real_worker_and_resume_or_stop(self):
        # 子进程只写测试文件；模拟按下 Q 后被暂停。
        for stop in (True, False):
            self.path.unlink(missing_ok=True)
            code = """import os, time, pathlib
p = pathlib.Path(os.environ['ANNA_PROGRESS'])
if os.environ['ANNA_RESUME'] == '1':
    p.write_text('resumed')
else:
    print('@anna-down 81', flush=True)
    p.write_text('started')
    time.sleep(10)
"""
            job = Job("farm", "测试", "farm_rotate.py", [])
            runner = QueueRunner([job])
            with patch("tools.ui.runner.progress_path", return_value=self.path), \
                 patch.object(Job, "command", return_value=[sys.executable, "-c", code]), \
                 patch.object(sg.KB, "up") as up:
                worker = threading.Thread(target=runner._run_queue)
                worker.start()
                try:
                    deadline = time.monotonic() + 5
                    while not self.path.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(runner.pause())
                    while not up.called and time.monotonic() < deadline:
                        time.sleep(.02)
                    up.assert_called_once_with(81)
                    self.assertEqual(self.path.read_text(), "started")
                    runner.stop() if stop else runner.resume()
                    worker.join(4)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(self.path.read_text(), "started" if stop else "resumed")
                finally:
                    runner.stop()
                    worker.join(2)

    def test_filter_failure_resume_preserves_role_refresh_claim_and_clears_on_completion(self):
        import fix_window
        rows = [dict(page=1, row=0, name="塞特", attempts=True, current=True,
                     signature=[5] * 20)]
        env = self.enterContext(patch.dict(os.environ, ANNA_PROGRESS=str(self.path), ANNA_RESUME="0"))
        self.enterContext(patch.object(sys, "argv", ["farm_rotate.py", "--characters", "1"]))
        for obj, name, value in [
            (farm.H, "find_game", Mock(hwnd=0)), (farm.KB, "set_target", None),
            (farm.bg, "ForegroundController", unittest.mock.MagicMock()),
            (fix_window, "main", None), (farm, "identify_current", (0, "塞特", rows, None)),
            (farm, "recover_scene", True), (farm, "back_to_town", True),
            (farm, "use_skills_for", ""), (farm.GF, "load_config", {"max_refresh": 5}),
            (farm.SG, "load_config", {"loop":{"attack_cycle": ["g"]}}),
            (farm.F, "enter_wavegate", True), (farm.F, "open_after_switch", True),
            (farm.gate, "is_gate", True), (farm.gate, "no_attempts_left", False),
            (farm.time, "sleep", None)]:
            self.enterContext(patch.object(obj, name, return_value=value))

        def result(*args, refresh_counter, run_no, **kwargs):
            if run_no == 1:
                refresh_counter["used"] = 4
                refresh_counter["save"]()
                farm.GS.claim_listener({"color": "blue", "reward": "测试", "qty": 1})
                return farm.F.FarmResult(entered=True, cleared=True)
            self.assertEqual(refresh_counter["used"], 4)
            if run_no == 2:
                return farm.F.FarmResult(stop_reason="filter_error")
            return farm.F.FarmResult(filter_failed=True)

        with patch.object(farm.F, "run_once", side_effect=result), patch.object(farm, "_reward_event") as replay:
            self.assertEqual(farm.main(), 1)
            state = json.loads(self.path.read_text(encoding="utf8"))
            self.assertEqual((state["completed"], state["total"], state["refresh"]), (0, 1, 4))
            self.assertEqual(state["used"], [[1, 0, "塞特"]])
            replay.reset_mock()
            env["ANNA_RESUME"] = "1"
            self.assertEqual(farm.main(), 0)
            self.assertFalse(self.path.exists())
            self.assertEqual(sum(call.kwargs.get("kind") == "claim" for call in replay.call_args_list), 1)

    def test_no_highlight_after_switch_requires_verified_reorder(self):
        def panel_rows(order):
            return [dict(page=1, row=i, current=False, name="塞特",
                         signature=[6 if k == pos else 0 for k in range(20)]) for i, pos in enumerate(order)]
        before = panel_rows([3, 8, 14])
        target = (1, 2, "塞特")
        self.assertFalse(farm.confirm_moved_role(before, panel_rows([3, 8, 14]), target))
        self.assertFalse(farm.confirm_moved_role(before, panel_rows([14, 8, 3]), target))
        self.assertFalse(farm.confirm_moved_role(before, panel_rows([14, 3, 18]), target))
        moved = panel_rows([14, 3, 8])
        self.assertTrue(farm.confirm_moved_role(before, moved, target))
        self.assertEqual(farm.align_used(moved, {target}, target, before), {(1, 0, "塞特")})

    def test_highlight_occlusion_last_row_and_ambiguity(self):
        geom = panel.PG.Geom(1, 24, 10)
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[604:639, 70:198] = (18, 50, 68)
        self.assertEqual(geom.current_row(frame), 11)
        frame[175:210, 70:310] = (30, 80, 100)
        self.assertIsNone(geom.current_row(frame))

    def test_late_town_confirmation_and_return_load(self):
        ctrl = Mock()
        frame = np.ones((720, 1280, 3), np.uint8)
        ctrl.post_screencap.return_value.wait.return_value.get.return_value = frame
        for times, states in [([0, 40.5, 46, 47], ["town", "town"]),
                              ([0, 14, 17, 18, 53, 54, 55], ["result", "other", "town", "town"])]:
            with patch("scene.where", side_effect=states), patch.object(panel, "close_town_notice", return_value=False), \
                 patch.object(time, "sleep"), patch.object(time, "monotonic", side_effect=times), \
                 patch.object(farm.gate, "click_move_to_town", return_value=True), patch.object(panel.KB, "tap") as tap:
                self.assertTrue(farm.back_to_town(ctrl, verbose=False))
                tap.assert_not_called()

    def test_return_deadlines_do_not_slide(self):
        cases = [
            ([0, 1, 44, 45], ["other", "other"], []),
            ([0, 1, 3, 8, 62, 63], ["result", "result", "other"], [True, True]),
            ([0, 1, 8, 10, 69, 70], ["result", "result", "other"], [False, True]),
            ([0, 40, 41, 50, 51], ["town", "other"], []),
        ]
        for times, states, sends in cases:
            with self.subTest(times=times), patch("scene.where", side_effect=states) as where, \
                 patch.object(panel, "close_town_notice", return_value=False), \
                 patch.object(time, "sleep"), patch.object(time, "monotonic", side_effect=times), \
                 patch.object(farm.gate, "click_move_to_town", side_effect=sends):
                self.assertFalse(farm.back_to_town(Mock(), verbose=False))
                self.assertEqual(where.call_count, len(states))

    def test_town_icons_require_all_three_and_character_hud(self):
        import scene
        f = np.zeros((720, 1280, 3), np.uint8)
        f[595:630, 1170:1205] = (200, 0, 200)
        f[640:675, 1178:1213] = (0, 85, 255)
        with patch("hud_probe.hud_present", return_value=1):
            self.assertFalse(scene.town_buttons(f))
            f[604:639, 1212:1247] = (255, 255, 0)
            self.assertTrue(scene.town_buttons(f))
        self.assertFalse(scene.town_buttons(f))

    def test_gold_particles_do_not_change_nickname(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        geom = panel.PG.Geom(1, 24, 10)
        frame[195:200, 63:85:2] = (190, 200, 220)
        with patch.object(panel, "is_blank", side_effect=lambda f, g, r: bool(r)), \
             patch.object(panel.CD, "identify_patch", return_value=("塞特", .9)):
            original = panel.scan_page(frame, geom)[0]
            frame[190:205, 100:190:4] = (12, 199, 245)
            moved = panel.scan_page(frame, geom)[0]
        self.assertEqual(original["signature"], moved["signature"])
        self.assertTrue(farm.same_nickname(original, moved))
