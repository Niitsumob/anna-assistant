"""软件内更新：下载 → 退出 → 替换文件 → 重启（不跳浏览器）。

## 为什么不能自己原地解压

程序运行中 exe、`_internal/*.dll` 都被系统锁定，ZIP 解压到当前目录会报
「文件被占用」。所以把「解压替换」交给一个**独立的 PowerShell 脚本**：
    1. 界面线程下载 zip 到 `%TEMP%/anna_updater/`
    2. 生成 update.ps1（内容见下）
    3. 用 `Start-Process` 以隐藏窗口启动 update.ps1，**它先等本进程退出**
    4. 本进程调用 QApplication.quit()
    5. ps1 解压覆盖 → 删除 zip → 重新启动 安娜小助手.exe

## 用户配置

`poc/ui_config.json` 会被更新包覆盖掉。所以替换前先备份、替换后还原。

## 失败回滚

如果解压中途失败（磁盘满/权限），ps1 会把 `poc/ui_config.json` 还原，
至少不会把用户配置弄丢；错误写进 `%TEMP%/anna_updater/last_error.txt`，
下次启动时界面读取并显示。能做到完整回滚（保留旧版本目录）要整目录复制，
代价是双倍磁盘和时间，不值得。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

UPDATE_DIR = Path(tempfile.gettempdir()) / "anna_updater"

#: 更新日志/错误，界面启动时读取
LAST_ERROR = UPDATE_DIR / "last_error.txt"
LAST_RESULT = UPDATE_DIR / "last_result.txt"


#: 下载 GitHub Release 时的加速镜像前缀（按顺序试）。
#: 2026-12-13 实测：直连 10 KB/s，ghfast.top 0.7~2.9 MB/s。
MIRRORS = [
    "",
    "https://ghfast.top/",
    "https://gh-proxy.com/",
]


def download(url: str, dest: Path, on_progress=None, timeout: float = 30.0) -> Path:
    """下载 zip，边下边报进度。返回下载好的文件路径。

    直连失败或太慢时自动换镜像（`url` 是 github.com 的地址，
    镜像是简单的前缀拼接）。`on_progress(done, total, speed_bps)`。
    """
    import time
    last_err: Exception | None = None
    for prefix in MIRRORS:
        full = prefix + url if prefix else url
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        try:
            req = urllib.request.Request(
                full, headers={"User-Agent": "anxiaozhushou-updater"})
            with urllib.request.urlopen(req, timeout=timeout) as resp, \
                    open(tmp, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                t0 = time.time()
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if on_progress is not None:
                        speed = done / max(0.1, time.time() - t0)
                        on_progress(done, total, speed)
            if total and tmp.stat().st_size != total:
                raise IOError(f"下载不完整：{tmp.stat().st_size}/{total}")
            tmp.replace(dest)
            return dest
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            try:
                tmp.unlink()
            except OSError:
                pass
            continue
    raise IOError(f"所有下载通道都失败：{last_err}")


#: 更新脚本模板。`{{...}}` 用 .format 替换（花括号在 PS 里很多，所以用自定义分隔符）。
_PS1 = r"""
$ErrorActionPreference = 'Stop'
$log = '{{log}}'
$zip = '{{zip}}'
$app = '{{app_dir}}'
$exe = '{{exe}}'
$waitPid = {{pid}}
$cfg = Join-Path $app 'poc\ui_config.json'
$cfgBak = Join-Path $env:TEMP 'anna_updater\ui_config.backup.json'

function Write-Result([string]$s) { Set-Content -Path '{{result}}' -Value $s -Encoding UTF8 }

try {
    Set-Content -Path $log -Value "waiting for pid $waitPid" -Encoding UTF8
    try {
        $p = Get-Process -Id $waitPid -ErrorAction Stop
        $p.WaitForExit(60000) | Out-Null
    } catch { }
    Start-Sleep -Seconds 2

    if (Test-Path $cfg) { Copy-Item $cfg $cfgBak -Force }
    Write-Result 'extracting'
    Expand-Archive -LiteralPath $zip -DestinationPath $app -Force

    if (Test-Path $cfgBak) { Copy-Item $cfgBak $cfg -Force }
    Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
    Write-Result 'ok'
    Start-Process -FilePath $exe -WorkingDirectory $app
} catch {
    $_ | Out-String | Set-Content -Path '{{error}}' -Encoding UTF8
    if (Test-Path $cfgBak) { Copy-Item $cfgBak $cfg -Force -ErrorAction SilentlyContinue }
    Write-Result 'failed'
    Start-Process -FilePath $exe -WorkingDirectory $app
}
"""


def write_updater(zip_path: Path, app_dir: Path, exe: Path) -> Path:
    """生成 update.ps1，返回路径。"""
    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    ps1 = UPDATE_DIR / "update.ps1"
    text = (_PS1
            .replace("{{log}}", str(UPDATE_DIR / "update.log"))
            .replace("{{zip}}", str(zip_path))
            .replace("{{app_dir}}", str(app_dir))
            .replace("{{exe}}", str(exe))
            .replace("{{result}}", str(LAST_RESULT))
            .replace("{{error}}", str(LAST_ERROR))
            .replace("{{pid}}", str(os.getpid())))
    ps1.write_text(text, encoding="utf-8-sig")
    return ps1


def launch(ps1: Path) -> None:
    """隐藏窗口启动更新脚本（不等待）。"""
    subprocess.Popen(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden",
         "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        creationflags=0x08000000,   # CREATE_NO_WINDOW
        close_fds=True,
    )


def read_result() -> tuple[str, str]:
    """上次更新的结果：(状态, 错误文本)。状态 ∈ '', 'ok', 'failed', 'extracting'。"""
    status = LAST_RESULT.read_text(encoding="utf-8-sig", errors="replace").strip() \
        if LAST_RESULT.exists() else ""
    err = LAST_ERROR.read_text(encoding="utf-8-sig", errors="replace").strip() \
        if LAST_ERROR.exists() else ""
    return status, err


def clear_result() -> None:
    for p in (LAST_RESULT, LAST_ERROR):
        try:
            p.unlink()
        except OSError:
            pass


def _selftest() -> int:
    fails = 0

    def expect(name, cond, extra=""):
        nonlocal fails
        if cond:
            print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    ps1 = write_updater(Path("C:/tmp/x.zip"), Path("C:/app"), Path("C:/app/安娜小助手.exe"))
    text = ps1.read_text(encoding="utf-8-sig")
    expect("脚本生成", ps1.exists())
    expect("没有遗留占位符", "{{" not in text)
    expect("写入进程号", f"$waitPid = {os.getpid()}" in text)
    expect("备份配置", "ui_config.backup.json" in text)
    expect("失败也重启", "Start-Process -FilePath $exe" in text)
    import shutil
    shutil.rmtree(UPDATE_DIR, ignore_errors=True)
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


if __name__ == "__main__":
    raise SystemExit(_selftest())
