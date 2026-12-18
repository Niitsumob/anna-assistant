"""波动门刷新上限和切号位置回放，全部拦截输入。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import farm_rotate as rotate
import gate_scan as gs
import gate_filter as gf


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.ui = Mock()
        self.enterContext(patch.object(gs, "_ui_coords", return_value=self.ui))
        self.enterContext(patch.object(gs.time, "sleep"))
        self.enterContext(patch.object(gs, "locate_refresh", return_value=(746, 511)))
        self.enterContext(patch.object(gs, "find_nodes", side_effect=lambda f: [1]*6 if f == "map" else []))
        self.enterContext(patch.object(gs, "refresh_anchor", side_effect=lambda f: (583, 380) if f == "dialog" else None))
        self.grab = self.enterContext(patch.object(gs, "grab", return_value="dialog"))
        self.read = self.enterContext(patch.object(gs, "read_refresh_count", return_value=10))

    def clicks(self):
        return [call.args[1] for call in self.ui.click.call_args_list]

    def test_restart_limit_cancels_and_preserves_fallback(self):
        self.grab.side_effect = ["map", "dialog", "dialog", "dialog", "map", "map"]
        counter = {"used": 0}
        scan = Mock(return_value={"ok": True, "nodes": [gf._node(1, 2, "blue")]})
        ok, _, info = gf.filter_gate(None, {"max_refresh": 10, "accept_colors": ["red"]},
                                     scan_fn=scan, counter=counter, verbose=False)
        self.assertFalse(ok)
        self.assertTrue(info["exhausted"])
        self.assertEqual(counter["used"], 10)
        self.assertIn("last_scan", counter)
        self.assertEqual(self.clicks(), [(746, 511), (693, 380)])

    def test_restart_one_left_waits_for_map_and_does_not_reconfirm(self):
        self.read.return_value = 9
        self.grab.side_effect = ["map", "dialog", "dialog", None, "dialog", "map", "empty", "map", "map"]
        counter = {"used": 0}
        batch = {"ok": True, "nodes": [gf._node(1, 2, "blue")]}
        scan = Mock(side_effect=[batch, {"ok": False, "nodes": []}, batch])
        _, _, info = gf.filter_gate(None, {"max_refresh": 10, "accept_colors": ["red"]},
                                    scan_fn=scan, counter=counter, verbose=False)
        self.assertTrue(info["exhausted"])
        self.assertEqual(counter["used"], 10)
        self.assertEqual(self.clicks(), [(746, 511), (583, 380)])

    def test_timeout_no_second_click(self):
        self.read.return_value = 4
        self.assertEqual(gs.refresh_once(None, 10, frame="map")[0], "error")
        self.assertEqual(self.clicks(), [(746, 511), (583, 380)])

    def test_unreadable_or_changing_no_confirmation(self):
        self.read.return_value = None
        self.assertEqual(gs.refresh_once(None, 10, frame="map")[0], "error")
        self.read.side_effect = [3, 4]
        self.assertEqual(gs.refresh_once(None, 10, frame="map")[0], "error")
        self.assertEqual(self.clicks(), [(746, 511)] * 2)

    def test_stale_counter_never_resets(self):
        self.read.return_value = 0
        self.grab.side_effect = ["dialog", "dialog", "map", "map"]
        self.assertEqual(gs.refresh_once(None, 10, used=5, frame="map")[:2], ("error", 5))
        self.assertEqual(self.clicks(), [(746, 511), (693, 380)])

    def test_no_dialog_for_zero_budget(self):
        self.assertEqual(gs.refresh_once(None, 0)[0], "limit")
        self.assertFalse(self.clicks())
        self.grab.assert_not_called()


class CountTests(unittest.TestCase):
    def test_digit_width_and_agreement(self):
        f = np.zeros((720, 1280, 3), np.uint8)
        f[342:350, 517:521] = 240
        f[342:350, 523:527] = 240
        for first, second, expected in [
                ("刷新次数10", "刷新次数10", 10), ("刷新次数0", "刷新次数0", None),
                ("刷新次数10", "刷新次数11", None), ("费用10", "费用10", None)]:
            engine = Mock(side_effect=[([[s, 0.99]], None) for s in (first, second)])
            with patch.object(gs, "_ocr", return_value=engine):
                self.assertEqual(gs.read_refresh_count(f, (583, 380)), expected)


class AlignmentTests(unittest.TestCase):
    def test_pinned_rows_and_duplicate_classes(self):
        def panel(names, active):
            return [dict(page=i//12+1, row=i%12, current=i==active, name=n)
                    for i,n in enumerate(names)]
        names = ["白"]*5 + ["塞特", "缇娜", "露娜"] + ["白"]*4 + ["缇娜"]
        before = panel(names, 5)
        current = (2, 0, "缇娜")
        used = {(1, 5, "塞特"), (1, 6, "缇娜"), current}
        names.insert(5, names.pop(12))
        after = panel(names, 5)
        self.assertEqual(rotate.align_used(after, used, current, before),
                         {(1, 6, "塞特"), (1, 7, "缇娜"), (1, 5, "缇娜")})
        after[8]["name"] = "其他"
        self.assertIsNone(rotate.align_used(after, used, current, before))
        self.assertIsNone(rotate.align_used(after[:-1], used, current, before))
        after[8]["name"] = "露娜"
        after[4]["current"] = True
        self.assertIsNone(rotate.align_used(after, used, current, before))
