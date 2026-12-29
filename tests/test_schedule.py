import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anna import schedule as S  # noqa: E402
from anna.config import settings  # noqa: E402

#: 2026-12-22 是星期二
TUESDAY = datetime(2026, 12, 22)


def at(hour, minute=0, second=0, day=0):
    return TUESDAY + timedelta(days=day, hours=hour, minutes=minute, seconds=second)


def plan(time="20:00", days=range(7), tasks=("mail",), on=True):
    return {"time": time, "days": list(days), "tasks": list(tasks), "on": on, "interrupt": False}


class Saved(unittest.TestCase):
    def test_times(self):
        for text, wanted in (("20:00", "20:00"), ("8:5", "08:05"), ("0:0", "00:00"), ("23:59", "23:59"), ("24:00", None), ("12:60", None), ("12", None),
                             ("", None), (None, None), (2000, None), ("12:00:00", None), ("-1:00", None)):
            self.assertEqual(S.clock_time(text), wanted, text)

    def test_normalize(self):
        def saved(*plans):
            return settings.normalize({"plans": list(plans)})["plans"]
        self.assertEqual(settings.normalize({})["plans"], [])
        self.assertEqual(settings.normalize({"plans": "不对"})["plans"], [])
        self.assertEqual(saved({"time": "25:00", "tasks": ["mail"]}, "不对", None), [])
        self.assertEqual(saved({"time": "9:30", "days": [6, 0, 0, 9, "x"], "tasks": ["wavegate", "check", "mail", "没有的"], "on": False}),
                         [plan("09:30", [0, 6], ["mail", "wavegate"], False)])
        self.assertEqual(saved({"time": "09:30"}), [plan("09:30", tasks=[])])               # 没写星期几是每天
        self.assertEqual(saved({"time": "09:30", "days": [], "tasks": "mail"}), [plan("09:30", [], [])])
        self.assertEqual([saved({"time": "09:30", "interrupt": one})[0]["interrupt"] for one in (True, 1, None)], [True, False, False])      # 以前存的没有这一项


class CuttingIn(unittest.TestCase):
    def test_only_the_one_that_asked(self):
        one, other = plan("20:00", tasks=["mail"]), {**plan("20:05", tasks=["mail"]), "interrupt": True}
        keeper = S.Timekeeper(at(19))
        keeper.tick([one, other], at(20), True)
        self.assertIsNone(keeper.cutting_in)
        keeper.tick([one, other], at(20, 5), True)
        self.assertIs(keeper.cutting_in.plan, other)


class Times(unittest.TestCase):
    def test_next(self):
        self.assertEqual(S.next_time(plan(), at(19, 59, 59)), at(20))
        self.assertEqual(S.next_time(plan(), at(20)), at(20, day=1))
        self.assertEqual(S.next_time(plan(days=[1]), at(20)), at(20, day=7))
        self.assertEqual(S.next_time(plan(days=[0]), at(10)), at(20, day=6))
        self.assertEqual(S.next_time(plan(days=[]), at(21)), at(20, day=1))
        self.assertIsNone(S.next_time(plan(on=False), at(10)))
        self.assertIsNone(S.next_time(plan(tasks=[]), at(10)))

    def test_last(self):
        self.assertEqual(S.last_time(plan(), at(20)), at(20))
        self.assertEqual(S.last_time(plan(), at(19, 59, 59)), at(20, day=-1))
        self.assertEqual(S.last_time(plan(days=[1]), at(19)), at(20, day=-7))
        self.assertIsNone(S.last_time(plan(on=False), at(21)))
        self.assertIsNone(S.last_time(plan(tasks=[]), at(21)))

    def test_words(self):
        self.assertEqual([S.days_text(plan(days=days)) for days in (range(7), [], range(5), [5, 6], [0, 2], [6])],
                         ["每天", "只做一次", "工作日", "周末", "每周一、三", "每周日"])
        self.assertEqual([S.when_text(at(20, day=day), at(10)) for day in (0, 1, 2, 5, 7)],
                         ["今天 20:00", "明天 20:00", "周四 20:00", "周日 20:00", "下周二 20:00"])

    def test_upcoming(self):
        late, early = plan("21:00"), plan("20:30")
        self.assertEqual(S.upcoming([late, early, plan("20:10", on=False)], at(20)), (at(20, 30), early))
        self.assertIsNone(S.upcoming([], at(20)))


class Keeping(unittest.TestCase):
    def setUp(self):
        self.keeper = S.Timekeeper(at(19))

    def tick(self, plans, now, busy=False):
        due, missed = self.keeper.tick(plans, now, busy)
        return due and due.plan, [gone.plan for gone in missed]

    def test_starts_once(self):
        one = plan()
        self.assertEqual(self.tick([one], at(19, 59, 58)), (None, []))
        due, _missed = self.keeper.tick([one], at(20, 0, 3), False)
        self.assertEqual((due.plan, due.at), (one, at(20)))
        self.keeper.finish(due)
        self.assertEqual(self.tick([one], at(20, 0, 8)), (None, []))
        self.assertEqual(self.tick([one], at(20, 0, 1, day=1))[0], one)
        self.assertTrue(one["on"])

    def test_before_the_assistant_was_opened(self):
        self.assertEqual(self.tick([plan("18:59"), plan("19:00")], at(19, 0, 5)), (None, []))

    def test_only_once(self):
        one = plan(days=[])
        due, _missed = self.keeper.tick([one], at(20), False)
        self.assertTrue(one["on"])
        self.keeper.finish(due)
        self.assertFalse(one["on"])

    def test_waits_until_it_can(self):
        one = plan()
        self.assertEqual(self.tick([one], at(20))[0], one)
        self.assertEqual(self.tick([one], at(20, 10)), (one, []))
        self.assertEqual(self.tick([one], at(20, 10, 1)), (None, [one]))
        self.assertEqual(self.tick([one], at(20, 10, 6)), (None, []))

    def test_time_spent_on_other_tasks_does_not_count(self):
        one = plan()
        for minute in (0, 9, 18, 27):
            self.assertEqual(self.tick([one], at(20, minute), busy=True), (None, []))
        self.assertEqual(self.tick([one], at(20, 30)), (one, []))

    def test_slept_through(self):
        self.assertEqual(self.tick([plan(days=[])], at(23)), (None, [plan(days=[], on=False)]))
        one = plan()
        self.assertEqual(self.tick([one], at(23, day=1), busy=True), (None, [one]))
        self.assertEqual(self.tick([one], at(20, 5, day=4)), (one, []))       # 睡了好几天，醒来时刚过今天的点：照做

    def test_in_order(self):
        first, second = plan("20:00"), plan("20:00", tasks=["wavegate"])
        early = plan("19:58")
        plans = [first, second, early]
        started = []
        for _ in range(3):
            due, _missed = self.keeper.tick(plans, at(20, 1), False)
            started.append(due.plan)
            self.keeper.finish(due)
        self.assertEqual([id(one) for one in started], [id(early), id(first), id(second)])

    def test_equal_plans_are_two_plans(self):
        plans = [plan(), plan()]
        self.keeper.tick(plans, at(20), False)
        self.assertEqual(len(self.keeper.waiting), 2)

    def test_removed_or_turned_off_while_waiting(self):
        one, two = plan(), plan("20:01")
        self.keeper.tick([one, two], at(20, 2), True)
        self.assertEqual(self.tick([two], at(20, 3)), (two, []))
        two["on"] = False
        self.assertEqual(self.tick([two], at(20, 4)), (None, []))

    def test_give_up(self):
        one = plan(days=[])
        self.keeper.tick([one], at(20), True)
        self.assertEqual([due.plan for due in self.keeper.give_up()], [one])
        self.assertEqual((one["on"], self.keeper.waiting), (False, []))

    def test_clock_set_back(self):
        one = plan()
        due, _missed = self.keeper.tick([one], at(20), False)
        self.keeper.finish(due)
        self.tick([one], at(19, 59, 50))                                        # 校时往回几秒，不能再做一次
        self.assertEqual(self.tick([one], at(20, 0, 1)), (None, []))
        self.tick([one], at(12))                                                # 往回拨了半天，按新的时间算
        self.assertEqual(self.tick([one], at(20))[0], one)


if __name__ == "__main__":
    unittest.main()
