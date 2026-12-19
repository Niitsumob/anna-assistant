"""安娜小助手 —— 图形界面。

布局参考 MaaEnd（MAA 系的 Tauri + WebView2 那套）：
    自绘标题栏 / 左侧任务卡片列表 / 中间「技能组」列 / 右侧连接·截图·日志 / 底部开始按钮

跑法（在 C:\\DSH\\AIWORK 下，必须管理员，脚本会自己提权）：
    python -m tools.ui.app
    pythonw -m tools.ui.app          # 不弹控制台

UI 只做三件事：拼参数、起子进程、显示输出。
自动化逻辑全部留在 poc/ 里，所以界面挂了也不影响刷图脚本。
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import (QLibraryInfo, QPoint, QProcess, QThread, QTranslator,
                            Qt, QTimer, Signal)
from PySide6.QtGui import QFont, QGuiApplication, QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMenu, QMessageBox,
                               QProgressDialog, QPushButton, QSizeGrip,
                               QVBoxLayout, QWidget)

from PySide6.QtWidgets import QStyle, QTabWidget
from . import characters as CHAR
from . import self_update
from . import tasks as T
from . import widgets as W
from .characters import CharacterPicker
from .gamestate import STATE_LABEL, detect as detect_state
from .gate_filter_panel import GateFilterPanel
from .hotkey import GlobalHotkey
from .paths import app_root, user_root
from .preview import PreviewWorker, capture_once
from .runner import Job, QueueRunner, progress_path
from .reward_summary import RewardSummary
from .updater import (UPDATE_REPO, check as check_update,
                      check_detailed as check_update_detailed)
from .skills import (TRIGGER_KINDS, SkillGroupEditor, SkillModel,
                     SkillOrderEditor, group_names, per_char_path)
from .skillbar_page import SkillBarCalibrator, SkillBarDialog
from .skill_names import skill_role_label
from .theme import C, FONT, FS_BASE, FS_SMALL, QSS

# 需要「人在城镇」才能跑的任务：在副本里勾它们只会白白失败
TOWN_TASKS = {"daily_all", "mail", "signin", "reward"}

WORKSPACE = app_root()
USER_ROOT = user_root()
HERE = Path(__file__).resolve().parent
# 打包版：配置跟着 exe 走（写在工作目录的 poc/ 下，用户看得见、好备份）；
# 源码版：仍然放在 tools/ui/ 下（跟原来一致）
CONFIG_PATH = (HERE / "ui_config.json") if not getattr(sys, "frozen", False) \
    else (USER_ROOT / "poc" / "ui_config.json")
SKILL_CFG = per_char_path(next(iter(CHAR.all_names()), "塞特"))
OUT_DIR = USER_ROOT / "poc" / "out"

APP_NAME = "安娜小助手"
APP_VERSION = "v2.0.6"
LOGO_ICO = WORKSPACE / "poc" / "assets" / "ui" / "logo.ico"
#: 更新源仓库（"owner/repo"）。发布时填上，用户启动就会收到新版本提示。
APP_REPO = UPDATE_REPO

ROUND_WINDOW = True      # 圆角无边框窗口；出问题就置 False 走直角

DEFAULT_CFG = {
    "window": [1560, 900],
    "tasks": list(T.DEFAULT_TASKS),
    "checked": dict(T.DEFAULT_CHECKED),
    "options": {},
}


# ---------------------------------------------------------------- 配置


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CFG))     # 深拷贝
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return cfg
    for key in ("window", "pos", "tasks"):
        if key in raw:
            cfg[key] = raw[key]
    # 老配置是「按标签页存任务清单」的，迁移一下
    if "tasks" not in raw and isinstance(raw.get("tabs"), dict):
        legacy = raw["tabs"].get("daily") or []
        merged = list(dict.fromkeys([*legacy, *T.DEFAULT_TASKS]))
        cfg["tasks"] = merged
    for key in ("checked", "options"):
        if isinstance(raw.get(key), dict):
            cfg[key].update(raw[key])
    _migrate_config(cfg)
    return cfg


def _migrate_config(cfg: dict) -> None:
    """把老版本的配置迁到当前结构（幂等，随便跑几次都行）。

    2026-12-12：「波动门」和「波动门·多角色」合并成一张卡（key 用 `farm`）。
        原来那张 rotate 卡要从任务清单里拿掉，但它的角色跳过名单要带过来。
    2026-12-12：这一版只给用户试用「波动门」，其他任务先不露出
        （`tasks.HIDE_FROM_UI`），所以任务清单要跟着筛一遍。
    """
    tasks = cfg.get("tasks")
    if isinstance(tasks, list):
        # 只留界面上允许露出的任务，其余（没做完的模块）从清单里摘掉
        cfg["tasks"] = [k for k in tasks if k not in T.HIDE_FROM_UI]
        if not cfg["tasks"]:
            cfg["tasks"] = list(T.DEFAULT_TASKS)
    if isinstance(tasks, list) and "rotate" in tasks:
        cfg["tasks"] = [k for k in cfg["tasks"] if k != "rotate"]
        old = (cfg.get("options") or {}).get("rotate") or {}
        farm = (cfg.get("options") or {}).setdefault("farm", {})
        if isinstance(old, dict):
            for k in ("skip", "characters", "fight_seconds", "dry_run"):
                if k in old and k not in farm:
                    farm[k] = old[k]
            # 老配置里只有 chars（勾选=要刷的）→ 反推跳过名单
            if "skip" not in farm and isinstance(old.get("chars"), list):
                farmed = set(old["chars"])
                farm["skip"] = [n for n in CHAR.all_names() if n not in farmed]
        cfg.get("options", {}).pop("rotate", None)
        checked = cfg.get("checked")
        if isinstance(checked, dict) and checked.pop("rotate", None):
            checked.setdefault("farm", True)


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 提权


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def relaunch_elevated() -> bool:
    """以管理员身份重开自己。

    - 源码运行（`python -m tools.ui.app`）：sys.argv[0] 是 app.py 的路径，
      直接塞进命令行会变成「执行脚本」而不是「运行模块」，相对 import 立刻失败。
      所以固定用 `-m tools.ui.app`，只转发真正的参数（sys.argv[1:]）。
    - 打包运行（exe）：sys.executable 就是 exe 本身，直接重启它，
      不要再加 `-m`（那会被当成解释器参数）。
    """
    try:
        if getattr(sys, "frozen", False):
            params = " ".join(f'"{a}"' if " " in a else a for a in sys.argv[1:])
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, str(user_root()), 1)
        else:
            args = ["-m", "tools.ui.app", *sys.argv[1:]]
            params = " ".join(f'"{a}"' if " " in a else a for a in args)
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, str(WORKSPACE), 1)
        return int(rc) > 32
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 找游戏窗口


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def enable_dpi_awareness() -> None:
    """声明本进程 DPI 感知（必须在任何窗口查询之前调用）。

    用户 2026-12-13 反馈：游戏明明是 1280×720，软件却报「客户区 1024×576」。
    1024×576 = 1280×720 ÷ 1.25 —— 用户把 Windows 显示缩放设成了 125%。
    游戏是 DPI 感知进程，客户区是真实像素；我们的 exe 没有声明感知时，
    Windows 会对 GetClientRect 做**假报**（返回按缩放折算后的逻辑尺寸），
    于是 1280×720 被读成 1024×576，分辨率预检/user32 裁剪全跟着出错。

    Qt 6 自己会声明 Per-Monitor V2，但那是 QApplication 构造**之后**才生效；
    `find_games()` / `client_size()` 在界面初始化早期就被调用，所以这里先声明。
    """
    try:
        # Per-Monitor V2（Win10 1703+）。这个函数在 user32，不在 shcore。
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


def client_size(hwnd: int) -> tuple[int, int]:
    r = _RECT()
    try:
        ctypes.windll.user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return r.right - r.left, r.bottom - r.top
    except Exception:  # noqa: BLE001
        return 0, 0


def is_minimized(hwnd: int) -> bool:
    try:
        return bool(ctypes.windll.user32.IsIconic(wintypes.HWND(hwnd)))
    except Exception:  # noqa: BLE001
        return False


#: 游戏客户区必须是 16:9 且**宽高是 1280×720 的整数倍**。验收标准来自实测：
#: 1280×720（原生）和 2560×1440（全屏）可用；2560×1400 这种不是 16:9 的会错位。
RES_W, RES_H = 1280, 720


def resolution_problem(cw: int, ch: int) -> str:
    """客户区尺寸不合规时返回一句中文说明，合规返回空串。

    判据（2026-12-11 踩过的坑）：游戏切过分辨率后界面不重排，分辨率不对
    会导致面板几何全错、识别分数从 0.95 掉到 0.2~0.4。要求：
      - 宽高比 16:9（1280×720 / 1920×1080 / 2560×1440 都行）；
      - 客户区不能小于 1280×720。
    """
    if cw <= 0 or ch <= 0:
        return ""
    if cw < RES_W or ch < RES_H:
        return f"客户区 {cw}×{ch} 太小，请把游戏调到 1280×720（16:9）或更大"
    if abs(cw / ch - 16 / 9) > 0.01:
        return (f"客户区 {cw}×{ch} 不是 16:9，界面坐标会全错；"
                f"请改回 1280×720 或 2560×1440")
    return ""


def restore_window(hwnd: int) -> None:
    """把最小化的游戏窗口还原（SW_RESTORE = 9）。"""
    try:
        ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 9)
    except Exception:  # noqa: BLE001
        pass


def find_games() -> list[tuple[int, str, tuple[int, int], bool]]:
    """找游戏窗口。返回 (hwnd, 标题, 客户区尺寸, 是否最小化)。

    注意：**最小化时 GetClientRect 会返回 0×0**，
    所以不能拿「客户区太小」当过滤条件，否则最小化的游戏会被判成「没有游戏」。
    """
    global _FIND_GAMES_ERROR
    _FIND_GAMES_ERROR = ""
    out: list[tuple[int, str, tuple[int, int], bool]] = []
    try:
        from maa.toolkit import Toolkit
        for w in Toolkit.find_desktop_windows():
            cls = w.class_name or ""
            if "Direct3DWindowClass" not in cls:
                continue
            title = w.window_name or "CLOSERS"
            minimized = is_minimized(w.hwnd)
            cw, ch = client_size(w.hwnd)
            if cw < 320 and not minimized:
                continue
            out.append((w.hwnd, title, (cw, ch), minimized))
    except Exception as exc:  # noqa: BLE001
        _FIND_GAMES_ERROR = f"{type(exc).__name__}: {exc}"
    return out


_FIND_GAMES_ERROR = ""


# ---------------------------------------------------------------- 主窗口


class UpdateChecker(QThread):
    """后台查新版本（网络请求不能卡住界面启动）。"""
    found = Signal(dict)
    done = Signal(object)            # CheckResult

    def __init__(self, repo: str, current: str, parent=None):
        super().__init__(parent)
        self._repo = repo
        self._current = current

    def run(self) -> None:  # noqa: D401
        result = check_update_detailed(self._repo, self._current)
        self.done.emit(result)
        if result.status == "new":
            self.found.emit(result.info)


class UpdateDownloader(QThread):
    """后台下载更新 zip，边下边报进度。"""
    progress = Signal(int, int, int)  # (已下载字节, 总字节, 速度 B/s)
    done = Signal(str)               # zip 路径（"" = 失败）
    failed = Signal(str)             # 错误信息

    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        self._url = url

    def run(self) -> None:  # noqa: D401
        dest = self_update.UPDATE_DIR / "update.zip"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            self_update.download(
                self._url, dest,
                on_progress=lambda d, t, s: self.progress.emit(d, t, s))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.done.emit(str(dest))


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.cards: dict[str, W.TaskCard] = {}
        self.runner: QueueRunner | None = None
        self.preview: PreviewWorker | None = None
        self.hwnd = 0
        # 技能组：一份配置、两个视图。
        # SkillModel 是唯一事实来源，组列和波动门卡片里改的是同一份 cfg / dirty，
        # 保存一次两份改动一起落盘（不要做成两个各自 load/save 的编辑器）。
        self.skill_model = SkillModel(SKILL_CFG)
        self.skills = SkillGroupEditor(self.skill_model)      # 「技能组」整列
        self.skill_order = SkillOrderEditor(self.skill_model)  # 波动门卡片里的释放顺序
        # 技能栏标定：键位全局一份（poc/skillbar.json），不按角色分。
        # 页面挂在「技能组」列顶部，默认收起（用户要求：首次启动提醒一下即可）。
        self.skillbar_page = SkillBarCalibrator(frame_provider=self._grab_frame)
        self.char_picker: CharacterPicker | None = None
        # 视图在卡片重建时先寄存到这里（一个永不显示的父控件）
        self._park = QWidget(self)
        self._park.hide()
        self._reward_open = False
        self._chars_open = False         # 角色折叠头默认收起（列表太长）
        self._order_open = True
        self._gate_open = False          # 波动门筛选也默认收起
        self._t0 = 0.0
        self._paused_at = None
        self._progress = ""
        self.pause_key = GlobalHotkey("Ctrl+F8", self)
        self.pause_key.pressed.connect(self._toggle_pause)
        self.hotkey: GlobalHotkey | None = None
        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self._update_elapsed)

        self.setWindowTitle(APP_NAME)
        if LOGO_ICO.exists():
            self.setWindowIcon(QIcon(str(LOGO_ICO)))
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setMinimumSize(1400, 720)
        self.resize(*self.cfg.get("window", DEFAULT_CFG["window"]))
        self._restore_position()

        self._build()
        self._refresh_games()
        self._rebuild_cards()

        # 自己保存后文件 mtime 会变，先把基准更新掉，免得监听器把它当成
        # 「外部修改」再重载一遍（那样会白打一行日志）。
        self.skill_model.saved.connect(self._on_skill_saved)

        # 监听技能组配置文件：外部改了（我用编辑器/脚本改）就自动重新载入，
        # 否则界面会一直显示启动时那份过期副本，保存时还会把它覆盖回去。
        self._skill_mtime = self._skill_cfg_mtime()
        self._watch = QTimer(self)
        self._watch.setInterval(2000)
        self._watch.timeout.connect(self._check_skill_cfg)
        self._watch.start()

        # 全局强制中止热键：游戏全屏在前台时界面点不到，只能靠系统级热键。
        self._install_hotkey()
        if hasattr(self, "ed_hotkey"):
            self.ed_hotkey.setText(str(self.cfg.get("hotkey") or "F9").upper())

        # 新版本提示：后台查一次（不阻塞启动，失败静默）
        self._update_thread: UpdateChecker | None = None
        self._downloader: UpdateDownloader | None = None
        self._dl_progress: QProgressDialog | None = None
        self._updating = False
        self._manual_check = False
        QTimer.singleShot(2500, self._check_update_bg)
        # 上次「软件内更新」的结果（更新脚本写的）
        QTimer.singleShot(1200, self._report_last_update)
        # 还没标定过技能栏：提示一下（只提示，不阻塞；标定页在「技能组」列顶部）
        QTimer.singleShot(1500, self._prompt_skillbar_calibration)

    def _open_skillbar_dialog(self) -> None:
        """从按钮打开技能栏标定弹窗。"""
        dlg = SkillBarDialog(self, frame_provider=self._grab_frame,
                             store_path=self.skillbar_page.SR.BINDING_PATH)
        dlg.page.saved.connect(self.skillbar_page.load)
        dlg.exec()
        self.skillbar_page.load()

    def _prompt_skillbar_calibration(self) -> None:
        """首次使用技能识别前弹出标定窗口（键位全局一份，标一次就行）。

        注意：**自检模式下不能弹** —— 自检用 `_pump` 跑事件循环，模态弹窗
        会把自检整个挂死（2026-12-14 踩过：卡在「切到新角色+保存」之后）。
        """
        if "--selfcheck" in sys.argv:
            return
        try:
            SR = self.skillbar_page.SR
            if SR.BINDING_PATH.exists():
                return
        except Exception:  # noqa: BLE001
            return
        self.log.append_line(
            "[技能栏] 还没标定按键：照游戏里的技能栏，把每格按的键填一遍"
            "（所有角色通用，只需一次）")
        dlg = SkillBarDialog(self, frame_provider=self._grab_frame)
        # 弹窗里保存后，把列里的标定页也重新载入 —— 否则用户填完关掉弹窗，
        # 看到的还是「全空」，以为没保存上（2026-12-14 用户反馈）。
        dlg.page.saved.connect(self.skillbar_page.load)
        dlg.exec()
        self.skillbar_page.load()
        pass

    def _check_update_bg(self, manual: bool = False) -> None:
        """查更新。`manual=True` 来自按钮：**无论结果如何都要给用户反馈**。"""
        if self._updating:
            if manual:
                self.log.append_line("[更新] 正在更新中，请稍候")
            return
        repo = str(self.cfg.get("update_repo") or APP_REPO)
        if not repo:
            if manual:
                self.log.append_line("[更新] 没有配置更新仓库")
            return
        if self._update_thread is not None and self._update_thread.isRunning():
            if manual:
                self.log.append_line("[更新] 正在检查，请稍候…")
            return
        if manual:
            self._manual_check = True
            self.btn_check_update.setEnabled(False)
            self.btn_check_update.setText("检查中…")
            self.log.append_line(f"[更新] 检查新版本（当前 {APP_VERSION}）…")
        self._update_thread = UpdateChecker(repo, APP_VERSION, self)
        self._update_thread.found.connect(self._on_update_found)
        self._update_thread.done.connect(self._on_check_done)
        self._update_thread.start()

    def _on_check_done(self, result) -> None:
        """检查完成：手动检查时把结果完整说出来，自动检查保持安静。"""
        manual = getattr(self, "_manual_check", False)
        self._manual_check = False
        if hasattr(self, "btn_check_update"):
            self.btn_check_update.setEnabled(True)
            self.btn_check_update.setText("")
        status = getattr(result, "status", "error")
        if manual:
            if status == "latest":
                self.log.append_line(f"[更新] 已是最新版本 {APP_VERSION}")
                QMessageBox.information(self, "检查更新",
                                        f"已经是最新版本：{APP_VERSION}")
            elif status == "error":
                err = getattr(result, "error", "") or "未知错误"
                self.log.append_line(f"[更新] 检查失败：{err}")
                QMessageBox.warning(
                    self, "检查更新失败",
                    f"联网检查失败：\n{err}\n\n"
                    f"可以先确认网络能打开 GitHub。\n"
                    f"发布页：https://github.com/{UPDATE_REPO}/releases")
        if status == "error" and not manual:
            self.log.append_line(f"[更新] 检查失败（自动检查不打扰）：{getattr(result, 'error', '')}")

    def _report_last_update(self) -> None:
        """更新重启后读一下上次结果；成功就清掉标记，失败把错误显示出来。"""
        status, err = self_update.read_result()
        if not status:
            return
        if status == "failed":
            self.log.append_line("[更新] 上次软件内更新失败：")
            for line in (err or "（没有错误详情）").splitlines()[-12:]:
                self.log.append_line(f"        {line}")
            self.log.append_line("       可以从发布页手动下载覆盖。")
        elif status == "ok":
            self.log.append_line(f"[更新] 已更新到 {APP_VERSION}")
        self_update.clear_result()

    def _on_update_found(self, info: dict) -> None:
        version = info.get("version") or ""
        url = info.get("url") or ""
        zip_url = info.get("zip") or ""
        if getattr(self, "_updating", False):
            return
        # 手动检查时按钮已恢复，这里不要再弹一次「检查中」
        if hasattr(self, "btn_check_update"):
            self.btn_check_update.setEnabled(True)
            self.btn_check_update.setText("")
        self.log.append_line(f"[更新] 有新版本 {version}（当前 {APP_VERSION}）")
        if not zip_url:
            # 发布没传 zip：只能打开下载页
            box = QMessageBox(self)
            box.setWindowTitle("发现新版本")
            box.setText(f"安娜小助手有新版本：{version}\n当前版本：{APP_VERSION}")
            if info.get("notes"):
                box.setDetailedText(str(info["notes"]))
            open_btn = box.addButton("打开下载页", QMessageBox.AcceptRole)
            box.addButton("以后再说", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn and url:
                import webbrowser
                webbrowser.open(url)
            return

        box = QMessageBox(self)
        box.setWindowTitle("发现新版本")
        if info.get("code_only"):
            size_hint = "约 6 MB（只替换程序与脚本，不用重下运行时）"
        else:
            size_hint = "约 276 MB（含完整运行时）"
        box.setText(f"安娜小助手有新版本：{version}\n当前版本：{APP_VERSION}\n\n"
                    f"可以在软件内更新：{size_hint}。\n"
                    f"下载完成后软件会自动关闭，替换文件后重新启动。")
        if info.get("notes"):
            box.setDetailedText(str(info["notes"]))
        now_btn = box.addButton("立即更新", QMessageBox.AcceptRole)
        box.addButton("以后再说", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is now_btn and zip_url:
            self._start_self_update(zip_url, version)

    def _start_self_update(self, zip_url: str, version: str) -> None:
        """下载 → 生成更新脚本 → 退出 → 脚本替换并重启。"""
        self._updating = True
        self.log.append_line(f"[更新] 正在下载 {version} …")
        self._dl_progress = QProgressDialog(
            "正在下载更新…", "", 0, 100, self)
        self._dl_progress.setWindowTitle("软件更新")
        self._dl_progress.setCancelButton(None)
        self._dl_progress.setWindowModality(Qt.WindowModal)
        self._dl_progress.setMinimumDuration(0)
        self._dl_progress.setAutoClose(False)
        self._dl_progress.setValue(0)
        self._dl_progress.show()

        self._downloader = UpdateDownloader(zip_url, self)
        self._downloader.progress.connect(self._on_dl_progress)
        self._downloader.done.connect(self._on_dl_done)
        self._downloader.failed.connect(self._on_dl_failed)
        self._downloader.start()

    def _on_dl_progress(self, done: int, total: int, speed: int = 0) -> None:
        pct = int(done * 100 / total) if total else 0
        dlg = getattr(self, "_dl_progress", None)
        if dlg is not None:
            dlg.setValue(min(pct, 100))
            speed_mb = speed / 1048576
            eta = ""
            if speed > 0 and total:
                left = (total - done) / speed
                eta = f" · 剩余约 {left:.0f} 秒" if left < 120 else \
                      f" · 剩余约 {left / 60:.0f} 分钟"
            dlg.setLabelText(
                f"正在下载更新… {done / 1048576:.1f} / {total / 1048576:.0f} MB"
                f"（{speed_mb:.1f} MB/s）{eta}")

    def _on_dl_failed(self, err: str) -> None:
        self._updating = False
        dlg = getattr(self, "_dl_progress", None)
        if dlg is not None:
            dlg.close()
        self.log.append_line(f"[更新] 下载失败：{err}")
        QMessageBox.warning(self, "下载失败",
                            f"更新包下载失败：\n{err}\n\n"
                            f"可以去发布页手动下载。")

    def _on_dl_done(self, zip_path: str) -> None:
        dlg = getattr(self, "_dl_progress", None)
        if dlg is not None:
            dlg.setValue(100)
            dlg.close()
        try:
            ps1 = self_update.write_updater(
                Path(zip_path), user_root(),
                Path(sys.executable) if getattr(sys, "frozen", False)
                else user_root() / "安娜小助手.exe")
            self_update.launch(ps1)
        except Exception as exc:  # noqa: BLE001
            self._updating = False
            self.log.append_line(f"[更新] 启动更新脚本失败：{exc}")
            QMessageBox.warning(self, "更新失败", f"更新脚本启动失败：\n{exc}")
            return
        self.log.append_line("[更新] 下载完成，软件即将关闭并自动重启…")
        QTimer.singleShot(800, QApplication.instance().quit)

    def _install_hotkey(self) -> None:
        spec = str(self.cfg.get("hotkey") or "F9")
        app = QApplication.instance()
        hk = GlobalHotkey(spec, self)
        hk.pressed.connect(self._on_hotkey_stop)
        if app is not None and hk.register(app):
            self.hotkey = hk
            self.log.append_line(f"[热键] 强制中止：{spec.upper()}（任何界面下都能按）")
            if hasattr(self, "lbl_hotkey"):
                self.lbl_hotkey.setText(f"当前：{spec.upper()}")
        else:
            self.hotkey = None
            self.log.append_line(
                f"[热键] {spec.upper()} 注册失败（可能被别的软件占用），"
                f"只能用界面上的「停止」按钮")
            if hasattr(self, "lbl_hotkey"):
                self.lbl_hotkey.setText(f"{spec.upper()} 被占用")

    def _apply_hotkey(self) -> None:
        """用户在界面上改中止热键：校验 → 重新注册 → 存配置。"""
        raw = self.ed_hotkey.text().strip()
        from .hotkey import parse_hotkey
        if parse_hotkey(raw) is None:
            QMessageBox.warning(
                self, "热键不合法",
                f"「{raw}」不是一个能识别的热键。\n\n"
                "可以写：F9、Ctrl+F9、Alt+Shift+F10、单个字母（如 K）等。")
            return
        app = QApplication.instance()
        if self.hotkey is not None:
            self.hotkey.unregister(app)
        spec = raw.upper()
        hk = GlobalHotkey(spec, self)
        hk.pressed.connect(self._on_hotkey_stop)
        if app is not None and hk.register(app):
            self.hotkey = hk
            self.cfg["hotkey"] = spec
            save_config(self.cfg)
            self.log.append_line(f"[热键] 已改为 {spec}（全局生效）")
            self.lbl_hotkey.setText(f"当前：{spec}")
        else:
            self.hotkey = None
            self.log.append_line(f"[热键] {spec} 注册失败（被别的软件占用）")
            self.lbl_hotkey.setText(f"{spec} 被占用")

    def _on_hotkey_stop(self) -> None:
        if self.runner is not None and self.runner.isRunning():
            self.log.append_line(
                f"[热键] 收到 {self.hotkey.spec.upper() if self.hotkey else ''}：强制中止当前任务")
            self._stop(hard=True)
        else:
            self.log.append_line("[热键] 当前没有在跑任务")

    # ------------------------------------------------------------ 配置文件监听

    def _skill_cfg_mtime(self) -> float:
        """只检查正在编辑的角色配置。"""
        try:
            return self.skill_model.path.stat().st_mtime
        except OSError:
            return 0.0

    def _check_skill_cfg(self) -> None:
        mtime = self._skill_cfg_mtime()
        if not mtime or mtime == self._skill_mtime:
            return
        self._skill_mtime = mtime
        if self.skill_model.is_dirty():
            self.log.append_line(
                "[技能组] 配置文件被外部修改了，但你有未保存的改动 —— "
                "点「重新载入」丢弃本地的，或先保存覆盖掉外部的")
            return
        self.skill_model.load(silent=True)
        self.log.append_line(
            f"[技能组] {self.skill_model.path.name} 被外部修改，已自动重新载入")

    def _on_skill_saved(self) -> None:
        self._skill_mtime = self._skill_cfg_mtime()
        self._refresh_skill_target()

    # ------------------------------------------------------------ 骨架

    def _restore_position(self) -> None:
        pos = self.cfg.get("pos")
        if not isinstance(pos, list) or len(pos) != 2:
            return
        x, y = int(pos[0]), int(pos[1])
        for screen in QGuiApplication.screens():
            if screen.availableGeometry().contains(QPoint(x + 80, y + 30)):
                self.move(x, y)
                return

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        if ROUND_WINDOW:
            self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.root = QWidget()
        self.root.setObjectName("Root")
        self.root.setStyleSheet(
            f"QWidget#Root {{ background: {C['bg']}; "
            f"border: 1px solid {C['border_strong']}; "
            f"border-radius: {10 if ROUND_WINDOW else 0}px; }}"
        )
        outer.addWidget(self.root)

        rv = QVBoxLayout(self.root)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)

        rv.addWidget(W.TitleBar(self, APP_NAME, APP_VERSION))

        body = QWidget()
        body.setObjectName("Body")
        bh = QHBoxLayout(body)
        bh.setContentsMargins(14, 10, 14, 10)
        bh.setSpacing(12)
        bh.addLayout(self._build_list_column(), 1)
        bh.addWidget(self._build_skill_column(), 0)
        bh.addWidget(self._build_sidebar(), 0)
        rv.addWidget(body, 1)

    def _build_list_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.list = W.ScrollList()
        col.addWidget(self.list, 1)

        bar = QWidget()
        bar.setFixedHeight(54)
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(2, 10, 2, 0)
        hb.setSpacing(10)

        self.chk_all = W.LabeledCheck("全选", True)
        self.chk_all.toggled.connect(self._toggle_all)
        hb.addWidget(self.chk_all)

        self.btn_expand = QPushButton("⇕")
        self.btn_expand.setToolTip("全部展开")
        self.btn_expand.setProperty("class", "ghost")
        self.btn_expand.setCursor(Qt.PointingHandCursor)
        self.btn_expand.clicked.connect(self._toggle_expand_all)
        hb.addWidget(self.btn_expand)

        self.btn_add = QPushButton("＋")
        self.btn_add.setToolTip("添加任务")
        self.btn_add.setProperty("class", "ghost")
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self._show_add_menu)
        hb.addWidget(self.btn_add)

        hb.addStretch(1)

        self.lbl_state = W.label("", FS_SMALL, C["text_muted"])
        hb.addWidget(self.lbl_state)

        self.btn_pause = QPushButton("暂停")
        self.btn_pause.setFixedHeight(38)
        self.btn_pause.setToolTip("立即停止操作。继续时先回城核对角色，保留本轮进度。")
        self.btn_pause.setProperty("class", "primary")
        self.btn_pause.setCursor(Qt.PointingHandCursor)
        self.btn_pause.clicked.connect(self._toggle_pause)
        self.btn_pause.hide()
        hb.addWidget(self.btn_pause)

        self.btn_stop = QPushButton("■  停止")
        self.btn_stop.setProperty("class", "danger")
        self.btn_stop.setFixedHeight(38)
        self.btn_stop.setCursor(Qt.PointingHandCursor)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_stop.setVisible(False)
        hb.addWidget(self.btn_stop)

        self.btn_start = QPushButton("▶   开始任务")
        self.btn_start.setProperty("class", "primary")
        self.btn_start.setFixedHeight(38)
        self.btn_start.setMinimumWidth(136)
        self.btn_start.setCursor(Qt.PointingHandCursor)
        self.btn_start.clicked.connect(self._start)
        hb.addWidget(self.btn_start)

        grip = QSizeGrip(self)
        grip.setFixedSize(12, 12)
        grip.setStyleSheet("background: transparent;")
        hb.addWidget(grip, 0, Qt.AlignBottom)

        col.addWidget(bar)
        return col

    def _build_skill_column(self) -> QWidget:
        """「技能组」列：整列独立滚动，只放「组」相关的编辑。

        选择角色时通过 SkillModel.switch_to() 切换独立配置。
        两个视图（这一列 + 波动门卡片里的释放顺序）会一起重新渲染。
        """
        host = QWidget()
        host.setFixedWidth(470)
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        bar = QWidget()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 6, 12, 0)
        bl.setSpacing(8)
        bl.addWidget(W.label("角色技能库", FS_BASE, bold=True))
        self.combo_skill = W.ComboBox()
        self.combo_skill.setFixedHeight(30)
        self.combo_skill.setToolTip("每个角色独立保存技能组和释放顺序")
        for name in CHAR.all_names():
            self.combo_skill.addItem(skill_role_label(name), str(per_char_path(name)))
        bl.addWidget(self.combo_skill, 1)
        # 未保存标记放顶部：列内容一长，底部那行状态就滚出视野了
        self.lbl_skill_dirty = W.label("", FS_SMALL, C["text_muted"])
        self.lbl_skill_dirty.setToolTip("这份配置有改动还没保存（保存后才会写进文件）")
        bl.addWidget(self.lbl_skill_dirty)
        v.addWidget(bar)

        self.lbl_skill_target = W.label("", 11, C["text_muted"])
        self.lbl_skill_target.setContentsMargins(12, 0, 12, 0)
        v.addWidget(self.lbl_skill_target)

        # 技能栏标定（键位全局一份，和角色无关）
        # 2026-12-14 用户要求：列里太窄放不下完整技能栏，改成「一个按钮 → 弹窗」。
        self.btn_skillbar = QPushButton("⌨")
        self.btn_skillbar.setFixedSize(42, 30)
        self.btn_skillbar.setToolTip(
            "打开技能栏标定窗口：把每一个格子绑定到什么键（所有角色通用，只需标一次）")
        self.btn_skillbar.clicked.connect(self._open_skillbar_dialog)
        bl.addWidget(self.btn_skillbar)
        self.lbl_skill_target.hide()
        self.combo_skill.setToolTip(self.lbl_skill_target.text())

        self.skill_scroll = W.ScrollList()
        self.skill_scroll.add(self.skills)
        v.addWidget(self.skill_scroll, 1)

        # 恢复上次选的编辑对象（配置里只存名字，路径按当前角色列表重算，
        # 免得改了角色模板之后指向一个不存在的文件）
        want = str(self.cfg.get("skill_target") or "")
        idx = self.combo_skill.findData(want) if want else 0
        if idx < 0:
            idx = 0
        self._skill_target_prev = idx
        self.combo_skill.setCurrentIndex(idx)
        if idx != 0:
            self.skill_model.switch_to(
                self.combo_skill.itemData(idx),
                ask=False, parent=self)
        self.combo_skill.currentIndexChanged.connect(self._on_skill_target_changed)
        self.skill_model.dirtyChanged.connect(lambda _d: self._refresh_skill_dirty())
        self._refresh_skill_target()

        return host

    # ------------------------------------------------------------ 每角色技能组

    def _refresh_skill_target(self) -> None:
        name = self.skill_model.path.stem
        try:
            rel = self.skill_model.path.relative_to(WORKSPACE)
        except ValueError:
            rel = self.skill_model.path
        if self.skill_model.seeded:
            self.lbl_skill_target.setText(
                f"还没有这个角色的配置，保存后生成 {rel}")
        else:
            self.lbl_skill_target.setText(f"角色配置：{rel}")
        self.combo_skill.setToolTip(self.lbl_skill_target.text())
        self._refresh_skill_dirty()

    def _refresh_skill_dirty(self) -> None:
        """顶部的「未保存」标记：列内容再长也不会被滚出视野。"""
        lbl = getattr(self, "lbl_skill_dirty", None)
        if lbl is None:
            return
        if self.skill_model.is_dirty():
            lbl.setText("● 未保存")
            lbl.setStyleSheet(
                f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {C["warn"]};')
        else:
            lbl.setText("")
            lbl.setStyleSheet("")

    def _on_skill_target_changed(self, _index: int) -> None:
        data = self.combo_skill.currentData()
        if not data:
            return
        ok = self.skill_model.switch_to(
            data, ask=True, parent=self)
        if not ok:
            # 用户取消：把下拉拨回原来那项，别让界面显示的和实际编辑的不一致
            self.combo_skill.blockSignals(True)
            self.combo_skill.setCurrentIndex(self._skill_target_prev)
            self.combo_skill.blockSignals(False)
            return
        self._skill_target_prev = self.combo_skill.currentIndex()
        self.cfg["skill_target"] = str(data)
        self._skill_mtime = self._skill_cfg_mtime()
        self._refresh_skill_target()

    def _build_sidebar(self) -> QWidget:
        side = QWidget()
        side.setFixedWidth(344)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(10)

        sv.addWidget(self._build_conn_card())
        sv.addWidget(self._build_shot_card())
        sv.addWidget(self._build_log_card(), 1)
        return side

    def _build_conn_card(self) -> QWidget:
        card = W.SideCard("连接设置", "🔗")
        body = card.body_lay

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(W.label("控制器", FS_SMALL, C["text_muted"]))
        row.addStretch(1)
        b1 = QPushButton("前台")
        b1.setProperty("class", "tab")
        b1.setProperty("active", "true")
        b1.setFixedSize(54, 26)
        b1.setCursor(Qt.PointingHandCursor)
        b1.setToolTip("会抢鼠标键盘，2026-12-08 决定只做前台")
        row.addWidget(b1)
        b2 = QPushButton("后台")
        b2.setProperty("class", "tab")
        b2.setFixedSize(54, 26)
        b2.setEnabled(False)
        b2.setToolTip("已废弃：封印者键盘必须抢前台，后台跑不了")
        row.addWidget(b2)
        body.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.combo_games = W.ComboBox()
        self.combo_games.setFixedHeight(30)
        self.combo_games.currentIndexChanged.connect(self._on_game_changed)
        row2.addWidget(self.combo_games, 1)
        btn_refresh = QPushButton("↻")
        btn_refresh.setFixedSize(30, 30)
        btn_refresh.setToolTip("重新扫描游戏窗口")
        btn_refresh.setCursor(Qt.PointingHandCursor)
        btn_refresh.clicked.connect(self._refresh_games)
        row2.addWidget(btn_refresh)
        body.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.dot_conn = W.Dot("idle")
        row3.addWidget(self.dot_conn)
        self.lbl_conn = W.label("未连接", FS_SMALL, C["text_muted"])
        row3.addWidget(self.lbl_conn)
        row3.addStretch(1)
        self.btn_restore = QPushButton("还原窗口")
        self.btn_restore.setProperty("class", "mini")
        self.btn_restore.setFixedHeight(24)
        self.btn_restore.setCursor(Qt.PointingHandCursor)
        self.btn_restore.setToolTip("把最小化的游戏窗口还原")
        self.btn_restore.clicked.connect(self._restore_game)
        self.btn_restore.setVisible(False)
        row3.addWidget(self.btn_restore)
        body.addLayout(row3)

        # 强制中止热键：游戏全屏在前台时界面点不到，只能靠全局热键。
        # 用户 2026-12-13 要求能在这里改（原来的 F9 写死在代码/配置里，界面上看不到）。
        row4 = QHBoxLayout()
        row4.setSpacing(6)
        row4.addWidget(W.label("中止热键", FS_SMALL, C["text_2"]))
        self.ed_hotkey = QLineEdit()
        self.ed_hotkey.setFixedHeight(26)
        self.ed_hotkey.setMaximumWidth(110)
        self.ed_hotkey.setPlaceholderText("例如 F9 / Ctrl+F9")
        self.ed_hotkey.setToolTip("跑步时按这个键强制中止当前任务（全局生效，游戏在前台也能按）")
        row4.addWidget(self.ed_hotkey)
        self.btn_hotkey = QPushButton("应用")
        self.btn_hotkey.setProperty("class", "mini")
        self.btn_hotkey.setFixedHeight(24)
        self.btn_hotkey.setCursor(Qt.PointingHandCursor)
        self.btn_hotkey.clicked.connect(self._apply_hotkey)
        row4.addWidget(self.btn_hotkey)
        row4.addStretch(1)
        self.lbl_hotkey = W.label("", FS_SMALL, C["text_muted"])
        row4.addWidget(self.lbl_hotkey)
        body.addLayout(row4)
        return card

    def _build_shot_card(self) -> QWidget:
        card = W.SideCard("实时截图", "🖥")
        body = card.body_lay

        self.shot = W.ShotView()
        self.shot.setFixedHeight(158)
        body.addWidget(self.shot)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_play = QPushButton("▶  播放")
        self.btn_play.setFixedHeight(28)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self._toggle_preview)
        row.addWidget(self.btn_play)
        self.btn_save = QPushButton()
        self.btn_save.setAccessibleName("保存截图")
        self.btn_save.setToolTip("保存截图")
        self.btn_save.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.btn_save.setFixedHeight(28)
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.clicked.connect(self._save_shot)
        row.addWidget(self.btn_save)
        row.addStretch(1)
        body.addLayout(row)
        return card

    def _build_log_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("SideCard")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(10, 6, 10, 10)
        self.log_tabs = QTabWidget()
        self.log_tabs.setStyleSheet(f"""
            QTabWidget::pane {{ border: 0; border-top: 1px solid {C['border']}; }}
            QTabBar::tab {{ padding: 7px 12px; color: {C['text_2']}; background: transparent; }}
            QTabBar::tab:selected {{ color: {C['accent_text']}; font-weight: bold;
                                    border-bottom: 2px solid {C['accent']}; }}
        """)
        outer.addWidget(self.log_tabs)
        log_page = QWidget()
        body = QVBoxLayout(log_page)
        body.setContentsMargins(0, 6, 0, 0)
        self.reward_summary = RewardSummary()
        self.log_tabs.addTab(log_page, "运行日志")
        self.log_tabs.addTab(self.reward_summary, "奖励统计")
        self._track_rewards = False

        self.log = W.LogView()
        body.addWidget(self.log, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        btn_clear = QPushButton()
        btn_clear.setAccessibleName("清空")
        btn_clear.setToolTip("清空")
        btn_clear.setIcon(self.style().standardIcon(QStyle.SP_TrashIcon))
        btn_clear.setToolTip("清空窗口内容，保留输出目录中的任务日志")
        btn_clear.setProperty("class", "ghost")
        btn_clear.clicked.connect(self.log.clear)
        row.addWidget(btn_clear)
        btn_open = QPushButton()
        btn_open.setAccessibleName("打开输出目录")
        btn_open.setToolTip("打开输出目录")
        btn_open.setIcon(self.style().standardIcon(QStyle.SP_DirOpenIcon))
        btn_open.setToolTip("打开输出目录 · 运行日志.log 保存带时间的任务记录，较早内容在 .1 和 .2 中")
        btn_open.setProperty("class", "ghost")
        btn_open.clicked.connect(self._open_out_dir)
        row.addWidget(btn_open)
        btn_update = QPushButton()
        btn_update.setAccessibleName("检查更新")
        btn_update.setToolTip("检查更新")
        btn_update.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        btn_update.setProperty("class", "ghost")
        btn_update.setToolTip(f"检查更新 · 当前版本 {APP_VERSION}")
        btn_update.clicked.connect(lambda: self._check_update_bg(manual=True))
        self.btn_check_update = btn_update
        row.addWidget(btn_update)
        row.addStretch(1)
        body.addLayout(row)
        return card

    # ------------------------------------------------------------ 卡片

    def _task_keys(self) -> list[str]:
        """当前任务清单。

        注意：**空列表是合法状态**（用户把卡片全删了），不要再退回默认清单 ——
        以前那样做，在只剩一张卡时「移除」会立刻把默认任务塞回来，看起来像删不掉。
        只有配置根本不是列表（损坏）才兜底。
        """
        keys = self.cfg.get("tasks")
        if not isinstance(keys, list):
            keys = list(T.DEFAULT_TASKS)
            self.cfg["tasks"] = keys
        return keys

    def _rebuild_cards(self) -> None:
        # 「释放顺序」面板是嵌在波动门卡片里的，重建前先寄存到一个永不显示的父控件
        # （卡片一删，它的子控件会跟着删）。技能组列的编辑器不受影响，它挂在列里。
        # 不要用 hide()+setParent(None)：显式隐藏的标志会跟着走，
        # 重新挂回布局后它还是隐藏的，折叠头就变成「能展开但里面空的」。
        if self.skill_order is not None and self.skill_order.parent() is not None:
            self.skill_order.setParent(self._park)
        self.char_picker = None          # 旧的会跟着卡片一起删掉，别留悬空引用
        self.list.clear()
        self.cards.clear()
        for key in self._task_keys():
            spec = T.TASKS.get(key)
            if spec is None:
                continue
            opts = self.cfg["options"].get(key)
            defaults = T.default_options(spec)
            if not isinstance(opts, dict):
                opts = dict(defaults)
            else:
                opts = dict(opts)
                for k, v in defaults.items():
                    opts.setdefault(k, v)      # 老配置没有的新选项补默认值
            self.cfg["options"][key] = opts
            card = W.TaskCard(spec, opts, self.cfg["checked"].get(key, True))
            card.toggled.connect(self._on_card_toggled)
            card.optionsChanged.connect(lambda k=key, c=card: self._on_options_changed(k, c))
            # 右键菜单只挂在**卡片主行**上，不要挂在整张卡：卡片展开后里面嵌着
            # 技能组/释放顺序等大块控件，右键它们（或在里面点右键）会冒泡到
            # 卡片，弹出「从列表移除」，用户反馈「想移除一个技能组，结果把
            # 整个波动门模块删了」（2026-12-13）。
            card.head.setContextMenuPolicy(Qt.CustomContextMenu)
            card.head.customContextMenuRequested.connect(
                lambda pos, k=key, c=card: self._card_menu(c, k, pos))
            if key in T.SKILL_EDITOR_TASKS:
                card.add_extra(self._build_farm_extras(opts))
                card.setExpanded(True)
            self.list.add(card)
            self.cards[key] = card
        self._sync_all_check()

    # ------------------------------------------------------------ 波动门的附加区块

    def _build_farm_extras(self, opts: dict) -> QWidget:
        """波动门卡片展开后的附加区：角色（折叠）+ 释放顺序 + 奖励占位。

        2026-12-12 合并：原来「波动门」和「波动门·多角色」是两张卡，
        角色勾选在后者、释放顺序在前者。现在合成一张，两者都挂这里；
        角色列表太长，收进折叠头（用户要求）。
        """
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # 1) 角色：勾上的 = 进副本。全自动流程里唯一需要用户设置的东西。
        self.char_picker = self._build_char_picker(opts)
        self._fold_chars = W.Collapsible(
            "角色筛选", "勾选参与副本",
            expanded=self._chars_open)
        self._fold_chars.set_content(self.char_picker)
        self.char_picker.show()
        self._fold_chars.header.clicked.connect(self._remember_folds)
        self._fold_chars.header.clicked.connect(
            lambda: self._scroll_fold_into_view(self._fold_chars))
        lay.addWidget(self._fold_chars)
        # 卡片只把「额外控件」的状态并进 options；这里的额外控件是最外层容器，
        # 所以把角色勾选的 optionsChanged / extra_options 透传上去，
        # 这样「跳过名单」才能跟着卡片一起持久化。
        host.extra_options = self.char_picker.extra_options
        host.optionsChanged = self.char_picker.optionsChanged

        # 2) 释放顺序 / 循环：也收进折叠头（2026-12-12 用户要求，卡片太长了）。
        #    技能库统一保存角色预设和副本规则。
        self._fold_order = W.Collapsible(
            "技能组释放顺序", "拖入右侧技能组或点 ＋",
            expanded=self._order_open)
        self._fold_order.set_content(self.skill_order)
        self.skill_order.show()
        self._fold_order.header.clicked.connect(self._remember_folds)
        self._fold_order.header.clicked.connect(
            lambda: self._scroll_fold_into_view(self._fold_order))
        lay.addWidget(self._fold_order)

        # 3) 波动门筛选（副本颜色/奖励筛选 + 自动刷新）
        #    配置在 poc/wavegate_filter.json，由面板自己读写，卡片不参与持久化。
        self.gate_filter = GateFilterPanel()
        self._fold_gate = W.Collapsible(
            "奖励筛选", "优先级与刷新策略",
            expanded=self._gate_open)
        self._fold_gate.set_content(self.gate_filter)
        self.gate_filter.show()
        self._fold_gate.header.clicked.connect(self._remember_folds)
        self._fold_gate.header.clicked.connect(
            lambda: self._scroll_fold_into_view(self._fold_gate))
        lay.addWidget(self._fold_gate)
        return host

    def _build_char_picker(self, opts: dict) -> "CharacterPicker":
        """角色勾选区（勾上 = 进副本）。

        这是全自动刷图里唯一需要用户设置的输入（2026-12-11 明确）：
        读面板、挑角色、切技能组都由 `poc/farm_rotate.py` 自己完成。

        兼容旧配置：以前存的是 `chars`（勾上的 = 要刷的），换算成跳过名单。
        """
        skip = opts.get("skip")
        if skip is None and isinstance(opts.get("chars"), list):
            farmed = set(opts["chars"])
            skip = [n for n in CHAR.all_names() if n not in farmed]
        picker = CharacterPicker(skip)
        picker.focusRequested.connect(self._focus_skill_for)
        return picker

    # ------------------------------------------------------------ 角色联动

    def _focus_skill_for(self, name: str) -> None:
        """在角色区点了某个角色 → 技能组列的「编辑对象」跟着切过去。

        只是**编辑时**的便利（想调某个角色的技能组，点一下就行）。
        真正跑图时是 `farm_rotate.py` 自己按角色名找 `poc/skills/<角色名>.json`，
        不依赖这里。
        """
        if not name or self.skill_model is None:
            return
        target = per_char_path(name)
        if self.skill_model.path == target:
            return
        if self.skill_model.is_dirty():
            self.log.append_line(
                f"[技能组] 有未保存的修改，先保存再切到「{name}」"
                f"（现在仍在编辑 {self.skill_model.path.name}）")
            return
        idx = self.combo_skill.findData(str(target))
        if idx >= 0 and idx != self.combo_skill.currentIndex():
            self.combo_skill.setCurrentIndex(idx)

    def _scroll_fold_into_view(self, fold) -> None:
        """展开折叠区后把它滚进视野。

        不这么做的话，折叠头在视口底部，内容一展开就全在视口外面，
        用户看到的就是「点了以后什么都没多出来」。
        """
        if fold is None or not fold.is_expanded():
            return
        QTimer.singleShot(60, lambda: self.list.ensureWidgetVisible(fold, 0, 8))

    def _remember_folds(self) -> None:
        fold_chars = getattr(self, "_fold_chars", None)
        if fold_chars is not None:
            self._chars_open = fold_chars.is_expanded()
        fold_order = getattr(self, "_fold_order", None)
        if fold_order is not None:
            self._order_open = fold_order.is_expanded()
        fold_gate = getattr(self, "_fold_gate", None)
        if fold_gate is not None:
            self._gate_open = fold_gate.is_expanded()

    def _build_reward_placeholder(self) -> QWidget:
        box = QWidget()
        box.setStyleSheet(
            f"background: {C['bg_sub']}; border: 1px dashed {C['border_strong']}; "
            f"border-radius: 8px;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        lay.addWidget(W.label("这里先空着。", FS_SMALL, C["text_2"], bold=True))
        hint = W.label(
            "「刷新奖励」还没想清楚怎么刷 —— 是反复进出波动门把可领的奖励刷出来，"
            "还是副本里有个重置按钮。想好了再往这块填。",
            FS_SMALL, C["text_muted"])
        hint.setWordWrap(True)
        lay.addWidget(hint)
        return box

    def _on_card_toggled(self, key: str, value: bool) -> None:
        self.cfg["checked"][key] = bool(value)
        self._sync_all_check()

    def _on_options_changed(self, key: str, card) -> None:
        self.cfg["options"][key] = card.options()

    def _sync_all_check(self) -> None:
        values = [c.isChecked() for c in self.cards.values()]
        self.chk_all.setChecked(bool(values) and all(values))

    def _toggle_all(self, value: bool) -> None:
        for card in self.cards.values():
            card.setChecked(value)
            self.cfg["checked"][card.spec.key] = value

    def _toggle_expand_all(self) -> None:
        cards = list(self.cards.values())
        target = not all(c.isExpanded() for c in cards) if cards else False
        for card in cards:
            card.setExpanded(target)
        self.btn_expand.setToolTip("全部收起" if target else "全部展开")

    def _build_add_menu(self) -> QMenu:
        """「＋ 添加任务」的菜单：列出当前列表里还没有的任务。"""
        menu = QMenu(self)
        keys = self._task_keys()
        added = False
        for key, spec in T.TASKS.items():
            if key in keys or key in T.HIDE_FROM_UI:
                continue
            act = menu.addAction(f"{spec.emoji}  {spec.label}")
            act.triggered.connect(lambda _c=False, k=key: self._add_task(k))
            added = True
        if not added:
            menu.addAction("所有任务都在列表里了").setEnabled(False)
        return menu

    def _show_add_menu(self) -> None:
        menu = self._build_add_menu()
        # 按钮在窗口底部，菜单往上弹；越界 Qt 会自己挪回来
        menu.exec(self.btn_add.mapToGlobal(QPoint(-4, -menu.sizeHint().height() - 6)))

    def _add_task(self, key: str) -> None:
        keys = self._task_keys()
        if key in keys:
            return
        keys.append(key)
        save_config(self.cfg)
        self._rebuild_cards()

    def _card_menu(self, card, key: str, pos) -> None:
        menu = QMenu(self)
        act = menu.addAction("从列表移除")
        act.triggered.connect(lambda: self._remove_task(key))
        menu.addSeparator()
        hint = menu.addAction("（移除后可用左下角「＋ 添加任务」加回来）")
        hint.setEnabled(False)
        menu.exec(card.mapToGlobal(pos))

    def _remove_task(self, key: str) -> None:
        """把卡片从列表里移除。

        以前加了「至少留一张」的保护，但现在只有一张波动门卡时，那个保护会让
        「从列表移除」变成点了没反应。空列表是允许的，左下角「＋ 添加任务」能加回来。
        """
        keys = self._task_keys()
        if key in keys:
            keys.remove(key)
            save_config(self.cfg)
            self._rebuild_cards()
            if not keys:
                self.log.append_line(
                    "[界面] 任务列表空了 —— 点左下角「＋ 添加任务」可以加回来")

    # ------------------------------------------------------------ 执行

    def _build_jobs(self) -> list[Job]:
        jobs: list[Job] = []
        for key in self._task_keys():
            card = self.cards.get(key)
            if card is None or not card.isChecked():
                continue
            spec = T.TASKS[key]
            options = card.options()
            if key == "farm" and options.get("dry_run"):
                role = self.skill_model.path.stem
                return [Job(key, f"训练场 · {role}", spec.script,
                            ["--training-role", role, "--fight-seconds", str(options.get("fight_seconds", 200))])]
            jobs.append(Job(key, spec.label, spec.script, spec.args(options)))
        return jobs

    def _choose_progress(self, job):
        path = progress_path()
        if not path.is_file():
            return True
        box = QMessageBox(self)
        box.setWindowTitle("波动门 · 未完成的任务")
        try:
            state = json.loads(path.read_text(encoding="utf8"))
            box.setText(f"已完成 {state['completed']} / {state['args']['characters']} 个角色"
                        f"　成功 {state['total']} 趟\n当前角色　{state['current'][2]}　"
                        f"已刷新 {state['refresh']} 次\n{state.get('reason') or '上次任务中断'}")
            box.setInformativeText("继续会沿用上次的奖励筛选和刷新上限，并重新核对角色。若仍在副本，会先尝试回城。")
            resume = box.addButton("继续上次任务", QMessageBox.AcceptRole)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            box.setText("进度文件无法读取。重新开始会备份原记录。")
            resume = None
        restart = box.addButton("重新开始", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if resume and box.clickedButton() == resume:
            job.resume = True
            return True
        if box.clickedButton() == restart:
            try:
                path.replace(path.with_suffix(".bak"))
                return True
            except OSError as exc:
                QMessageBox.warning(self, "无法备份上次进度", str(exc))
        return False

    def _toggle_pause(self):
        if not self.runner or not self.runner.isRunning() or self.btn_pause.isHidden():
            return
        if self._paused_at is None:
            if not self.runner.pause():
                return
            self._paused_at = time.time()
        else:
            self._t0 += time.time() - self._paused_at
            self._paused_at = None
            self.runner.resume()
        self._update_elapsed()

    def _set_progress(self, text):
        self._progress = text
        self._update_elapsed()

    def _start(self) -> None:
        if self.runner is not None and self.runner.isRunning():
            return
        jobs = self._build_jobs()
        if not jobs:
            self.log.append_line("[提示] 没有勾选任何任务")
            return
        training = "--training-role" in jobs[0].args
        if training and self.skill_model.is_dirty() and not self.skill_model.save(self):
            return
        if (not training and any(job.key == "farm" for job in jobs) and self.char_picker is not None
                and not self.char_picker.has_selection()):
            self.log.append_line("[提示] 请至少勾选一个参与波动门的角色")
            QMessageBox.information(self, "未选择角色", "请在角色筛选中至少勾选一个参与波动门的角色。")
            return
        if not is_admin():
            self.log.append_line("[错误] 需要管理员权限才能操作游戏，请以管理员身份运行")
            return

        # 分辨率不对就别开跑：坐标、面板几何、识别都会错位。
        # 弹一个**阻塞**提示（用户必须看到），点「仍然继续」才跑。
        if self.hwnd:
            cw, ch = client_size(self.hwnd)
            problem = resolution_problem(cw, ch)
            if problem:
                # DPI 虚拟化兜底：未声明感知的进程会把 1280×720 读成 1024×576。
                # 截图是真像素，用它的尺寸复核一次再决定要不要拦。
                probe = capture_once(self.hwnd)
                real = None if probe is None else (probe.shape[1], probe.shape[0])
                if real and not resolution_problem(*real):
                    self.log.append_line(
                        f"[提示] 窗口尺寸接口报 {cw}×{ch}，但截图实际是 "
                        f"{real[0]}×{real[1]}，按截图尺寸继续")
                    cw, ch = real
                    problem = ""
            if problem:
                self.log.append_line(f"[提示] {problem}")
                ans = QMessageBox.warning(
                    self, "分辨率不对",
                    f"{problem}\n\n"
                    "正确做法：把游戏窗口改成 1280×720（16:9），"
                    "或者全屏 2560×1440；改完若界面没重排，"
                    "结束游戏进程重新启动最可靠。\n\n是否仍然继续？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    return

        for job in jobs:
            if job.key == "farm" and not training and "--dry-run" not in job.args:
                if not self._choose_progress(job):
                    return
        self._preflight(jobs)
        save_config(self.cfg)
        for card in self.cards.values():
            card.setStatus("idle", "")
        self.log.append_line(f"\n===== 开始 {len(jobs)} 个任务 =====")

        self.log_tabs.setCurrentIndex(0)
        self._track_rewards = not training and any(
            job.key == "farm" and "--dry-run" not in job.args for job in jobs)
        if self._track_rewards:
            self.reward_summary.reset()
        self.runner = QueueRunner(jobs, self, version=APP_VERSION)
        self.runner.reward.connect(self.reward_summary.receive)
        self.runner.reset_rewards.connect(self.reward_summary.reset)
        self.runner.progress.connect(self._set_progress)
        self.runner.log.connect(self.log.append_line)
        self.runner.task_started.connect(self._on_task_started)
        self.runner.task_finished.connect(self._on_task_finished)
        self.runner.queue_finished.connect(self._on_queue_finished)
        self.runner.start()

        self._t0 = time.time()
        self._tick.start()
        self.btn_start.setEnabled(False)
        self.btn_start.setText("运行中…")
        self.btn_stop.setVisible(True)
        self.lbl_state.setText("运行中")

    def _stop(self, hard: bool = False) -> None:
        if self.runner is not None and self.runner.isRunning():
            self.log.append_line("[停止] 正在终止当前任务…")
            self.runner.stop(hard=hard)
            self.btn_pause.setEnabled(False)
            self.btn_stop.setEnabled(False)

    def _on_task_started(self, key: str) -> None:
        self._progress = ""
        self._paused_at = None
        if key == "farm" and self._track_rewards:
            self.btn_start.hide()
            self.btn_pause.setEnabled(True)
            self.btn_pause.show()
            if not self.pause_key.register(QApplication.instance()):
                self.log.append_line("[暂停] Ctrl+F8 被占用，请使用界面按钮")
            self._update_elapsed()
        card = self.cards.get(key)
        if card is not None:
            card.setStatus("running", "运行中")

    def _on_task_finished(self, key: str, ok: bool, cost: float) -> None:
        self.pause_key.unregister(QApplication.instance())
        self.btn_pause.hide()
        self.btn_start.show()
        self._paused_at = None
        card = self.cards.get(key)
        if card is None:
            return
        if ok:
            card.setStatus("ok", f"完成 · {cost:.0f}s")
        else:
            card.setStatus("fail", f"失败 · {cost:.0f}s")

    def _on_queue_finished(self, ok: bool, total: float) -> None:
        self._tick.stop()
        if self._track_rewards and self.reward_summary.items:
            self.reward_summary.selector.setCurrentIndex(0)
            self.log_tabs.setCurrentIndex(1)
        self.btn_start.setEnabled(True)
        self.btn_start.setText("▶   开始任务")
        self.btn_stop.setVisible(False)
        self.btn_stop.setEnabled(True)
        stopped = self.runner is not None and self.runner.stopped
        status = "已停止" if stopped else ("全部完成" if ok else "有任务失败")
        self.lbl_state.setText(f"{status} · {self._progress or f'{total:.0f}s'}")
        if not ok and self._track_rewards and progress_path().is_file():
            self.log.append_line("[进度] 已保留波动门断点，下次开始可选择继续。")
        self.log.append_line(f"===== 结束：{status}，共 {total:.0f}s =====\n")

    def _update_elapsed(self) -> None:
        if self._t0:
            paused = self._paused_at is not None
            self.btn_pause.setText(("继续" if paused else "暂停") + ("  Ctrl+F8" if self.pause_key.ok else ""))
            elapsed = (self._paused_at or time.time()) - self._t0
            state = "已暂停" if paused else "运行中"
            self.lbl_state.setText(f"{state} · {self._progress or f'{elapsed:.0f}s'}")

    # ------------------------------------------------------------ 连接 / 截图

    def _refresh_games(self) -> None:
        self.combo_games.blockSignals(True)
        self.combo_games.clear()
        games = find_games()
        if not games:
            err = _FIND_GAMES_ERROR
            self.combo_games.addItem(
                "未找到游戏窗口" + (f"（{err}）" if err else ""), 0)
            self.hwnd = 0
            if err:
                self.log.append_line(f"[连接] 枚举窗口失败：{err}")
        else:
            for hwnd, title, (cw, ch), minimized in games:
                text = f"{title}  ·  已最小化" if minimized else f"{title}  ·  {cw}×{ch}"
                self.combo_games.addItem(text, hwnd)
                self.combo_games.setItemData(
                    self.combo_games.count() - 1, f"hwnd {hwnd}", Qt.ToolTipRole)
            self.hwnd = games[0][0]
        self.combo_games.blockSignals(False)
        self._update_conn_label()

    def _on_game_changed(self, _index: int) -> None:
        self.hwnd = int(self.combo_games.currentData() or 0)
        self._update_conn_label()

    def _update_conn_label(self) -> None:
        if self.hwnd:
            minimized = is_minimized(self.hwnd)
            self.btn_restore.setVisible(minimized)
            if minimized:
                self.lbl_conn.setText("已找到 · 但窗口最小化了")
                self.lbl_conn.setStyleSheet(
                    f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {C["warn"]};')
                self.dot_conn.setState("warn")
                self.shot.setPlaceholder("窗口最小化，抓不到画面")
            else:
                cw, ch = client_size(self.hwnd)
                problem = resolution_problem(cw, ch)
                if problem:
                    self.lbl_conn.setText(f"已连接 · {cw}×{ch} · 分辨率不对")
                    self.lbl_conn.setStyleSheet(
                        f'font-family: "{FONT}"; font-size: {FS_SMALL}px; '
                        f'color: {C["warn"]};')
                    self.lbl_conn.setToolTip(problem)
                    self.dot_conn.setState("warn")
                    self.shot.setPlaceholder("分辨率不对，抓到的画面会错位")
                else:
                    self.lbl_conn.setText(f"已连接 · {cw}×{ch}")
                    self.lbl_conn.setStyleSheet(
                        f'font-family: "{FONT}"; font-size: {FS_SMALL}px; '
                        f'color: {C["accent_text"]};')
                    self.lbl_conn.setToolTip("")
                    self.dot_conn.setState("ok")
                    self.shot.setPlaceholder("点击「播放」查看实时画面")
        else:
            self.btn_restore.setVisible(False)
            self.lbl_conn.setText("未找到 CLOSERS 窗口")
            self.lbl_conn.setStyleSheet(
                f'font-family: "{FONT}"; font-size: {FS_SMALL}px; color: {C["danger"]};')
            self.dot_conn.setState("fail")
            self.shot.setPlaceholder("未连接")

    def _restore_game(self) -> None:
        if not self.hwnd:
            return
        restore_window(self.hwnd)
        QTimer.singleShot(600, self._refresh_games)

    def _toggle_preview(self) -> None:
        if self.preview is not None and self.preview.isRunning():
            self.preview.stop()
            self.preview.wait(1500)
            self.preview = None
            self.btn_play.setText("▶  播放")
            self.shot.setPlaceholder("已暂停")
            return
        if not self.hwnd:
            self.log.append_line("[提示] 没找到游戏窗口，刷新一下连接")
            return
        self.preview = PreviewWorker(self.hwnd, fps=12, parent=self)
        self.preview.frame_ready.connect(self.shot.setImage)
        self.preview.failed.connect(self._on_preview_failed)
        self.preview.start()
        self.btn_play.setText("■  暂停")

    def _on_preview_failed(self, message: str) -> None:
        self.log.append_line(f"[截图] {message}")
        self.btn_play.setText("▶  播放")
        self.shot.setPlaceholder("截图失败")
        if self.preview is not None:
            self.preview.wait(800)
            self.preview = None

    def _grab_frame(self):
        """给技能组编辑器用：抓一帧当前游戏画面（只读）。"""
        if not self.hwnd:
            return None
        return capture_once(self.hwnd)

    def _preflight(self, jobs: list[Job]) -> None:
        """开跑前看一眼：在副本里却勾了日常任务，先提醒一句。

        用户 2026-12-09 踩过：人在副本里点了「开始任务」，
        「全套界面日常」先跑，回不了城就反复按 ESC，
        结果后面的「波动门（只测战斗循环）」被搅黄了。
        """
        keys = {j.key for j in jobs}
        town = keys & TOWN_TASKS
        if not town or "farm" not in keys:
            return
        farm = self.cards.get("farm")
        if farm is None or not farm.options().get("test"):
            return
        if not self.hwnd:
            return
        state = detect_state(capture_once(self.hwnd))
        if state == "town":
            return
        names = "、".join(T.TASKS[k].label for k in sorted(town))
        self.log.append_line("")
        self.log.append_line(
            f"[提示] 当前画面看起来是「{STATE_LABEL.get(state, state)}」，不是城镇。")
        self.log.append_line(f"       但这次勾了：{names} —— 这些要先回城，在副本里会失败。")
        self.log.append_line("       只想测战斗循环的话，把日常任务取消勾选，只留「波动门」。")
        self.log.append_line("")

    def _save_shot(self) -> None:
        if not self.hwnd:
            self.log.append_line("[提示] 没找到游戏窗口")
            return
        img = capture_once(self.hwnd)
        if img is None:
            self.log.append_line("[截图] 抓图失败")
            return
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / f"ui_shot_{time.strftime('%Y%m%d_%H%M%S')}.png"
        try:
            from PIL import Image
            Image.fromarray(img[..., ::-1]).save(path)
            self.log.append_line(f"[截图] 已保存 {path}")
        except Exception as exc:  # noqa: BLE001
            self.log.append_line(f"[截图] 保存失败：{exc}")

    def _open_out_dir(self) -> None:
        try:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            import os
            os.startfile(str(OUT_DIR))       # noqa: S606
        except Exception as exc:  # noqa: BLE001
            self.log.append_line(f"[提示] 打不开目录：{exc}")

    # ------------------------------------------------------------ 收尾

    def closeEvent(self, event):  # noqa: N802
        if self.skill_model.is_dirty():
            ret = QMessageBox.question(
                self, "技能组有未保存的修改", "保存了对技能组的修改吗？要先保存吗？",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes)
            if ret == QMessageBox.Cancel:
                event.ignore()
                return
            if ret == QMessageBox.Yes:
                self.skill_model.save(self)
        if self.runner is not None and self.runner.isRunning():
            self.runner.stop()
            self.runner.wait(3000)
        if self.preview is not None and self.preview.isRunning():
            self.preview.stop()
            self.preview.wait(1500)
        self.pause_key.unregister(QApplication.instance())
        self.cfg["window"] = [self.width(), self.height()]
        if not self.isMaximized():
            self.cfg["pos"] = [self.x(), self.y()]
        save_config(self.cfg)
        super().closeEvent(event)


# ---------------------------------------------------------------- 单实例

_MUTEX = None


def acquire_single_instance() -> bool:
    """只允许跑一个界面实例。

    踩过的坑：启动器可以重复点，起了两个窗口，一个改完代码重启了、
    另一个还是旧版本 —— 结果在旧窗口上点什么都不对。
    """
    global _MUTEX
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        _MUTEX = kernel32.CreateMutexW(None, False, "ClosersAssistant.UI.SingleInstance")
        return kernel32.GetLastError() != 183      # ERROR_ALREADY_EXISTS
    except Exception:  # noqa: BLE001
        return True


def bring_existing_to_front() -> None:
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        hwnd = user32.FindWindowW(None, APP_NAME)
        if hwnd:
            user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 自检


def _pump(app, times: int = 6) -> None:
    """让 Qt 把布局 / 绘制事件跑完。"""
    for _ in range(times):
        app.processEvents()
        time.sleep(0.03)


def _say(text: str) -> None:
    """打印一行。控制台是 GBK 时 emoji 会编不出来，别让自检因此崩掉。"""
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(enc, "replace").decode(enc, "replace"), flush=True)


def run_selfcheck(win: "MainWindow", app: QApplication, real_click: bool = False) -> int:
    """跑一遍关键交互，逐条报告是否真的生效。

    为什么要这个东西：界面「看起来点了没反应」这种问题，
    靠看截图很难判断，必须程序化地把状态量出来。

    2026-12-11 改版后，技能组被拆成「技能组列 + 波动门卡片里的释放顺序」，
    所以这里改成验证：列里有编辑器、组列表 8 个、改 gap 能写回、
    卡片展开/收起、重建卡片后两个视图都还在、角色勾选能拼出 --only/--skip。
    """
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        results.append((name, bool(ok), detail))
        _say(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail else ""))
        return bool(ok)

    def arg_value(args: list[str], flag: str):
        try:
            return args[args.index(flag) + 1]
        except (ValueError, IndexError):
            return None

    # 自检期间不要动用户的配置文件
    real_save = save_config
    backup = json.loads(json.dumps(win.cfg, ensure_ascii=False))
    globals()["save_config"] = lambda _cfg: None
    try:
        card = win.cards.get("farm")
        if not check("波动门卡片在列表里", card is not None):
            return 1

        # ---------------- 技能组列（组）
        sk = win.skills
        check("技能组列里的编辑器可见", sk.isVisible())
        check("技能组编辑器有高度", sk.height() > 300, f"h={sk.height()}")
        from .skills import SkillPicker
        picker = SkillPicker(character=win.skill_model.path.stem)
        icons = picker.findChildren(QPushButton)
        names = {btn.toolTip() for btn in icons}
        check("技能选择器每个技能只显示一个图标",
              bool(icons) and len(icons) == len(names) and all(not b.icon().isNull() for b in icons),
              f"按钮 {len(icons)}，技能 {len(names)}")
        picker.deleteLater()

        # 用独立样本验证保存，避免用户正在编辑的空组触发校验弹窗。
        from .skills import presets
        tmp_group = "自检组"
        win.skill_model.cfg = {
            tmp_group: {"steps": [{"key": "A"}, {"key": "D", "casts": 2}],
                        "gap": 0.2, "cooldown": 1.0, "hold_dir": True},
            "loop": {"attack_cycle": [tmp_group]},
            "triggers": [{"group": tmp_group, "when": "mana_below",
                          "threshold": 0.5, "cooldown": 5.0, "enabled": True}],
        }
        presets.migrate(win.skill_model.cfg, [tmp_group])
        win.skill_model.notify_structure()
        _pump(app)
        n_groups = sk.group_list.count()
        check("技能组列表显示配置里的组", n_groups == len(group_names(win.skill_model.cfg)),
              f"count={n_groups}")

        gap_name = sk.current
        check("组列表默认选中了一个组", bool(gap_name), str(gap_name))
        if gap_name:
            # 2026-12-14：组内间隔/按住方向已改成固定值，不再让用户调：
            # 选中一个组就会补上默认 gap=0.22 和 hold_dir=True。
            check("组固定运行参数已就位",
                  0.01 <= float(sk.cfg[gap_name].get("gap", 0)) <= 1.0
                  and sk.cfg[gap_name].get("hold_dir") is not None,
                  f"{gap_name}: gap={sk.cfg[gap_name].get('gap')} "
                  f"hold={sk.cfg[gap_name].get('hold_dir')}")
            # 触发一次 dirty（改了步骤），后面的「未保存标记 / 保存」用例要靠它。
            sk._add_step_name = None  # 占位，避免误用
            before_steps = len(sk.cfg[gap_name].get("steps") or [])
            sk._touch()               # 直接标记 dirty + 回写当前组
            check("改动会标记未保存",
                  win.skill_model.is_dirty(), "dirty=False")
        check("技能组列显示未保存标记", "未保存" in sk.lbl_status.text(),
              sk.lbl_status.text())
        check("顶部的未保存标记也亮（列内容长时不会被滚出视野）",
              "未保存" in win.lbl_skill_dirty.text(),
              win.lbl_skill_dirty.text())

        win.skills.speed.spins[1].setValue(0.37)
        _pump(app)
        check("标准档速度写入角色配置", win.skill_model.cfg["_seconds"][1] == 0.37)
        check("两个视图共用同一个 model",
              win.skills.model is win.skill_order.model
              and win.skills.cfg is win.skill_order.cfg)

        # 保存时两份改动一起落盘。这里把路径临时指到系统临时目录，
        # 在临时目录保留原角色文件名，以便按职业校验图标。
        save_ok, save_detail = False, ""
        # 先把两个视图的控件值都回写进 cfg，再校验 —— 否则 _problems() 看的是
        # 控件之外那份旧 cfg（自检自己塞的临时组会在切换编辑对象时被换掉）。
        win.skill_model.commit()
        problems = win.skill_model._problems()
        if problems:
            save_detail = "；".join(problems[:3])
        else:
            import tempfile
            tmp = Path(tempfile.mkdtemp()) / win.skill_model.path.name
            old_path = win.skill_model.path
            try:
                win.skill_model.path = tmp
                save_ok = win.skill_model.save(win)
                data = json.loads(tmp.read_text(encoding="utf-8"))
                # 组内间隔界面上不再可调，这里只验证它原样落盘（合法区间）
                gap_saved = (0.01 <= float(data[gap_name].get("gap", 0)) <= 1.0
                             if gap_name else False)
                order_saved = (abs(float(data["_seconds"][1]) - 0.37) < 1e-6
                               and data[tmp_group]["steps"][1]["casts"] == 2)
                save_ok = bool(save_ok) and gap_saved and order_saved
                save_detail = f"组内={gap_saved} 标准档={order_saved}"
            except Exception as exc:  # noqa: BLE001
                save_ok, save_detail = False, f"{type(exc).__name__}: {exc}"
            finally:
                win.skill_model.path = old_path
                win.skill_model.load(silent=True)
                win._refresh_skill_target()
                try:
                    tmp.unlink()
                    tmp.parent.rmdir()
                except OSError:
                    pass
        check("保存时两份改动一起落盘", save_ok, save_detail)

        # ---------------- 每角色技能组：编辑对象下拉
        check("编辑对象下拉有「全部角色」",
              win.combo_skill.count() == len(CHAR.all_names()),
              f"count={win.combo_skill.count()}")
        check("下拉第一项是首个角色配置",
              Path(str(win.combo_skill.itemData(0))) == SKILL_CFG,
              str(win.combo_skill.itemData(0)))

        # 上面几步改过配置，先清掉脏标记，免得切换时弹「要不要保存」
        # 找一个**还没有专属配置**的角色来验「创建空配置」的行为
        win.skill_model.dirty = False
        probe_name = next((n for n in CHAR.all_names()
                           if not per_char_path(n).exists() and per_char_path(n) != win.skill_model.path), None)
        if probe_name is None:
            check("（跳过）所有角色都已有专属配置，无法验证「创建空配置」", True)
        else:
            idx_char = win.combo_skill.findData(str(per_char_path(probe_name)))
            win.combo_skill.setCurrentIndex(idx_char)
            _pump(app, 4)
            check(f"切到「{probe_name}」后编辑的是它自己的配置文件",
                  win.skill_model.path == per_char_path(probe_name),
                  str(win.skill_model.path))
            check("该角色还没有配置文件时，使用空配置（还不落盘）",
                  win.skill_model.seeded and not per_char_path(probe_name).exists(),
                  f"seeded={win.skill_model.seeded} "
                  f"文件存在={per_char_path(probe_name).exists()}")
            check("切换后组列表跟着重渲染",
                  win.skills.group_list.count() == len(group_names(win.skill_model.cfg)),
                  f"count={win.skills.group_list.count()}")
            check("提示语会说「保存后生成」",
                  "保存后生成" in win.lbl_skill_target.text(),
                  win.lbl_skill_target.text())

        win.skill_model.dirty = False
        win.combo_skill.setCurrentIndex(0)
        _pump(app, 4)
        check("切回首个角色后恢复对应路径",
              win.skill_model.path == SKILL_CFG, str(win.skill_model.path))
        check("首个角色的新建标记符合文件状态", win.skill_model.seeded == (not SKILL_CFG.exists()))
        if not win.skill_model.group_names():
            # 空白安装切回角色后没有默认组，临时创建一组验证后续控件。
            win.skill_model.cfg[tmp_group] = {"steps": [{"key": "A"}]}
            win.skill_model.notify_structure()
        n_groups = len(win.skill_model.group_names())

        # 有未保存改动、又不确认时，必须切不走（否则改动就悄悄丢了）
        win.skill_model.dirty = True
        blocked = not win.skill_model.switch_to(per_char_path("尤莉"), ask=False)
        check("有未保存改动且不确认时切不走", blocked)
        check("被拒绝后仍在编辑首个角色", win.skill_model.path == SKILL_CFG,
              str(win.skill_model.path))
        win.skill_model.dirty = False
        win.skill_model.dirtyChanged.emit(False)

        # 切到不存在的角色配置 + 保存 → 真的生成那个 json（临时目录里模拟）
        # 注意：配置必须自洽（输出循环非空等），否则 save() 会弹「配置看起来有问题」，
        # 自检里弹模态框就直接卡死了。
        char_ok, char_detail = False, ""
        import shutil
        import tempfile
        tdir = Path(tempfile.gettempdir()) / "closers_selfcheck_chars"
        try:
            if tdir.exists():
                shutil.rmtree(tdir, ignore_errors=True)
            tdir.mkdir(exist_ok=True)
            common = tdir / "common.json"
            common.write_text(json.dumps(
                {"loop": {"attack_cycle": ["g1"], "group_gap": 0.0},
                 "g1": {"steps": ["A"]}}, ensure_ascii=False), encoding="utf-8")
            tmp_model = SkillModel(common)
            # 故意放进一个还不存在的子目录：模拟第一次给角色存配置时 poc/skills/ 还没建
            target = tdir / "新目录" / "某角色.json"
            sw = tmp_model.switch_to(target, ask=False)
            assert sw and "g1" not in tmp_model.cfg
            tmp_model.cfg = json.loads(common.read_text(encoding="utf-8"))
            probs = tmp_model._problems()
            saved = False
            if not probs:
                saved = tmp_model.save(win)
            char_ok = bool(saved and target.exists()
                           and json.loads(target.read_text(encoding="utf-8"))["g1"]["steps"] == ["A"])
            char_detail = f"切换={sw} 保存={saved} 文件={target.exists()}" + (
                f" 校验问题={probs[:3]}" if probs else "")
        except Exception as exc:  # noqa: BLE001
            char_detail = f"{type(exc).__name__}: {exc}"
        finally:
            shutil.rmtree(tdir, ignore_errors=True)
        check("切到新角色 + 保存后真的生成该角色的 json（目录也会自动建）",
              char_ok, char_detail)

        # ---------------- 卡片展开 / 收起 + 折叠区
        card.setExpanded(True)
        _pump(app)
        check("卡片能展开", card.isExpanded())
        fold_order = getattr(win, "_fold_order", None)
        check("释放顺序收在折叠头里", fold_order is not None)
        check("释放顺序默认展开",
              fold_order is not None and fold_order.is_expanded())
        if fold_order is not None:
            fold_order.set_expanded(True)
        _pump(app, 6)
        check("展开后释放顺序面板可见", win.skill_order.isVisible())
        check("释放顺序面板有高度", win.skill_order.height() >= 46,
              f"h={win.skill_order.height()}")
        check("技能库统一保存", win.skills.btn_save.isVisible())
        check("释放条件常驻", win.skill_order.rules.isVisible())
        check("不再需要调节按钮", not hasattr(win.skill_order, "toggle_rules"))

        # 「刷新奖励机制」占位折叠头 2026-12-12 删掉了，改测波动门筛选那个折叠区
        fold = getattr(win, "_fold_gate", None)
        check("波动门筛选折叠区存在", fold is not None)
        check("波动门筛选默认是收起的", fold is not None and not fold.is_expanded(),
              f"expanded={fold.is_expanded() if fold else '?'}")

        from PySide6.QtTest import QTest
        if fold is not None:
            QTest.mouseClick(fold.header, Qt.LeftButton)
            _pump(app)
            check("点一下折叠头能展开", fold.is_expanded())
            check("展开后内容可见", fold.content.isVisible())
            check("展开后内容有高度", fold.content.height() > 40,
                  f"h={fold.content.height()}")

            # ---- 真实鼠标点击（走操作系统那一层）
            if real_click:
                fold.set_expanded(False)
                _pump(app)
                # 真实点击之前必须把窗口拿到最前面，否则坐标虽然对，
                # 点到的是压在上面的控制台/别的窗口
                win.raise_()
                win.activateWindow()
                _pump(app, 8)
                center = fold.header.mapToGlobal(fold.header.rect().center())
                _say(f"      窗口 {win.geometry().getRect()}  目标点 "
                     f"({center.x()},{center.y()})")
                user32 = ctypes.windll.user32
                user32.SetCursorPos(center.x(), center.y())
                time.sleep(0.25)
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                _pump(app, 10)
                check("真实鼠标点击也能展开", fold.is_expanded(),
                      f"在 ({center.x()},{center.y()}) 点了一下")
                try:
                    OUT_DIR.mkdir(parents=True, exist_ok=True)
                    win.grab().save(str(OUT_DIR / "selfcheck_fold.png"))
                    _say(f"      截图 -> {OUT_DIR / 'selfcheck_fold.png'}")
                except Exception as exc:  # noqa: BLE001
                    _say(f"      截图失败：{exc}")

            fold.set_expanded(False)
            _pump(app)
            check("点一下能收起", not fold.is_expanded())

        card.setExpanded(False)
        _pump(app)
        check("卡片收起后释放顺序面板跟着隐藏", not win.skill_order.isVisible())

        # ---------------- 重建卡片之后两个视图都还得在（踩过的坑：hide() 会残留）
        win._rebuild_cards()
        _pump(app)
        card = win.cards.get("farm")
        card.setExpanded(True)
        # 重建后展开面板再检查尺寸
        fold_order2 = getattr(win, "_fold_order", None)
        if fold_order2 is not None:
            fold_order2.set_expanded(True)
        _pump(app, 8)
        check("重建卡片后技能组编辑器还在",
              win.skills.isVisible() and win.skills.height() > 300,
              f"h={win.skills.height()}")
        check("重建卡片后释放顺序面板还在",
              win.skill_order.isVisible() and win.skill_order.height() >= 46,
              f"h={win.skill_order.height()}")
        check("重建后组列表还在", win.skills.group_list.count() == n_groups,
              f"count={win.skills.group_list.count()}")

        # ---------------- 释放顺序里的三块配置
        sk = win.skill_order
        check("最高优先级下拉里有组可选", sk.cb_priority.count() >= 2,
              f"count={sk.cb_priority.count()}")
        sk.cb_priority.setCurrentIndex(1)
        sk.sp_priority.setValue(3.5)
        sk.chk_priority.setChecked(True)
        _pump(app)
        prio = (sk.cfg.get("loop") or {}).get("priority") or {}
        check("最高优先级写回了配置",
              prio.get("enabled") is True and abs(float(prio.get("interval", 0)) - 3.5) < 0.01
              and bool(prio.get("group")),
              str(prio))

        sk.chk_buff.setChecked(True)
        sk.chk_buff.setChecked(False)
        _pump(app)
        check("开局 BUFF 开关能关掉",
              (sk.cfg.get("open_buff") or {}).get("enabled") is False)
        sk.chk_buff.setChecked(True)
        _pump(app)
        check("开局 BUFF 开关能开回来",
              (sk.cfg.get("open_buff") or {}).get("enabled") is True)

        check("条件触发的条件类型都认识",
              all(r.get("when") in dict(TRIGGER_KINDS) for r in sk._triggers()),
              str([r.get("when") for r in sk._triggers()]))

        # 撞墙检测：2026-12-12 起固定常开（用户：不开不行），界面上没有开关了
        stuck_cfg = (sk.cfg.get("loop") or {}).get("stuck") or {}
        check("撞墙检测固定为启用（没有开关）",
              stuck_cfg.get("enabled") is True
              and not hasattr(sk, "chk_stuck"),
              f"enabled={stuck_cfg.get('enabled')} "
              f"有开关={hasattr(sk, 'chk_stuck')}")

        # ---------------- 滚轮不能误改数值（没点选时）
        # 用标准档验证滚轮行为。
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        sp = win.skills.speed.spins[1]
        before = sp.value()
        wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(sp, wheel)
        _pump(app, 2)
        check("滚轮不会误改没选中的数值", sp.value() == before,
              f"{before} -> {sp.value()}")

        # ---------------- 对话框能不能正常构造
        # 踩过：TriggerDialog 里 connect 到一个已被删掉的方法，
        # 构造时抛 AttributeError 被 Qt 吞掉，表现是「＋ 按钮点了没反应」。
        try:
            from .skills import StepDialog, TriggerDialog
            d_step = StepDialog(win, {"key": "A"}, character=win.skill_model.path.stem, cfg=win.skill_model.cfg)
            d_trig = TriggerDialog(win, None, sorted(sk._group_names()))
            dlg_ok, dlg_detail = True, ""
            d_step.deleteLater()
            d_trig.deleteLater()
        except Exception as exc:  # noqa: BLE001
            dlg_ok, dlg_detail = False, f"{type(exc).__name__}: {exc}"
        check("按键/条件触发对话框能正常构造", dlg_ok, dlg_detail)

        check("条件触发有血/蓝/血或蓝三种",
              len(TRIGGER_KINDS) >= 3, str([k for k, _ in TRIGGER_KINDS]))

        # ---------------- 移除 / 加回任务
        checked_before = dict(win.cfg.get("checked") or {})
        win._remove_task("farm")
        _pump(app)
        check("移除后卡片确实消失", "farm" not in win.cards)
        check("移除波动门后释放顺序面板不再显示", not win.skill_order.isVisible())
        menu = win._build_add_menu()
        labels = [a.text() for a in menu.actions()]
        check("移除后能从「＋ 添加任务」里找回波动门",
              any("波动门" in t and "多角色" not in t for t in labels), str(labels))
        win._add_task("farm")
        _pump(app)
        check("加回来之后卡片回来了", "farm" in win.cards)
        card = win.cards.get("farm")
        if card is not None:
            card.setExpanded(True)
            _pump(app)
            check("加回来之后释放顺序面板重新挂上", win.skill_order.isVisible())
        win.cfg["checked"] = checked_before

        # ---------------- 合并后的波动门卡片：角色勾选 + 释放顺序同卡
        merged = T.TASKS.get("farm")
        check("「波动门」任务改用轮换脚本",
              merged is not None and merged.script == "poc/farm_rotate.py",
              getattr(merged, "script", ""))
        check("单角色版本保留在注册表里（调试用、默认不显示）",
              "farm_single" in T.TASKS and "farm_single" not in T.DEFAULT_TASKS,
              str(list(T.TASKS)))
        check("不再分两张卡：注册表里没有独立的多角色任务",
              "rotate" not in T.TASKS, str(list(T.TASKS)))
        check("默认任务清单里只有一张波动门",
              T.DEFAULT_TASKS.count("farm") == 1 and "rotate" not in T.DEFAULT_TASKS,
              str(T.DEFAULT_TASKS))

        mcard = win.cards.get("farm")
        check("波动门卡片在列表里", mcard is not None)
        mcard.setExpanded(True)
        _pump(app, 6)
        fold_chars = getattr(win, "_fold_chars", None)
        check("角色区收在折叠头里（不再是一条长列表）",
              fold_chars is not None and not fold_chars.is_expanded(),
              f"expanded={fold_chars.is_expanded() if fold_chars else None}")
        fold_chars.set_expanded(True)
        _pump(app, 8)
        picker = win.char_picker
        check("展开折叠头后能看到角色区",
              fold_chars.content.isVisible() and picker is not None
              and picker.isVisible())
        count = len(picker._rows) if picker is not None else 0
        n_all = len(CHAR.all_names())
        check(f"角色区列出 {n_all} 个角色", count == n_all, f"{count} 个")
        if picker is not None:
            pix_ok = sum(1 for r in picker._rows.values()
                         if r.avatar.pixmap() is not None
                         and not r.avatar.pixmap().isNull())
            check(f"{n_all} 个角色头像都读出来了", pix_ok == n_all, f"{pix_ok}/{n_all}")
            check("角色行不再显示 P1R1 这种位置小字",
                  not any(hasattr(r, "lbl_rows") for r in picker._rows.values()))

            picker._set_all(True)
            _pump(app)
            check("默认全部可进副本",
                  picker.count_text() == f"已选择 {n_all} / {n_all}",
                  picker.count_text())
            all_args = merged.args(mcard.options())
            check("都不跳过时命令行不带 --skip",
                  arg_value(all_args, "--skip") is None, str(all_args))

            for name in ("白", "VR"):
                picker._rows[name].check.setChecked(False)
            _pump(app)
            args = merged.args(mcard.options())
            check("取消两个角色后 --skip 拼对了",
                  arg_value(args, "--skip") == "白,VR", str(args))
            check("不再需要 --only（程序自己按面板挑）",
                  arg_value(args, "--only") is None, str(args))
            # 不能写死 2：用户可能把「轮换角色数」改成任何合法值（自检不该依赖
            # 用户的实际配置）。这里只验证参数存在且是合法整数。
            check("参数里带 --characters / --fight-seconds",
                  (arg_value(args, "--characters") or "").isdigit()
                  and int(arg_value(args, "--characters")) >= 1
                  and (arg_value(args, "--fight-seconds") or "").isdigit(),
                  str(args))
            check("跳过名单存进了这张卡片的选项",
                  sorted(mcard.options().get("skip") or []) == ["VR", "白"],
                  str(mcard.options().get("skip")))
            check(f"提示语显示「已选择 {n_all-2} / {n_all}」",
                  picker.count_text() == f"已选择 {n_all-2} / {n_all}",
                  picker.count_text())

            picker._set_all(False)
            _pump(app)
            args = merged.args(mcard.options())
            skip_all = arg_value(args, "--skip") or ""
            check(f"全部跳过时 --skip 是 {n_all} 个",
                  len([x for x in skip_all.split(",") if x]) == n_all, str(args))
            picker._invert()
            _pump(app)
            check("反选按钮生效",
                  picker.count_text() == f"已选择 {n_all} / {n_all}",
                  picker.count_text())

            # ---- 重建卡片后角色区块还要在（踩过的坑：hide() 会残留）
            picker._rows["白"].check.setChecked(False)
            skip_before = list(mcard.options().get("skip") or [])
            win._rebuild_cards()
            _pump(app)
            mcard = win.cards.get("farm")
            if mcard is not None:
                mcard.setExpanded(True)
            _pump(app, 6)
            fold2 = getattr(win, "_fold_chars", None)
            if fold2 is not None:
                fold2.set_expanded(True)
            _pump(app, 8)
            picker2 = win.char_picker
            check("重建卡片后角色区块还在",
                  picker2 is not None and picker2.isVisible()
                  and len(picker2._rows) == n_all, f"{len(picker2._rows) if picker2 else 0} 行")
            check("重建后跳过名单跟着回来",
                  picker2 is not None
                  and sorted(picker2.value()) == sorted(skip_before),
                  f"before={skip_before} "
                  f"after={picker2.value() if picker2 else None}")

            # ---- 点角色行 → 技能组编辑对象跟着切（联动）
            win.skill_model.dirty = False
            picker2.focusRequested.emit("尤莉")
            _pump(app, 4)
            check("点角色行会把技能组切到该角色",
                  win.skill_model.path == per_char_path("尤莉"),
                  str(win.skill_model.path))
            check("联动之后顶部提示也跟着变",
                  "尤莉" in win.lbl_skill_target.text(),
                  win.lbl_skill_target.text())
            win.skill_model.dirty = False
            win.combo_skill.setCurrentIndex(0)
            _pump(app, 4)
            win.skill_model.dirty = True
            picker2.focusRequested.emit("白")
            _pump(app, 4)
            check("有未保存改动时点角色不会把编辑对象切走",
                  win.skill_model.path == SKILL_CFG,
                  str(win.skill_model.path))
            win.skill_model.dirty = False
            win.skill_model.dirtyChanged.emit(False)

        # ---------------- 连接状态
        games = find_games()
        check("能找到游戏窗口", bool(games), str(games))
        if games:
            hwnd, _t, size, minimized = games[0]
            check("窗口状态识别正确",
                  (not minimized and size[0] > 0) or minimized,
                  f"size={size} minimized={minimized}")
            check("界面显示和实际状态一致",
                  win.hwnd == hwnd,
                  f"win.hwnd={win.hwnd} 实际={hwnd}")

        # ---------------- 技能组配置可读
        check("技能组配置能解析", isinstance(win.skill_model.cfg.get("loop"), dict),
              f"组数={len(win.skill_model.group_names())}")

        # ---------------- 技能栏标定（键位全局一份）
        try:
            SR = win.skillbar_page.SR
            n_top, n_bot = len(SR.TOP_KEYS), len(SR.BOT_KEYS)
            check("技能栏标定模板是 11+12 格",
                  (n_top, n_bot) == (11, 12), f"{n_top}+{n_bot}")
            check("技能栏标定页默认值正确",
                  SR.slot_key(1, True) == "W" and SR.slot_key(0, False) == "SPACE",
                  f"上1={SR.slot_key(1, True)} 下0={SR.slot_key(0, False)}")
            check("技能栏标定页已挂进界面",
                  getattr(win, "btn_skillbar", None) is not None
                  and win.btn_skillbar.isVisible())
        except Exception as exc:  # noqa: BLE001
            check("技能栏标定模块可用", False, str(exc))

        # ---------------- 软件内更新
        check("更新模块已装载",
              hasattr(win, "_downloader") and hasattr(win, "_updating"))
        check("更新脚本模板完整",
              "Expand-Archive" in self_update._PS1 and "{{" in self_update._PS1)
    finally:
        globals()["save_config"] = real_save
        win.cfg = backup
        win.skill_model.load(silent=True)

    ok = sum(1 for _n, o, _d in results if o)
    _say(f"\n自检结果：{ok}/{len(results)} 通过")
    if ok != len(results):
        _say(f"失败项：{[n for n, o, _d in results if not o]}")
    return 0 if ok == len(results) else 1


# ---------------------------------------------------------------- 入口


def main() -> int:
    argv = sys.argv[1:]
    shot_path = None
    # DPI 感知要最先声明：晚于任何窗口枚举就会读到虚拟化尺寸
    enable_dpi_awareness()
    # 控制台是 GBK 时，自检里打印任务名（带 emoji）会抛 UnicodeEncodeError，
    # 异常被 Qt 吞掉后表现成「自检跑到一半就不动了」。统一改成替换字符。
    try:
        sys.stdout.reconfigure(errors="replace")   # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    for i, arg in enumerate(argv):
        if arg == "--shot" and i + 1 < len(argv):
            shot_path = argv[i + 1]

    if "--no-elevate" not in argv and not is_admin():
        if relaunch_elevated():
            return 0
        print("需要管理员权限才能操作游戏窗口")

    # 调试模式（截图 / 自检）不占用单实例名额，否则开发时没法边跑边截
    debug_mode = any(m in argv for m in ("--selfcheck", "--shot"))
    if not debug_mode and not acquire_single_instance():
        print("已经有一个界面在跑了，把它切到前面。")
        bring_existing_to_front()
        return 0

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    if LOGO_ICO.exists():
        app.setWindowIcon(QIcon(str(LOGO_ICO)))
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    # Qt 自带控件的文案中文化（保存/放弃/取消、确定/取消 这类）。
    # 不装翻译的话 QMessageBox 的标准按钮会是英文（用户 2026-12-12 反馈）。
    # 必须挂在 app 上保活，否则 translator 被回收就失效。
    app._qt_translator = QTranslator(app)
    _tr_dir = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    if app._qt_translator.load("qtbase_zh_CN", _tr_dir):
        app.installTranslator(app._qt_translator)
    font = QFont(FONT)
    font.setPointSize(9)
    app.setFont(font)
    app.setStyleSheet(QSS)

    # 在编辑器读取角色配置前清除旧连招。新文件带格式版本，后续更新保持不变。
    from .skills import CLASS_BY_NAME, presets
    try:
        removed = presets.reset_old_skills(USER_ROOT / "poc", CLASS_BY_NAME)
        presets.migrate_directions(USER_ROOT / "poc", CLASS_BY_NAME)
    except OSError as exc:
        QMessageBox.critical(None, "无法重置旧技能组", str(exc))
        return 1

    win = MainWindow()
    if removed:
        win.log.append_line(f"[技能库] 已清除 {len(removed)} 份旧配置，请新建或导入技能组并设置释放顺序。")
    win.show()

    if "--selfcheck" in argv:
        def _run_check() -> None:
            # 自检里抛异常时不能让窗口一直挂在那儿（以前会「卡住不动」）
            try:
                code = run_selfcheck(win, app, real_click="--real-click" in argv)
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                code = 1
            app.exit(code)
        QTimer.singleShot(700, _run_check)
        return app.exec()

    if "--expand-all" in argv:
        win._toggle_expand_all()

    if "--demo" in argv:
        win.log.append_line("$ run_daily.py --only mail")
        win.log.append_line("=== mail ===")
        win.log.append_line("  [clean] town       mass=0.144 town=0.932")
        win.log.append_line("  [warn] 邮件面板加载慢，重试一次")
        win.log.append_line("  MailReport(ok=True, claimed=3, ms=4210)")
        win.log.append_line("[退出码 1]")
        for key, card in win.cards.items():
            card.setStatus("ok", "完成 · 12s")

    if "--preview" in argv:
        QTimer.singleShot(300, win._toggle_preview)

    if "--skills" in argv:
        # 技能组列一直开着；这个参数只用来选中某个组（截图 / 调试用）
        card = win.cards.get("farm")
        if card is not None:
            card.setExpanded(True)
        i = argv.index("--skills")
        if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            win.skills._select(argv[i + 1])

    # --skill-target <角色名>：切换「编辑对象」下拉（截图 / 调试用）
    for i, arg in enumerate(argv):
        if arg == "--skill-target" and i + 1 < len(argv):
            want = argv[i + 1]
            data = str(per_char_path(want))
            idx = win.combo_skill.findData(data)
            if idx >= 0:
                win.combo_skill.setCurrentIndex(idx)

    # --card <key>：展开指定任务卡片，出图时看它的展开区长什么样（调试用）
    for i, arg in enumerate(argv):
        if arg == "--card" and i + 1 < len(argv):
            target = win.cards.get(argv[i + 1])
            if target is not None:
                target.setExpanded(True)
                QTimer.singleShot(
                    250, lambda c=target: win.list.ensureWidgetVisible(c, 0, 0))

    if shot_path:
        if "--speed" in argv:
            win.skills.tabs.setCurrentIndex(1)
        if "--scroll-bottom" in argv:
            QTimer.singleShot(400, lambda: win.list.verticalScrollBar().setValue(
                win.list.verticalScrollBar().maximum()))

        def _snap() -> None:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            win.grab().save(str(shot_path))
            app.quit()
        QTimer.singleShot(900, _snap)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
