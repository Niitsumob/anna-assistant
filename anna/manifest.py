"""更新信任根。公钥在第一次正式构建前配置，只接受独立的更新签名。"""
import json
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

UPDATE_KEY = "58f50c0b61014ea0d502613775a7362830f1e950e02c908a2a5f513516c3eeff"
REPO = "Niitsumob/anna-assistant"


def prefix(version):
    if not isinstance(version,str) or not re.fullmatch(r"v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}",version):
        raise ValueError("版本号不对")
    return f"https://github.com/{REPO}/releases/download/{version}/"


def verify(raw, signature, version):
    if not UPDATE_KEY:
        raise ValueError("尚未配置更新公钥")
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(UPDATE_KEY)).verify(signature, raw)
    doc = json.loads(raw)
    if doc["version"] != version or doc["repo"] != REPO:
        raise ValueError("清单和目标版本不符")
    names = set()
    for asset in doc["assets"]:
        name = asset["name"]
        if not re.fullmatch(r"[A-Za-z0-9._-]+\.(zip|annapatch)",name) or name in names:
            raise ValueError("文件名不对")
        if asset["url"] != prefix(version)+name:
            raise ValueError("下载地址不对")
        if type(asset["size"]) is not int or not 0 < asset["size"] <= 1024**3:
            raise ValueError("文件大小不对")
        if not re.fullmatch("[0-9a-f]{64}",asset["sha256"]):
            raise ValueError("缺少或损坏的 SHA-256")
        names.add(name)
    if len(names)!=2 or f"anna-assistant-{version}.zip" not in names or not any(
            re.fullmatch("anna-"+re.escape(version)+r"-[0-9a-f]{10}\.annapatch",n) for n in names):
        raise ValueError("缺少对应版本的完整包或小包")
    return doc
