"""技能就绪、组间优先级和旧版连按迁移。测试不发送真实按键。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "poc"))
import skill_groups as sg
import skill_recognizer as sr
import skill_presets as presets
import hud_probe
import dungeon_farm as farm


class CastPolicy(unittest.TestCase):
    def test_training_traces(self):
        # 塞特训练场单按 A、双按 A、单按 Q 的暗/亮时间点
        for changes in [(0.043, 0.216, 0.577, 8.466),
                        (0.043, 0.216, 0.393, 8.454), (0.047, 6.013)]:
            for phase in range(0, 50, 5):
                guard = sg.CastGuard(0)
                for tick in range(phase, 9000, 50):
                    now = tick / 1000
                    bright = sum(t <= now for t in changes) % 2 == 0
                    if guard.recovered(now, bright):
                        break
                self.assertGreaterEqual(now, changes[-1])
                self.assertLess(now, changes[-1] + 0.11)

    def test_short_dark_is_not_full_cd(self):
        guard = sg.CastGuard(0)
        for t in (0.05, 0.11, 0.17):
            self.assertFalse(guard.recovered(t, False))
        for t in (0.22, 0.35, 0.8, 2, 4):
            self.assertFalse(guard.recovered(t, True))

    def test_explicit_combo_reset(self):
        bar = sg.SkillBar(None, "BEAST")
        bar.valid = True
        slot = ("bottom", 4)
        bar.slots["finish"] = slot
        guard = bar.guards[slot] = sg.CastGuard(0)
        guard.recovered(.05, False)
        self.assertFalse(guard.recovered(.46, True))
        with patch.object(sg.time, "monotonic", return_value=.55):
            bar.allow_combo_reset("finish")
        self.assertNotIn(slot, bar.guards)
        bar.guards[slot] = sg.CastGuard(.6)
        bar.allow_combo_reset("finish")
        self.assertIn(slot, bar.guards)

    def test_loading_hud_does_not_start_battle(self):
        ctrl = Mock()
        ctrl.post_screencap.return_value.wait.return_value.get.return_value = np.zeros(
            (720, 1280, 3), np.uint8)
        for method, hits in [(farm.start_battle_wait, 3), (farm._wait_buff_ready, 2)]:
            with patch.object(farm, "in_gate", side_effect=AssertionError("重复 OCR")), patch.object(
                    farm.ui_state, "detect", return_value=("world", {"town": 0})), patch.object(
                    farm, "hud_present", return_value=.21), patch.object(
                    farm, "hp_ratio", side_effect=[0, 0] + [1] * hits) as hp, patch.object(
                    farm.time, "monotonic", return_value=1), patch.object(
                    farm.time, "sleep") as sleep:
                self.assertTrue(method(ctrl, verbose=False))
                self.assertEqual(hp.call_count, hits + 2)
                waits = [c.args[0] for c in sleep.call_args_list if c.args[0] >= 1]
                self.assertEqual(waits, [4.0] if hits == 3 else [])

    def test_condition_recheck_after_cast(self):
        cfg = {"restore": {"steps": ["A"]},
               "triggers": [{"group": "restore", "when": "mana_below", "threshold": .5,
                             "cooldown": 12}] * 2}
        runner = sg.GroupRunner(None, cfg)
        with patch.object(hud_probe, "hp_ratio", return_value=1), patch.object(
                hud_probe, "hud_present", return_value=.4), patch.object(
                hud_probe, "mana_ratio", side_effect=lambda f: f):
            self.assertEqual(len(list(runner.matching_rules(.2, lambda: .8))), 1)
            self.assertFalse(runner.ready_triggers(.8))

    def test_training_refuses_town(self):
        import farm_rotate as fr
        import scene
        fg = Mock()
        with patch.object(fr, "use_skills_for", return_value="塞特.json"), patch.object(
                sg, "load_config", return_value={"loop": {"attack_cycle": ["g"]}}), patch.object(
                scene, "town_title_text", return_value=["城镇"]), patch.object(sg.KB, "tap") as tap:
            self.assertEqual(fr.training(fg, "塞特", 1), 1)
            tap.assert_not_called()

    def test_legacy_migration(self):
        old = {"_casts": {"foo": 2}, "first": {"steps": ["foo", {"key": "foo", "casts": 7}]},
               "second": {"steps": [{"key": "foo", "dir": "UP"}]}}
        cfg = presets.unpack(old)
        self.assertNotIn("_casts", cfg)
        self.assertEqual([presets.casts(st) for st in cfg["first"]["steps"]], [2, 7])
        self.assertEqual(cfg["second"]["steps"], [{"key":"foo", "casts":2, "dir":"UP"}])
        self.assertIn("_casts", old)

    def test_cached_identity_and_brightness(self):
        f = np.ones((720, 1280, 3), np.uint8)
        bar = sg.SkillBar(lambda: f, "BEAST")
        results = {"top": [{"name": "foo", "col": 1, "score": .56}],
                   "bottom": [{"name": "foo", "col": 1, "score": .93}]}
        levels = {"top": [100, 100], "bottom": [100, 100]}
        with patch.object(hud_probe, "hud_present", return_value=.4), patch.object(
                sr, "recognize_bar", return_value=results) as scan, patch.object(
                sr, "measure_baseline", return_value=levels), patch.object(sr, "slot_key", return_value="A"):
            self.assertEqual(bar.resolve("foo", True), "A")
            self.assertEqual(bar.slots["foo"], ("bottom", 1))
            levels["bottom"][1] = 25
            bar.sample_at = 0
            self.assertIsNone(bar.resolve("foo", True))
            levels["bottom"][1] = 100
            bar.sample_at = 0
            self.assertEqual(bar.resolve("foo", True), "A")
            scan.assert_called_once()

    def test_partial_ready_and_atomic_casts(self):
        cfg = {"_class_code": "BEAST", "loop":{"priority":{"enabled":True,"group":"foo","mode":"ready"}},
               "foo":{"steps":[{"key":"dark"}, {"key":"lit","casts":10}, {"key":"lit"}]}}
        runner = sg.GroupRunner(None, cfg, skillbar_provider=Mock())
        runner.bar.valid = True
        runner.bar.slots = {"lit": ("top",0)}
        runner.bar.wait = Mock()
        def resolve(key, ready):
            return "Q" if key == "lit" and not runner.bar.guards else None
        runner.bar.resolve = resolve
        with patch.object(sg.KB, "tap", return_value=True) as tap:
            self.assertEqual(runner.run_priority(), 10)
            self.assertTrue(runner.priority_due())
            self.assertEqual(runner.run_priority(), 0)
            self.assertEqual(tap.call_count, 10)
            cfg["loop"]["priority"]["mode"] = "timer"
            self.assertFalse(runner.priority_due())

    def test_trigger_zero_and_no_key(self):
        with patch.object(hud_probe,"mana_ratio",return_value=.2):
            self.assertFalse(hud_probe.evaluate({"when":"mana_below","threshold":0},None))
        rule = {"group":"restore","cooldown":5}
        runner = sg.GroupRunner(None, {"restore":{"steps":["Q"]}})
        with patch.object(sg.KB,"tap",return_value=False), patch.object(sg.time,"sleep"):
            self.assertEqual(runner.run_triggered(rule), 0)
            self.assertFalse(runner.sent)

    def test_fight_priority_only_between_groups(self):
        ctrl = Mock()
        frame = object()
        ctrl.post_screencap.return_value.wait.return_value.get.return_value = frame
        runner = sg.GroupRunner(None, {
            "loop":{"attack_cycle":["one","two"],"stuck":{"enabled":False},
                    "priority":{"group":"high","mode":"ready","enabled":True}},
            "high":{"steps":["E"]},"one":{"steps":["A","Q"]},"two":{"steps":["D"]},
            "move1":{"steps":["C"]}})
        keys = []
        def send(k):
            keys.append(k)
            return True
        with patch.object(farm.gate,"is_gate",side_effect=lambda f: "D" in keys), patch.object(
                farm.dungeon_death,"is_dead",return_value=False), patch.object(
                farm, "sample",return_value=[]), patch.object(farm,"detect_advance_multi",
                return_value=Mock(side=None)), patch.object(sg.KB,"tap",side_effect=send), patch.object(
                sg.time,"sleep"):
            result = farm.fight(ctrl,max_seconds=1,verbose=False,runner=runner)
        self.assertTrue(result.cleared)
        self.assertEqual(keys, ["E","A","Q","E","D"])
