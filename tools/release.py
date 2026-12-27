"""发布：推了版本标签以后由 GitHub 自动运行，见 `.github/workflows/release.yml`。

    python -X utf8 tools/release.py --check        只检查能不能发，推标签之前在本机跑；会问服务器放没放这个版本的核心
    python -X utf8 tools/release.py                检查、打包、发布。要有 gh 和写权限，平时不用手动跑
    python -X utf8 tools/release.py --new-key 文件   生成一对签更新清单的密钥，只用做一次。私钥写进文件，公钥显示出来

助手只装更新清单里写着的包，清单要签过名。私钥放在 GitHub 仓库的 Actions secret `UPDATE_SIGNING_KEY` 里，公钥是 `anna/update.py` 的 `UPDATE_KEY`。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from anna import cloud, update  # noqa: E402
from anna.version import VERSION  # noqa: E402

KEY_ENV = "UPDATE_SIGNING_KEY"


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
    if not re.fullmatch(r"[0-9a-f]{64}", update.UPDATE_KEY):
        raise SystemExit("anna/update.py 里的 UPDATE_KEY 还没填，发出去的版本以后都更新不了")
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


def new_key(path: Path) -> str:
    """生成密钥，私钥写进文件，返回公钥。文件已经有了就不动它。"""
    path = path.resolve()
    if path.is_relative_to(ROOT):
        raise SystemExit("私钥不要放在仓库里，换个地方")
    key = Ed25519PrivateKey.generate()
    try:
        with open(path, "x", encoding="ascii") as file:
            file.write(key.private_bytes_raw().hex())
    except FileExistsError:
        raise SystemExit(f"{path} 已经有了，没有动它。换掉密钥的话，用旧公钥的版本就更新不了了") from None
    return key.public_key().public_bytes_raw().hex()


def signing_key() -> Ed25519PrivateKey:
    """签清单的私钥。取出来就从环境变量里删掉，后面打包用的那些程序看不到它。"""
    text = os.environ.pop(KEY_ENV, "").strip()
    if not text:
        raise SystemExit(f"没有签更新清单的私钥。在 GitHub 仓库的 Settings → Secrets and variables → Actions 里加上 {KEY_ENV}，再重新运行")
    try:
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(text))
    except ValueError:
        raise SystemExit(f"{KEY_ENV} 的内容不对，应该是 64 位十六进制") from None
    if key.public_key().public_bytes_raw().hex() != update.UPDATE_KEY:
        raise SystemExit(f"{KEY_ENV} 和 anna/update.py 里的 UPDATE_KEY 不是一对，发出去的版本以后都更新不了")
    return key


def sign(out: Path, key: Ed25519PrivateKey, version: str) -> list[Path]:
    """给打好的包写更新清单并签名，返回要上传的全部文件。"""
    packages = [*out.glob("*.zip"), *out.glob("*.annapatch")]
    if [path.suffix for path in packages] != [".zip", ".annapatch"]:
        raise SystemExit(f"应该正好有一个完整包和一个小包，现在是：{'、'.join(path.name for path in packages) or '没有'}")
    assets = []
    for path in packages:
        # GitHub 会改掉名字里的特殊字符，那样清单里的地址就不对了
        if version not in path.name or not re.fullmatch(r"[A-Za-z0-9._-]+", path.name):
            raise SystemExit(f"{path.name} 这个文件名不对")
        with open(path, "rb") as file:
            sha256 = hashlib.file_digest(file, "sha256").hexdigest()
        assets.append({"name": path.name, "url": f"https://github.com/{update.REPO}/releases/download/{version}/{path.name}",
                       "size": path.stat().st_size, "sha256": sha256})
    data = json.dumps({"version": version, "assets": assets}, indent=2).encode()
    signature = key.sign(data).hex()
    update.verify_manifest(data, signature)         # 用助手自己的办法验一遍，通不过就不发
    manifest, signed = out / update.MANIFEST, out / update.SIGNATURE
    manifest.write_bytes(data)
    signed.write_text(signature, encoding="ascii")
    return [*packages, manifest, signed]


def main() -> int:
    if sys.argv[1:2] == ["--new-key"]:
        if len(sys.argv) != 3:
            raise SystemExit("后面写上私钥要存到哪个文件")
        print(f"私钥存好了，自己保管，不要发给别人。公钥是：\n{new_key(Path(sys.argv[2]))}")
        return 0
    title, body = check(tag=os.environ.get("GITHUB_REF_NAME", ""))
    if "--check" in sys.argv[1:]:
        server_ready()
        print(f"可以发布：{title}")
        return 0
    key = signing_key()                             # 打包要十几分钟，密钥不对、服务器没准备好，先在这里停下
    server_ready()
    subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "tools" / "build.py")], check=True)
    out = ROOT / "out"
    (out / "说明.md").write_text(body, encoding="utf-8")
    files = [str(path) for path in sign(out, key, VERSION)]
    # gh 先传成草稿，全都传完了才公开，用户不会看到传了一半的版本
    subprocess.run(["gh", "release", "create", VERSION, *files, "--verify-tag", "--latest", "--title", title, "--notes-file", str(out / "说明.md")],
                   check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
