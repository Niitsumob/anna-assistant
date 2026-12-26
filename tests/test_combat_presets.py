import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna.combat import presets as P  # noqa: E402
from anna.vision.skills import COMMON  # noqa: E402

POTION = next(iter(COMMON))


def new_file():
    """新格式的文件：有速度档，调度按副本存。"""
    return {
        "_skill_schema": 1,
        "_seconds": [0.2, 0.3, 0.5, 0.8, 1.2],
        "_speeds": {"斩": 2, "突": 4},
        "连招": {"steps": [{"key": "斩"}, {"key": "突", "dir": "DOWN"}], "cooldown": 8},
        "位移": {"steps": [{"key": "闪"}], "hold_dir": True},
        "open_buff": {"steps": [{"key": "变身"}]},
        "_profiles": {
            "wavegate": {"loop": {"attack_cycle": ["连招"], "move_cycle": ["位移"], "group_gap": 0.2},
                         "triggers": [{"when": "hp_below", "value": 0.5, "group": "位移"}],
                         "opening": {"enabled": True, "group": "连招"}},
            "daily": {"loop": {"attack_cycle": ["位移", "连招"]}, "triggers": [], "opening": {"enabled": False}},
        },
    }


def old_file():
    """老格式：每组自己的间隔，调度在最外层。"""
    return {
        "连招": {"keys": ["A", {"key": "S", "after": 0.3}], "gap": 0.2},
        "位移": {"steps": [{"key": "D", "dir": "LEFT"}], "gap": 0.5},
        "loop": {"attack_cycle": ["连招"]},
        "triggers": [{"when": "mana_below", "value": 0.3, "group": "位移"}],
    }


class Constants(unittest.TestCase):
    def test_values(self):
        self.assertEqual((P.SCHEMA, P.MAX_CASTS, P.SPEEDS, P.DEFAULT), (1, 99, (0.2, 0.3, 0.5, 0.8, 1.2), 1))
        self.assertEqual(P.RESERVED, {"loop", "triggers", "open_buff", "form"})


class PotionSteps(unittest.TestCase):
    """喝药改由设置里的开关管，以前编进预设的读的时候去掉。"""

    RED, GOLD = "药水·紫色胶囊", "药水·金色 140041"

    def test_only_the_potion_goes(self):
        data = new_file()
        data["回蓝"] = {"steps": [self.RED, {"key": "回蓝技能"}, {"key": self.GOLD, "casts": 2}]}
        data["_profiles"]["wavegate"]["triggers"].append({"when": "mana_or_hp_below", "group": "回蓝"})
        cfg = P.unpack(data)
        self.assertEqual(cfg["回蓝"]["steps"], [{"key": "回蓝技能"}])
        self.assertEqual([rule["group"] for rule in cfg["triggers"]], ["位移", "回蓝"])

    def test_groups_left_empty_disappear_everywhere(self):
        data = new_file()
        data["药"] = {"steps": [{"key": self.RED}]}
        data["_speeds"][self.RED] = 3
        plan, daily = data["_profiles"]["wavegate"], data["_profiles"]["daily"]
        plan["loop"].update(attack_cycle=["连招", "药"], priority={"enabled": True, "group": "药"})
        plan["triggers"] = [{"when": "hp_below", "group": "药"}, "写坏了", {"when": "hp_below", "group": "位移"}]
        plan["opening"] = {"enabled": True, "group": "药"}
        daily["loop"]["attack_cycle"] = ["药", "位移"]
        daily["opening"] = {"enabled": True, "group": "药"}
        before = copy.deepcopy(data)
        cfg = P.unpack(data)
        self.assertEqual(data, before)
        self.assertNotIn("药", cfg)
        self.assertEqual((cfg["loop"]["attack_cycle"], "priority" in cfg["loop"], cfg["triggers"]), (["连招"], False, ["写坏了", {"when": "hp_below", "group": "位移"}]))
        self.assertEqual((cfg["open_buff"]["enabled"], "group" in cfg["open_buff"], cfg["_speeds"]), (False, False, {"斩": 2, "突": 4}))
        self.assertEqual((cfg["_profiles"]["daily"]["loop"]["attack_cycle"], cfg["_profiles"]["daily"]["opening"]), (["位移"], {"enabled": False}))
        self.assertNotIn(self.RED, str(P.pack(cfg)))

    def test_old_style_and_opening(self):
        data = {**old_file(), "药": {"keys": [self.GOLD]}, "open_buff": {"enabled": True, "steps": [self.GOLD]}}
        cfg = P.unpack(data)
        self.assertEqual(("药" in cfg, cfg["open_buff"]), (False, {"enabled": True, "steps": []}))

    def test_what_was_used(self):
        data = {"药": {"keys": [self.GOLD, "A"]}, "甲": {"steps": [{"key": self.RED}, {"key": self.GOLD}, 3]}, "_speeds": {"药水·绿色 140102": 1}, "乙": "文字", "丙": {"steps": None}}
        self.assertEqual(P.potions_in(data), [self.GOLD, self.RED])
        self.assertEqual((P.potions_in(None), P.potions_in([1])), ([], []))


class Directions(unittest.TestCase):
    def test_left_and_right_are_removed(self):
        data = {"a": {"steps": [{"key": "x", "dir": "LEFT"}, {"key": "y", "dir": "UP"}, "z"]},
                "b": {"keys": [{"key": "x", "dir": "RIGHT"}, {"key": "y", "dir": "DOWN"}]}}
        self.assertTrue(P.strip_horizontal(data))
        self.assertEqual(data, {"a": {"steps": [{"key": "x"}, {"key": "y", "dir": "UP"}, "z"]},
                                "b": {"keys": [{"key": "x"}, {"key": "y", "dir": "DOWN"}]}})

    def test_nothing_to_remove(self):
        data = {"a": {"steps": [{"key": "x", "dir": "UP"}]}, "_seconds": [1, 2], "loop": {"attack_cycle": ["a"]},
                "b": {"steps": "乱写"}, "c": "文字"}
        before = copy.deepcopy(data)
        self.assertFalse(P.strip_horizontal(data))
        self.assertEqual(data, before)

    def test_only_one_of_the_two_lists_needs_it(self):
        self.assertTrue(P.strip_horizontal({"a": {"keys": [{"key": "x", "dir": "LEFT"}]}}))
        self.assertTrue(P.strip_horizontal({"a": {"steps": [{"key": "x", "dir": "RIGHT"}]}}))


class Unpack(unittest.TestCase):
    def test_wavegate_schedule_comes_to_the_top(self):
        data = new_file()
        cfg = P.unpack(data)
        self.assertEqual(cfg["loop"], {"attack_cycle": ["连招"], "move_cycle": ["位移"], "group_gap": 0.2})
        self.assertEqual(cfg["triggers"], [{"when": "hp_below", "value": 0.5, "group": "位移"}])
        self.assertEqual(cfg["open_buff"], {"steps": [{"key": "变身"}], "enabled": True, "group": "连招"})
        self.assertEqual(list(cfg["_profiles"]), ["daily"])                   # 别的副本原样留着
        self.assertEqual(cfg["连招"], data["连招"])
        self.assertEqual(data, new_file())                                    # 不改传进来的

    def test_other_dungeon(self):
        cfg = P.unpack(new_file(), "daily")
        self.assertEqual(cfg["loop"], {"attack_cycle": ["位移", "连招"]})
        self.assertEqual(cfg["triggers"], [])
        self.assertEqual(cfg["open_buff"], {"steps": [{"key": "变身"}], "enabled": False})   # 开局组的步骤是共用的
        self.assertEqual(list(cfg["_profiles"]), ["wavegate"])

    def test_dungeon_without_a_schedule_yet(self):
        cfg = P.unpack(new_file(), "新副本")
        self.assertEqual((cfg["loop"], cfg["triggers"]), ({}, []))
        self.assertEqual(cfg["open_buff"], {"steps": [{"key": "变身"}], "enabled": False})
        self.assertEqual(sorted(cfg["_profiles"]), ["daily", "wavegate"])

    def test_old_file_is_the_wavegate_schedule(self):
        cfg = P.unpack(old_file())
        self.assertEqual(cfg["loop"], {"attack_cycle": ["连招"]})
        self.assertEqual(cfg["triggers"], old_file()["triggers"])
        self.assertEqual(cfg["_profiles"], {})
        self.assertNotIn("open_buff", cfg)
        self.assertNotIn("_skill_schema", cfg)                                # 只是读，不顺手改成新格式
        self.assertEqual(cfg["位移"]["steps"], [{"key": "D"}])                 # 左右方向去掉了

    def test_other_dungeon_on_an_old_file(self):
        cfg = P.unpack(old_file(), "daily")
        self.assertEqual((cfg["loop"], cfg["triggers"]), ({}, []))
        self.assertEqual(cfg["_profiles"]["wavegate"]["loop"], {"attack_cycle": ["连招"]})   # 原有的调度归到波动门
        self.assertEqual(cfg["_skill_schema"], 1)
        self.assertEqual(cfg["open_buff"], {"enabled": False})

    def test_wavegate_missing_from_a_new_file_keeps_the_top_level(self):
        data = new_file()
        del data["_profiles"]["wavegate"]
        data["loop"] = {"attack_cycle": ["位移"]}
        cfg = P.unpack(data)
        self.assertEqual(cfg["loop"], {"attack_cycle": ["位移"]})
        self.assertEqual(cfg["open_buff"], {"steps": [{"key": "变身"}]})

    def test_opening_replaces_what_the_file_had_at_the_top(self):
        data = new_file()
        data["open_buff"] = {"enabled": True, "group": "位移"}
        data["_profiles"]["wavegate"]["opening"] = {"enabled": False}
        self.assertEqual(P.unpack(data)["open_buff"], {"enabled": False})
        del data["_profiles"]["wavegate"]["opening"]
        self.assertEqual(P.unpack(data)["open_buff"], {"enabled": False})
        data["_profiles"]["wavegate"]["opening"] = {}
        self.assertEqual(P.unpack(data)["open_buff"], {})                     # 最外层原有的开关和组名都不算数
        self.assertNotIn("open_buff", P.unpack({key: value for key, value in data.items() if key != "open_buff"}))

    def test_missing_parts_of_a_profile(self):
        data = new_file()
        data["_profiles"]["wavegate"] = {}
        data["loop"], data["triggers"] = {"attack_cycle": ["位移"]}, [{"group": "位移"}]
        cfg = P.unpack(data)
        self.assertEqual((cfg["loop"], cfg["triggers"]), ({}, []))            # 最外层残留的调度不算数

    def test_shared_cast_counts_are_spread_over_the_steps(self):
        data = {"_casts": {"A": 3, "S": 2},
                "连招": {"keys": ["A", {"key": "S"}, {"key": "A", "casts": 5}, {"key": "D"}]},
                "别的": {"steps": [{"key": "A"}], "keys": ["S"]}, "乱写": {"steps": "x"}, "_备注": {"steps": ["A"]},
                "字": "A"}
        cfg = P.unpack(data)
        self.assertEqual(cfg["连招"], {"steps": [{"key": "A", "casts": 3}, {"key": "S", "casts": 2},
                                              {"key": "A", "casts": 5}, {"key": "D"}]})
        self.assertEqual(cfg["别的"], {"steps": [{"key": "A", "casts": 3}]})     # 两种写法都有时以 steps 为准
        self.assertEqual(cfg["乱写"], {"steps": "x"})
        self.assertEqual(cfg["_备注"], {"steps": ["A"]})                       # 下划线开头的不是组
        self.assertNotIn("_casts", cfg)

    def test_no_shared_casts_leaves_string_steps_alone(self):
        cfg = P.unpack(old_file())
        self.assertEqual(cfg["连招"]["keys"], ["A", {"key": "S", "after": 0.3}])
        self.assertNotIn("steps", cfg["连招"])


class Pack(unittest.TestCase):
    def test_schedule_goes_under_the_dungeon(self):
        cfg = P.unpack(new_file())
        cfg["_class_code"] = "STRIKER"
        data = P.pack(cfg)
        self.assertEqual(data, new_file())
        self.assertIn("_class_code", cfg)                                     # 不改传进来的

    def test_round_trip_for_another_dungeon(self):
        self.assertEqual(P.pack(P.unpack(new_file(), "daily"), "daily"), new_file())

    def test_packing_an_old_file(self):
        data = P.pack(old_file())
        self.assertEqual(data["_skill_schema"], 1)
        self.assertEqual(data["_profiles"], {"wavegate": {"loop": {"attack_cycle": ["连招"]},
                                                          "triggers": old_file()["triggers"], "opening": {}}})
        self.assertNotIn("loop", data)
        self.assertNotIn("triggers", data)
        self.assertEqual(data["位移"]["steps"], [{"key": "D"}])

    def test_opening_that_only_names_a_group_leaves_no_open_buff(self):
        data = P.pack({"a": {"steps": []}, "open_buff": {"enabled": True, "group": "a"}})
        self.assertNotIn("open_buff", data)
        self.assertEqual(data["_profiles"]["wavegate"]["opening"], {"enabled": True, "group": "a"})

    def test_empty_schedule(self):
        self.assertEqual(P.pack({"a": {"steps": []}}, "daily"),
                         {"a": {"steps": []}, "_skill_schema": 1,
                          "_profiles": {"daily": {"loop": {}, "triggers": [], "opening": {}}}})


class Delays(unittest.TestCase):
    def setUp(self):
        self.cfg = {"_seconds": [0.21, 0.31, 0.51, 0.81, 1.21], "_speeds": {"斩": 3},
                    "_custom_delays": {"旧": 0.66}}

    def test_speed_tier(self):
        self.assertEqual(P.speed_index(self.cfg, "斩"), 3)
        self.assertEqual(P.speed_index(self.cfg, "没分档"), 1)
        self.assertEqual(P.speed_index(self.cfg, POTION), 0)
        self.assertEqual(P.speed_index({}, "斩"), 1)

    def test_common_items_ignore_their_tier(self):
        self.cfg["_speeds"][POTION] = 4
        self.assertEqual(P.speed_index(self.cfg, POTION), 0)
        self.assertEqual(P.delay(self.cfg, {"key": POTION, "_legacy_delay": 0.9}), 0.21)

    def test_delay_from_the_tier(self):
        self.assertEqual(P.delay(self.cfg, {"key": "斩"}), 0.81)
        self.assertEqual(P.delay(self.cfg, {"key": "没分档"}), 0.31)
        self.assertEqual(P.delay({}, {"key": "没分档"}), 0.3)                  # 文件里没写就用默认的五档
        self.assertEqual(P.delay({}, {"key": POTION}), 0.2)

    def test_leftovers_from_old_files_come_first(self):
        self.assertEqual(P.delay(self.cfg, {"key": "旧"}), 0.66)
        self.assertEqual(P.delay(self.cfg, {"key": "旧", "_legacy_delay": 0.44}), 0.44)
        self.assertEqual(P.delay(self.cfg, {"key": "斩", "_legacy_delay": 0.44}), 0.44)

    def test_casts(self):
        for value, expected in ((1, 1), (2, 2), (99, 99), (100, 1), (0, 1), (-3, 1), ("3", 1), (2.0, 1), (True, 1), (None, 1)):
            self.assertEqual(P.casts({"key": "斩", "casts": value}), expected, value)
            self.assertIs(type(P.casts({"key": "斩", "casts": value})), int, value)
        self.assertEqual(P.casts({"key": "斩"}), 1)

    def test_hold_seconds(self):
        for value, expected in ((0.1, 0.1), (1.5, 1.5), (10, 10), (3, 3), (0.09, 0), (10.01, 0), (0, 0), ("1", 0),
                                (True, 0), (None, 0), (-1, 0)):
            self.assertEqual(P.hold_seconds({"key": "斩", "hold_seconds": value}), expected, value)
        self.assertEqual(P.hold_seconds({"key": "斩"}), 0)


class Migrate(unittest.TestCase):
    def test_new_file_is_left_alone(self):
        cfg = P.unpack(new_file())
        before = copy.deepcopy(cfg)
        P.migrate(cfg, ["连招", "位移"])
        self.assertEqual(cfg, before)

    def test_gap_becomes_a_tier(self):
        cfg = {"a": {"keys": ["A", {"key": "S"}], "gap": 0.5}, "b": {"steps": [{"key": "D"}], "gap": 0.2}}
        P.migrate(cfg, ["a", "b"])
        self.assertEqual(cfg["_seconds"], [0.2, 0.3, 0.5, 0.8, 1.2])
        self.assertEqual(cfg["_speeds"], {"A": 2, "S": 2, "D": 0})
        self.assertEqual(cfg["a"], {"steps": [{"key": "A"}, {"key": "S"}], "gap": 0.5})
        self.assertNotIn("_custom_delays", cfg)

    def test_after_is_added_to_the_gap(self):
        cfg = {"a": {"steps": [{"key": "A", "after": 0.3}, {"key": "S", "after": 0.01}, {"key": "D", "after": 0}], "gap": 0.2}}
        P.migrate(cfg, ["a"])
        self.assertEqual(cfg["_speeds"], {"A": 2, "D": 0})                    # 0.2+0.3=0.5；没有 after 的就是 0.2
        self.assertEqual(cfg["_custom_delays"], {"S": 0.23})                  # after 太小时按 0.03 算
        self.assertEqual(cfg["a"]["steps"], [{"key": "A"}, {"key": "S"}, {"key": "D"}])

    def test_gap_defaults_and_floor(self):
        cfg = {"a": {"steps": [{"key": "A"}]}, "b": {"steps": [{"key": "S"}], "gap": 0.01},
               "c": {"steps": [{"key": "D"}], "gap": "0.8"}}
        P.migrate(cfg, ["a", "b", "c"])
        self.assertEqual(cfg["_custom_delays"], {"A": 0.16, "S": 0.03})
        self.assertEqual(cfg["_speeds"], {"D": 3})

    def test_same_skill_with_different_waits_keeps_them_per_step(self):
        cfg = {"a": {"steps": [{"key": "A"}], "gap": 0.2}, "b": {"steps": [{"key": "A"}, {"key": "S"}], "gap": 0.5}}
        P.migrate(cfg, ["a", "b"])
        self.assertEqual(cfg["a"]["steps"], [{"key": "A", "_legacy_delay": 0.2}])
        self.assertEqual(cfg["b"]["steps"], [{"key": "A", "_legacy_delay": 0.5}, {"key": "S"}])
        self.assertEqual(cfg["_speeds"], {"S": 2})

    def test_same_wait_everywhere_is_one_tier(self):
        cfg = {"a": {"steps": [{"key": "A"}], "gap": 0.3}, "b": {"steps": [{"key": "A", "after": 0.1}], "gap": 0.2}}
        P.migrate(cfg, ["a", "b"])
        self.assertEqual(cfg["_speeds"], {"A": 1})

    def test_only_named_groups_and_real_step_lists(self):
        cfg = {"a": {"steps": "乱写", "gap": 0.2}, "b": {"keys": ["A"], "gap": 0.2}, "c": {"keys": ["S"], "gap": 0.5}}
        P.migrate(cfg, ["a", "b"])
        self.assertEqual(cfg["a"], {"steps": "乱写", "gap": 0.2})
        self.assertEqual(cfg["c"], {"keys": ["S"], "gap": 0.5})
        self.assertEqual(cfg["_speeds"], {"A": 0})

    def test_steps_of_the_caller_are_not_shared(self):
        step = {"key": "A", "after": 0.3}
        cfg = {"a": {"steps": [step], "gap": 0.2}}
        P.migrate(cfg, ["a"])
        self.assertEqual(step, {"key": "A", "after": 0.3})

    def test_delay_after_migrating_matches_the_old_waits(self):
        cfg = {"a": {"steps": [{"key": "A", "after": 0.3}, {"key": "S"}], "gap": 0.25},
               "b": {"steps": [{"key": "S"}], "gap": 0.8}}
        P.migrate(cfg, ["a", "b"])
        waits = [[P.delay(cfg, step) for step in cfg[name]["steps"]] for name in ("a", "b")]
        self.assertEqual(waits, [[0.55, 0.25], [0.8]])


class Assign(unittest.TestCase):
    def test_tier_is_set_and_old_waits_are_dropped(self):
        cfg = {"_speeds": {}, "_custom_delays": {"A": 0.66, "S": 0.7},
               "a": {"steps": [{"key": "A", "_legacy_delay": 0.4}, {"key": "S", "_legacy_delay": 0.4}, "A"]},
               "b": {"steps": [{"key": "A", "_legacy_delay": 0.9}]}, "c": {"steps": [{"key": "A", "_legacy_delay": 1}]}}
        P.assign(cfg, ["a", "b"], ["A"], 3)
        self.assertEqual(cfg["_speeds"], {"A": 3})
        self.assertEqual(cfg["_custom_delays"], {"S": 0.7})
        self.assertEqual(cfg["a"]["steps"], [{"key": "A"}, {"key": "S", "_legacy_delay": 0.4}, "A"])
        self.assertEqual(cfg["b"]["steps"], [{"key": "A"}])
        self.assertEqual(cfg["c"]["steps"], [{"key": "A", "_legacy_delay": 1}])   # 没列出的组不动

    def test_several_skills_and_no_leftovers(self):
        cfg = {"_speeds": {"A": 0}, "a": {"keys": ["A"]}}
        P.assign(cfg, ["a"], ["A", "S"], 4)
        self.assertEqual(cfg["_speeds"], {"A": 4, "S": 4})


class Rename(unittest.TestCase):
    def cfg(self):
        cfg = P.unpack(new_file())
        cfg["loop"]["priority"] = {"enabled": True, "group": "连招", "interval": 2.0}
        cfg["_profiles"]["daily"]["triggers"] = [{"when": "hp_below", "value": 0.2, "group": "连招"}]
        cfg["_profiles"]["daily"]["opening"] = {"enabled": True, "group": "连招"}
        return cfg

    def test_every_reference_follows(self):
        cfg = self.cfg()
        order = list(cfg)
        P.rename_group(cfg, "连招", " 爆发 ")
        self.assertEqual(list(cfg), ["爆发" if name == "连招" else name for name in order])    # 位置不变，名字去掉空白
        self.assertEqual(cfg["loop"]["attack_cycle"], ["爆发"])
        self.assertEqual(cfg["loop"]["move_cycle"], ["位移"])
        self.assertEqual(cfg["loop"]["priority"]["group"], "爆发")
        self.assertEqual(cfg["open_buff"]["group"], "爆发")
        daily = cfg["_profiles"]["daily"]
        self.assertEqual(daily["loop"]["attack_cycle"], ["位移", "爆发"])
        self.assertEqual(daily["triggers"][0]["group"], "爆发")
        self.assertEqual(daily["opening"], {"enabled": True, "group": "爆发"})

    def test_triggers_of_the_current_dungeon(self):
        cfg = self.cfg()
        P.rename_group(cfg, "位移", "闪避")
        self.assertEqual(cfg["triggers"][0]["group"], "闪避")
        self.assertEqual(cfg["loop"]["move_cycle"], ["闪避"])
        self.assertEqual(cfg["_profiles"]["daily"]["loop"]["attack_cycle"], ["闪避", "连招"])
        self.assertEqual(cfg["loop"]["priority"]["group"], "连招")
        self.assertEqual(cfg["open_buff"]["group"], "连招")

    def test_bad_names(self):
        for name, message in (("", "1 到 80"), ("   ", "1 到 80"), ("x" * 81, "1 到 80"), ("换\n行", "1 到 80"),
                              ("_内部", "保留名"), ("loop", "保留名"), ("triggers", "保留名"), ("open_buff", "保留名"),
                              ("form", "保留名"), ("位移", "已经有")):
            cfg = self.cfg()
            before = copy.deepcopy(cfg)
            with self.assertRaises(ValueError) as raised:
                P.rename_group(cfg, "连招", name)
            self.assertIn(message, str(raised.exception), name)
            self.assertEqual(cfg, before)
        cfg = self.cfg()
        P.rename_group(cfg, "连招", "x" * 80)
        self.assertIn("x" * 80, cfg)

    def test_renaming_the_opening_group_itself(self):
        cfg = {"open_buff": {"steps": [{"key": "变身"}], "enabled": False}, "a": {"steps": []},
               "loop": {}, "_profiles": {"daily": {"loop": {}}, "别的": {"opening": {"enabled": True, "group": "a"}}}}
        P.rename_group(cfg, "open_buff", "变身组")
        self.assertEqual(cfg["变身组"], {"steps": [{"key": "变身"}]})
        self.assertEqual(cfg["open_buff"], {"enabled": False, "group": "变身组"})     # 开关留在原处，记下新名字
        self.assertEqual(cfg["_profiles"]["daily"]["opening"], {"group": "变身组", "enabled": True})
        self.assertEqual(cfg["_profiles"]["别的"]["opening"], {"enabled": True, "group": "a"})   # 已经指了别的组的不动
        self.assertEqual(list(cfg)[0], "变身组")

    def test_renaming_form_when_it_is_the_opening_group(self):
        cfg = {"form": {"steps": [{"key": "变身"}]}, "loop": {}, "_profiles": {"daily": {}}}
        P.rename_group(cfg, "form", "变身组")
        self.assertEqual(cfg["open_buff"], {"group": "变身组", "enabled": True})
        self.assertEqual(cfg["_profiles"]["daily"]["opening"], {"group": "变身组", "enabled": True})

    def test_renaming_form_when_open_buff_has_its_own_steps(self):
        for field in ("steps", "keys"):
            cfg = {"form": {"steps": [{"key": "变身"}]}, "open_buff": {field: ["A"]}, "_profiles": {"daily": {}}}
            P.rename_group(cfg, "form", "变身组")
            self.assertEqual(cfg["open_buff"], {field: ["A"]})
            self.assertEqual(cfg["_profiles"]["daily"], {})

    def test_ordinary_group_does_not_become_the_opening(self):
        cfg = {"a": {"steps": []}, "_profiles": {"daily": {}}}
        P.rename_group(cfg, "a", "b")
        self.assertEqual(cfg, {"b": {"steps": []}, "_profiles": {"daily": {}}})

    def test_missing_priority_is_fine(self):
        cfg = {"a": {"steps": []}, "loop": {"priority": None, "attack_cycle": ["a", "a"]}}
        P.rename_group(cfg, "a", "b")
        self.assertEqual(cfg["loop"], {"priority": None, "attack_cycle": ["b", "b"]})


class Forget(unittest.TestCase):
    def test_references_are_removed(self):
        profile = {"loop": {"attack_cycle": ["a", "b", "a"], "move_cycle": ["a"],
                            "priority": {"enabled": True, "group": "a"}},
                   "triggers": [{"group": "a"}, {"group": "b"}], "opening": {"enabled": True, "group": "a"}}
        P.forget_group(profile, "a")
        self.assertEqual(profile, {"loop": {"attack_cycle": ["b"], "move_cycle": []},
                                   "triggers": [{"group": "b"}], "opening": {"enabled": False}})

    def test_others_are_kept(self):
        profile = {"loop": {"attack_cycle": ["a", "b"], "priority": {"enabled": True, "group": "b"}},
                   "triggers": [{"group": "b"}], "opening": {"enabled": True, "group": "b"}}
        before = copy.deepcopy(profile)
        P.forget_group(profile, "不存在")
        self.assertEqual(profile, before)
        P.forget_group(profile, "a")
        self.assertEqual(profile["loop"], {"attack_cycle": ["b"], "priority": {"enabled": True, "group": "b"}})

    def test_empty_profile(self):
        for profile in ({}, {"loop": {"priority": None}}, {"loop": {}}):
            before = copy.deepcopy(profile)
            P.forget_group(profile, "a")
            self.assertEqual(profile, before)


class VerticalChase(unittest.TestCase):
    """上下追怪没写过当作开，只有用户关掉时才写着 False。存取的时候不能替用户写。"""

    def test_untouched_by_reading_and_writing(self):
        for loop in ({}, {"vertical_chase": False}, {"vertical_chase": True}):
            for dungeon in ("wavegate", "别的副本"):
                cfg = P.unpack({"_profiles": {dungeon: {"loop": loop}}}, dungeon)
                self.assertEqual(cfg["loop"], loop)
                self.assertEqual(P.pack(cfg, dungeon)["_profiles"][dungeon]["loop"], loop)


if __name__ == "__main__":
    unittest.main()
