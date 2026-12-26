"""检查新版本、下载、换上去。不含界面。

程序开着的时候自己的文件换不掉，所以分两步：先在这里下载、核对、解开到程序文件夹里的一个临时文件夹；然后交给
一个独立的脚本，等助手退出以后把文件一个个换过去，再把助手打开。换到一半出错就全部换回来。用户的配置在单独的
文件夹里，整个过程不碰它。

发布页上有两种包：完整包（`.zip`），和只有程序本身的小包（`.annapatch`，其实也是 zip）。运行环境没变时用小包，
省得每次下载几百兆。小包故意不叫 `.zip`：旧版（v2.0.9 及以前）更新时会拿发布页上的 zip 直接解压，拿到小包就装坏了。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
import zipfile
from anna import manifest
from dataclasses import dataclass
from pathlib import Path

REPO = "Niitsumob/anna-assistant"
#: 查最新版本的地址，前面的连不上就换后面的。国内直连 GitHub 经常不通
CHECK_URLS = ("https://api.github.com/repos/{repo}/releases/latest",
              "https://gh-proxy.com/https://api.github.com/repos/{repo}/releases/latest")
#: 下载时加在地址前面的加速镜像。旧项目 2026-12-13 实测：直连 10 KB/s，ghfast.top 0.7~2.9 MB/s。
#: 2026-12-26：ghfast.top 的域名没了，api.kkgithub.com 连不上，都去掉；ghproxy.net 慢一些，放最后
MIRRORS = ("", "https://gh-proxy.com/", "https://ghproxy.net/")
CHECK_SECONDS, DOWNLOAD_SECONDS = 3.0, 30.0
#: 直连的前几秒太慢就换镜像：看这么久，低于这个速度（字节/秒）就不等了
SLOW_AFTER, SLOW_SPEED = 6.0, 200 * 1024
AGENT = {"User-Agent": "anna-updater"}
WORK = "更新临时"
EXE = "安娜小助手.exe"
RUNTIME_FILE = "_internal/anna/运行环境.txt"


class Failed(Exception):
    """更新没做成。内容直接给用户看。"""


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    page: str
    url: str                # 要下载的包；发布页上没有能用的包时是空的
    size: int = 0
    sha256: str = ""        # 来自验签通过的清单


def numbers(text: str) -> tuple[int, ...]:
    """`v1.2.3-beta` → (1, 2, 3)。没有数字的是空的。"""
    found = re.search(r"\d+(?:\.\d+)*", text or "")
    return tuple(int(part) for part in found.group().split(".")) if found else ()


def newer(latest: str, current: str) -> bool:
    a, b = numbers(latest), numbers(current)
    if not a or not b:
        return False
    length = max(len(a), len(b))
    return a + (0,) * (length - len(a)) > b + (0,) * (length - len(b))


def pick(assets, runtime: str) -> dict:
    """发布页上的包里该下哪一个：运行环境一样就用小包，不然用完整包。"""
    assets = [asset for asset in assets or [] if isinstance(asset, dict)]
    for asset in assets:
        if runtime and str(asset.get("name", "")).endswith(f"-{runtime}.annapatch"):
            return asset
    return next((asset for asset in assets if str(asset.get("name", "")).lower().endswith(".zip")), {})


def _open(url: str, seconds: float):
    return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=seconds)  # noqa: S310  地址都是上面写死的


def check(current: str, runtime: str = "", *, open_url=_open) -> Release | None:
    """有新版本就返回它，已经是最新的返回 None，查不了抛 `Failed`。"""
    if not numbers(current):
        raise Failed(f"现在是{current}，不检查更新")
    reason = ""
    for address in CHECK_URLS:
        try:
            with open_url(address.format(repo=REPO), CHECK_SECONDS) as reply:
                data = json.loads(reply.read().decode("utf-8", "replace"))
            tag = data["tag_name"]
            base = manifest.prefix(tag)
        except Exception as error:  # noqa: BLE001  网络错误的种类很多，哪一种都是换下一个地址
            reason = f"{type(error).__name__}"
            continue
        if not newer(tag, current):
            return None
        # 发布接口仅用于发现版本。清单和签名走官方地址，镜像只传输已签名的资产。
        try:
            with open_url(base+"manifest.json", CHECK_SECONDS) as reply:
                raw = reply.read(65537)
            with open_url(base+"manifest.sig", CHECK_SECONDS) as reply:
                sig = reply.read(65)
            if len(raw) > 65536 or len(sig) != 64:
                raise ValueError
            signed = manifest.verify(raw,sig,tag)
            asset = pick(signed["assets"],runtime)
            return Release(tag, str(signed["notes"]).strip()[:800], f"https://github.com/{REPO}/releases/tag/{tag}",
                           asset["url"], asset["size"], asset["sha256"])
        except Exception as problem:
            raise Failed("更新清单校验失败，请稍后重试") from problem
    raise Failed(f"连不上更新服务器（{reason}），等一会儿再试")


def _fetch(url: str, target: Path, release: Release, report, give_up_if_slow: bool, open_url, clock) -> None:
    hasher, done, started = hashlib.sha256(), 0, clock()
    with open_url(url, DOWNLOAD_SECONDS) as reply, open(target, "wb") as file:
        total = int(reply.headers.get("Content-Length") or 0) or release.size
        while chunk := reply.read(256 * 1024):
            if done + len(chunk) > release.size:
                raise OSError("包超过清单大小")
            file.write(chunk)
            hasher.update(chunk)
            done += len(chunk)
            seconds = clock() - started
            report(done, total)
            if give_up_if_slow and seconds > SLOW_AFTER and done / seconds < SLOW_SPEED:
                raise OSError("太慢")
    if (total and done != total) or (release.size and done != release.size):
        raise OSError("没下全")
    if hasher.hexdigest() != release.sha256.lower():
        raise OSError("校验值对不上")


def download(release: Release, app: Path, report=lambda done, total: None, *, open_url=_open, clock=time.monotonic) -> Path:
    """下载并解开，返回解开以后的文件夹。`report(已下载, 总共)`。"""
    if not release.url:
        raise Failed("发布页上没有能直接装的包，请到发布页手动下载")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", release.sha256 or "") or release.size <= 0:
        raise Failed("缺少更新包校验值或大小")
    work = app / WORK
    clean(app)
    work.mkdir(parents=True)
    package, reasons = work / "包.zip", []
    # 直连太慢时先换镜像；镜像都不行，最后再直连一次，慢也认了
    for prefix, impatient in [*((prefix, not prefix) for prefix in MIRRORS), ("", False)]:
        try:
            _fetch(prefix + release.url, package, release, report, impatient, open_url, clock)
            break
        except Exception as error:  # noqa: BLE001
            reasons.append(str(error) or type(error).__name__)
    else:
        clean(app)
        raise Failed(f"没下载成：{reasons[-1]}")
    fresh = work / "新"
    try:
        with zipfile.ZipFile(package) as archive:
            seen, expanded = set(), 0
            for item in archive.infolist():
                name = item.orig_filename
                parts = name.rstrip("/").split("/")
                expanded += item.file_size
                if (name != item.filename or "\\" in name or ":" in name or name.casefold() in seen
                        or parts[0] not in (EXE, "_internal") or (parts[0] == EXE and len(parts) != 1)
                        or any(not s or s.endswith((" ", ".")) or Path(s).is_reserved() for s in parts)
                        or (item.external_attr >> 16) & 0o170000 == 0o120000 or expanded > 3 * 1024**3):
                    raise OSError("不安全的压缩包条目")
                seen.add(name.casefold())
            archive.extractall(fresh)
    except (OSError, zipfile.BadZipFile) as error:
        clean(app)
        raise Failed(f"下载的包打不开：{error}") from error
    package.unlink()
    if not (fresh / EXE).is_file() or not (fresh / "_internal/anna").is_dir():
        clean(app)
        raise Failed("下载的包不对，里面没有程序")
    return fresh


#: 换文件的脚本。先把旧文件挪到「旧」，再把新文件挪过来；出错就照着记录倒着挪回去。
#: `_internal\\anna` 是程序自己的部分，两种包里都是完整的，所以整个换掉，新版删掉的文件不会留下来。
SCRIPT = r"""param([int]$WaitPid, [string]$App, [string]$Exe)
$ErrorActionPreference = 'Stop'
$work = Join-Path $App '更新临时'
$new = Join-Path $work '新'
$old = Join-Path $work '旧'
$moved = New-Object System.Collections.ArrayList
function Move-Safely([string]$From, [string]$To) {
    New-Item -ItemType Directory -Force (Split-Path $To) | Out-Null
    for ($try = 0; ; $try++) {
        try { Move-Item -LiteralPath $From -Destination $To; break }
        catch { if ($try -ge 30) { throw }; Start-Sleep -Milliseconds 500 }
    }
    [void]$moved.Add(@($From, $To))
}
try {
    try { (Get-Process -Id $WaitPid -ErrorAction Stop).WaitForExit(60000) | Out-Null } catch { }
    $own = Join-Path $App '_internal\anna'
    if (Test-Path -LiteralPath $own) { Move-Safely $own (Join-Path $old '_internal\anna') }
    foreach ($file in Get-ChildItem -LiteralPath $new -Recurse -File) {
        $name = $file.FullName.Substring($new.Length + 1)
        $target = Join-Path $App $name
        if (Test-Path -LiteralPath $target) { Move-Safely $target (Join-Path $old $name) }
        Move-Safely $file.FullName $target
    }
    $result = 'ok'
} catch {
    $result = "$_"
    for ($i = $moved.Count - 1; $i -ge 0; $i--) {
        $pair = $moved[$i]
        try {
            if ((Test-Path -LiteralPath $pair[0] -PathType Container) -and -not (Get-ChildItem -LiteralPath $pair[0] -Recurse -File)) {
                Remove-Item -LiteralPath $pair[0] -Recurse
            }
            Move-Item -LiteralPath $pair[1] -Destination $pair[0]
        } catch { $result += "`n$_" }
    }
}
Set-Content -LiteralPath (Join-Path $work '结果.txt') -Value $result -Encoding UTF8
$style = if ($Exe -like '*.exe') { 'Normal' } else { 'Hidden' }
Start-Process -FilePath (Join-Path $App $Exe) -WorkingDirectory $App -WindowStyle $style
"""


def install(app: Path, *, pid: int | None = None, exe: str = EXE) -> subprocess.Popen:
    """启动换文件的脚本。调用以后助手要马上退出，脚本在等它。"""
    # 固定脚本长度。路径通过子进程环境传递，不插入 PowerShell 源码。
    env = dict(os.environ, ANNA_SWAP_DIR=str(app.resolve()), ANNA_SWAP_EXE=exe)
    body = "& {\n" + SCRIPT + "\n} " + str(int(pid or os.getpid())) + " $env:ANNA_SWAP_DIR $env:ANNA_SWAP_EXE"
    encoded = base64.b64encode(body.encode("utf-16-le")).decode("ascii")
    program = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [str(program), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
    if len(subprocess.list2cmdline(command)) >= 32766:
        raise Failed("更新脚本超过 Windows 长度限制")
    return subprocess.Popen(command, env=env, cwd=str(app), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def last_result(app: Path) -> str | None:
    """上次更新换得怎么样：None 是没更新过，空的是成功，其他是出错的原因。看过就清掉。"""
    try:
        text = (app / WORK / "结果.txt").read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    clean(app)
    return "" if text == "ok" else text or "原因不明"


def clean(app: Path) -> None:
    shutil.rmtree(app / WORK, ignore_errors=True)


def runtime_of(app: Path) -> str:
    """现在这份程序的运行环境编号，打包时写进去的。"""
    try:
        return (app / RUNTIME_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
