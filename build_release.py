# -*- coding: utf-8 -*-
"""一键打便携版：PyInstaller + 精选资源 + 桌面文件夹。

用法（在项目根目录）：
    python build_release.py

产物：
    dist/安娜小助手/   ← 整个文件夹就是发布包（双击 安娜小助手.exe 启动）
    dist/安娜小助手.zip  ← 发给用户的压缩包

## 为什么不是「把整个 poc/ 打进去」

`poc/` 有 3.4 GB（其中 `assets/extracted` 2.3 GB 是解包的全量素材，
`poc/out` 1 GB 是历史输出）。运行只需要：
  - `poc/*.py` 脚本
  - 识别模板：`assets/*.png`、`characters/`、`characters_hd/`、`catalog_icons/`、
    `reward_icons/`、`ui/`、`extracted/rewards/`（77 MB 的奖励图标池）
  - 配置文件：`wavegate_filter.json`、
    `wavegate_rewards_by_color.json`、`reward_catalog.json`
不打包 `all_icons`（2.2 GB，只有技能栏识别实验用；真要做时再单独放）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
APP_DIR = DIST / "安娜小助手"
APP_NAME = "安娜小助手"
IMAGE_ROOT = Path("closers-maa/assets/resource/image")
GATE_ASSETS = {
    "gate_refresh.png", "gate_reward_title.png", "wavegate_chest_badge.png",
    "result_menu_title.png", "result_move_town.png", "quickmenu_title.png", "panel_title.png",
}

#: 必须随包的 poc 子项（相对 poc/）
POC_DIRS = [
    "assets/characters", "assets/characters_hd", "assets/catalog_icons",
    "assets/catalog_icons_new", "assets/reward_icons", "assets/ui",
    "assets/extracted/rewards",
    # 技能栏识别模板（2026-12-14 起按技能名驱动）：
    #   skillbar_named = 用户命名过的技能图标（文件名就是技能中文名）
    # **不再带 skillbar_extra**（2026-12-15 核实）：那 4 个实机截图模板
    # （APOPHIS/ISIS/MEDJED/BASTET）和 skillbar_named 里的中文名版本是
    # 同一图形，64×64 的命名版质量更好；实测去掉后 23 格识别结果逐格相同。
    "assets/skillbar_named", "assets/skillbar_classes",
]
#: 根目录级资源（poc/assets/*.png 模板等）
POC_ASSETS_GLOBS = ["*.png", "*.PNG"]
#: 配置 / 数据文件
POC_FILES = [
    "wavegate_filter.json",
    "wavegate_rewards_by_color.json", "reward_catalog.json",
    "panel_map.json",
]
#: 界面自己的配置：打包后程序读取 `<exe目录>/poc/ui_config.json`，
#: 首次发布时把开发机的当初始值带过去（用户之后改的是发布目录里那份）。
UI_CONFIG_SRC = ROOT / "tools" / "ui" / "ui_config.json"

#: 随包嵌入式 Python（用户机器不用装任何东西）
PY_VER = "3.12.10"
PY_EMBED_URL = (f"https://www.python.org/ftp/python/{PY_VER}/"
                f"python-{PY_VER}-embed-amd64.zip")
PY_DIR = ROOT / "build" / "python_embed"
PY_DEPS = ["maafw==5.16.1", "numpy==2.5.4", "opencv-python==5.0.0.93",
           "psutil==7.2.2", "pillow",
           # 城镇判定要用 OCR 读右上角的 `chN. 第N季`（2026-12-15）：
           # 用户机器上没装过这个包，必须随包带（~16MB）。
           # 不带的话 gate_scan._ocr() 返回 None，城镇永远认不出来 →
           # 一直按 ESC（用户实测就是这个）。
           "rapidocr_onnxruntime==1.4.4"]
PYPI_MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"
PY_CHECK = ("import cv2, numpy, maa, psutil, PIL; "
            "import rapidocr_onnxruntime")

HIDDEN_IMPORTS = [
    "tools.ui.app", "maa", "maa.toolkit", "maa.controller", "maa.resource",
    "maa.tasker", "maa.define", "maa.library", "maa.agent_client",
]

#: exe 的清单：声明 Per-Monitor V2 DPI 感知。
#: 不声明的话，Windows 显示缩放 125% 的机器上 GetClientRect 会假报
#: 1280×720 为 1024×576（用户 2026-12-13 反馈），分辨率预检全错。
MANIFEST_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="AnnaAssistant" version="1.0.0.0"
                    processorArchitecture="*"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="requireAdministrator" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
      <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
    </windowsSettings>
  </application>
</assembly>
"""


def _maa_package() -> Path | None:
    """找 site-packages 里的 maa（连它自带的 bin 一起打包）。"""
    try:
        import maa
        return Path(maa.__file__).resolve().parent
    except Exception:  # noqa: BLE001
        return None


def _prepare_embedded_python() -> Path:
    """下载官方 embeddable Python 并把依赖装进去，缓存在 build/python_embed/。

    只在缓存不完整时联网（首次构建、或删了 build/ 之后）。
    `python312._pth` 必须加 `Lib\\site-packages` 和 `import site`，
    否则 embeddable 包默认不扫描 site-packages。
    """
    exe = PY_DIR / "python.exe"
    ok = False
    if exe.exists():
        r = subprocess.run([str(exe), "-c", PY_CHECK], capture_output=True)
        ok = r.returncode == 0
    if ok:
        _log(f"嵌入式 Python 已缓存：{PY_DIR}")
        return PY_DIR

    if PY_DIR.exists():
        _log("嵌入式 Python 缓存不完整，重建")
        shutil.rmtree(PY_DIR)
    PY_DIR.mkdir(parents=True, exist_ok=True)

    zip_path = ROOT / "build" / "python_embed.zip"
    _log(f"下载 Python {PY_VER} embeddable…")
    urllib.request.urlretrieve(PY_EMBED_URL, zip_path)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(PY_DIR)
    zip_path.unlink()

    (PY_DIR / "python312._pth").write_text(
        f"python312.zip\n.\nLib\\site-packages\nimport site\n", encoding="utf-8")
    _log("安装依赖（镜像源）…")
    rc = subprocess.call([
        sys.executable, "-m", "pip", "install", "--quiet",
        "--target", str(PY_DIR / "Lib" / "site-packages"),
        "--no-warn-script-location", "-i", PYPI_MIRROR, *PY_DEPS])
    if rc != 0:
        raise RuntimeError(f"pip 安装依赖失败（退出码 {rc}）")
    r = subprocess.run([str(exe), "-c", PY_CHECK], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(
            "嵌入式 Python 自检失败：\n" + r.stderr.decode("utf-8", "replace"))
    _log(f"嵌入式 Python 就绪：{PY_DIR}")
    return PY_DIR


def _log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def _copy_poc(dst_poc: Path) -> None:
    """把运行必需的 poc 内容拷到发布目录（白名单）。"""
    dst_poc.mkdir(parents=True, exist_ok=True)
    (dst_poc / "skills").mkdir(exist_ok=True)  # 用户预设仅在本地生成
    n = 0
    for py in sorted((ROOT / "poc").glob("*.py")):
        shutil.copy2(py, dst_poc / py.name)
        n += 1
    for fname in POC_FILES:
        src = ROOT / "poc" / fname
        if src.exists():
            shutil.copy2(src, dst_poc / fname)
            n += 1
    for rel in POC_DIRS:
        src = ROOT / "poc" / rel
        if not src.exists():
            print(f"[build]   (缺) {rel}")
            continue
        target = dst_poc / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, target, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        n += 1
    for pat in POC_ASSETS_GLOBS:
        for p in (ROOT / "poc" / "assets").glob(pat):
            shutil.copy2(p, dst_poc / "assets" / p.name)
            n += 1
    _log(f"poc 资源：{n} 项")


def _copy_extra(dst: Path) -> None:
    """poc/out 里有程序会读的文件（相机快照等），只带少量；其余不要。"""
    (dst / "poc" / "out").mkdir(parents=True, exist_ok=True)
    # 空目录即可 —— 运行时会自己往里写
    for name in ("gate_now.png",):
        src = ROOT / "poc" / "out" / name
        if src.exists():
            shutil.copy2(src, dst / "poc" / "out" / name)


def build() -> int:
    if APP_DIR.exists():
        _log(f"清理旧产物 {APP_DIR}")
        shutil.rmtree(APP_DIR)
    APP_DIR.mkdir(parents=True, exist_ok=True)

    _log("PyInstaller 打包 exe…")
    manifest_path = ROOT / "build" / "app.manifest"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(MANIFEST_XML, encoding="utf-8")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", APP_NAME,
        "--noconsole",
        "--icon", str(ROOT / "poc" / "assets" / "ui" / "logo.ico"),
        "--manifest", str(manifest_path),
        "--distpath", str(APP_DIR.parent),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        # 界面代码一起打进去（脚本仍在 poc/ 里，由系统 Python 跑）
        "--add-data", f"{ROOT / 'tools'};tools",
        "--paths", str(ROOT),
        *sum([["--hidden-import", h] for h in HIDDEN_IMPORTS], []),
        str(ROOT / "entry_main.py"),
    ]
    # maa 包里有原生库（bin/agent），必须整个作为数据打进去，
    # 否则打包后 `import maa.toolkit` 失败 → 找不到游戏窗口
    maa_dir = _maa_package()
    if maa_dir is not None:
        cmd[cmd.index(str(ROOT / "entry_main.py")):cmd.index(str(ROOT / "entry_main.py"))] = [
            "--add-data", f"{maa_dir};maa",
        ]
        _log(f"maa 包：{maa_dir}")
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc != 0:
        _log(f"PyInstaller 失败（退出码 {rc}）")
        return rc

    # PyInstaller 产物：dist/安娜小助手/安娜小助手.exe
    exe_dir = APP_DIR
    exe = exe_dir / f"{APP_NAME}.exe"
    if not exe.exists():
        # 可能是 --name 的目录结构差异，找一下
        cands = list(DIST.glob(f"{APP_NAME}*/{APP_NAME}.exe"))
        if cands:
            exe_dir = cands[0].parent
            exe = cands[0]
    _log(f"exe: {exe}")

    _log("拷贝 poc 资源…")
    _copy_poc(exe_dir / "poc")
    _copy_extra(exe_dir)
    # dungeon_gate、ui_state 按项目相对路径加载，不在 poc/assets 内。
    for folder in ("Dungeon", "Common"):
        rel = IMAGE_ROOT / folder
        shutil.copytree(ROOT / rel, exe_dir / rel, dirs_exist_ok=True)

    _log("放入嵌入式 Python…")
    embed_src = _prepare_embedded_python()
    shutil.copytree(embed_src, exe_dir / "python", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    if UI_CONFIG_SRC.exists():
        cfg = json.loads(UI_CONFIG_SRC.read_text(encoding="utf-8"))
        # 不把开发机的绝对路径带进发布包（默认显示首个角色）
        cfg.pop("skill_target", None)
        (exe_dir / "poc" / "ui_config.json").write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 启动 bat（用户双击也行）
    (exe_dir / "启动.bat").write_text(
        f'@echo off\r\ncd /d "%~dp0"\r\nstart "" "{APP_NAME}.exe"\r\n',
        encoding="gbk", errors="replace")

    _log("打 zip…")
    zip_base = DIST / APP_NAME
    if (DIST / f"{APP_NAME}.zip").exists():
        (DIST / f"{APP_NAME}.zip").unlink()
    shutil.make_archive(str(zip_base), "zip", root_dir=str(DIST),
                        base_dir=APP_NAME)
    size_mb = (DIST / f"{APP_NAME}.zip").stat().st_size / 1024 / 1024
    _log(f"完成：{DIST / (APP_NAME + '.zip')}  ({size_mb:.0f} MB)")

    _log("打代码包（软件内增量更新用）…")
    code_zip = DIST / "anna-assistant-code.zip"
    if code_zip.exists():
        code_zip.unlink()
    with zipfile.ZipFile(code_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(exe, f"{APP_NAME}.exe")
        for f in (exe_dir / IMAGE_ROOT).rglob("*.png"):
            z.write(f, f.relative_to(exe_dir).as_posix())
        for f in (exe_dir / "_internal" / "tools").rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(exe_dir).as_posix())
        # poc/ 下：脚本和配置全带；assets/ 只带**识别必需的小模板**，
        # 大目录（extracted 79M / characters_hd 1.8M）留给完整包。
        # 2026-12-15 修：以前 assets/ 整个排除，导致增量更新后技能模板丢了，
        # 用户端技能识别会全失效。
        SMALL_ASSET_DIRS = {"skillbar_named", "skillbar_classes", "characters",
                            "catalog_icons", "catalog_icons_new",
                            "reward_icons", "ui"}
        for f in (exe_dir / "poc").rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(exe_dir)
            parts = rel.parts
            if parts[:2] == ("poc", "skills") or parts == ("poc", "wavegate_filter.json"):
                continue  # 增量更新保留本地角色配置与筛选偏好
            if "assets" in parts:
                idx = parts.index("assets")
                if idx + 1 >= len(parts):
                    continue
                sub = parts[idx + 1]
                # assets 下只放行白名单小目录；extracted(79M)/characters_hd 等排除。
                # 注意别再用「后缀是 .png 就放行」——extracted 里 779 个 PNG
                # 会全部混进来（2026-12-15 踩过）。
                if sub not in SMALL_ASSET_DIRS and sub not in GATE_ASSETS:
                    continue
                z.write(f, rel.as_posix())
                continue
            if f.suffix in (".py", ".json"):
                z.write(f, rel.as_posix())
        # 增量更新必须带上 OCR：老用户的 python/ 里没有 rapidocr，
        # 城镇判定会静默失效（认不出城镇 → 一直按 ESC）。
        # 只带 OCR 相关的几个包，不动其它运行时（否则代码包会涨到几百 MB）。
        ocr_pkgs = ("rapidocr_onnxruntime", "onnxruntime", "pyclipper",
                    "shapely", "tqdm", "yaml")
        site = exe_dir / "python" / "Lib" / "site-packages"
        for pkg in ocr_pkgs:
            d = site / pkg
            if not d.exists():
                continue
            for f in d.rglob("*"):
                if f.is_file() and "__pycache__" not in f.parts:
                    z.write(f, f.relative_to(exe_dir).as_posix())
            # **`.libs` 和 `.dist-info` 也要带**：shapely 的 GEOS DLL
            # 在 `shapely.libs/`，少了它 import 直接报
            # 「DLL load failed while importing lib」。
            for suffix in (".libs", "-*.dist-info"):
                for d2 in site.glob(pkg.replace("_", "[-_]") + suffix):
                    if not d2.is_dir():
                        continue
                    for f in d2.rglob("*"):
                        if f.is_file() and "__pycache__" not in f.parts:
                            z.write(f, f.relative_to(exe_dir).as_posix())
    code_mb = code_zip.stat().st_size / 1024 / 1024
    _log(f"代码包：{code_zip}  ({code_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
