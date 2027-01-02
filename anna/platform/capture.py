"""截图、鼠标点击，以及截图出问题时的恢复。

截图和鼠标走 MaaFramework 的 Win32 控制器。下面的做法是旧项目进游戏试出来的：

- 画面是 BGR 顺序。
- 界面坐标都按 1280×720 写，点击前换算到控制器报告的实际尺寸。全屏下不换算的话，
  点 (1185,620) 会落到屏幕中间（2026-12-11）。MaaFramework 5.16.1 默认自己也换算一遍（截图缩到
  短边 720，坐标再按同样的倍数放大），两遍叠起来全屏会点到屏幕外，所以让它按原尺寸工作，截图由这里来缩。
- 游戏里的界面窗口能被拖动，按下以后指针只要动过一个像素就会把窗口拖走。所以点击分两步：
  先把指针移到目标并停 0.14 秒，再原地按下、等 80 毫秒、松开。0 毫秒的按下、按住时没有移动
  事件的点击会被游戏吃掉，所以按住时还要在原地移动一次。
- MaaFramework 的「按下」把指针精确放到目标，「移动」却总是落在目标左上一个像素（2026-12-23 实测）：
  面板每点一下就跳一像素。移动前先把坐标补回来，见 `aim`。
- 只在等待场景确认的阶段重连截图，不重放点击和按键。连续认不出场景约 5 秒、15 秒时
  各重连一次，第二次之前保存一张诊断图。
- 每天重置时游戏会在任何界面上弹一个提示框。所有流程都从 `GameController.frame` 拿画面，所以在那里点掉，
  后面的判断看不到它。
- 切换角色时先黑屏约 6 秒再出进度条，发出操作后的 5 秒内黑屏算正常过渡。
"""

from __future__ import annotations

import ctypes
import gc
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from anna.images import write_image
from anna.platform.window import BASE_SIZE

#: 截图方式。前者按窗口在桌面上的位置裁剪，后者直接取窗口内容、能穿透遮挡。
CAPTURE_DESKTOP = "DXGI_DesktopDup_Window"
CAPTURE_WINDOW = "FramePool"
INPUT_SEIZE = "Seize"
INPUT_NONE = "Null"

#: 点击：指针移到位后停多久再按下（秒），按下多久再松开（毫秒），点完等多久（秒）
MOVE_SETTLE = 0.14
CLICK_HOLD_MS = 80
CLICK_SETTLE = 1.0
#: 滚轮一格
WHEEL_NOTCH = 120

#: 自己弹出来的提示框：点一下等多久，最多点几下；点不掉就歇这么久再管（秒）
POPUP_SETTLE = 0.8
POPUP_TRIES = 3
POPUP_REST = 5.0
#: 每次按住多久再松开（毫秒）：短的没反应就按久一点
POPUP_HOLD_MS = (80, 160, 260)

#: 连续认不出场景多少秒后重连，依次是第一次、第二次
RECONNECT_AFTER = (5, 15)
#: 加载画面上只有一个百分比会动，卡在同一个数上好几秒很平常：这么久一点都没变，才当作截图卡住了（秒）
LOADING_STILL = 20.0
#: 认得出是在加载的时候，各个等待都先停表（`CaptureWatch.paused`）；一个阶段里最多停这么久，免得游戏真的卡死了一直等（秒）。隔多久在日志里说一声
LONGEST_LOADING, SAY_LOADING = 900.0, 60.0
#: 发出切换操作后，黑屏算作正常过渡的时长（秒）
FADE_SECONDS = 5
#: 判断画面是否静止、是否黑屏时的取样步长（像素）
SAMPLE_STEP = 12
#: 保留多少张出错时的截图
KEEP_FAILURES = 60


def connect_maa(hwnd: int, capture: str, mouse: str, keyboard: str):
    """建立并连接一个 MaaFramework 的 Win32 控制器。"""
    from maa import define
    from maa.controller import Win32Controller

    controller = Win32Controller(
        hwnd,
        getattr(define.MaaWin32ScreencapMethodEnum, capture),
        getattr(define.MaaWin32InputMethodEnum, mouse),
        getattr(define.MaaWin32InputMethodEnum, keyboard))
    controller.set_screenshot_use_raw_size(True)        # 坐标就是窗口里的像素，不让它再换算一遍
    controller.post_connection().wait()
    return controller


def shrink(frame):
    """把实际尺寸的截图缩到短边 720，和 MaaFramework 自己缩的结果一样。"""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or not frame.size:
        return frame
    height, width = frame.shape[:2]
    scale = BASE_SIZE[1] / min(width, height)
    size = int(round(width * scale)), int(round(height * scale))
    return frame if size == (width, height) else cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def primary_screen(hwnd: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """窗口画面的左上角在桌面上的位置，和主屏幕的尺寸。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    corner = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(corner)):
        raise OSError(ctypes.get_last_error(), "找不到窗口的位置")
    return (corner.x, corner.y), (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def aim(at: int, corner: int, screen: int) -> int:
    """要让指针落在窗口里的 `at`，「移动」该给什么坐标（一个方向）。算不出来就原样返回。

    MaaFramework 把桌面坐标乘 65535 除以主屏幕尺寸，去掉小数交给 Windows；Windows 再乘主屏幕尺寸
    除以 65536，向下取整。两次都往小了取，所以照原样给总是差一个像素。
    """
    for value in (at, at + 1):
        sent = int((value + corner) * 65535 / screen)
        if sent * screen >> 16 == at + corner:
            return value
    return at


#: 进副本的加载画面上，队伍第三、第四格在哪（1280×720 的左、上、宽、高，两格差多少）
PARTY_SPOT, PARTY_PITCH = (658, 30, 280, 440), 317
#: 人物卡下面那一长条暗蓝色的菱形花纹：不管队伍里有几个人、每个人读到多少，它都一样。左上角在哪（1280×720），上下左右让几个像素，多像才算
STRIP, STRIP_AT, STRIP_ROOM, STRIP_MIN = "ui/loading_strip.png", (64, 502), 4, 0.6
#: 换角色先是一片黑，中间一个小框「正在进入据点区域…」：框在哪（占画面的比例，左、上、右、下），最下面不看（全屏时可能盖着任务栏），
#: 多亮算亮，框外面最多、框里面最少亮多少
NOTE_SPOT, NOTE_BOTTOM, NOTE_LIT, NOTE_OUTSIDE, NOTE_INSIDE = (0.33, 0.25, 0.67, 0.68), 0.95, 24, 0.004, 0.04
#: 去城镇的加载画面上，两条警戒线在哪些行（1280×720）；全屏时界面的大小不一样，线会挪一点
LINES_AT = (58, 82, 2), (560, 590, 2)


def _party_cards(frame: np.ndarray) -> bool:
    """进副本时的加载画面：四格竖着的人物卡。没人的格子都是同一张暗蓝色的底，最后两格一模一样；三个人以上时认不出，当作没认出来。"""
    height, width = frame.shape[:2]
    left, top, across, down = PARTY_SPOT
    rows = np.arange(top, top + down, 8) * height // 720
    third, fourth = (frame[np.ix_(rows, np.arange(at, at + across, 8) * width // 1280)][..., :3].astype(np.int16) for at in (left, left + PARTY_PITCH))
    blue = float(fourth[..., 0].mean() - fourth[..., 2].mean())
    return 18 <= fourth.mean() <= 42 and 10 <= fourth[..., 1].std() <= 21 and 12 <= blue <= 30 and float(np.abs(third - fourth).mean()) < 3.5


def _card_strip(frame: np.ndarray) -> bool:
    """进副本时的加载画面，照人物卡下面那条花纹认：三个人、四个人的队伍也认得出（用户 2026-12-28，巴力读条太久被当成认不出画面）。"""
    from anna.vision.templates import template
    strip = template(STRIP)
    if strip is None:
        return False
    height, width = frame.shape[:2]
    (left, top), (down, across) = STRIP_AT, strip.shape[:2]
    y0, y1 = ((top - STRIP_ROOM) * height // 720, (top + down + STRIP_ROOM) * height // 720)
    band = frame[y0:y1, :, :3]
    if not 5 <= band.mean() <= 32:                      # 很暗，但不是全黑：别的画面在这里就挡掉了
        return False
    band = cv2.resize(band, (1280, down + 2 * STRIP_ROOM), interpolation=cv2.INTER_AREA)[:, left - STRIP_ROOM:left + across + STRIP_ROOM]
    return float(cv2.matchTemplate(band, strip, cv2.TM_CCOEFF_NORMED).max()) >= STRIP_MIN


def _entering_note(frame: np.ndarray) -> bool:
    """换角色时先出的那一片黑，中间一个小框写着「正在进入据点区域…」。"""
    lit = frame[::6, ::6, :3].max(axis=2) > NOTE_LIT
    height, width = lit.shape
    lit = lit[:int(height * NOTE_BOTTOM)]
    x0, y0, x1, y1 = (round(part * size) for part, size in zip(NOTE_SPOT, (width, height) * 2))
    inside = lit[y0:y1, x0:x1]
    outside = lit.sum() - inside.sum()
    return bool(inside.mean() >= NOTE_INSIDE and outside <= NOTE_OUTSIDE * lit.size)


def loading_screen(frame: np.ndarray) -> bool:
    """加载画面：一片黑里一个小框，接着上下各有一条横贯画面的黄色警戒线（换角色、去城镇），或者四格人物卡（进副本）。"""
    return bool(_warning_lines(frame) or _party_cards(frame) or _card_strip(frame) or _entering_note(frame))


def _warning_lines(frame: np.ndarray) -> bool:
    height, width = frame.shape[:2]
    for first, last, step in LINES_AT:
        lines = frame[np.arange(first, last, step) * height // 720][:, ::max(1, width // 160), :3]
        yellow = (lines[..., 0] < 85) & (lines[..., 1] > 125) & (lines[..., 2] > 150)
        if yellow.mean(axis=1).max() < 0.65:
            return False
    return True


def usable(frame) -> bool:
    """是不是一张有内容的彩色图。"""
    return isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] >= 3 and bool(frame.size)


def same_picture(before, after) -> bool:
    """两帧是不是一点都没变。游戏活着的时候，人物、特效总有一处在动。"""
    return usable(before) and usable(after) and before.shape == after.shape and np.array_equal(before[::SAMPLE_STEP, ::SAMPLE_STEP, :3], after[::SAMPLE_STEP, ::SAMPLE_STEP, :3])


class GameController:
    """一个游戏窗口的截图和鼠标。

    `recoverable=True` 时可以重连：截图中断后重新找窗口、重建控制器，持有这个对象的
    代码不用换引用。
    """

    def __init__(self, hwnd: int, *, capture: str = CAPTURE_DESKTOP, mouse: str = INPUT_SEIZE,
                 keyboard: str = INPUT_SEIZE, recoverable: bool = False,
                 connect: Callable = connect_maa,
                 sleep: Callable[[float], None] = time.sleep,
                 log: Callable[[str], None] = print,
                 on_mouse: Callable[[str], None] | None = None,
                 popup: Callable[[np.ndarray], tuple[int, int] | None] | None = None,
                 tap=None,
                 screen: Callable[[int], tuple] = primary_screen,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.hwnd = int(hwnd)
        self.recoverable = recoverable
        self._settings = (capture, mouse, keyboard)
        self._connect_raw = connect
        self._sleep, self._log, self._on_mouse = sleep, log, on_mouse
        #: 画面 → 要点掉的提示框的按钮在哪，没有是 None
        self._popup, self._clock, self._popup_rest = popup, clock, float("-inf")
        #: 点掉过几个提示框
        self.popups = 0
        self._screen = screen
        #: 诊断记录（`diagnose.Recording`）：截到的画面顺便给它一份，没开是 None
        self._tap = tap
        self._raw = None
        if recoverable:
            self._connect()
        else:
            self._raw = connect(self.hwnd, *self._settings)

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        self.close()
        return False

    def _connect(self) -> bool:
        try:
            self._raw = self._connect_raw(self.hwnd, *self._settings)
            return True
        except Exception as exc:  # noqa: BLE001
            self._log(f"[截图] 连接失败 {type(exc).__name__}")
            return False

    def _live(self):
        if self._raw is None:
            raise RuntimeError("截图控制器尚未连接")
        return self._raw

    def close(self) -> None:
        raw, self._raw = self._raw, None
        if raw is not None:
            try:
                raw.post_inactive().wait()
            except Exception:  # noqa: BLE001
                pass
            del raw
            gc.collect()

    def reconnect(self, find_game: Callable[[], int | None], window_exists: Callable[[int], bool],
                  set_target: Callable[[int], None]) -> bool:
        """重新找游戏窗口并重建控制器。原来的窗口还在时不换到别的窗口上。"""
        try:
            found = find_game()
            if not found:
                self._log("[截图] 暂未找到游戏窗口")
                return False
            if found != self.hwnd and window_exists(self.hwnd):
                self._log("[截图] 检测到不同窗口，保留原游戏窗口")
                found = self.hwnd
            self.close()
            self.hwnd = int(found)
            set_target(self.hwnd)
            return self._connect()
        except Exception as exc:  # noqa: BLE001
            self._log(f"[截图] 重建失败 {type(exc).__name__}")
            return False

    # ------------------------------------------------------------ 读

    def _shoot(self) -> np.ndarray:
        wanted = self._tap is not None and self._tap.due()
        frame = shrink(self._live().post_screencap().wait().get())
        if wanted and usable(frame):
            self._tap.frame(frame)
        return frame

    def frame(self) -> np.ndarray:
        """截一帧。上面有要点掉的提示框时先点掉，返回点掉以后的画面。"""
        frame = self._shoot()
        if self._popup is None or self._clock() < self._popup_rest:
            return frame
        for number in range(POPUP_TRIES):
            at = self._popup(frame)
            if at is None:
                self.popups += number > 0
                return frame
            self._log(f"  [提示框] 入场限制已初始化（每日、每周的重置），点确认 @ {at}")
            self.click(at, settle=POPUP_SETTLE, hold_ms=POPUP_HOLD_MS[number])
            frame = self._shoot()
        if self._popup(frame) is None:
            self.popups += 1
        else:
            self._popup_rest = self._clock() + POPUP_REST
            self._log(f"  [警告] 次数重置的提示框点了 {POPUP_TRIES} 次都没关掉，{POPUP_REST:.0f} 秒后再试")
        return frame

    def hung(self) -> bool:
        """系统说游戏窗口「未响应」。只问，不动它。"""
        try:
            return bool(ctypes.windll.user32.IsHungAppWindow(ctypes.c_void_p(self.hwnd)))
        except (AttributeError, OSError):
            return False

    def resolution(self) -> tuple[int, int]:
        """控制器报告的实际尺寸，拿不到时按 1280×720。"""
        try:
            size = self._live().resolution
            if isinstance(size, (list, tuple)) and len(size) == 2 and int(size[0]) > 0 and int(size[1]) > 0:
                return int(size[0]), int(size[1])
        except Exception:  # noqa: BLE001
            pass
        return BASE_SIZE

    def to_client(self, xy) -> tuple[int, int]:
        """把按 1280×720 写的坐标换算到实际尺寸。"""
        width, height = self.resolution()
        if (width, height) == BASE_SIZE:
            return int(xy[0]), int(xy[1])
        x = int(round(xy[0] * width / BASE_SIZE[0]))
        y = int(round(xy[1] * height / BASE_SIZE[1]))
        return max(0, min(width - 1, x)), max(0, min(height - 1, y))

    # ------------------------------------------------------------ 写

    def _mouse(self, event: str) -> None:
        if self._on_mouse is not None:
            self._on_mouse(event)

    def _aim(self, x: int, y: int) -> tuple[int, int]:
        """「移动」要给的坐标，见 `aim`。"""
        try:
            corner, size = self._screen(self.hwnd)
            return aim(x, corner[0], size[0]), aim(y, corner[1], size[1])
        except Exception:  # noqa: BLE001  量不到窗口的位置：照原样给，最多差一个像素
            return x, y

    def hover(self, xy) -> None:
        """只把指针移过去，不点。`xy` 按 1280×720 写。"""
        raw = self._live()
        raw.post_touch_move(*self._aim(*self.to_client(xy))).wait()

    def scroll(self, xy, notches: int) -> None:
        """把指针移到 `xy` 上滚滚轮，正数往上，负数往下，一格一格算。"""
        self.hover(xy)
        self._sleep(MOVE_SETTLE)
        self._live().post_scroll(0, WHEEL_NOTCH * notches).wait()

    def click(self, xy, settle: float = CLICK_SETTLE, hold_ms: int = CLICK_HOLD_MS,
              move_settle: float = MOVE_SETTLE, right: bool = False) -> None:
        """点一下。`xy` 按 1280×720 写。先把指针移到位，再在同一个像素上按下、移动一次、松开。`right` 是右键。"""
        button = {"contact": 1} if right else {}
        raw = self._live()
        x, y = self.to_client(xy)
        move = self._aim(x, y)
        raw.post_touch_move(*move).wait()
        self._sleep(move_settle)
        self._mouse("down")
        try:
            raw.post_touch_down(x, y, **button).wait()
            raw.post_touch_move(*move).wait()
            self._sleep(hold_ms / 1000.0)
        finally:                                    # 按下以后不管出什么事都要松开
            raw.post_touch_up(**button).wait()
            self._mouse("up")
        self._sleep(settle)

    def tap_key(self, vk: int, settle: float = 0.0) -> None:
        """通过控制器点按一个键。只用于界面上的键（例如 ESC），战斗按键走 `Keyboard`。"""
        self._live().post_click_key(int(vk)).wait()
        if settle:
            self._sleep(settle)


def shot_path(folder: Path, stage: str) -> Path:
    """出错的画面存成什么名字。每张都不一样：以前有的用固定的名字，下一次运行就把上一次的盖掉了，用户找不到日志里写的那张。"""
    return Path(folder) / f"error_{stage}_{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() // 1000 % 1000000:06d}.png"


def keep_recent(folder: Path) -> None:
    """只留最近的若干张。"""
    for old in sorted(Path(folder).glob("error_*.png"), key=lambda p: p.stat().st_mtime_ns)[:-KEEP_FAILURES]:
        old.unlink(missing_ok=True)


class FailureShots:
    """出错时把当时的画面存下来，只留最近的若干张。存图失败不能盖过任务本身的错误。

    `visible()` 是游戏在不在前台。截图是按窗口在桌面上的位置裁的，游戏被挡住时截到的是别的窗口，不能存。
    """

    def __init__(self, folder: Path, log: Callable[[str], None] = print, visible: Callable[[], bool] = lambda: True) -> None:
        self.folder = Path(folder)
        self._log, self._visible = log, visible

    def save(self, controller: GameController, stage: str, frame=None, reason: str = "") -> Path | None:
        reason = reason or stage
        try:
            if not usable(frame):
                if not self._visible():
                    self._log(f"[截图] {reason}。游戏不在前台，没有截图")
                    return None
                frame = controller.frame()
            path = shot_path(self.folder, stage)
            if usable(frame) and write_image(path, frame):
                self._log(f"[截图] {reason}。当时的画面已保存到 {path}")
                keep_recent(self.folder)
                return path
            self._log(f"[截图] {reason}。画面没有存上，请检查这个文件夹能不能写：{self.folder}")
        except Exception as exc:  # noqa: BLE001
            self._log(f"[截图] {reason}。画面没有存上：{exc}")
        return None


class CaptureWatch:
    """一个等待阶段的截图监视：每次读一帧并说明这帧能不能用，连续认不出时重连。

    `paused` 是这个阶段里花在加载画面上的秒数。各个等待算超时的时候要把它扣掉：看得出是在读条，读多久都接着等
    （用户 2026-12-28，进巴力读条太久，任务被当成认不出画面中止了）。

    用法：循环里 `frame = watch.read()`；拿到帧并认出了场景就调 `known()`，没认出就调
    `unknown()`；整个阶段超时调 `timeout()`。发出会引起黑屏过渡的操作后调 `transition()`。

    控制器不可重连时监视不起作用，`read()` 直接返回截到的帧。
    """

    def __init__(self, controller: GameController, stage: str, *,
                 is_foreground: Callable[[], bool],
                 focus: Callable[[], bool],
                 reconnect: Callable[[], bool],
                 folder: Path,
                 clock: Callable[[], float] = time.monotonic,
                 log: Callable[[str], None] = print) -> None:
        self.controller = controller
        self.stage = stage
        self.enabled = controller.recoverable
        self._is_foreground, self._focus, self._reconnect = is_foreground, focus, reconnect
        self._folder = Path(folder)
        self._clock, self._log = clock, log
        self.since: float | None = None
        self.attempts = 0
        self.sample: np.ndarray | None = None
        self.still_since = 0.0          # 画面从什么时候起一点都没变
        self.frame: np.ndarray | None = None
        self.diagnostic: Path | None = None
        self.loading = False
        self.paused = 0.0
        self._loading_at: float | None = None       # 上一次看到加载画面的时刻
        self._said = 0.0
        self.reason = ""
        self.started = 0.0
        self.fade_until = 0.0

    def transition(self) -> None:
        self.fade_until = self._clock() + FADE_SECONDS

    def _pause(self) -> None:
        """又看到了加载画面：从上一次看到到现在，这段时间不算。"""
        if self._loading_at is not None and self.paused < LONGEST_LOADING:
            self.paused += self.started - self._loading_at
        if self.paused - self._said >= SAY_LOADING:
            self._said = self.paused
            self._log(f"  [读条] 游戏还在加载，已经 {self.paused:.0f} 秒了，接着等" if self.paused < LONGEST_LOADING
                      else f"  [读条] 加载了 {self.paused:.0f} 秒还没好，可能卡死了，不再多等")

    def read(self) -> np.ndarray | None:
        before, self._loading_at = self._loading_at, None
        self.frame = None
        self.loading = False
        if self.enabled:
            self.started = self._clock()
            if not self._is_foreground():
                self._focus()
                if not self._is_foreground():
                    self.reason = "游戏未在前台"
                    return None
        try:
            frame = self.controller.frame()
        except Exception as exc:  # noqa: BLE001
            self.reason = f"截图异常 {type(exc).__name__}"
            return None
        if not self.enabled:
            return frame
        if not self._is_foreground():
            self.reason = "截图时焦点已变化"
            return None
        if not usable(frame):
            self.reason = "无有效截图"
            return None
        self.frame = frame
        sample = frame[::SAMPLE_STEP, ::SAMPLE_STEP, :3]
        if sample.mean() < 1 or sample.std() < 1:
            self.loading = self.started < self.fade_until
            self.reason = "黑屏或纯色"
            return None
        self.reason = "场景未识别"
        loader = loading_screen(frame)
        if loader:
            self._loading_at = before
            self._pause()
            self._loading_at = self.started
        still = self.sample is not None and np.array_equal(self.sample, sample)
        if not still:
            self.still_since = self.started
        if loader and self.started - self.still_since < LOADING_STILL:
            self.loading = True
        elif still:
            self.reason = "未识别且采样画面静止"
        self.sample = sample.copy()
        return None if loader else frame

    def known(self) -> None:
        if self.attempts:
            self._log(f"[截图/{self.stage}] 画面恢复正常了（重新连接过 {self.attempts} 次截图），不用处理")
        self.since = None
        self.attempts = 0
        if not self.loading:
            self.sample = None
        self.diagnostic = None

    def unknown(self) -> None:
        if not self.enabled:
            return
        if self.loading:
            self.known()
            return
        if self.since is None:
            self.since = self.started
        elapsed = self._clock() - self.since
        if self.attempts >= len(RECONNECT_AFTER) or elapsed < RECONNECT_AFTER[self.attempts]:
            return
        self.attempts += 1
        if self.attempts == 2:
            self._save()
        self._log(f"[截图/{self.stage}] 已经 {elapsed:.1f} 秒认不出画面（{self.reason}），可能还在加载，第 {self.attempts} 次重新连接截图")
        if not self._reconnect():
            self._log("[截图] 等待游戏窗口或下次重试")

    def timeout(self) -> None:
        if not self.enabled or self.since is None:
            return
        if self.diagnostic is None:
            self._save()
        if self.diagnostic:
            self._log(f"[截图] 一直认不出画面，当时的画面在 {self.diagnostic}")
        else:
            self._log(f"[截图] 一直认不出画面（{self.reason}），请确认游戏在前台、没有最小化")

    def _save(self) -> None:
        # 没有游戏帧时不存，免得把桌面截进去。
        if self.frame is None:
            self._log(f"[截图/{self.stage}] {self.reason}，没有画面可以保存")
            return
        path = shot_path(self._folder, self.stage)
        if write_image(path, self.frame):
            self.diagnostic = path
            self._log(f"[截图] 认不出的画面已保存到 {path}")
            keep_recent(self._folder)
