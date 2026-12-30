import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import cloud  # noqa: E402
from anna import events as E  # noqa: E402
from anna import runner as R  # noqa: E402


class FakeProcess:
    """假的任务进程：按脚本吐出几行输出，可以被结束。"""

    def __init__(self, lines=(), code=0, on_line=None, hangs=False, read_error=None):
        self.lines, self.code, self.on_line = list(lines), code, on_line
        self.hangs, self.read_error = hangs, read_error
        self.returncode = None
        self.calls = []
        self.stdout = self

    def __iter__(self):
        for line in self.lines:
            if self.on_line:
                self.on_line(line)
            if self.returncode is not None:
                return
            yield line + "\n"
        if self.read_error:
            raise self.read_error

    def close(self):
        self.calls.append("close")

    def poll(self):
        return self.returncode

    def terminate(self):
        self.calls.append("terminate")
        self.returncode = 1

    def kill(self):
        self.calls.append("kill")
        self.returncode = -9

    def wait(self, timeout=None):
        self.calls.append(("wait", timeout))
        if self.hangs and self.returncode is None:
            raise subprocess.TimeoutExpired("task", timeout)
        if self.returncode is None:
            self.returncode = self.code
        return self.returncode


class Harness:
    def __init__(self, processes, jobs=None, **extra):
        self.processes = list(processes)
        self.commands, self.shown, self.happened, self.released = [], [], [], []
        self.now = 0.0
        self.waits, self.on_wait = [], lambda: None
        self.jobs = jobs or [R.Job("farm", "波动门", ["task", "farm"])]
        self.queue = R.TaskQueue(
            self.jobs, spawn=self.spawn,
            release_key=lambda vk: self.released.append(vk),
            release_mouse=lambda: self.released.append("mouse"),
            clock=lambda: self.now, wait=self.wait, on_log=self.shown.append,
            on_event=lambda job, event: self.happened.append(("event", job.key, event)),
            on_job_started=lambda job: self.happened.append(("started", job.key)),
            on_job_resumed=lambda job: self.happened.append(("resumed", job.key, job.resume)),
            on_job_finished=lambda job, ok, seconds: self.happened.append(("finished", job.key, ok, seconds)),
            on_finished=lambda ok, seconds: self.happened.append(("all", ok, seconds)), **extra)

    def wait(self, event, seconds):
        self.waits.append(seconds)
        self.now += seconds
        self.on_wait()

    def spawn(self, command):
        self.commands.append(command)
        process = self.processes.pop(0)
        if isinstance(process, Exception):
            raise process
        return process


class Jobs(unittest.TestCase):
    def test_command_adds_resume_arguments_only_when_resuming(self):
        job = R.Job("farm", "波动门", ["task", "farm"], resume_argv=["--resume"])
        self.assertEqual(job.command(), ["task", "farm"])
        job.resume = True
        self.assertEqual(job.command(), ["task", "farm", "--resume"])
        self.assertEqual(job.argv, ["task", "farm"])


class WrappingUp(unittest.TestCase):
    """定时到点了，要正在跑的先收工：不结束进程，放个文件让任务自己停。"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.flag = Path(folder.name) / "记录" / "收工"

    def test_waits_for_the_task_and_drops_the_rest(self):
        jobs = [R.Job("banquet", "巴力", ["task"], pausable=True, retries=5), R.Job("mail", "邮件领取", ["mail"])]
        seen = []

        def on_line(line):
            if line == "第二趟":
                seen.append((h.queue.wrap_up(), self.flag.is_file(), h.queue.wrap_up()))
        process = FakeProcess(["第一趟", "第二趟", "回城了"], code=R.EARLY, on_line=on_line)
        h = Harness([process], jobs, called_off=self.flag)
        self.assertFalse(h.queue.run())
        self.assertEqual((seen, h.queue.wrapped, self.flag.exists()), ([(True, True, False)], True, False))
        self.assertNotIn("terminate", process.calls)
        self.assertEqual((h.commands, h.waits), ([["task"]], []))                   # 不重试，后面的也不做
        self.assertEqual(h.shown[-2:], ["回城了", "\n[收工] 邮件领取这次不做了"])

    def test_already_finishing(self):
        """最后一个任务正好做完了：照常算全部做完。"""
        h = Harness([FakeProcess(["好"], on_line=lambda line: h.queue.wrap_up())], called_off=self.flag)
        self.assertTrue(h.queue.run())

    def test_no_more_retries(self):
        h = Harness([FakeProcess(["坏了"], code=1)], [R.Job("farm", "波动门", ["task"], retries=5)], called_off=self.flag)
        h.on_wait = h.queue.wrap_up
        self.assertFalse(h.queue.run())
        self.assertEqual(len(h.commands), 1)

    def test_not_while_paused_or_stopped(self):
        h = Harness([], called_off=self.flag)
        h.queue._can_pause = True
        h.queue.pause()
        self.assertEqual((h.queue.wrap_up(), self.flag.exists()), (False, False))
        h.queue.resume()
        self.assertTrue(h.queue.wrap_up())
        self.assertFalse(Harness([]).queue.wrap_up())                               # 命令行跑的没有定时
        h = Harness([], called_off=self.flag)
        h.queue.stop()
        self.assertFalse(h.queue.wrap_up())

    def test_leftover_flag_is_cleared(self):
        self.flag.parent.mkdir()
        self.flag.touch()
        seen = []
        Harness([FakeProcess(["开始"], on_line=lambda line: seen.append(self.flag.exists()))], called_off=self.flag).queue.run()
        self.assertEqual(seen, [False])


class Running(unittest.TestCase):
    def test_output_is_shown_line_by_line(self):
        h = Harness([FakeProcess(["第一行", "第二行"])])
        self.assertTrue(h.queue.run())
        self.assertEqual(h.shown, ["\n===== 波动门 =====", "第一行", "第二行"])
        self.assertEqual(h.commands, [["task", "farm"]])

    def test_callbacks_in_order(self):
        h = Harness([FakeProcess(["a"])])
        h.queue.run()
        self.assertEqual(h.happened, [("started", "farm"), ("finished", "farm", True, 0.0), ("all", True, 0.0)])

    def test_process_is_closed_and_waited_for(self):
        process = FakeProcess(["a"])
        Harness([process]).queue.run()
        self.assertEqual(process.calls, ["close", ("wait", 10)])

    def test_failed_task_reports_its_exit_code(self):
        h = Harness([FakeProcess(["出错了"], code=3)])
        self.assertFalse(h.queue.run())
        self.assertEqual(h.shown[-1], "[退出码 3]")
        self.assertEqual(h.happened[-2:], [("finished", "farm", False, 0.0), ("all", False, 0.0)])

    def test_task_that_cannot_start(self):
        h = Harness([OSError("找不到程序")])
        self.assertFalse(h.queue.run())
        self.assertEqual(h.shown[-1], "[启动失败] 找不到程序")
        self.assertEqual(h.happened[-1], ("all", False, 0.0))

    def test_queue_continues_after_a_failed_task(self):
        jobs = [R.Job("mail", "邮件领取", ["task", "mail"]), R.Job("farm", "波动门", ["task", "farm"])]
        h = Harness([FakeProcess(code=1), FakeProcess(["好"])], jobs)
        self.assertFalse(h.queue.run())
        self.assertEqual(h.commands, [["task", "mail"], ["task", "farm"]])
        self.assertEqual([x for x in h.happened if x[0] == "finished"],
                         [("finished", "mail", False, 0.0), ("finished", "farm", True, 0.0)])

    def test_time_is_measured_per_task_and_in_total(self):
        jobs = [R.Job("mail", "邮件领取", ["a"]), R.Job("farm", "波动门", ["b"])]
        h = Harness([], jobs)
        h.processes = [FakeProcess(["x"], on_line=lambda line: setattr(h, "now", h.now + 2.5)),
                       FakeProcess(["x"], on_line=lambda line: setattr(h, "now", h.now + 4))]
        h.queue.run()
        self.assertEqual(h.happened[-3:], [("started", "farm"), ("finished", "farm", True, 4.0), ("all", True, 6.5)])
        self.assertEqual(h.happened[1], ("finished", "mail", True, 2.5))

    def test_read_error_is_reported_and_the_process_still_cleaned_up(self):
        process = FakeProcess(["a"], read_error=OSError("管道断了"))
        h = Harness([process])
        h.queue.run()
        self.assertIn("[读取输出失败] 管道断了", h.shown)
        self.assertEqual(process.calls, ["close", ("wait", 10)])

    def test_process_that_will_not_exit_is_killed(self):
        process = FakeProcess(["a"], hangs=True)
        h = Harness([process])
        self.assertFalse(h.queue.run())
        self.assertEqual(process.calls, ["close", ("wait", 10), "kill", ("wait", None)])

    def test_trailing_line_ends_are_stripped(self):
        process = FakeProcess()
        process.__class__ = type("Crlf", (FakeProcess,), {"__iter__": lambda self: iter(["一\r\n", "二\n", "三"])})
        h = Harness([process])
        h.queue.run()
        self.assertEqual(h.shown[1:], ["一", "二", "三"])


class Events(unittest.TestCase):
    def test_events_are_delivered_and_not_shown(self):
        h = Harness([FakeProcess(["开始", E.encode("progress", run=2), "结束"])])
        h.queue.run()
        self.assertEqual(h.shown[1:], ["开始", "结束"])
        self.assertIn(("event", "farm", E.Event("progress", {"run": 2})), h.happened)

    def test_key_and_mouse_events_stay_inside(self):
        h = Harness([FakeProcess([E.encode("key", state="down", vk=0x25), E.encode("key", state="up", vk=0x25),
                                  E.encode("mouse", state="down"), E.encode("mouse", state="up")])])
        h.queue.run()
        self.assertEqual(h.shown, ["\n===== 波动门 ====="])
        self.assertEqual([x for x in h.happened if x[0] == "event"], [])
        self.assertEqual(h.released, [])

    def test_keys_still_held_when_the_process_ends_are_released(self):
        h = Harness([FakeProcess([E.encode("key", state="down", vk=0x27), E.encode("key", state="down", vk=0x41),
                                  E.encode("key", state="up", vk=0x41), E.encode("key", state="down", vk=0x10),
                                  E.encode("mouse", state="down")], code=1)])
        h.queue.run()
        self.assertEqual(h.released, ["mouse", 0x10, 0x27])

    def test_release_happens_after_the_process_is_gone(self):
        process = FakeProcess([E.encode("key", state="down", vk=0x27)])
        h = Harness([process])
        h.queue._release_key = lambda vk: h.released.append((vk, process.returncode, list(process.calls)))
        h.queue.run()
        self.assertEqual(h.released, [(0x27, 0, ["close", ("wait", 10)])])

    def test_held_keys_do_not_leak_into_the_next_task(self):
        jobs = [R.Job("a", "甲", ["a"]), R.Job("b", "乙", ["b"])]
        h = Harness([FakeProcess([E.encode("key", state="down", vk=0x27)]), FakeProcess(["x"])], jobs)
        h.queue.run()
        self.assertEqual(h.released, [0x27])

    def test_broken_event_lines_are_shown_as_text(self):
        h = Harness([FakeProcess(["@anna {坏的"])])
        h.queue.run()
        self.assertEqual(h.shown[-1], "@anna {坏的")


class Stopping(unittest.TestCase):
    def test_stop_ends_the_process_and_the_queue(self):
        jobs = [R.Job("a", "甲", ["a"]), R.Job("b", "乙", ["b"])]
        h = Harness([], jobs)
        process = FakeProcess(["一", "二", "三"], on_line=lambda line: line == "二" and h.queue.stop())
        h.processes = [process, FakeProcess(["不该运行"])]
        self.assertFalse(h.queue.run())
        self.assertEqual(process.calls[0], "terminate")
        self.assertEqual(h.commands, [["a"]])
        self.assertEqual(h.shown, ["\n===== 甲 =====", "一", "\n[已停止]"])
        self.assertEqual(h.happened, [("started", "a"), ("finished", "a", False, 0.0), ("all", False, 0.0)])
        self.assertTrue(h.queue.stopped)

    def test_hard_stop_kills(self):
        h = Harness([])
        process = FakeProcess(["一", "二"], on_line=lambda line: h.queue.stop(hard=True))
        h.processes = [process]
        h.queue.run()
        self.assertEqual(process.calls[0], "kill")
        self.assertNotIn("terminate", process.calls)

    def test_stopped_task_does_not_report_an_exit_code(self):
        h = Harness([])
        h.processes = [FakeProcess(["一"], on_line=lambda line: h.queue.stop())]
        h.queue.run()
        self.assertFalse(any("退出码" in line for line in h.shown))

    def test_successful_exit_still_counts_as_unfinished_when_stopped(self):
        h = Harness([])
        process = FakeProcess(["一"])
        process.terminate = lambda: None                    # 进程不理会结束请求，自己正常退出
        process.on_line = lambda line: h.queue.stop()
        h.processes = [process]
        self.assertFalse(h.queue.run())
        self.assertEqual(h.happened[-2], ("finished", "farm", False, 0.0))

    def test_stop_before_running_runs_nothing(self):
        h = Harness([FakeProcess(["不该运行"])])
        h.queue.stop()
        self.assertFalse(h.queue.run())
        self.assertEqual(h.commands, [])
        self.assertEqual(h.shown, ["\n[已停止]"])
        self.assertEqual(h.happened, [("all", False, 0.0)])

    def test_stop_while_starting_terminates_at_once(self):
        process = FakeProcess(["不该显示"])
        h = Harness([])

        def spawn(command):
            h.queue._stop = True                            # 进程还没交回来，stop 找不到它
            return process

        h.queue._spawn = spawn
        h.queue.run()
        self.assertEqual(process.calls[0], "terminate")
        self.assertNotIn("不该显示", h.shown)

    def test_stop_ignores_a_process_that_already_exited(self):
        h = Harness([])
        process = FakeProcess(["一"])
        process.returncode = 0
        h.queue._process = process
        h.queue.stop()
        self.assertEqual(process.calls, [])

    def test_errors_from_ending_the_process_are_ignored(self):
        h = Harness([])
        process = FakeProcess(["一"])
        process.terminate = lambda: (_ for _ in ()).throw(OSError("拒绝访问"))
        h.queue._process = process
        h.queue.stop()
        self.assertTrue(h.queue.stopped)


class Pausing(unittest.TestCase):
    def make(self, first_lines=("一", "二", "三"), pause_at="二", progress=True, pausable=True):
        self.job = R.Job("farm", "波动门", ["task", "farm"], pausable=pausable,
                         resume_argv=["--resume"], has_progress=lambda: progress)
        h = Harness([], [self.job])
        self.results = []

        def on_line(line):
            if line == pause_at:
                self.results.append(h.queue.pause())

        self.first = FakeProcess(first_lines, on_line=on_line)
        h.processes = [self.first, FakeProcess(["接着跑"])]
        return h

    def resume_when_paused(self, h, also=lambda: None):
        original = h.queue._on_log

        def on_log(text):
            original(text)
            if text.startswith("[暂停]"):
                also()
                h.queue.resume()

        h.queue._on_log = on_log

    def test_pause_ends_the_process_and_resume_starts_it_again(self):
        h = self.make()
        self.resume_when_paused(h)
        self.assertTrue(h.queue.run())
        self.assertEqual(self.results, [True])
        self.assertEqual(self.first.calls[0], "terminate")
        self.assertEqual(h.commands, [["task", "farm"], ["task", "farm", "--resume"]])
        self.assertEqual(h.shown, ["\n===== 波动门 =====", "一",
                                   "[暂停] 已停止操作并释放按键，继续时将重新核对角色", "接着跑"])
        self.assertEqual(h.happened, [("started", "farm"), ("resumed", "farm", True),
                                      ("finished", "farm", True, 0.0), ("all", True, 0.0)])

    def test_keys_are_released_when_pausing(self):
        h = self.make(first_lines=(E.encode("key", state="down", vk=0x27), "二"))
        seen = []
        self.resume_when_paused(h, also=lambda: seen.append(list(h.released)))
        h.queue.run()
        self.assertEqual(seen, [[0x27]])

    def test_without_saved_progress_the_task_starts_over(self):
        h = self.make(progress=False)
        self.resume_when_paused(h)
        h.queue.run()
        self.assertEqual(h.commands, [["task", "farm"], ["task", "farm"]])
        self.assertIn(("resumed", "farm", False), h.happened)

    def test_paused_time_is_not_counted(self):
        h = self.make()
        self.first.on_line = lambda line: (setattr(h, "now", h.now + 3), line == "二" and h.queue.pause())
        self.resume_when_paused(h, also=lambda: setattr(h, "now", h.now + 100))
        h.queue.run()
        self.assertIn(("finished", "farm", True, 6.0), h.happened)
        self.assertEqual(h.happened[-1], ("all", True, 106.0))

    def test_tasks_that_cannot_pause_refuse(self):
        h = self.make(pausable=False)
        h.queue.run()
        self.assertEqual(self.results, [False])
        self.assertEqual(h.commands, [["task", "farm"]])
        self.assertEqual(self.first.calls, ["close", ("wait", 10)])

    def test_pause_is_refused_outside_a_task(self):
        h = self.make()
        self.assertFalse(h.queue.pause())
        self.resume_when_paused(h)
        h.queue.run()
        self.assertFalse(h.queue.pause())

    def test_second_pause_while_paused_is_refused(self):
        h = self.make()
        again = []
        self.resume_when_paused(h, also=lambda: again.append((h.queue.paused, h.queue.pause())))
        h.queue.run()
        self.assertEqual(again, [(True, False)])
        self.assertFalse(h.queue.paused)

    def test_pause_after_stop_is_refused(self):
        h = self.make()
        self.first.on_line = lambda line: (h.queue.stop(), self.results.append(h.queue.pause()))
        h.queue.run()
        self.assertEqual(self.results[0], False)

    def test_stop_right_after_pause_does_not_announce_a_pause(self):
        h = self.make()
        self.first.on_line = lambda line: line == "二" and (h.queue.pause(), h.queue.stop())
        self.assertFalse(h.queue.run())
        self.assertEqual(h.shown, ["\n===== 波动门 =====", "一", "\n[已停止]"])

    def test_stop_while_paused_ends_the_queue(self):
        h = self.make()
        original = h.queue._on_log
        h.queue._on_log = lambda text: (original(text), text.startswith("[暂停]") and h.queue.stop())
        self.assertFalse(h.queue.run())
        self.assertEqual(h.commands, [["task", "farm"]])
        self.assertEqual(h.shown[-1], "\n[已停止]")
        self.assertNotIn(("resumed", "farm", True), h.happened)

    def test_run_waits_until_resumed_from_another_thread(self):
        h = self.make()
        paused = threading.Event()
        original = h.queue._on_log
        h.queue._on_log = lambda text: (original(text), text.startswith("[暂停]") and paused.set())
        result = []
        worker = threading.Thread(target=lambda: result.append(h.queue.run()))
        worker.start()
        self.assertTrue(paused.wait(2))
        worker.join(0.1)
        self.assertTrue(worker.is_alive())
        self.assertEqual(len(h.commands), 1)
        h.queue.resume()
        worker.join(2)
        self.assertEqual(result, [True])

    def test_task_that_finished_just_as_it_was_paused_is_not_restarted(self):
        h = self.make()
        self.first.terminate = lambda: None
        self.assertTrue(h.queue.run())
        self.assertEqual(h.commands, [["task", "farm"]])
        self.assertFalse(h.queue.paused)

    def test_pause_state_does_not_carry_into_the_next_task(self):
        h = self.make()
        self.first.terminate = lambda: None
        h.jobs.append(R.Job("mail", "邮件领取", ["task", "mail"]))
        h.processes[1] = FakeProcess(["x"], code=2)
        h.queue.run()
        self.assertEqual(h.shown[-1], "[退出码 2]")

    def test_paused_task_does_not_report_an_exit_code(self):
        h = self.make()
        self.resume_when_paused(h)
        h.queue.run()
        self.assertFalse(any("退出码" in line for line in h.shown))


def failing(reason="进不了波动门", code=1, then=lambda: None):
    """说出原因再失败的进程。`then` 在它结束之前做，用来改断点。"""
    return FakeProcess([f"=== 中止原因：{reason} ==="], code=code, on_line=lambda line: then())


class Retrying(unittest.TestCase):
    """失败了自己再来。等待是假的，记在 `waits` 里。"""

    def queue(self, *processes, retries=3, rotation=True, marks=("银河",), **extra):
        """`marks` 是断点依次走到的地方，最后一个一直用下去；None 是没有断点。"""
        self.mark = list(marks)

        def at():
            return self.mark[0]
        more = dict(pausable=True, resume_argv=["--resume"], skip_argv=["--skip-current"], has_progress=lambda: at() is not None, mark=at,
                    stuck=lambda: at() or "") if rotation else {}
        self.job = R.Job("farm", "波动门", ["farm"], retries=retries, **more)
        self.h = Harness(processes, [self.job], **extra)
        return self.h

    def move(self):
        self.mark.pop(0)

    def said(self):
        return [line for line in self.h.shown if "[重试]" in line]

    def told(self, kind):
        return [item[2].data for item in self.h.happened if item[0] == "event" and item[2].kind == kind]

    def test_goes_on_from_the_checkpoint(self):
        h = self.queue(failing(), FakeProcess(["好了"]))
        self.assertTrue(h.queue.run())
        self.assertEqual((h.commands, h.waits), ([["farm"], ["farm", "--resume"]], [5]))
        self.assertEqual(self.said(), ["[重试] 第 1 次失败：进不了波动门。5 秒后自动重试（1/3）", "[重试] 接着断点做", "\n[重试] 波动门：重试过 1 次，做完了"])
        self.assertEqual((self.told("retry"), self.told("restarted")),
                         ([{"failures": 1, "limit": 3, "seconds": 5, "reason": "进不了波动门", "skip": ""}], [{"resume": True}]))
        self.assertEqual([item[:3] for item in h.happened if item[0] != "event"], [("started", "farm"), ("finished", "farm", True), ("all", True, 5.0)])

    def test_zero_stops_at_once(self):
        h = self.queue(failing(), retries=0)
        self.assertFalse(h.queue.run())
        self.assertEqual((len(h.commands), h.waits, self.said()), (1, [], []))

    def test_without_a_checkpoint_it_starts_over_and_then_gives_up(self):
        jobs = {"rotation": True, "marks": (None,)}, {"rotation": False}
        for kind in jobs:
            h = self.queue(*[failing() for _ in range(3)], **kind)
            h.jobs.append(R.Job("mail", "邮件", ["mail"]))
            h.processes.append(FakeProcess())
            self.assertFalse(h.queue.run())
            self.assertEqual((h.commands, h.waits), ([["farm"]] * 3 + [["mail"]], [5, 15]))       # 放弃以后做下一个
            self.assertIn("[重试] 从头开始", self.said())
            self.assertIn("[重试] 连续失败 3 次，放弃这个任务", self.said())
            self.assertEqual(self.said()[-1], "\n[重试] 波动门：重试过 2 次，没做完")

    def test_waits_grow(self):
        h = self.queue(*[failing() for _ in range(7)], retries=7, rotation=False)
        h.queue.run()
        self.assertEqual(h.waits, [5, 15, 30, 60, 60, 60])

    def test_stuck_role_is_skipped(self):
        h = self.queue(failing(), failing(), failing("切号失败"), FakeProcess([]), marks=("银河", "J"))
        h.processes[3].lines, h.processes[3].on_line = ["跳过"], lambda line: self.move()
        self.assertTrue(h.queue.run())
        self.assertEqual(h.commands[2:], [["farm", "--resume"], ["farm", "--resume", "--skip-current"]])
        self.assertEqual((h.waits, [data["skip"] for data in self.told("retry")]), ([5, 15, 30], ["", "", "银河"]))
        self.assertIn("[重试] 第 3 次失败：切号失败。30 秒后跳过银河，接着往下做（3/3）", self.said())
        self.assertEqual(self.said()[-1], "\n[重试] 波动门：重试过 3 次，跳过了 银河（切号失败），做完了")

    def test_next_role_is_counted_from_one(self):
        """跳过以后往前走了，再失败的是下一个角色：重新数，也不再带着「跳过」。"""
        h = self.queue(failing(), failing(), failing("又坏了", then=lambda: self.move()), FakeProcess(), retries=2, marks=("银河", "J"))
        self.assertTrue(h.queue.run())
        self.assertEqual(h.commands, [["farm"], ["farm", "--resume"], ["farm", "--resume", "--skip-current"], ["farm", "--resume"]])
        self.assertEqual([data["failures"] for data in self.told("retry")], [1, 2, 1])
        self.assertIn("跳过了 银河（进不了波动门），做完了", self.said()[-1])

    def test_skipping_that_does_not_help_gives_up(self):
        h = self.queue(*[failing() for _ in range(3)], retries=2)
        self.assertFalse(h.queue.run())
        self.assertEqual(len(h.commands), 3)
        self.assertIn("[重试] 跳过卡住的角色以后还是做不下去，放弃这个任务，断点留着", self.said())
        self.assertNotIn("跳过了", self.said()[-1])

    def test_progress_starts_the_count_again(self):
        h = self.queue(failing(), failing(then=lambda: self.move()), failing(), FakeProcess(), retries=3, marks=("第一趟", "第二趟"))
        self.assertTrue(h.queue.run())
        self.assertEqual([data["failures"] for data in self.told("retry")], [1, 1, 2])

    def test_going_back_and_forth_is_not_progress(self):
        """切号切到一半和回城失败时断点来回变，不能一直数不到上限。"""
        places = ["甲", "甲→乙"] * 10
        h = self.queue(*[failing(then=lambda: self.move()) for _ in range(12)], retries=3, marks=places)
        self.assertFalse(h.queue.run())
        self.assertEqual([data["failures"] for data in self.told("retry")], [1, 1, 2, 3])
        self.assertEqual(len(h.commands), 5)

    def test_pointless(self):
        h = self.queue(failing(code=R.POINTLESS))
        self.assertFalse(h.queue.run())
        self.assertEqual((len(h.commands), h.waits, self.said()), (1, [], ["[重试] 这种情况再试也一样，不重试"]))

    def test_crash_after_the_end_does_not_play_everything_again(self):
        """做完时断点已经删了，进程退出时才崩：从头再来会把打过的角色又打一遍。"""
        h = self.queue(FakeProcess([E.encode("progress", completed=2), "=== 正常完成 ==="], code=3221225477), marks=(None,))
        self.assertFalse(h.queue.run())
        self.assertEqual((len(h.commands), h.waits), (1, []))

    def test_nobody_left_to_play(self):
        """最后一个也跳过了，一趟都没打成：断点删了，任务算没做完，但不从头再来。"""
        h = self.queue(failing(), FakeProcess([E.encode("progress", completed=0), "=== 中止原因：1 个角色都跳过了，一趟都没打成 ==="], code=1,
                                              on_line=lambda line: "中止" in line and self.move()), retries=1, marks=("银河", None))
        self.assertFalse(h.queue.run())
        self.assertEqual(h.commands, [["farm"], ["farm", "--resume", "--skip-current"]])
        self.assertIn("跳过了 银河（进不了波动门），没做完", self.said()[-1])

    def test_process_that_cannot_start_is_tried_again(self):
        h = self.queue(OSError("被占用了"), FakeProcess(), rotation=False)
        self.assertTrue(h.queue.run())
        self.assertIn("[重试] 第 1 次失败：被占用了。5 秒后自动重试（1/3）", self.said())

    def test_reasons(self):
        for lines, reason in ((["Traceback", "RuntimeError: 坏了"], "RuntimeError: 坏了"), (["[中止] 无法确认当前角色", "后面的话"], "无法确认当前角色"), ([], "退出码 1"),
                              (["=== 合计 0/2 趟成功 ===", ""], "合计 0/2 趟成功"), (["[恢复] 已参与 1 个角色", "没找到城镇。"], "没找到城镇")):
            self.queue(FakeProcess(lines, code=1), FakeProcess(), rotation=False).queue.run()
            self.assertEqual(self.told("retry")[0]["reason"], reason)

    def test_stop_while_waiting(self):
        for hard in (False, True):
            h = self.queue(failing())
            h.on_wait = lambda: h.queue.stop(hard)
            self.assertFalse(h.queue.run())
            self.assertEqual((len(h.commands), self.told("restarted"), h.shown[-1]), (1, [], "\n[已停止]"))

    def test_stopped_task_is_never_restarted(self):
        h = self.queue(failing(then=lambda: self.h.queue.stop(hard=True)))
        self.assertFalse(h.queue.run())
        self.assertEqual((len(h.commands), h.waits, self.said()), (1, [], []))

    def test_pause_while_waiting(self):
        """等着重试时也能暂停；用户点了继续就马上接着做，失败次数重新数。"""
        h = self.queue(failing(), failing(), failing(), FakeProcess(), retries=2)
        paused = []

        def pause():
            if len(h.waits) == 2:
                paused.append(h.queue.pause())
        h.on_wait = pause
        show = h.queue._on_log
        h.queue._on_log = lambda text: (show(text), text.startswith("[暂停]") and (setattr(h, "now", h.now + 100), h.queue.resume()))
        self.assertTrue(h.queue.run())
        self.assertEqual((paused, h.waits), ([True], [5, 15, 5]))
        self.assertEqual(h.commands[2], ["farm", "--resume"])                       # 本来要跳过的，用户来看过了就再试一次
        self.assertNotIn("跳过了", self.said()[-1])
        self.assertIn(("finished", "farm", True, 25.0), h.happened)                 # 暂停的时间不算

    def test_tasks_that_cannot_pause_refuse_while_waiting_too(self):
        h = self.queue(failing(), FakeProcess(), rotation=False)
        paused = []
        h.on_wait = lambda: paused.append(h.queue.pause())
        self.assertTrue(h.queue.run())
        self.assertEqual(paused, [False])

    # 连不上服务器

    def cut(self, then=lambda: None):
        return failing("联系不上服务器", cloud.CUT, then)

    def test_offline_is_not_a_failure(self):
        """等到通了再照原来的命令来一次：不占重试次数，不跳过角色，设成失败就停的也等。"""
        for retries in (0, 3):
            answers = [False] * 10 + [True] * 9
            h = self.queue(*[self.cut() for _ in range(5)], FakeProcess(["好了"]), retries=retries, online=lambda: answers.pop(0))
            self.assertTrue(h.queue.run())
            self.assertEqual((h.commands, h.waits), ([["farm"]] * 6, [30] * 15))
            self.assertEqual((self.said(), self.told("retry"), self.told("offline")[0], self.told("online")[0]),
                             ([], [], {"seconds": 3600, "reason": "联系不上服务器"}, {"seconds": 330}))
            self.assertFalse(any("退出码" in line for line in h.shown))

    def test_offline_before_the_process_starts(self):
        h = self.queue(cloud.Unreachable("连不上"), FakeProcess(), rotation=False)
        self.assertTrue(h.queue.run())
        self.assertEqual(h.waits, [30])

    def test_offline_halfway_goes_on_from_the_checkpoint(self):
        h = self.queue(self.cut(self.move), FakeProcess(), marks=("银河", "塞特"))
        self.assertTrue(h.queue.run())
        self.assertEqual(h.commands, [["farm"], ["farm", "--resume"]])

    def test_offline_while_skipping_a_role(self):
        """正要跳过一个角色时断网：通了还是跳过它。跳过以后往前走了才断的，不能再多跳一个。"""
        for moves, after in ((False, ["farm", "--resume", "--skip-current"]), (True, ["farm", "--resume"])):
            h = self.queue(failing(), self.cut(self.move if moves else lambda: None), FakeProcess(), retries=1, marks=("银河", "塞特"))
            self.assertTrue(h.queue.run())
            self.assertEqual(h.commands[1:], [["farm", "--resume", "--skip-current"], after])
            self.assertIn("跳过了 银河", self.said()[-1])

    def test_offline_too_long(self):
        """最多等一小时，几个任务合起来算；中间联系上过就重新算。"""
        jobs = [R.Job(name, name, [name], retries=3) for name in "甲乙丙"]
        kept = FakeProcess([E.encode("kept", text="回执")], code=cloud.CUT)
        h = Harness([self.cut(), self.cut(), kept, FakeProcess()], jobs, online=lambda: len(h.commands) == 3)
        self.assertFalse(h.queue.run())
        self.assertEqual((h.commands, len(h.waits)), ([["甲"], ["乙"], ["丙"], ["丙"]], 121))
        self.assertEqual([item[2] for item in h.happened if item[0] == "finished"], [False, False, True])
        self.assertEqual(sum("放弃这个任务" in line for line in h.shown), 2)

    def test_offline_and_stopped_or_wrapped_up(self):
        for act in ("stop", "wrap"):
            with tempfile.TemporaryDirectory() as folder:
                h = self.queue(self.cut(), called_off=Path(folder) / "收工", online=lambda: self.fail("不用再看了"))
                h.on_wait = h.queue.stop if act == "stop" else h.queue.wrap_up
                self.assertFalse(h.queue.run())
                self.assertEqual((len(h.commands), h.waits), (1, [30]))

    def test_offline_and_paused(self):
        h = self.queue(self.cut(), FakeProcess())
        h.on_wait = h.queue.pause
        show = h.queue._on_log
        h.queue._on_log = lambda text: (show(text), text.startswith("[暂停]") and h.queue.resume())
        self.assertTrue(h.queue.run())
        self.assertEqual((len(h.commands), h.waits), (2, [30]))

    def test_offline_after_everybody_played(self):
        h = self.queue(FakeProcess([E.encode("progress"), "断了"], code=cloud.CUT, on_line=lambda line: line == "断了" and self.move()), marks=("银河", None))
        self.assertFalse(h.queue.run())
        self.assertEqual((len(h.commands), h.waits), (1, []))

    def test_receipt_is_kept(self):
        """回执交给下一个任务，不给界面和反馈包看；空的是被拒绝了。"""
        kept = []
        h = self.queue(FakeProcess([E.encode("kept", text="回执"), E.encode("kept", text="")], code=R.POINTLESS), keep=kept.append)
        h.queue.run()
        self.assertEqual((kept, self.told("kept"), any("回执" in line for line in h.shown)), (["回执", ""], [], False))

    def test_real_waiting_ends_at_once(self):
        for act in ("stop", "pause"):
            h = self.queue(failing(), FakeProcess())
            h.queue._wait = R._wait
            show, waiting, paused = h.queue._on_log, threading.Event(), threading.Event()
            h.queue._on_log = lambda text: (show(text), "秒后" in text and waiting.set(), text.startswith("[暂停]") and paused.set())
            worker = threading.Thread(target=h.queue.run, daemon=True)
            worker.start()
            self.assertTrue(waiting.wait(5))
            getattr(h.queue, act)()
            if act == "pause":
                self.assertTrue(paused.wait(3))
                h.queue.stop()
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(h.commands), 1)


class Logging(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "out"

    def read(self):
        return (self.folder / "运行日志.log").read_text(encoding="utf-8").splitlines()

    def test_everything_goes_to_the_file_with_a_timestamp(self):
        h = Harness([FakeProcess(["第一行", E.encode("progress", run=1)])], log_folder=self.folder, version="3.0.0")
        h.queue.run()
        lines = self.read()
        self.assertRegex(lines[0], r"^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\] \[任务\] 安娜小助手 3\.0\.0，共 1 个任务$")
        self.assertEqual([line.split("] ", 1)[1] for line in lines[1:]],
                         ["===== 波动门 =====", "第一行", "[任务] 波动门 成功，耗时 0.0s", "[结束] 全部成功，耗时 0.0s"])

    def test_summary_lines_are_only_in_the_file(self):
        h = Harness([FakeProcess(["x"], code=1)], log_folder=self.folder)
        h.queue.run()
        self.assertFalse(any("[结束]" in line or "耗时" in line for line in h.shown))
        self.assertTrue(self.read()[-1].endswith("[结束] 有任务未完成，耗时 0.0s"))
        self.assertTrue(self.read()[-2].endswith("[任务] 波动门 未完成，耗时 0.0s"))

    def test_colour_codes_and_blank_lines_are_left_out_of_the_file(self):
        h = Harness([FakeProcess(["\x1b[31m红字\x1b[0m", "", "   "])], log_folder=self.folder)
        h.queue.run()
        self.assertEqual(h.shown[1:], ["\x1b[31m红字\x1b[0m", "", "   "])
        self.assertEqual([line.split("] ", 1)[1] for line in self.read()[1:3]], ["===== 波动门 =====", "红字"])

    def test_file_is_closed_when_the_queue_ends(self):
        h = Harness([FakeProcess(["x"])], log_folder=self.folder)
        h.queue.run()
        self.assertIsNone(h.queue._file_log)
        os.replace(self.folder / "运行日志.log", self.folder / "moved.log")      # 文件没被占着才能改名

    def test_log_appends_across_runs(self):
        Harness([FakeProcess(["第一次"])], log_folder=self.folder).queue.run()
        Harness([FakeProcess(["第二次"])], log_folder=self.folder).queue.run()
        text = "\n".join(self.read())
        self.assertIn("第一次", text)
        self.assertIn("第二次", text)

    def test_without_a_folder_nothing_is_written(self):
        h = Harness([FakeProcess(["x"])])
        h.queue.run()
        self.assertFalse(self.folder.exists())

    def test_folder_that_cannot_be_created_only_warns(self):
        blocker = Path(self.tmp.name) / "文件"
        blocker.write_text("x")
        h = Harness([FakeProcess(["x"])], log_folder=blocker / "out")
        self.assertTrue(h.queue.run())
        self.assertEqual(h.shown[0], "[警告] 无法创建日志文件，本次仅显示在窗口中")
        self.assertIn("x", h.shown)

    def test_write_failure_warns_once_and_the_task_goes_on(self):
        h = Harness([FakeProcess(["一", "二", "三"])], log_folder=self.folder)
        original = R.TaskLog.write_line

        def failing(log, text):
            if text == "一":
                raise OSError("磁盘满了")
            original(log, text)

        R.TaskLog.write_line = failing
        self.addCleanup(setattr, R.TaskLog, "write_line", original)
        self.assertTrue(h.queue.run())
        self.assertEqual(h.shown[1:], ["一", "[警告] 日志写入失败，后续仅显示在窗口中", "二", "三"])
        self.assertFalse(any("二" in line for line in self.read()))

    def test_log_rotates_and_keeps_two_backups(self):
        log = R.TaskLog(self.folder)
        self.addCleanup(log.close)
        self.assertEqual((log.maxBytes, log.backupCount), (2 * 1024 * 1024, 2))
        log.maxBytes = 200
        for index in range(40):
            log.write_line(f"第 {index} 行，凑一点长度凑一点长度")
        log.close()
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         ["运行日志.log", "运行日志.log.1", "运行日志.log.2"])


@unittest.skipUnless(os.name == "nt", "任务进程只在 Windows 上跑")
class RealProcess(unittest.TestCase):
    """用真实的进程跑一遍，子进程只打印几行字，不碰游戏和输入。"""

    def run_script(self, script, **extra):
        h = Harness([], [R.Job("demo", "演示", [sys.executable, "-c", script], **extra)])
        h.queue._spawn = R.spawn
        return h

    def test_output_events_and_exit_code_come_through(self):
        h = self.run_script(
            "import os, sys\n"
            "print('中文输出')\n"
            "print(os.environ['ANNA_EVENTS'], sys.stdout.encoding.lower(), sys.stdin.read() == '')\n"
            "print('@anna {\"kind\":\"progress\",\"run\":1}')\n"
            "print('@anna {\"kind\":\"key\",\"state\":\"down\",\"vk\":39}')\n"
            "print('写到错误输出', file=sys.stderr)\n"
            "sys.exit(4)\n")
        self.assertFalse(h.queue.run())
        self.assertIn("中文输出", h.shown)
        self.assertIn("1 utf-8 True", h.shown)
        self.assertIn("写到错误输出", h.shown)
        self.assertEqual(h.shown[-1], "[退出码 4]")
        self.assertIn(("event", "demo", E.Event("progress", {"run": 1})), h.happened)
        self.assertEqual(h.released, [39])

    def test_stop_ends_a_running_process_quickly(self):
        h = self.run_script("import time\nprint('开始', flush=True)\ntime.sleep(60)\n")
        original = h.queue._on_log
        h.queue._on_log = lambda text: (original(text), text == "开始" and h.queue.stop(hard=True))
        worker = threading.Thread(target=h.queue.run)
        worker.start()
        worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(h.shown[-1], "\n[已停止]")


if __name__ == "__main__":
    unittest.main()
