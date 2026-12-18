"""波动门选图和轮换的无输入回归测试。"""
from io import StringIO
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import dungeon_gate as gate
import farm_rotate as rotate
import gate_filter as gf
import gate_scan as gs
import skill_groups as sg
from tools.ui.runner import Job, QueueRunner


class TownNoticeTests(unittest.TestCase):
    def test_requires_both_notice_title_and_aligned_confirmation(self):
        import cv2
        import numpy as np
        import panel_reader as reader
        import task_common as tasks

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[517:548, 603:753] = tasks.tpl("town_notice_ok.png")
        self.assertIsNone(reader.town_notice_button(frame))
        frame[52:96, 599:754] = tasks.tpl("town_notice_title.png")
        self.assertEqual(reader.town_notice_button(frame), (678, 532))
        self.assertEqual(reader.town_notice_button(cv2.resize(frame, (2560, 1440))), (678, 532))
        frame[517:548] = 0
        self.assertIsNone(reader.town_notice_button(frame))
        frame[:] = 0
        frame[164:231, 679:877] = tasks.tpl("town_snow_title.png")
        self.assertIsNone(reader.town_notice_button(frame))
        frame[468:499, 603:753] = tasks.tpl("town_notice_ok.png")
        self.assertEqual(reader.town_notice_button(frame), (678, 483))


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.ctrl = Mock()
        self.nodes = []
        self.read = []
        self.clicks = []
        self.selected = None
        self.enterContext(patch.object(gs, "click_node", side_effect=self.click))
        self.enterContext(patch.object(gs, "grab", return_value=object()))
        self.enterContext(patch.object(gs, "normalize", side_effect=lambda f: f))
        self.enterContext(patch.object(gs, "is_gate", return_value=True))
        self.enterContext(patch.object(gs, "find_nodes", side_effect=lambda f: self.snapshot()["nodes"]))
        self.enterContext(patch.object(gs, "locate_reward_panel", return_value=None))
        self.enterContext(patch.object(gs, "_node_reward_names", side_effect=self.names))
        self.enterContext(patch.object(gs, "click_refresh", side_effect=AssertionError("不应刷新")))

    def snapshot(self, *args, **kw):
        return dict(ok=True, nodes=[dict(x=100*i, y=50, color=color, selected=self.selected == i,
                                         rewards=[], rewards_known=False)
                                    for i, (color, _) in enumerate(self.nodes)])

    def click(self, ctrl, node, **kw):
        self.selected = node["x"]//100
        self.clicks.append(self.selected)

    def names(self, frame, geom, color):
        self.assertEqual(self.nodes[self.selected][0], color)
        self.read.append(self.selected)
        return [self.nodes[self.selected][1]]

    def run_gate(self, cfg, counter=None):
        return gf.filter_gate(self.ctrl, cfg, verbose=False, scan_fn=self.snapshot, counter=counter)

    def test_skip_disabled_and_stop_at_first_choice(self):
        self.nodes = [("blue","B"), ("green","G"), ("red","强化槽类型变更工具"), ("red","R")]
        self.selected = 0
        cfg = dict(accept_colors=["green","red"], reject_rewards=["强化槽类型变更工具"],
                   rewards_by_color={"red":["强化槽类型变更工具","R"],"green":["G"]})
        ok, chosen, _ = self.run_gate(cfg)
        self.assertTrue(ok)
        self.assertEqual(chosen["x"], 200)
        self.assertEqual(self.read, [2])
        self.assertEqual(self.clicks, [2])

    def test_read_selected_without_click_and_return_to_best(self):
        self.nodes = [("green","second"), ("green","third"), ("blue","first")]
        self.selected = 0
        ok, chosen, _ = self.run_gate(dict(accept_rewards=["first","second","third"],
                                           reward_priority=["first","second","third"]))
        self.assertTrue(ok)
        self.assertEqual(chosen["x"], 0)
        self.assertEqual(self.read, [0,1])
        self.assertEqual(self.clicks, [1,0])

    def test_fallback_reuses_reads_and_ignores_checkboxes(self):
        self.nodes = [("blue","B"), ("green","A"), ("green","C")]
        cfg = dict(accept_colors=["green"], rewards_by_color={"green":["Z"]},
                   order_by_color={"green":["A","C","Z"]}, max_refresh=0)
        counter = {"used":0}
        self.assertTrue(self.run_gate(cfg,counter)[2]["exhausted"])
        self.assertEqual(self.read, [1,2])
        ok, chosen, _ = self.run_gate(gf.fallback_config(cfg),counter)
        self.assertTrue(ok)
        self.assertEqual(chosen["x"],100)
        self.assertEqual(self.read, [1,2])
        self.assertNotIn("last_scan",counter)
        self.assertIsNone(gf.fallback_config({"burn_mode":"quick"}))

    def test_fallback_when_both_colors_disabled(self):
        self.nodes = [("blue","B"), ("green","A"), ("green","C")]
        cfg = dict(accept_colors=[], order_by_color={"green":["C","A"]}, max_refresh=0)
        self.assertTrue(self.run_gate(cfg)[2]["exhausted"])
        self.assertEqual(self.clicks, [])
        ok, chosen, _ = self.run_gate(gf.fallback_config(cfg))
        self.assertTrue(ok)
        self.assertEqual(chosen["x"],200)
        self.assertEqual(self.read,[1,2])

    def test_no_chest_does_not_trigger_sweep(self):
        with patch.object(gate, "_claim_screen", return_value=True), patch.object(
                gate.gate_claimable, "claim_btn_state", return_value={"bright":0, "claimable":False}), patch.object(
                gate.gate_claimable, "find_claimable", return_value=None) as sweep:
            gate.claim_pending(self.ctrl, verbose=False)
            sweep.assert_not_called()
            gate.claim_pending(self.ctrl, verbose=False, recover=True)
            sweep.assert_called_once()


class RotationTests(unittest.TestCase):
    def test_matching_first_portrait_is_not_a_page_match(self):
        import panel_reader as reader
        import numpy as np
        geom = Mock()
        geom.portrait.side_effect = lambda frame, row, pad: frame[row]
        rng = np.random.default_rng(3)
        before, after = rng.integers(100, 255, (2, 12, 15, 15, 3), dtype=np.uint8)
        after[0] = before[0]
        self.assertFalse(reader.same_page(before, after, geom))
        after[1:] = before[1:]
        self.assertTrue(reader.same_page(before, after, geom))

    def test_switch_moves_to_front_without_reusing_previous_slots(self):
        names = ["塞特","莫娅","莫娅","缇娜","塞特"] + ["白"]*7 + ["缇娜"]
        def panel():
            return [dict(name=name, page=i//12+1, row=i%12, current=i==0, attempts=True)
                    for i, name in enumerate(names)]
        used = {(1,0,"塞特")}
        for index in (3, 4, 12):
            row = rotate.next_role(panel(), used, ["塞特","缇娜"], [], 2)
            self.assertEqual((row["page"]-1)*12+row["row"], index)
            current = (row["page"], row["row"], row["name"])
            used.add(current)
            names.insert(0, names.pop(index))
            used = rotate.align_used(panel(), used, current)
        self.assertEqual(len(used), 4)
        self.assertIsNone(rotate.next_role(panel(), used, ["塞特","缇娜"], [], 0))

    def test_order_and_cap(self):
        names = ["缇娜"]*5 + ["塞特"]*5 + ["白","白","露娜","露娜","银河","银河"]
        rows = [dict(name=n, page=1+i//12, row=i%12, current=i==0, attempts=True) for i,n in enumerate(names)]
        rows[1]["blocked"] = "red"
        rows[2]["attempts"] = False
        used = {(1,0,"缇娜")}
        got = []
        while (row := rotate.next_role(rows, used, [], [], 2)):
            used.add((row["page"], row["row"], row["name"]))
            got.append(row["name"])
        self.assertEqual(got, ["缇娜","塞特","塞特","白","白","露娜","露娜","银河","银河"])
        self.assertIn((1,3,"缇娜"),used)
        self.assertEqual(rotate.next_role(rows, used, [], [], 0)["row"],4)

    def test_long_press_and_repeat(self):
        runner = sg.GroupRunner(None, {"g":{"steps":[{"key":"A","hold_seconds":.5,"casts":2}]}})
        with patch.object(sg.KB,"down",return_value=True) as down, patch.object(
                sg.KB,"up",return_value=True) as up, patch.object(sg.time,"sleep") as wait:
            self.assertEqual(runner.run("g"),2)
            self.assertEqual((down.call_count,up.call_count),(2,2))
            self.assertEqual([c.args[0] for c in wait.call_args_list].count(.5),2)
            with patch.object(sg.time,"sleep",side_effect=RuntimeError):
                self.assertRaises(RuntimeError,runner.run,"g")
            self.assertEqual(up.call_count,3)

    def test_forced_stop_releases_only_held_keys(self):
        job = Job("farm","训练场","farm_rotate.py",[])
        runner = QueueRunner([job])
        proc = Mock(returncode=1)
        proc.stdout = StringIO("@anna-down 65\n@anna-up 65\n@anna-down 81\n")
        with patch.object(job,"command",return_value=["python"]), patch(
                "tools.ui.runner.subprocess.Popen",return_value=proc), patch.object(sg.KB,"up") as up:
            runner._run_one(job)
            up.assert_called_once_with(81)
