"""独立签名工具。私钥只从进程环境读，不传给打包器或 gh。"""
import hashlib
import json
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from anna import cloud, manifest


def load_key(value):
    try:
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(value))
    except (ValueError,TypeError):
        raise SystemExit("需要配置 ANNA_UPDATE_SEED（32 字节十六进制）") from None
    pub = key.public_key().public_bytes_raw().hex()
    if pub != manifest.UPDATE_KEY or pub in {*cloud.VERIFY_KEYS.values(), *cloud.RELEASE_KEYS.values()}:
        raise SystemExit("更新密钥不匹配或与其他用途重复")
    return key


def sign(out: Path, version, notes, packages, key):
    assets = []
    for path in packages:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream,"sha256").hexdigest()
        assets.append(dict(name=path.name,url=manifest.prefix(version)+path.name,size=path.stat().st_size,sha256=digest))
    raw = json.dumps(dict(repo=manifest.REPO,version=version,notes=notes,assets=assets),
                     ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    sig = key.sign(raw)
    manifest.verify(raw,sig,version)
    paths = [out/"manifest.json",out/"manifest.sig"]
    paths[0].write_bytes(raw)
    paths[1].write_bytes(sig)
    return paths
