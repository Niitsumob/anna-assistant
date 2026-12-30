"""反馈包：每次运行自动记下来的数据，出了问题照着它查。

放在 `用户数据/反馈/<时间>-<任务>/`：

- `运行.json`：版本、环境、选项、每个任务的结果、每次重试之前失败的原因、停下的原因、这期间存下的截图的文件名
- `日志.txt`：界面上看到的日志，每行前面是从开始算起的秒数
- `事件.jsonl`：进度和奖励
- `按键.jsonl`：任务发出去的每一次按键和鼠标按下、松开
- `技能.json`：参加的角色当时的技能配置，只留在本机，交出去的时候不带
- `截图/`：这期间存下的画面。整屏，有昵称和聊天，只留在本机；用户自己把整个文件夹发给开发的人时才带上
- `诊断/`：打开了诊断记录才有，见 `diagnose`。和截图一样只留在本机

任务失败后自动重试的，全都接着记在同一个包里。

交给开发端用 `export`：去掉技能配置、截图和诊断记录，把路径里的用户名抹掉。
"""

from __future__ import annotations

import ctypes
import json
import platform
import re
import shutil
import threading
import time
from pathlib import Path

from anna import diagnose, version
from anna.config import files
from anna.config.files import Home
from anna.events import Event
from anna.platform.window import GameWindow
from anna.runner import REASON, Job

FORMAT = 1
RUN, LOG, EVENTS, INPUTS, SKILLS = "运行.json", "日志.txt", "事件.jsonl", "按键.jsonl", "技能.json"
#: 本机最多留多少个包，再多就删最早的
KEEP = 50
#: 截图最多复制多少张进包里；再早的包就不留截图了，一张有一两兆
SHOTS = "截图"
MAX_SHOTS = 20
KEEP_SHOTS = 10


def scrub(text: str) -> str:
    """抹掉路径里的用户名。"""
    return re.sub(r"(?i)([a-z]:[\\/]+(?:users|documents and settings)[\\/]+)[^\\/\r\n\"]+", r"\1…", text)


def environment(window: GameWindow | None, admin: bool) -> dict:
    """这台机器现在的情况。不含机器名、用户名。"""
    remote = False
    try:
        remote = bool(ctypes.windll.user32.GetSystemMetrics(0x1000))        # SM_REMOTESESSION：在微软远程桌面里
    except (AttributeError, OSError):
        pass
    game = None if window is None else {"画面": f"{window.client[0]}×{window.client[1]}", "全屏": window.fullscreen, "最小化": window.minimized,
                                           "HDR亮度倍数": round(window.brightness, 2)}
    return {"系统": platform.platform(), "微软远程桌面": remote, "管理员": admin, "游戏窗口": game}


class Recorder:
    """记一次运行。用 `callbacks` 包住原来的回调交给 `TaskQueue`，记录写不进去也不影响任务。"""

    def __init__(self, home: Home, jobs: list[Job], *, env: dict, options: dict, by: str = "界面", case: str = "", skills: dict | None = None,
                 diagnosing: bool = False, clock=time.monotonic, now=time.localtime):
        """`diagnosing` 是要不要诊断记录：让这几个任务的进程把画面和判断存进这个包里。"""
        self._home, self._clock = home, clock
        self._started = clock()
        self._lock = threading.Lock()
        self._files: dict[str, object] = {}
        self._shots = {path.name for path in home.shots.glob("*.png")}
        stamp = time.strftime("%Y%m%d-%H%M%S", now())
        name = f"{stamp}-{jobs[0].key if len(jobs) == 1 else 'queue'}"
        self.folder = next(folder for number in range(1000) if not (folder := home.feedback / (name + (f"-{number}" if number else ""))).exists())
        self.info = {"格式": FORMAT, "版本": version.VERSION, "提交": version.commit(), "执行者": by, "用例": case,
                     "开始": time.strftime("%Y-%m-%d %H:%M:%S", now()), "环境": env, "选项": options,
                     "任务": [{"任务": job.key, "名字": job.label, "接着上次": job.resume, "结果": "没轮到"} for job in jobs],
                     "结果": "没有正常结束", "原因": "", "用时": 0.0, "截图": []}
        self._jobs = jobs
        self._last = ""
        self._reason_before = ""            # 这个任务开始之前的原因：前面的任务留下的，重试时不能抹掉
        self._runs: set[tuple[str, int]] = set()
        self._replayed = False
        #: 诊断记录在哪。没打开，或者只有不截游戏的自检，就是 None
        self.diagnosis: Path | None = None
        recorded = [job for job in jobs if job.key != "check"] if diagnosing else []
        if recorded:
            self.diagnosis = self.folder / diagnose.FOLDER
        for job in recorded:            # 重试、暂停后继续都用同一条命令，接着写同一个文件夹
            job.argv += ["--diagnose", str(self.diagnosis), "--since", repr(self._started)]
        self.info["诊断"] = {"开着": bool(recorded), "存了": 0, "丢了": 0, "删了": 0}
        try:
            self.folder.mkdir(parents=True)
            self._save()
            if skills:
                files.write(self.folder / SKILLS, skills)
            old = packs(home)
            for pack in old[KEEP_SHOTS:]:
                shutil.rmtree(pack / SHOTS, ignore_errors=True)
            for pack in old[KEEP:]:
                shutil.rmtree(pack, ignore_errors=True)
        except OSError:
            pass

    # ------------------------------------------------------------ 写
    def _save(self) -> None:
        files.write(self.folder / RUN, self.info)

    def _at(self) -> float:
        return round(self._clock() - self._started, 3)

    def _line(self, name: str, text: str) -> None:
        with self._lock:
            try:
                file = self._files.get(name) or self._files.setdefault(name, open(self.folder / name, "a", encoding="utf-8", buffering=1))  # noqa: SIM115
                file.write(text + "\n")
            except OSError:
                pass

    def _collect(self) -> None:
        """把新存的截图复制一份进包里，这样发一个文件夹就够了，也不怕原来那张以后被清掉。"""
        for path in sorted(self._home.shots.glob("*.png"), key=lambda path: path.name):
            if path.name in self._shots or path.name in self.info["截图"]:
                continue
            self.info["截图"].append(path.name)
            if len(self.info["截图"]) <= MAX_SHOTS:
                try:
                    (self.folder / SHOTS).mkdir(exist_ok=True)
                    shutil.copy2(path, self.folder / SHOTS / path.name)
                except OSError:
                    pass

    def log(self, text: str) -> None:
        for line in text.split("\n"):
            if line.strip():
                self._line(LOG, f"{self._at():9.2f}  {line}")
                if not line.startswith(("[退出码", "[重试]", "[联网]", "[截图", "[诊断")):
                    self._last = line.strip()
                if line.startswith("[截图") and "已保存到" in line:
                    self._collect()
                found = REASON.search(line)
                if found:
                    self.info["原因"] = next(part for part in found.groups() if part)

    def event(self, kind: str, data: dict) -> None:
        self._line(EVENTS, json.dumps({"t": self._at(), "kind": kind, **data}, ensure_ascii=False))

    def _event(self, job: Job, event: Event) -> None:
        """进度、奖励和重试。续跑的进程会把断点里打过的那几趟从头报一遍给界面，记过的就不再记，不然奖励会翻倍。"""
        if event.kind == "reward":
            if event.data["step"] == "start":
                run = job.key, event.data["run"]
                self._replayed = run in self._runs
                self._runs.add(run)
            if self._replayed:
                return
        elif event.kind == "retry":
            entry = self.info["任务"][self._jobs.index(job)]
            entry.setdefault("重试", []).append({"时间": self._at(), "原因": event.data["reason"], "跳过": event.data["skip"]})
            self.info["原因"] = self._reason_before
            try:
                self._save()                # 马上存：后面助手自己也可能出事
            except OSError:
                pass
        elif event.kind == "online":            # 断过网，等了多久
            self.info["任务"][self._jobs.index(job)].setdefault("断网", []).append({"时间": self._at(), "等了": event.data["seconds"]})
            self.info["原因"] = self._reason_before
        self.event(event.kind, event.data)

    def _start(self, job: Job) -> None:
        self._reason_before = self.info["原因"]
        self._job(job, 结果="进行中")

    def input(self, kind: str, data: dict) -> None:
        self._line(INPUTS, json.dumps({"t": self._at(), "kind": kind, **data}, ensure_ascii=False))

    def _job(self, job: Job, **values) -> None:
        self.info["任务"][self._jobs.index(job)].update(values)

    def finish(self, ok: bool, stopped: bool) -> None:
        self._collect()
        if self.diagnosis is not None:
            self.info["诊断"].update(diagnose.counts(self.diagnosis))
        self.info.update(结果="中途停止" if stopped else "成功" if ok else "没做完", 用时=self._at())
        if not ok and not self.info["原因"]:
            self.info["原因"] = self._last      # 没写明原因的，最后说的那句话多半就是
        with self._lock:
            for file in self._files.values():
                file.close()
            self._files = {}
        try:
            self._save()
        except OSError:
            pass

    # ------------------------------------------------------------ 接到队列上
    def callbacks(self, stopped, **outer) -> dict:
        """`TaskQueue` 要的那组回调：先记下来，再转给 `outer` 里原来的。`stopped()` 是队列是不是被停掉的。"""
        def both(name, mine):
            then = outer.get(name)

            def call(*values):
                mine(*values)
                if then is not None:
                    then(*values)
            return call
        return {
            "on_log": both("on_log", self.log),
            "on_event": both("on_event", self._event),
            "on_input": both("on_input", lambda job, event: self.input(event.kind, event.data)),
            "on_job_started": both("on_job_started", self._start),
            "on_job_resumed": both("on_job_resumed", lambda job: self.event("resumed", {"job": job.key})),
            "on_job_finished": both("on_job_finished", lambda job, ok, seconds: self._job(job, 结果="成功" if ok else "没做完", 用时=round(seconds, 1))),
            "on_finished": both("on_finished", lambda ok, seconds: self.finish(ok, stopped())),
        }


# ---------------------------------------------------------------- 已有的包

def packs(home: Home) -> list[Path]:
    """本机的反馈包，新的在前。"""
    return sorted((path.parent for path in home.feedback.glob(f"*/{RUN}")), key=lambda path: path.name, reverse=True)


def find(home: Home, name: str) -> Path:
    """按名字找，`last` 是最近一次。找不到抛 `LookupError`。"""
    found = packs(home)
    if name == "last" and found:
        return found[0]
    for path in found:
        if path.name == name:
            return path
    raise LookupError(f"没有这个反馈包：{name}")


def export(pack: Path, target: Path) -> Path:
    """复制一份能交出去的：不带技能配置，路径里没有用户名。返回新的位置。"""
    folder = target / pack.name
    folder.mkdir(parents=True, exist_ok=True)
    for name in (RUN, LOG, EVENTS, INPUTS):
        if (pack / name).is_file():
            (folder / name).write_text(scrub((pack / name).read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    return folder
