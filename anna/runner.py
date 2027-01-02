"""任务队列：一个任务一个进程，挨个跑，把输出接出来。

任务放在单独的进程里，是因为停止必须立刻生效：任务大部分时间卡在等待和截图里，
只有结束进程才能马上停下来。任务崩了也不会带走界面。

任务没做完时可以自己等一会儿再起一个进程（`Job.retries`），免得挂机一整天，却在第一个角色上就停住了。用户按了
停止、暂停、中止的不算失败，绝不自己重新开始。

定时可以要求正在跑的先收工（`wrap_up`）：不结束进程，只放一个文件，任务打完手上这一把看到了，自己回城、留好断点再退出。

这个模块不依赖界面库。界面在自己的线程里调用 `TaskQueue.run()`，通过回调拿结果；
`pause`、`resume`、`stop` 可以从别的线程调用。
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from anna import cloud, events

#: 任务进程的输出读完后，等它退出的最长时间（秒），超时强制结束
EXIT_SECONDS = 10
LOG_NAME = "运行日志.log"
LOG_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 2
#: 任务进程用这个退出码表示「再试也一样」：选项不对、断点对不上。命令行参数写错时 argparse 退出用的也是 2，正好同一个意思
POINTLESS = 2
#: 任务进程用这个退出码表示「照要求提前收工了」：没做完，但不是失败，不重试
EARLY = 30
#: 连不上服务器时隔多久看一次通了没有、最多等多久（秒）。没联系上就一直没成的几个任务合起来算
ONLINE_EVERY, ONLINE_LIMIT = 30, 3600
#: 第几次失败以后等多久再试（秒），再往后都等最后这么久
RETRY_WAITS = (5, 15, 30, 60)
#: 日志里说明为什么停下的行。「[恢复] 已参与……」是续跑成功了，不是原因
REASON = re.compile(r"中止原因：(.+?) ===|^\[启动失败\] (.+)|^\[恢复\] (?!已参与)(.+)|^\[中止\] (.+)|^\[出错\] (.+)")


class TaskLog(RotatingFileHandler):
    """把任务输出存到本地文件：一个当前文件加两个备份，每个最多 2 MB。"""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(folder / LOG_NAME, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
        self.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", "%Y-%m-%d %H:%M:%S"))

    def handleError(self, record) -> None:      # noqa: N802  标准库的方法名
        raise OSError("写入任务日志失败")

    def write_line(self, text: str) -> None:
        plain = re.sub(r"\x1b\[[0-9;]*m", "", text)
        for line in plain.splitlines():
            if line.strip():
                self.emit(logging.LogRecord("task", logging.INFO, "", 0, line, (), None))


@dataclass
class Job:
    """队列里的一个任务。"""

    key: str
    label: str
    argv: list[str]
    #: 能不能暂停后接着跑
    pausable: bool = False
    #: 接着上次的进度跑时追加的参数
    resume_argv: list[str] = field(default_factory=list)
    #: 有没有可以接着跑的进度
    has_progress: Callable[[], bool] = lambda: False
    #: 这次启动是不是接着上次的进度
    resume: bool = False
    #: 连续失败几次就放弃，0 是失败就停
    retries: int = 0
    #: 接着断点跑、但是跳过卡住的那个角色时，再追加的参数。没有角色可跳的任务是空的
    skip_argv: list[str] = field(default_factory=list)
    #: 断点走到哪了，只用来比较「和上次失败时一样不一样」。没有断点返回 None
    mark: Callable[[], object] = lambda: None
    #: 断点停在哪个角色上，写给人看
    stuck: Callable[[], str] = lambda: ""
    #: 这次启动要不要跳过卡住的角色
    skip: bool = False
    #: 合着打的是哪几个任务，只做一个的是空的
    members: tuple[str, ...] = ()

    def command(self) -> list[str]:
        return [*self.argv, *(self.resume_argv if self.resume else []), *(self.skip_argv if self.resume and self.skip else [])]


class Retries:
    """一个任务失败以后还试不试。

    「连续失败」看有没有往前走：断点到了一个从没失败过的地方，就从 1 重新数。和所有失败过的地方比，不能只和上一次比：
    切号切到一半失败和回城失败，断点会来回变，只比上一次就永远数不到上限。
    """

    def __init__(self, job: Job) -> None:
        self._job = job
        self._seen: list = []               # 失败时断点到过的地方
        self.failures = 0                   # 在同一个地方连续失败了几次
        self.again = 0                      # 一共重试了几次
        self.skipped: list[str] = []        # 跳过了谁、为什么
        self._skipping = ""

    def start_over(self) -> None:
        """用户自己点了继续，重新数。"""
        self._seen.clear()
        self.failures, self._skipping = 0, ""

    def ended(self, ok: bool) -> bool:
        """进程结束了。返回断点有没有往前走；跳过了角色又往前走了，才算真的跳过了。"""
        forward = ok or self._job.mark() not in self._seen
        if self._skipping and forward:
            self.skipped.append(self._skipping)
        self._skipping = ""
        return forward

    def failed(self, reason: str) -> str:
        """失败了，安排下一次怎么启动。返回空的就再试，不然是放弃的说明。"""
        job, skipping = self._job, self._skipping
        if self.ended(False):
            self._seen.append(job.mark())
            self.failures = 0
        elif skipping:
            return "跳过卡住的角色以后还是做不下去，放弃这个任务，断点留着"
        self.failures += 1
        job.resume, job.skip = bool(job.has_progress()), False
        if self.failures >= job.retries:
            if not (job.skip_argv and job.resume):
                return f"连续失败 {self.failures} 次，放弃这个任务"
            job.skip = True
            self._skipping = f"{job.stuck() or '卡住的角色'}（{reason}）"
        return ""

    @property
    def seconds(self) -> int:
        return RETRY_WAITS[min(self.failures, len(RETRY_WAITS)) - 1]


def spawn(command: list[str], cwd: Path | None = None, core: bytes = b"", notes: dict[str, str] | None = None) -> subprocess.Popen:
    """启动一个任务进程：不弹黑窗口，输出按行、按 UTF-8 接出来。`core` 从标准输入交过去，不经过硬盘。`notes` 是 `cloud.Shared.notes`。"""
    env = os.environ.copy()
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", events.ENV: "1"})
    env.pop(cloud.ENV, None)
    if core:
        env[cloud.ENV] = "stdin"
    for name in (cloud.KEPT, cloud.FREE):
        env.pop(name, None)
    env.update({name: note for name, note in (notes or {}).items() if note})
    process = subprocess.Popen(
        command, cwd=str(cwd) if cwd else None, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE if core else subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if core:
        for give in (lambda: process.stdin.buffer.write(core), process.stdin.close):
            try:
                give()
            except OSError:             # 进程一起来就退出了，为什么写在它的输出里
                pass
    return process


def _nothing(*args) -> None:
    pass


def _wait(event: threading.Event, seconds: float) -> None:
    """等一会儿，`event` 一来就不等了。分成小段等：Windows 上一整段等完之前按 Ctrl+C 没有反应。"""
    any(event.wait(0.5) for _ in range(round(seconds * 2)))


class TaskQueue:
    def __init__(self, jobs: list[Job], *,
                 release_key: Callable[[int], object],
                 release_mouse: Callable[[], object],
                 spawn: Callable[[list[str]], object] = spawn,
                 log_folder: Path | None = None,
                 called_off: Path | None = None,
                 online: Callable[[], bool] = lambda: True,
                 keep: Callable[[str], object] = _nothing,
                 version: str = "",
                 clock: Callable[[], float] = time.time,
                 wait: Callable[[threading.Event, float], object] = _wait,
                 on_log: Callable[[str], None] = _nothing,
                 on_event: Callable[[Job, events.Event], None] = _nothing,
                 on_input: Callable[[Job, events.Event], None] = _nothing,
                 on_job_started: Callable[[Job], None] = _nothing,
                 on_job_resumed: Callable[[Job], None] = _nothing,
                 on_job_finished: Callable[[Job, bool, float], None] = _nothing,
                 on_finished: Callable[[bool, float], None] = _nothing) -> None:
        self._jobs = jobs
        self._release_key, self._release_mouse = release_key, release_mouse
        self._spawn = spawn
        self._log_folder = log_folder
        self._called_off = called_off       # 放在这里的文件告诉任务收工
        self._online, self._keep = online, keep     # 看服务器通了没有；记下任务进程交来的回执，空的是作废
        self._cut_since: float | None = None        # 从什么时候起联系不上服务器
        self._wrap = False
        self._version = version
        self._clock, self._wait = clock, wait
        self._on_log, self._on_event, self._on_input = on_log, on_event, on_input
        self._on_job_started, self._on_job_resumed = on_job_started, on_job_resumed
        self._on_job_finished, self._on_finished = on_job_finished, on_finished
        self._file_log: TaskLog | None = None
        self._stop = False
        self._interrupted = False
        self._can_pause = False
        self._resume = threading.Event()
        self._resume.set()
        #: 等着重试的时候收到了停止或暂停，马上醒过来
        self._wake = threading.Event()
        self._process = None
        self._reason = ""                   # 上一个进程为什么停下
        self._moved = False                 # 这个任务报过进度，也就是存过断点

    # ------------------------------------------------------------ 外部控制

    @property
    def stopped(self) -> bool:
        return self._stop

    @property
    def paused(self) -> bool:
        return not self._resume.is_set()

    @property
    def wrapped(self) -> bool:
        """被要求收工了。"""
        return self._wrap

    def wrap_up(self) -> bool:
        """让正在做的任务打完手上这一把就收工，队列里后面的也不做了。已经要求过、停了、暂停着、放不了文件的返回假。"""
        if self._called_off is None or self._wrap or self._stop or self.paused:
            return False
        try:
            self._called_off.parent.mkdir(parents=True, exist_ok=True)
            self._called_off.touch()
        except OSError:
            return False
        self._wrap = True
        self._wake.set()                    # 正等着重试的话不用等了
        return True

    def _clear_call(self) -> None:
        if self._called_off is not None:
            try:
                self._called_off.unlink(missing_ok=True)
            except OSError:
                pass

    def pause(self) -> bool:
        """暂停当前任务：结束它的进程，等 `resume` 后从保存的进度接着跑。不能暂停时返回 False。"""
        if not self._can_pause or self._stop or self.paused:
            return False
        self._resume.clear()
        self._interrupted = True
        self._wake.set()
        self._end_process(hard=False)
        return True

    def resume(self) -> None:
        self._resume.set()

    def stop(self, hard: bool = False) -> None:
        """停止整个队列。`hard=True`（强制中止热键）直接杀进程。"""
        self._stop = True
        self._resume.set()
        self._wake.set()
        self._end_process(hard)

    def _end_process(self, hard: bool) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.kill() if hard else process.terminate()
            except Exception:  # noqa: BLE001  进程可能正好自己退出了
                pass

    # ------------------------------------------------------------ 日志

    def _report(self, text: str, *, show: bool = True) -> None:
        if show:
            self._on_log(text)
        if self._file_log is not None:
            try:
                self._file_log.write_line(text)
            except OSError:
                self._close_log()
                self._on_log("[警告] 日志写入失败，后续仅显示在窗口中")

    def _close_log(self) -> None:
        log, self._file_log = self._file_log, None
        if log is not None:
            try:
                log.close()
            except OSError:
                pass

    # ------------------------------------------------------------ 运行

    def run(self) -> bool:
        """把队列跑完，返回是否全部成功。会一直占着调用它的线程。"""
        if self._log_folder is not None:
            try:
                self._file_log = TaskLog(self._log_folder)
            except OSError:
                self._on_log("[警告] 无法创建日志文件，本次仅显示在窗口中")
        self._clear_call()                  # 上次没收拾掉的，不能一开始就收工
        try:
            self._report(f"[任务] 安娜小助手 {self._version}，共 {len(self._jobs)} 个任务", show=False)
            return self._run_all()
        finally:
            self._clear_call()
            self._close_log()

    def _run_all(self) -> bool:
        started = self._clock()
        all_ok = True
        summary = []
        for job in self._jobs:
            if self._stop:
                all_ok = False
                break
            if self._wrap:
                self._report(f"\n[收工] {job.label}这次不做了")
                all_ok = False
                continue
            self._report(f"\n===== {job.label} =====")
            self._can_pause = job.pausable
            self._on_job_started(job)
            job_started = self._clock()
            retries = Retries(job)
            ok, paused = self._run_job(job, retries)
            self._can_pause = False
            self._interrupted = False
            self._resume.set()
            seconds = self._clock() - job_started - paused
            if self._stop:
                ok = False
            if retries.again:
                skipped = f"，跳过了 {'、'.join(retries.skipped)}" if retries.skipped else ""
                summary.append(f"[重试] {job.label}：重试过 {retries.again} 次{skipped}，{'做完了' if ok else '没做完'}")
            self._report(f"[任务] {job.label} {'成功' if ok else '未完成'}，耗时 {seconds:.1f}s", show=False)
            self._on_job_finished(job, ok, seconds)
            all_ok = all_ok and ok
        if summary:
            self._report("\n" + "\n".join(summary))
        if self._stop:
            self._report("\n[已停止]")
        total = self._clock() - started
        self._report(f"[结束] {'全部成功' if all_ok else '有任务未完成'}，耗时 {total:.1f}s", show=False)
        self._on_finished(all_ok, total)
        return all_ok

    def _run_job(self, job: Job, retries: Retries) -> tuple[bool, float]:
        """做一个任务，中间可能暂停、可能失败了重试。返回 (做完没有, 暂停了多久)。"""
        paused = 0.0
        self._moved = False
        while True:
            before = job.mark()
            code = self._run_one(job)
            if self._stop:
                return False, paused
            if code in (0, EARLY):
                retries.ended(True)
                return code == 0, paused
            if code == cloud.CUT and not self._interrupted:
                if not self._get_online(job, retries, before):
                    return False, paused
                if not self._interrupted:
                    continue
            elif not self._interrupted:
                if self._wrap or not self._try_again(job, retries, code) or self._stop or self._wrap:
                    return False, paused
                if not self._interrupted:
                    continue
            else:
                retries.ended(False)
            pause_started = self._clock()
            self._report("[暂停] 已停止操作并释放按键，继续时将重新核对角色")
            self._resume.wait()
            paused += self._clock() - pause_started
            if self._stop:
                return False, paused
            self._interrupted = False
            retries.start_over()
            job.resume, job.skip = bool(job.has_progress()), False
            self._on_job_resumed(job)

    def _done_before_it_failed(self, job: Job) -> bool:
        """断点只在每个角色都做完或者跳过了才删掉，从头再来会把打过的角色又打一遍。"""
        return bool(self._moved and job.resume_argv and not job.has_progress())

    def _get_online(self, job: Job, retries: Retries, before: object) -> bool:
        """联系不上服务器：不算失败，等通了接着做。`before` 是进程启动时断点在哪。返回假是不做了：等太久、停止、收工；等的时候暂停了也返回真。"""
        if self._wrap or self._done_before_it_failed(job):
            return False
        if job.mark() != before:            # 做到一半断的，从断点接着；一开始就没连上的，照原来的命令再来一次
            retries.ended(False)
            job.resume, job.skip = bool(job.has_progress()), False
        started = self._clock()
        if self._cut_since is None:
            self._cut_since = started
        until = self._cut_since + ONLINE_LIMIT
        if started < until:
            self._on_event(job, events.Event("offline", {"seconds": round(until - started), "reason": self._reason}))
            self._report(f"[联网] 等网络恢复后自动接着做，最多再等 {round((until - started) / 60)} 分钟")
        while not (self._stop or self._wrap or self._interrupted):
            if self._clock() >= until:
                self._report(f"[联网] 等了 {ONLINE_LIMIT // 60} 分钟还是连不上服务器，放弃这个任务")
                return False
            self._wake.clear()
            if not (self._stop or self._wrap or self._interrupted):
                self._wait(self._wake, ONLINE_EVERY)
            if not (self._stop or self._wrap or self._interrupted) and self._online():
                self._on_event(job, events.Event("online", {"seconds": round(self._clock() - started)}))
                self._report(f"[联网] 又能连上服务器了，{'接着断点做' if job.resume else '开始做'}")
                return True
        return not (self._stop or self._wrap)

    def _try_again(self, job: Job, retries: Retries, code: int | None) -> bool:
        """失败以后决定还试不试，要试就先等一会儿。等的时候被停止或暂停也返回真，由外面处理。"""
        if not job.retries:
            return False
        if code == POINTLESS:
            self._report("[重试] 这种情况再试也一样，不重试")
            return False
        if self._done_before_it_failed(job):
            retries.ended(True)
            self._report("[重试] 该打的角色都试过了，没有能接着做的，不重试")
            return False
        given_up = retries.failed(self._reason)
        if given_up:
            self._report(f"[重试] {given_up}")
            return False
        seconds, count = retries.seconds, f"{retries.failures}/{job.retries}"
        how = f"跳过{job.stuck() or '卡住的角色'}，接着往下做" if job.skip else "自动重试"
        self._on_event(job, events.Event("retry", {"failures": retries.failures, "limit": job.retries, "seconds": seconds, "reason": self._reason,
                                                   "skip": job.stuck() if job.skip else ""}))
        self._report(f"[重试] 第 {retries.failures} 次失败：{self._reason}。{seconds} 秒后{how}（{count}）")
        self._wake.clear()
        if not (self._stop or self._interrupted):
            self._wait(self._wake, seconds)
        if not (self._stop or self._interrupted):
            retries.again += 1
            self._report(f"[重试] {'接着断点做' if job.resume else '从头开始'}")
            self._on_event(job, events.Event("restarted", {"resume": job.resume}))
        return True

    def _run_one(self, job: Job) -> int | None:
        """跑一个进程，返回退出码，没启动起来是 None。为什么停下记在 `_reason` 里。"""
        try:
            process = self._spawn(job.command())
        except Exception as exc:  # noqa: BLE001
            self._report(f"[启动失败] {exc}")
            self._reason = str(exc)
            return getattr(exc, "code", None)       # 见 `cloud.Refused`
        self._process = process
        if self._stop or self._interrupted:        # 启动的那一瞬间收到了停止或暂停
            process.terminate()
        held = events.HeldInputs()
        reason = last = ""
        try:
            for raw in process.stdout:
                line = raw.rstrip("\r\n")
                event = events.decode(line)
                if event is None:
                    self._report(line)
                    last = line.strip(" =") or last
                    found = REASON.search(line)
                    reason = next(filter(None, found.groups())) if found else reason
                elif held.feed(event):
                    self._on_input(job, event)
                elif event.kind == "kept":          # 只给下一个进程用，不写进日志和反馈包
                    self._cut_since = None
                    self._keep(str(event.data.get("text", "")))
                else:
                    self._moved = self._moved or event.kind == "progress"
                    self._on_event(job, event)
        except Exception as exc:  # noqa: BLE001
            self._report(f"[读取输出失败] {exc}")
        finally:
            process.stdout.close()
            try:
                process.wait(timeout=EXIT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            self._process = None
            held.release(self._release_key, self._release_mouse)
        code = process.returncode
        self._reason = (reason or last).rstrip("。") or f"退出码 {code}"      # 没写明原因的，最后说的那句话多半就是
        if code not in (0, EARLY, cloud.CUT) and not self._stop and not self._interrupted:
            self._report(f"[退出码 {code}]")
        return code
