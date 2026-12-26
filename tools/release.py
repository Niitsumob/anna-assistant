"""发布：推了版本标签以后由 GitHub 自动运行，见 `.github/workflows/release.yml`。

    python -X utf8 tools/release.py --check        只检查能不能发，推标签之前在本机跑；会问服务器放没放这个版本的核心
    python -X utf8 tools/release.py                检查、打包、发布。要有 gh 和写权限，平时不用手动跑
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from anna import cloud  # noqa: E402
from anna.version import VERSION  # noqa: E402


def notes(version: str, folder: Path = ROOT / "发布说明") -> tuple[str, str]:
    """这一版的标题和正文。没写或者写得不全就不让发。"""
    path = folder / f"{version}.md"
    title, _, body = path.read_text(encoding="utf-8").strip().partition("\n") if path.is_file() else ("", "", "")
    if not (title.strip("# ") and body.strip()):
        raise SystemExit(f"先写好 发布说明/{version}.md：第一行是标题，空一行，后面是正文")
    return f"{version} · {title.strip('# ')}", body.strip() + "\n"


def check(version: str = VERSION, tag: str = "") -> tuple[str, str]:
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise SystemExit(f"anna/version.py 里的版本号是「{version}」，不能发布")
    if tag and tag != version:
        raise SystemExit(f"标签是 {tag}，anna/version.py 里是 {version}，对不上")
    if not (cloud.URL.startswith("https://") and cloud.VERIFY and cloud.RELEASE_KEY):
        raise SystemExit("anna/cloud.py 里还没填服务器的地址和公钥，发出去谁都用不了")
    if cloud.from_source():
        raise SystemExit("这个目录里有没公开的源码，不能发布")
    return notes(version)


def server_ready() -> None:
    """服务器上要先有这个版本的核心，不然用户一更新谁都用不了。"""
    kept = os.environ.get("LOCALAPPDATA", "")
    with tempfile.TemporaryDirectory() as folder:
        os.environ["LOCALAPPDATA"] = folder
        try:
            cloud.fetch()
        except cloud.NotActivated:
            return
        except cloud.Refused as problem:
            raise SystemExit(f"服务器还没准备好，先放好 {VERSION} 的核心：{problem}") from problem
        finally:
            os.environ["LOCALAPPDATA"] = kept
    raise SystemExit("服务器的回应不对劲，先查清楚")


def main() -> int:
    from anna import manifest
    if not re.fullmatch("[a-f0-9]{64}", manifest.UPDATE_KEY) or manifest.UPDATE_KEY in (cloud.VERIFY, cloud.RELEASE_KEY):
        raise SystemExit("请先配置独立更新公钥")
    if re.fullmatch(r"v\d+\.\d+\.\d+", VERSION) and tuple(map(int, VERSION[1:].split("."))) <= (3, 2, 12):
        raise SystemExit("请使用新版本号，以免覆盖旧版")
    title, body = check(tag=os.environ.get("GITHUB_REF_NAME", ""))
    if "--check" in sys.argv[1:]:
        server_ready()
        print(f"可以发布：{title}")
        return 0
    from tools import sign_update
    key = sign_update.load_key(os.environ.pop("ANNA_UPDATE_SEED", ""))
    server_ready()
    subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "tools" / "build.py")], check=True)
    out = ROOT / "out"
    (out / "说明.md").write_text(body, encoding="utf-8")
    assets = [*out.glob("*.zip"), *out.glob("*.annapatch")]
    packages = [*assets, *sign_update.sign(out, VERSION, body, assets, key)]
    # gh 先传成草稿，两个包都传完了才公开，用户不会看到传了一半的版本
    subprocess.run(["gh", "release", "create", VERSION, *packages, "--verify-tag", "--latest", "--title", title, "--notes-file", str(out / "说明.md")],
                   check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
