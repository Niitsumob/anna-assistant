import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_base import UiTest, drop, pump  # noqa: E402

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QContextMenuEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from anna.config import settings  # noqa: E402
from anna.config.files import Home  # noqa: E402
from anna.ui import page_gates, theme  # noqa: E402
from anna.vision.gate import COLORS  # noqa: E402
from anna.vision.rewards import shared_tiers  # noqa: E402

NAMES = {color: [item["name"] for item in items] for color, items in shared_tiers().items()}


def item(color, index):
    return {"color": color, "name": NAMES[color][index]}


def chosen(**ticked):
    """`purple=2`：紫门开着，勾了最前面两个。没写的门关着、也没勾。"""
    return {"accept_colors": list(ticked), "rewards_by_color": {color: NAMES[color][:ticked.get(color, 0)] for color in COLORS}}


# ---------------------------------------------------------------- 真的用鼠标拖

def drag(source, row, target, at):
    """在窗口上按下、移动、松开，走 Qt 自己的整套拖放，不直接调列表的函数。"""
    window = source.window().windowHandle()
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    source.scrollToItem(source.item(row))
    start = source.viewport().mapTo(source.window(), source.visualItemRect(source.item(row)).center())
    end = target.viewport().mapTo(target.window(), at)

    def go(step=1):         # 拖动时 Qt 自己转消息，后面的动作只能排进定时器
        if step <= 6:
            QTest.mouseMove(window, start + (end - start) * step / 6)
            QTimer.singleShot(5, lambda: go(step + 1))
        else:
            QTest.mouseRelease(window, left, none, end)
    QTest.mousePress(window, left, none, start)
    QTimer.singleShot(20, go)
    QTest.mouseMove(window, start + QPoint(0, 14))
    QTest.qWait(100)


def drag_session(folder):
    """离屏平台不做拖放，所以在单独的进程里用 minimal 平台跑这一段，把每一步的结果打出来。"""
    home = Home(Path(folder))
    settings.save_filter(home, {**chosen(purple=1, green=2), "color_priority": ["purple", "green"]})
    page = page_gates.GatesPage(home)
    page.resize(1100, 760)
    page.show()
    pump()
    purple, green, blue, low = page.columns["purple"].list, page.columns["green"].list, page.columns["blue"].list, page.low
    seen = {"accepts": [purple.viewport().acceptDrops(), low.viewport().acceptDrops()]}

    def note(name):
        seen[name] = [purple.names()[:4], purple.count(), blue.count(), low.entries(), green.chosen(), page._later.isActive()]
        page.flush()
    under = lambda box, row: QPoint(40, box.visualItemRect(box.item(row)).bottom())  # noqa: E731
    drag(purple, 0, purple, under(purple, 2))
    note("栏里换次序")
    drag(purple, 0, low, QPoint(30, 15))
    note("拖进空的")
    drag(blue, 3, low, QPoint(2, 15))
    note("不进的门也能拖，放在最前面")
    drag(low, 0, low, low.visualItemRect(low.item(1)).center() + QPoint(low.visualItemRect(low.item(1)).width() // 2 - 2, 0))
    note("低优先级里换次序")
    drag(green, 1, low, QPoint(low.viewport().width() - 5, 15))
    note("勾着的拖进来")
    page._search.setText(NAMES["purple"][3].lower())
    shown = next(row for row in range(purple.count()) if not purple.item(row).isHidden())
    drag(purple, shown, purple, QPoint(40, purple.viewport().height() - 5))
    drag(purple, shown, low, QPoint(2, 15))
    note("找奖励的时候")
    drag(low, 0, purple, under(purple, shown))
    note("不能拖回栏里")
    page._search.setText("")
    seen["上面看不到的"] = [[box.item(row).text() for row in range(box.count()) if box.item(row).isHidden()] for box in (blue, green)]
    seen["saved"] = settings.load_filter(home)["low_priority"]
    drop(page)
    print(json.dumps(seen))


class Drag(UiTest):
    def test_with_the_mouse(self):
        code = f"import sys; sys.path[:0] = [{str(Path(__file__).resolve().parent)!r}]; import test_ui_gates; test_ui_gates.drag_session({str(self.folder / 'x')!r})"
        done = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=90,
                              env={**os.environ, "QT_QPA_PLATFORM": "minimal"})
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        seen = json.loads(done.stdout)
        a, b, c, d = NAMES["purple"][:4]
        moved = [b, c, a, d]
        first, last, ticked = {"color": "purple", "name": b}, item("blue", 3), item("green", 1)
        counts = [len(NAMES["purple"]), len(NAMES["blue"])]
        both, one = NAMES["green"][:2], NAMES["green"][:1]
        self.assertEqual(seen, {
            "accepts": [True, True],
            "栏里换次序": [moved, *counts, [], both, True],
            "拖进空的": [moved, *counts, [first], both, True],
            "不进的门也能拖，放在最前面": [moved, *counts, [last, first], both, True],
            "低优先级里换次序": [moved, *counts, [first, last], both, True],
            "勾着的拖进来": [moved, *counts, [first, last, ticked], one, True],
            "找奖励的时候": [moved, *counts, [item("purple", 3), first, last, ticked], one, True],
            "不能拖回栏里": [moved, *counts, [item("purple", 3), first, last, ticked], one, False],
            "上面看不到的": [[last["name"]], [ticked["name"]]],
            "saved": [item("purple", 3), first, last, ticked]})


# ---------------------------------------------------------------- 不用拖的办法、提示、保存

class LowPriority(UiTest):
    def show(self, *low, **ticked):
        page = self.keep(page_gates.GatesPage(self.home))
        page.show_filter(settings.filters.normalize({**chosen(**ticked), "low_priority": list(low)}))
        self.said = []
        page.say.connect(lambda text, bad: self.said.append((text, bad)))
        return page

    def test_shown_and_saved(self):
        low = [item("blue", 1), item("purple", 5), item("green", 0)]
        page = self.show(*low, purple=2)
        self.assertEqual((page.low.entries(), page.filter()["low_priority"], page._later.isActive()), (low, low, False))
        self.assertIn(f"蓝门的{NAMES['blue'][1]}", page.low.item(0).toolTip())
        page.save()
        self.assertEqual(settings.load_filter(self.home)["low_priority"], low)

    def test_right_click_on_a_reward(self):
        page = self.show(purple=2)
        action, = page._menu("purple", NAMES["purple"][4]).actions()
        self.assertEqual(action.text(), "放进低优先级")
        action.trigger()
        action, = page._menu("purple", NAMES["purple"][1]).actions()
        self.assertEqual(action.text(), "取消勾选，放进低优先级")
        action.trigger()
        self.assertEqual((page.low.entries(), page.columns["purple"].list.chosen()), ([item("purple", 4), item("purple", 1)], NAMES["purple"][:1]))
        self.assertTrue(page._later.isActive())

    def test_right_click_reaches_the_page(self):
        page = self.show(purple=2)
        rewards = page.columns["blue"].list             # 这种门不进，里面的也要能点
        page.resize(1100, 760)
        page.show()
        pump()
        with mock.patch.object(page, "_menu", return_value=mock.Mock()) as menu:
            for at in (rewards.visualItemRect(rewards.item(2)).center(), QPoint(5, rewards.viewport().height() - 3)):
                QApplication.sendEvent(rewards.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, rewards.viewport().mapToGlobal(at)))
        menu.assert_called_once_with("blue", NAMES["blue"][2])
        page.show_filter(settings.filters.normalize({**chosen(purple=2), "low_priority": [item("blue", 1), item("blue", 2)]}))
        pump()
        at = page.low.visualItemRect(page.low.item(1)).center()
        with mock.patch.object(page_gates, "QMenu") as menu:
            QApplication.sendEvent(page.low.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, page.low.viewport().mapToGlobal(at)))
        menu.return_value.exec.assert_called_once()
        (text, remove), = [call.args for call in menu.return_value.addAction.call_args_list]
        remove()
        self.assertEqual((text, page.low.entries()), ("移出低优先级", [item("blue", 1)]))

    def test_order_and_removal_by_keyboard(self):
        a, b, c = low = [item("blue", 1), item("purple", 5), item("green", 0)]
        page = self.show(*low, purple=2)
        control = Qt.KeyboardModifier.ControlModifier
        page.low.setCurrentRow(0)
        for key, order in ((Qt.Key.Key_Down, [b, a, c]), (Qt.Key.Key_Right, [b, c, a]), (Qt.Key.Key_Right, [b, c, a]),
                           (Qt.Key.Key_Left, [b, a, c]), (Qt.Key.Key_Up, [a, b, c])):
            QTest.keyClick(page.low, key, control)
            self.assertEqual(page.low.entries(), order)
        QTest.keyClick(page.low, Qt.Key.Key_Delete)
        self.assertEqual(page.low.entries(), [b, c])
        self.assertTrue(page._later.isActive())

    def test_removal_by_the_cross_and_all_at_once(self):
        a, b, c = low = [item("blue", 1), item("purple", 5), item("green", 0)]
        page = self.show(*low, purple=2)
        page.resize(1100, 760)
        page.show()
        pump()
        box, left = page.low.viewport(), Qt.MouseButton.LeftButton
        cross = lambda row: page_gates.ChipPainter.cross(page.low.visualItemRect(page.low.item(row))).center()  # noqa: E731
        QTest.mouseClick(box, left, Qt.KeyboardModifier.NoModifier, page.low.visualItemRect(page.low.item(1)).center())
        self.assertEqual((page.low.entries(), page.low.currentRow()), (low, 1))           # 点名字只是选中
        QTest.mousePress(box, left, Qt.KeyboardModifier.NoModifier, cross(1))
        QTest.mouseRelease(box, left, Qt.KeyboardModifier.NoModifier, cross(2))
        self.assertEqual(page.low.entries(), low)                                         # 按下以后移开了，不算
        QTest.mouseClick(box, left, Qt.KeyboardModifier.NoModifier, cross(1))
        self.assertEqual((page.low.entries(), page._later.isActive()), ([a, c], True))
        self.assertFalse(page._clear.isHidden())
        page._clear.click()
        self.assertEqual((page.low.entries(), page._clear.isHidden(), page.filter()["low_priority"]), ([], True, []))
        QTest.keyClick(page.low, Qt.Key.Key_Delete)

    def visible(self, page, color):
        box = page.columns[color].list
        return [box.item(row).text() for row in range(box.count()) if not box.item(row).isHidden()]

    def test_only_shown_in_one_place(self):
        """放进低优先级的，上面那一栏就不显示了；移出来回到老地方。"""
        names = NAMES["purple"]
        page = self.show(item("purple", 5), item("blue", 1), purple=2)
        self.assertEqual((self.visible(page, "purple"), self.visible(page, "blue")), (names[:5] + names[6:], NAMES["blue"][:1] + NAMES["blue"][2:]))
        self.assertEqual(page.filter()["order_by_color"]["purple"], names)                # 存下来的次序不缺
        page.low.remove(0)
        self.assertEqual(self.visible(page, "purple"), names)
        page._menu("purple", names[1]).actions()[0].trigger()                             # 勾着的放进去：取消勾选
        self.assertEqual((self.visible(page, "purple"), page.columns["purple"].list.chosen()), (names[:1] + names[2:], names[:1]))
        page._clear.click()
        self.assertEqual((self.visible(page, "purple"), page.columns["purple"].list.chosen()), (names, names[:1]))

    def test_hidden_ones_stay_out_of_everything(self):
        names = NAMES["purple"]
        page = self.show(item("purple", 1), purple=0)
        box = page.columns["purple"].list
        box.tick_all(True)
        self.assertNotIn(names[1], box.chosen())
        self.assertEqual(page.low.entries(), [item("purple", 1)])
        box.setCurrentRow(0)
        QTest.keyClick(box, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)          # 隔着看不见的那个，一下就换过去
        self.assertEqual(self.visible(page, "purple")[:2], [names[2], names[0]])
        page._search.setText(names[1].lower())
        self.assertNotIn(names[1], self.visible(page, "purple"))                          # 找奖励也不把它露出来
        page._search.setText("")
        self.assertNotIn(names[1], self.visible(page, "purple"))

    def test_put_in_from_a_closed_door_and_opened_later(self):
        page = self.show(purple=2)
        page.columns["blue"].list.tick(NAMES["blue"][1], True)
        page._menu("blue", NAMES["blue"][1]).actions()[0].trigger()
        page.columns["blue"].switch.setChecked(True)                                      # 门打开了也还留在低优先级里
        self.assertEqual((page.low.entries(), page.columns["blue"].list.chosen(), page.filter()["low_priority"]), ([item("blue", 1)], [], [item("blue", 1)]))

    def test_old_settings_with_both(self):
        """关着的门里勾着、又放进了低优先级的旧设置：算低优先级的。"""
        page = self.show()
        cfg = {**chosen(purple=1), "low_priority": [item("blue", 1)]}
        cfg["rewards_by_color"]["blue"] = NAMES["blue"][:2]
        page.show_filter(settings.filters.normalize(cfg))
        self.assertEqual((page.low.entries(), page.columns["blue"].list.chosen(), page._later.isActive()), ([item("blue", 1)], NAMES["blue"][:1], False))

    def test_hint(self):
        hint = lambda page: page._burn_note.text()  # noqa: E731
        page = self.show(item("blue", 1), purple=2)
        self.assertEqual(hint(page), "")
        page = self.show(item("blue", 1), purple=0)
        self.assertEqual(hint(page), "正常想要的一个都没有：先把刷新次数用完，再按低优先级挑。")
        page._limit.setValue(0)
        self.assertEqual(hint(page), "正常想要的一个都没有：不刷新，直接按低优先级挑。")
        page._burn.setChecked(True)
        self.assertIn("按低优先级挑。保底时没勾的颜色和奖励也会进", hint(page))
        page.low.remove(0)
        self.assertEqual(hint(page), "一个奖励都没勾，等于不看奖励：开着的门都会进。")        # 和实际选门的规则一致
        page.columns["purple"].switch.setChecked(False)
        self.assertIn("一扇门都不会进", hint(page))
        page.columns["blue"].list.tick(NAMES["blue"][1], True)      # 勾了的那种门没开，开着的又没勾：真的都不进
        page.columns["purple"].switch.setChecked(True)
        self.assertIn("一扇门都不会进", hint(page))

    def test_fits_the_smallest_window(self):
        page = self.show(*[item("purple", index) for index in range(3, 12)], purple=2)
        for size, rows in (((876, 573), 1), ((1176, 753), 2)):
            page.resize(*size)
            page.show()
            pump()
            self.assertEqual((page.size().toTuple(), page.low.height()), (size, 8 + 38 * rows))
            self.assertGreaterEqual(page.columns["blue"].list.height(), 4 * 34)
        page.low.clear()                                            # 空了就只剩一行高
        pump()
        self.assertEqual(page.low.height(), 46)
        for dark in (True, False):
            theme.apply(QApplication.instance(), dark)
            pump()
            self.assertFalse(page.grab().isNull())
        self.assertIn(theme.current().muted, page.columns["blue"].list.styleSheet())
        self.assertEqual(page.columns["purple"].list.styleSheet(), "")


if __name__ == "__main__":
    unittest.main()
