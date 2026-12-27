"""打包：`python -X utf8 tools/build.py`。产物都在 `out/` 里，不进仓库。

- `out/dist/安娜小助手/`：能直接运行的文件夹
- `out/anna-assistant-版本.zip`：完整包，发给用户。名字不用中文：GitHub 会把发布文件名里的中文去掉
- `out/anna-版本-环境编号.annapatch`：只有程序本身的小包，软件内更新用
- `out/校验值.txt`

发布时把两个包一起传到发布页，文件名不要改：助手靠名字里的环境编号判断能不能只下小包。完整包解开就是程序文件，
外面没有多套一层文件夹，这样旧版（v2.0.9 及以前）的软件内更新也能直接装上。
"""

from __future__ import annotations

import hashlib
import tempfile
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from anna import cloud  # noqa: E402
from anna.cloud import from_source  # noqa: E402
from anna.update import EXE, RUNTIME_FILE  # noqa: E402
from anna.version import BUILD_FILE, VERSION, commit  # noqa: E402

OUT = ROOT / "out"
NAME = EXE.removesuffix(".exe")
APP = OUT / "dist" / NAME
OWN = Path("_internal/anna")
#: 新算法的编号 → v3.2.12 当时的编号。那一版还把安装清单算在里面，环境其实没变，接上它，用户就不用再下一次完整包
SAME_AS = {"1faea06f14": "e04f14d63e"}

#: 要管理员权限（不然按键发不进游戏）；声明按显示器感知 DPI（不然缩放 125% 时量出来的游戏窗口是错的）
MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="AnnaAssistant" version="1.0.0.0" processorArchitecture="*"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="requireAdministrator" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
  </application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
    <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
  </windowsSettings></application>
</assembly>
"""


def say(text: str) -> None:
    print(f"[打包] {text}", flush=True)


def freeze() -> None:
    if from_source():
        raise SystemExit("这个目录里有没公开的源码，不能打包发出去。请在干净的公开仓库里打包")
    if "--trial" not in sys.argv[1:] and not (cloud.URL and cloud.VERIFY and cloud.RELEASE_KEY):      # --trial：只试打得出来，不能发出去
        raise SystemExit("anna/cloud.py 里还没填服务器的地址和公钥")
    from tools import native
    with tempfile.TemporaryDirectory() as tmp:
        source = native.stage(ROOT, Path(tmp))
        _freeze(source)


def _freeze(source):
    work = OUT / "work"
    work.mkdir(parents=True, exist_ok=True)
    (work / "app.manifest").write_text(MANIFEST, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", "--name", NAME, "--noconsole",
                    "--icon", str(ROOT / "anna/data/ui/logo.ico"), "--manifest", str(work / "app.manifest"),
                    "--distpath", str(APP.parent), "--workpath", str(work), "--specpath", str(work), "--paths", str(source),
                    "--add-data", f"{ROOT / 'anna/data'};anna/data",
                    # maa 自己带一堆动态库，识字的包带模型，都要整个带上
                    "--collect-all", "maa", "--collect-data", "rapidocr_onnxruntime",
                    # 有的模块打包工具看不到谁在用，按登记的带上
                    "--collect-submodules", "anna", *[f"--hidden-import={name}" for name in cloud.NEEDS],
                    "--hidden-import=cryptography.hazmat.primitives.serialization",
                    "--hidden-import=cryptography.x509", "--hidden-import=cryptography.hazmat.primitives.asymmetric.x25519",
                    "--hidden-import=cryptography.hazmat.primitives.ciphers.aead", "--hidden-import=cryptography.hazmat.primitives.kdf.hkdf",
                    "--hidden-import=ctypes.wintypes", "--hidden-import=anna.cloud", "--hidden-import=anna.wire",
                    "--exclude-module", "tkinter", str(source / "anna/__main__.py")], check=True, cwd=source)
    for name in ("cloud", "wire"):
        if not list((APP / OWN).glob(name + "*.pyd")) or (APP / OWN / (name + ".py")).exists():
            raise SystemExit(f"打包结果没有使用原生模块 {name}")


def try_it(app: Path) -> None:
    """真的启动一次打出来的程序：少打进去一个库，这里就能发现。不联网，不开游戏。"""
    done = subprocess.run([str(app / EXE), "--verify"], env={**os.environ, "__COMPAT_LAYER": "RunAsInvoker"},
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    text = done.stdout.decode("utf-8", "replace")
    if done.returncode or "运行库都能用" not in text:
        raise SystemExit(f"打出来的程序不能用：\n{text}")


def runtime_id(app: Path) -> str:
    """运行环境的编号：`_internal` 里除了程序自己那部分，有一个文件不一样编号就不一样。

    各个库的安装清单（RECORD）不算：里面记着安装时临时生成的文件，每次打包都不一样，程序也用不到它。
    """
    hasher = hashlib.sha256()
    own = app / OWN
    for path in sorted((app / "_internal").rglob("*")):
        if not path.is_file() or own in path.parents or path.name == "RECORD" and path.parent.suffix == ".dist-info":
            continue
        hasher.update(path.relative_to(app).as_posix().encode())
        if path.suffix == ".zip":               # 每次打包时间戳都不同，只比里面的内容
            with zipfile.ZipFile(path) as archive:
                hasher.update(repr(sorted((item.filename, item.CRC) for item in archive.infolist())).encode())
        else:
            hasher.update(hashlib.sha256(path.read_bytes()).digest())
    found = hasher.hexdigest()[:10]
    return SAME_AS.get(found, found)


def pack(app: Path, target: Path, wanted=lambda name: True) -> Path:
    """把程序文件夹打成一个包，用户自己的东西绝不带进去。"""
    target.unlink(missing_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(app.rglob("*")):
            name = path.relative_to(app)
            if path.is_file() and (name.as_posix() == EXE or name.parts[0] == "_internal") and wanted(name):
                archive.write(path, name.as_posix())
    return target


def main() -> int:
    freeze()
    (APP / OWN / BUILD_FILE.name).write_text(commit(), encoding="utf-8")
    try_it(APP)
    say("启动过一次，截图库、文字识别和核心要用的模块都在")
    runtime = runtime_id(APP)
    (APP / RUNTIME_FILE).write_text(runtime, encoding="utf-8")
    version = VERSION if VERSION.isascii() else "dev"
    for old in [*OUT.glob("*.zip"), *OUT.glob("*.annapatch")]:
        old.unlink()
    packages = [pack(APP, OUT / f"anna-assistant-{version}.zip"),
                pack(APP, OUT / f"anna-{version}-{runtime}.annapatch", lambda name: name.as_posix() == EXE or OWN in name.parents)]
    lines = []
    for path in packages:
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
        say(f"{path.name}：{path.stat().st_size / 1048576:.1f} MB")
    (OUT / "校验值.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.rmtree(OUT / "work", ignore_errors=True)
    say(f"好了，在 {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
