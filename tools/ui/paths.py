"""程序根目录：源码运行和打包成 exe 后都能找到 `poc/`、`tools/`。

- 源码运行：`Path(__file__).resolve().parents[2]`（= C:\\DSH\\AIWORK）
- 打包运行（PyInstaller 的**文件夹**模式）：数据文件在 exe 旁边，
  根目录 = `Path(sys.executable).parent`
- 打包运行（单文件模式）：数据解到 `sys._MEIPASS` 临时目录，
  但**配置和输出**必须写回 exe 旁边（临时目录会被删）

所以分两个概念：
    app_root()   资源/代码根目录（只读，找 poc/tools 等随包数据）
    user_root()  用户数据根目录（可写，配置、日志、输出）
便携版两者相同；单文件模式下 app_root 是临时目录、user_root 是 exe 目录。
"""

from __future__ import annotations

import sys
from pathlib import Path

#: 探测结果缓存（None = 还没探测过；[] = 探测过但一个能用的都没有）
_PY_CACHE: list[str] | None = None
#: 探测失败时记下试过的路径，方便把错误说清楚
_PY_LAST_ERROR: dict = {"tried": []}

#: 刷图脚本 import 的第三方包。探测解释器时要求它们在 *纯解释器参数* 下也成立：
#: 同时验证「这是真 Python（不是商店占位符）」和「依赖装在这个 Python 里」。
#: 解释器验收：只查脚本**必须**能跑起来的基础依赖。
#: 2026-12-15 踩过：往这里加 `rapidocr_onnxruntime` 会把所有老用户卡死 ——
#: 他们的 python/ 是上一个版本装的、还没有 OCR，探测直接判「找不到解释器」。
#: OCR 有没有单独用 `has_ocr()` 查，缺了只降级城镇判据，不影响刷图。
_PROBE_CODE = "import cv2, numpy, maa"
_PROBE_TIMEOUT = 20


def _interpreter_ok(prefix: list[str]) -> bool:
    """某个解释器命令前缀能不能真的跑起来、并且带齐依赖。"""
    import subprocess
    if not Path(prefix[0]).exists():
        return False
    try:
        r = subprocess.run([*prefix, "-c", _PROBE_CODE], capture_output=True,
                           timeout=_PROBE_TIMEOUT, creationflags=0x08000000)
    except Exception:  # noqa: BLE001
        return False
    return r.returncode == 0


def has_ocr(prefix: list[str] | None = None) -> bool:
    """这个解释器能不能 import OCR（城镇判定的可选依赖）。

    缺了不影响刷图，只是 `scene.where()` 少一条城镇兜底判据。
    老用户的 python/ 里没有它，代码包增量更新会补（自 v1.2.1 起）。
    """
    import subprocess
    prefix = prefix or python_for_scripts()
    if not prefix:
        return False
    try:
        r = subprocess.run([*prefix, "-c", "import rapidocr_onnxruntime"],
                           capture_output=True, timeout=_PROBE_TIMEOUT,
                           creationflags=0x08000000)
    except Exception:  # noqa: BLE001
        return False
    return r.returncode == 0


def describe_python_problem() -> str:
    """给用户看的「为什么跑不起来」。"""
    tried = _PY_LAST_ERROR.get("tried") or []
    lines = [
        "找不到可用的 Python 解释器，无法运行刷图脚本。",
        "发布版自带嵌入式 Python（软件目录下的 python\\ 文件夹），"
        "如果它不见了，重新解压完整的发布包即可。",
        "",
        "也可以自己装 Python 3.12（从 python.org 下载，安装时勾选 Add to PATH），"
        "然后执行  pip install maafw opencv-python numpy psutil pillow",
        "",
        "注意：微软商店的 python 占位符不能用（运行会直接退出，退出码 9009）。",
    ]
    if tried:
        lines += ["", "本次尝试过的解释器："]
        lines += [f"  - {t}" for t in tried[:8]]
    return "\n".join(lines)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """找资源（poc/assets、tools 等）。

    打包版把 `poc/` 放在 **exe 旁边**（不是 `_internal` 里），
    和用户数据同目录，所以这里也返回 exe 所在目录。
    源码运行返回项目根目录。
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def user_root() -> Path:
    """找 / 建用户数据（配置、输出）。打包时 = exe 所在目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def python_for_scripts() -> list[str]:
    """运行 poc/ 脚本用的命令前缀。

    源码运行：`[sys.executable, "-u"]`
    打包运行：PyInstaller 的 exe 不能当 Python 解释器用，**优先找系统 Python**：
      1. `sys.executable` 旁边（同一目录）的 python.exe（便携版可以附一个）
      2. `py -3.12` 启动器
      3. PATH 里的 python
      4. 常见安装位置
    都找不到时返回 `[]`，调用方应把错误明确报给用户。

    ## 配置

    打包版**自带嵌入式 Python**：exe 旁边有个 `python/` 目录（Python 官方
    embeddable 包 + 依赖），优先用它，用户机器完全不用装 Python。
    找不到 `python/` 才退回「找系统 Python」的老逻辑。

    ## 为什么要探测、跳过商店占位符

    用户 2026-12-13 在别的电脑上遇到：日志里只有 `[退出码 9009]`，没有任何
    脚本输出。9009 = Windows「找不到命令」——PATH 里的 python.exe 是微软商店
    的 AppExecutionAlias 占位符（`%LOCALAPPDATA%\\Microsoft\\WindowsApps\\python.exe`，
    指向 AppInstallerPythonRedirector.exe），它不跑代码，直接以非零码退出。

    所以这里的每个候选都要先**试跑一次 `import` 验收**，装不了跑不动的一律跳过。
    探测结果缓存；`invalidate()` 用于用户在软件运行期间装好 Python 后重试。
    """
    if not is_frozen():
        return [sys.executable, "-u"]
    global _PY_CACHE
    if _PY_CACHE is not None:
        return list(_PY_CACHE)
    import shutil
    exe_dir = Path(sys.executable).resolve().parent
    py = shutil.which("py")
    candidates: list[list[str]] = []
    # 1) 随包嵌入式 Python（最优先；发布包自带，用户不用装任何东西）
    bundled = exe_dir / "python" / "python.exe"
    if bundled.exists():
        candidates.append([str(bundled), "-u"])
    # 2) 用户自己放在软件目录里的 python.exe
    for name in ("python.exe",):
        p = exe_dir / name
        if p.exists():
            candidates.append([str(p), "-u"])
    if py:
        # 官方启动器按版本选真 Python，不受商店占位符影响
        candidates.append([py, "-3.12", "-u"])
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            candidates.append([found, "-u"])
    local = Path.home() / "AppData" / "Local" / "Programs" / "Python"
    if local.exists():
        for p in sorted(local.glob("Python3*/python.exe"), reverse=True):
            candidates.append([str(p), "-u"])
    for prog in (Path("C:/Python312/python.exe"), Path("C:/Python311/python.exe")):
        if prog.exists():
            candidates.append([str(prog), "-u"])

    tried: list[str] = []
    for cand in candidates:
        if _interpreter_ok(cand):
            _PY_CACHE = cand
            return list(cand)
        tried.append(" ".join(cand[:2]))
    _PY_CACHE = []
    _PY_LAST_ERROR["tried"] = tried
    return []


def invalidate() -> None:
    """清掉解释器探测缓存（用户刚装好 Python 时调用）。"""
    global _PY_CACHE
    _PY_CACHE = None
    _PY_LAST_ERROR["tried"] = []


def scripts_root() -> Path:
    """poc/ 脚本所在目录（打包时是 exe 旁边的那份）。

    优先 exe 旁边的 `poc/`（可读可改），没有再退回资源目录里的 `poc/`。
    """
    if not is_frozen():
        return app_root() / "poc"
    beside = Path(sys.executable).resolve().parent / "poc"
    if beside.exists():
        return beside
    return app_root() / "poc"
