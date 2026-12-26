"""诊断记录：任务一边跑，一边存游戏画面，并记下那一刻认出了什么、往哪走、为什么。默认关着，出问题要查原因时才开。

放在这次反馈包的 `诊断/` 里：

- `画面/000123.456.jpg`：从任务自己截的帧里抽出来的，不额外截图。文件名就是秒数，和 `日志.txt`、`按键.jsonl` 开头的秒数是
  同一个零点。整屏，有昵称和聊天，只留在本机
- `画面.jsonl`：每存一张、丢一张、删一张各记一行，用来数数。某一段既没有存也没有丢，是游戏不在前台，或者任务那时没截图
- `判断.jsonl`：`note` 记下的每一件事。`pic` 是看的就是这一张，`near` 是看的那一帧没存、这是之前最近的一张。
  值是 0、假、空的都省掉不写

任务绝不等它：主线程只复制一份画面放进队列，编码和写盘都在后台线程里；后台跟不上就把画面丢掉。任务进程随时可能被
直接结束，所以画面一张一个文件，记录写一行算一行；自动重试再起的进程接着写同一个文件夹，秒数是接着走的，不会重名。

别的模块要记东西，调 `note("名字", 键=值)` 就行，没打开时什么都不做。
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading
import time
from collections import deque
from pathlib import Path
from queue import SimpleQueue
from typing import Callable

import cv2
import numpy as np

FOLDER = "诊断"
PICTURES, INDEX, NOTES = "画面", "画面.jsonl", "判断.jsonl"

#: 平时、战斗中隔多久存一张（秒）
IDLE, FIGHT = 1.0, 0.25
#: 血条只有几像素高，靠颜色认，所以不做色度降采样。实机画面一张约 360 KB，编码约 7 毫秒
JPEG = (cv2.IMWRITE_JPEG_QUALITY, 92, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444)
#: 等着写的画面最多几张，一张在内存里有 2.6 MB
PENDING = 6
#: 一次记录最多留多大、多久的画面，超过就删最早的
MAX_BYTES, MAX_SECONDS = 2 * 1024 ** 3, 2 * 3600
#: 硬盘剩余不到这么多就停下
MIN_FREE = 5 * 1024 ** 3
#: 连着这么多次写不进去就停下
FAILURES = 5
#: 本机留最近几次的记录
KEEP = 3
#: 任务结束时最多等后台线程多久（秒）
CLOSE_SECONDS = 3.0


def _stem(t: float) -> str:
    return f"{t:010.3f}"


def _time(name: str) -> float | None:
    """画面的文件名 → 秒数。不是我们存的返回 None。"""
    try:
        return float(name.removesuffix(".jpg")) if name.endswith(".jpg") else None
    except ValueError:
        return None


def _blank(value) -> bool:
    return value is None or isinstance(value, (bool, int, float, str, list, tuple, dict)) and not value


def _plain(value):
    """numpy 的数字和数组换成普通的，别的写成文字。"""
    return value.tolist() if hasattr(value, "tolist") else str(value)


class Recording:
    """一个任务进程里的诊断记录。`due` `frame` `note` `fighting` 只能在任务的主线程里调。

    `log` 也只在主线程里用：后台线程直接打印的话，会和主线程正在写的按键事件混在同一行里，界面就不知道哪些键还按着了。
    """

    def __init__(self, folder: Path, log: Callable[[str], None], since: float | None = None, *, clock: Callable[[], float] = time.monotonic,
                 free: Callable[[Path], int] = lambda folder: shutil.disk_usage(folder).free):
        self.folder = Path(folder)
        self._log, self._clock, self._free = log, clock, free
        self._since = clock() if since is None else since
        #: 游戏在不在前台。截图是按窗口在桌面上的位置裁的，不在前台时截到的是别的窗口，不能存
        self.visible: Callable[[], bool] = lambda: False
        self._every, self._next = IDLE, float("-inf")
        self._name = ""                 # 最近存的一张
        self._this = False              # 最近截的那一帧就是它
        self._off = False
        self._message = ""              # 后台线程想说的话，由主线程写进日志
        self._waiting, self._lock = 0, threading.Lock()
        self._queue: SimpleQueue = SimpleQueue()
        self._files: dict[str, object] = {}
        self._kept: deque[tuple[float, int]] | None = None      # 留着的画面：(秒数, 大小)，早的在前
        self._total = self._failed = 0
        self._thread = threading.Thread(target=self._work, name="诊断记录", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ 主线程
    def _at(self) -> float:
        return round(self._clock() - self._since, 3)

    def fighting(self, on: bool) -> None:
        self._every = FIGHT if on else IDLE
        self._next = min(self._next, self._clock() + self._every)

    def due(self) -> bool:
        """马上要截的这一帧要不要存。截之前、截之后都要在前台，免得正好在这中间切换窗口。"""
        self._this = False
        if self._message:
            self._log(self._message)
            self._message = ""
        return not self._off and self._clock() >= self._next and self.visible()

    def frame(self, image: np.ndarray) -> None:
        if self._off or not self.visible():
            return
        now = self._clock()
        self._next = self._next + self._every if now - self._next < self._every else now + self._every
        t = self._at()
        if self._waiting >= PENDING:
            self._queue.put((INDEX, {"t": t, "lost": 1}))
            return
        with self._lock:
            self._waiting += 1
        self._name, self._this = _stem(t), True
        self._queue.put((PICTURES, (t, np.array(image[:, :, :3]))))       # 复制一份：外面接着要用这一帧

    def note(self, kind: str, data: dict) -> None:
        if not self._off:
            which = {"pic" if self._this else "near": self._name} if self._name else {}
            self._queue.put((NOTES, {"t": self._at(), "kind": kind, **which, **data}))

    def close(self) -> None:
        """把排着队的写完。写不完也不多等，不能耽误任务结束。"""
        self._queue.put(None)
        self._thread.join(CLOSE_SECONDS)

    # ------------------------------------------------------------ 后台线程
    def _work(self) -> None:
        while (item := self._queue.get()) is not None:
            where, what = item
            try:
                if where == PICTURES:
                    self._picture(*what)
                elif not self._off:
                    self._line(where, what)
            except Exception as error:  # noqa: BLE001  记不上就算了，不能影响任务
                self._failed += 1
                if where == PICTURES:
                    self._try_line({"t": what[0], "lost": 1})
                if self._failed >= FAILURES:
                    self._stop(f"诊断记录写不进去（{type(error).__name__}: {error}），已经自动停下，任务不受影响")
            finally:
                if where == PICTURES:
                    with self._lock:
                        self._waiting -= 1
        for file in self._files.values():
            file.close()

    def _stop(self, reason: str) -> None:
        if not self._off:
            self._off, self._message = True, f"[诊断] {reason}"
            self._try_line({"t": self._at(), "stopped": reason})

    def _line(self, name: str, data: dict) -> None:
        file = self._files.get(name)
        if file is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            file = self._files[name] = open(self.folder / name, "a", encoding="utf-8", buffering=1)  # noqa: SIM115  写一行就交给系统，进程被结束也还在
        file.write(json.dumps({key: value for key, value in data.items() if key == "t" or not _blank(value)}, ensure_ascii=False, separators=(",", ":"), default=_plain) + "\n")

    def _try_line(self, data: dict) -> None:
        try:
            self._line(INDEX, data)
        except Exception:  # noqa: BLE001
            pass

    def _picture(self, t: float, image: np.ndarray) -> None:
        if self._off:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        if self._free(self.folder) < MIN_FREE:
            self._stop(f"硬盘剩余不到 {MIN_FREE // 1024 ** 3} GB，诊断记录已经自动停下，任务不受影响")
            return
        if self._kept is None:
            self._open()
        ok, data = cv2.imencode(".jpg", image, JPEG)
        if not ok:
            raise OSError("画面压缩不了")
        path = self.folder / PICTURES / f"{_stem(t)}.jpg"
        half = path.with_suffix(".tmp")                     # 先写到旁边再改名，写到一半被结束也不会留下半张图
        half.write_bytes(data)
        os.replace(half, path)
        self._failed = 0
        self._kept.append((t, len(data)))
        self._total += len(data)
        self._line(INDEX, {"t": t, "pic": path.stem})
        self._trim(t)

    def _open(self) -> None:
        """存第一张之前：看看前面的进程已经存了多少，再清掉太早的记录。真的要存画面了才清，免得几次没开始成的运行把有用的挤掉。"""
        folder = self.folder / PICTURES
        folder.mkdir(exist_ok=True)
        found = []
        with os.scandir(folder) as entries:
            for entry in entries:
                t = _time(entry.name)
                if t is not None:
                    found.append((t, entry.stat().st_size))
                elif entry.name.endswith(".tmp"):
                    os.unlink(entry.path)
        self._kept = deque(sorted(found))
        self._total = sum(size for _t, size in found)
        threading.Thread(target=drop_old, args=(self.folder,), daemon=True).start()     # 几千个文件要删好几秒，另开一个线程

    def _trim(self, now: float) -> None:
        while len(self._kept) > 1 and (self._total > MAX_BYTES or now - self._kept[0][0] > MAX_SECONDS):
            t, size = self._kept.popleft()
            self._total -= size
            with contextlib.suppress(OSError):          # 正被别的程序看着，删不掉就留着
                (self.folder / PICTURES / f"{_stem(t)}.jpg").unlink()
            self._line(INDEX, {"t": now, "removed": _stem(t)})


def drop_old(folder: Path) -> None:
    """只留最近几次的诊断记录，`folder` 是正在写的这一份。只删反馈包里我们自己建的那个子文件夹。"""
    if folder.name != FOLDER:
        return
    others = [path.parent for path in folder.parent.parent.glob(f"*/{FOLDER}/{PICTURES}") if path.parent != folder and (path.parent.parent / "运行.json").is_file()]
    for old in sorted(others, key=lambda path: path.parent.name, reverse=True)[KEEP - 1:]:
        shutil.rmtree(old, ignore_errors=True)


def counts(folder: Path) -> dict:
    """这一份记录存了、丢了、因为超过上限删了多少张画面。"""
    found = {"存了": 0, "丢了": 0, "删了": 0}
    try:
        lines = (Path(folder) / INDEX).read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        for word, name in (('"pic"', "存了"), ('"lost"', "丢了"), ('"removed"', "删了")):
            found[name] += word in line
    return found


# ---------------------------------------------------------------- 一个进程里只有一份，哪里都能记

_now: Recording | None = None


def start(folder: Path, log: Callable[[str], None], since: float | None = None, **more) -> Recording:
    """打开。`since` 是反馈包开始的时刻，按 `time.monotonic` 算：Windows 上它是开机以来的时间，各个进程读到的是同一个数，
    改系统时间也不影响，所以记下的秒数和日志对得上。"""
    global _now
    stop()
    _now = Recording(folder, log, since, **more)
    return _now


def stop() -> None:
    global _now
    recording, _now = _now, None
    if recording is not None:
        recording.close()


def active() -> bool:
    return _now is not None


def note(kind: str, **data) -> None:
    """记一件事。没打开时什么都不做。"""
    if _now is not None:
        _now.note(kind, data)


def fighting(on: bool) -> None:
    """战斗开始、结束：战斗中存得密一些。"""
    if _now is not None:
        _now.fighting(on)


def tap(visible: Callable[[], bool]) -> Recording | None:
    """接到截图上的那一头，没打开是 None。`visible()` 是游戏在不在前台。"""
    if _now is not None:
        _now.visible = visible
    return _now
