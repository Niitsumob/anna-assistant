"""用鼠标拖：技能组、释放速度、输出循环。

离屏平台没有拖放（`QDrag.exec` 直接返回），`minimal` 平台有：按下、移动、松开都走 Qt 自己的拖放流程，也不碰真的鼠标。
平台整个进程只能选一个，所以别的平台上另开一个进程来跑这个文件。
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from ui_base import APP, UiTest, pump, skill  # noqa: E402

from anna.combat import presets  # noqa: E402
from anna.ui import tiles  # noqa: E402
from anna.ui.page_skills import SkillsPage  # noqa: E402

REAL = APP.platformName() == "minimal"
LEFT = Qt.MouseButton.LeftButton
FIRST, SECOND = "紧急闪避", "强制打断"


class Watch(QObject):
    """看窗口有没有收到拖放事件：收到了才说明 Qt 真的拖起来了。"""

    began = False

    def eventFilter(self, _window, event):  # noqa: N802
        self.began = self.began or event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove)
        return False


@unittest.skipIf(REAL, "已经在能拖的平台上")
class Elsewhere(unittest.TestCase):
    def test_in_a_process_that_can_drag(self):
        done = subprocess.run([sys.executable, "-X", "utf8", "-B", str(Path(__file__).resolve())], env={**os.environ, "QT_QPA_PLATFORM": "minimal"},
                              cwd=Path(__file__).resolve().parent.parent, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stderr, r"Ran [1-9]\d* tests")


@unittest.skipUnless(REAL, "这个平台没有拖放")
class Drag(UiTest):
    def setUp(self):
        super().setUp()
        self.role(空=skill())
        self.page = self.keep(SkillsPage(self.home, "塞特"))
        self.page.resize(1100, 760)
        self.page.show()
        pump()

    def tab(self, name):
        self.page.tabs.button(name).click()
        pump()

    def at(self, view, row=None, dx=0, dy=0):
        """列表里一格的中心（不给第几格就是整个框的中心），窗口里的坐标。"""
        rect = view.viewport().rect() if row is None else view.visualItemRect(view.item(row))
        return view.viewport().mapTo(self.page, rect.center() + QPoint(dx, dy))

    def move(self, at):
        QCursor.setPos(self.page.mapToGlobal(at))
        QTest.mouseMove(self.page.windowHandle(), at)

    def drag(self, start, *stops, during=None):
        """从 `start` 按下，依次经过各处，在最后一处松开。`during` 在松开之前调用，返回假就再等等。"""
        window, left, errors, patience = self.page.windowHandle(), list(stops), [], 400
        watch = Watch()
        window.installEventFilter(watch)

        def step():
            nonlocal patience
            if not watch.began:
                return
            patience -= 1
            try:
                self.assertGreater(patience, 0, "一直没等到")
                if left:
                    self.move(left.pop(0))
                elif during is None or during() is not False:
                    timer.stop()
                    QTest.mouseRelease(window, LEFT, Qt.KeyboardModifier.NoModifier, self.page.mapFromGlobal(QCursor.pos()))
            except BaseException as error:      # noqa: BLE001  定时器里抛出来的测试看不到
                errors.append(error)
                timer.stop()
                QTest.keyClick(window, Qt.Key.Key_Escape)
        timer = QTimer()
        timer.timeout.connect(step)
        timer.start(15)
        QCursor.setPos(self.page.mapToGlobal(start))
        QTest.mousePress(window, LEFT, Qt.KeyboardModifier.NoModifier, start)
        self.move(start + QPoint(0, -4))
        self.move(start + QPoint(0, -16))       # 走得够远，这里才开始拖；拖完才返回
        running = timer.isActive()
        timer.stop()
        window.removeEventFilter(watch)
        self.assertTrue(watch.began, "没有拖起来")
        self.assertFalse(running, "还没松开就结束了")
        if errors:
            raise errors[0]
        pump()

    def keys(self, group="甲"):
        return [step["key"] for step in self.page.model.steps(group)]

    # ------------------------------------------------------------ 技能组
    def catalogue(self, key):
        view = self.page.groups._catalog
        return self.at(view, next(row for row in range(view.count()) if view.item(row).data(tiles.KEY) == key))

    def test_from_the_catalogue_to_where_it_is_dropped(self):
        steps = self.page.groups._steps
        self.drag(self.catalogue(FIRST), self.at(steps, 1), self.at(steps, 1, -12))
        self.assertEqual(self.keys(), ["A", FIRST, "D"])            # 插在中间，也没有再当成点击加到最后
        self.assertTrue(self.page.model.dirty)
        self.drag(self.catalogue(SECOND), self.at(steps), self.at(steps, 2, 200))
        self.assertEqual(self.keys(), ["A", FIRST, "D", SECOND])
        self.drag(self.catalogue(SECOND), self.at(steps, 0), self.at(steps, 0, -15))
        self.assertEqual(self.keys(), [SECOND, "A", FIRST, "D", SECOND])

    def test_into_an_empty_group(self):
        self.page.groups.show_group("空")
        self.drag(self.catalogue(FIRST), self.at(self.page.groups._steps))
        self.assertEqual(self.keys("空"), [FIRST])

    def test_steps_change_places(self):
        steps = self.page.groups._steps
        self.drag(self.at(steps, 0), self.at(steps, 1), self.at(steps, 1, 15))
        self.assertEqual(self.keys(), ["D", "A"])
        self.drag(self.at(steps, 1), self.at(steps, 0), self.at(steps, 0, -15))
        self.assertEqual(self.keys(), ["A", "D"])
        self.drag(self.at(steps, 1), self.at(steps, 1, 5), self.at(steps, 1, 10))      # 放回原处
        self.assertEqual(self.keys(), ["A", "D"])

    def test_dropped_where_nothing_takes_it(self):
        self.drag(self.catalogue(FIRST), self.at(self.page.groups._catalog), self.catalogue(SECOND))
        self.assertEqual(self.keys(), ["A", "D"])
        self.assertFalse(self.page.model.dirty)

    def test_a_shaky_click_is_still_a_click(self):
        start, window = self.catalogue(FIRST), self.page.windowHandle()
        with mock.patch.object(tiles.Tiles, "startDrag", side_effect=AssertionError("不该拖起来")):
            QTest.mousePress(window, LEFT, Qt.KeyboardModifier.NoModifier, start)
            for shift in ((3, 1), (5, 2), (2, -3)):
                self.move(start + QPoint(*shift))
            QTest.mouseRelease(window, LEFT, Qt.KeyboardModifier.NoModifier, start + QPoint(2, -3))
            pump()
        self.assertEqual(self.keys(), ["A", "D", FIRST])

    def test_shows_where_it_will_go(self):
        steps, seen = self.page.groups._steps, []
        self.drag(self.catalogue(FIRST), self.at(steps, 1), self.at(steps, 1, -12), during=lambda: seen.append(steps._mark))
        rect = steps.visualItemRect(steps.item(1))
        self.assertTrue(rect.left() - 4 <= seen[0].x() <= rect.left(), (seen, rect))
        self.assertIsNone(steps._mark)
        self.drag(self.catalogue(FIRST), self.at(steps, 1), self.catalogue(SECOND))
        self.assertIsNone(steps._mark)          # 又拖出去了

    def test_a_long_group_scrolls_at_its_edges(self):
        self.page.model.set_steps("甲", [{"key": "A"}] * 80 + [{"key": "D"}])
        self.page.groups._fill_steps()
        pump()
        steps = self.page.groups._steps
        bar = steps.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bottom = self.at(steps, None, 0, steps.viewport().height() // 2 - 6)
        self.drag(self.catalogue(FIRST), self.at(steps), bottom, during=lambda: bar.value() == bar.maximum())
        self.assertGreater(self.keys().index(FIRST), 60)
        self.assertIn("D", self.keys())

    # ------------------------------------------------------------ 释放速度
    def speed(self, key):
        return presets.speed_index(self.page.model.cfg, key)

    def test_a_skill_goes_to_another_speed(self):
        self.tab("speed")
        lists = self.page.speed._lists
        full = next(index for index, view in enumerate(lists) if view.count())
        view, target = lists[full], lists[(full + 1) % 5]
        self.assertEqual(target.count(), 0)                         # 空的一档也要放得进去
        key, before, marks = view.item(3).data(tiles.KEY), view.count(), []
        self.drag(self.at(view, 3), self.at(target), during=lambda: marks.append(target._mark))
        self.assertEqual(self.speed(key), (full + 1) % 5)
        self.assertEqual((view.count(), target.count()), (before - 1, 1))
        self.assertGreater(marks[0].width(), target.width() * .8)   # 提示的是整个框，里面的次序是固定的
        self.drag(self.at(target, 0), self.at(view, 0))
        self.assertEqual(self.speed(key), full)
        self.assertEqual((view.count(), target.count()), (before, 0))

    def test_dropping_on_its_own_speed_changes_nothing(self):
        self.tab("speed")
        view = next(view for view in self.page.speed._lists if view.count())
        self.drag(self.at(view, 0), self.at(view, 3))
        self.assertFalse(self.page.model.dirty)
        self.assertIsNone(view._mark)

    def test_the_page_scrolls_to_a_speed_out_of_sight(self):
        self.page.resize(1100, 420)
        self.tab("speed")
        lists = self.page.speed._lists
        view = next(view for view in lists if view.count())
        index, key = lists.index(view), view.item(0).data(tiles.KEY)
        area = view.parentWidget()
        while not hasattr(area, "verticalScrollBar"):
            area = area.parentWidget()
        self.assertGreater(area.verticalScrollBar().maximum(), 0)
        edge = area.viewport().mapTo(self.page, QPoint(400, area.viewport().height() - 5))
        bar = area.verticalScrollBar()
        self.drag(self.at(view, 0), edge, during=lambda: bar.value() == bar.maximum())
        self.assertEqual(bar.value(), bar.maximum())
        self.assertIn(self.speed(key), (index, 3, 4))

    # ------------------------------------------------------------ 释放策略
    def cycle(self, *names):
        self.page.model.loop["attack_cycle"] = list(names)
        self.tab("plan")
        return self.page.plan._cycle

    def test_the_cycle_changes_order(self):
        view = self.cycle("甲", "乙", "空")
        self.drag(self.at(view, 0), self.at(view, 2), self.at(view, 2, 25))
        self.assertEqual(self.page.model.loop["attack_cycle"], ["乙", "空", "甲"])
        self.drag(self.at(view, 2), self.at(view, 0), self.at(view, 0, -25))
        self.assertEqual(self.page.model.loop["attack_cycle"], ["甲", "乙", "空"])
        self.assertTrue(self.page.model.dirty)

    def test_dropped_right_on_another_group(self):
        """正好放在另一组的中间：也要换过去，不能没反应，更不能把哪一组弄丢。"""
        view = self.cycle("甲", "乙", "空")
        self.drag(self.at(view, 0), self.at(view, 2))
        self.assertEqual(self.page.model.loop["attack_cycle"][0], "乙")
        self.assertEqual(sorted(self.page.model.loop["attack_cycle"]), sorted(["甲", "乙", "空"]))
        self.assertEqual([view.item(row).data(tiles.KEY) for row in range(view.count())], self.page.model.loop["attack_cycle"])


if __name__ == "__main__":
    unittest.main()
