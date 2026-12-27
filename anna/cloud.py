"""开始之前和服务器的通信。"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import http.client
import importlib.abc
import importlib.util
import json
import marshal
import os
import re
import secrets
import ssl
import sys
import time
import zlib
from ctypes import wintypes
from pathlib import Path
from urllib import error, request

from cryptography import x509
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from anna import wire
from anna.version import VERSION

#: 服务器的地址和几个公钥，换服务器才要改
URL = "https://an1.sixarea.top:8443"
VERIFY = "c640d3742504fbb28efd622ef054b981bf7e6f38451493df64443751972618c5"
RELEASE_KEY = "fa9dedc48b1e6dfe82bde08c31fd607fe382e28c5465d153381f970961eb28d3"
#: 换密钥时新旧并存：编号 → 公钥。对方说了用的是哪个编号就用哪个；没说，或者这里没有那个编号，就用上面两个
VERIFY_KEYS = {"1": VERIFY}
RELEASE_KEYS = {"1": RELEASE_KEY}
#: 服务器证书的公钥指纹，对上一个就行。换证书之前先把新的加进来，发一版，再换。只有一个时末尾的逗号不能少
PINS = ("14e4628346c464fc53bfaedb5c0c4ba099eada642c33362dd672414006cd6f02",)
#: 写了密钥编号的包以它开头，后面是编号的长度（一个字节）和编号，再后面和没写编号的一样
KID_MARK = b"ANNA-KID"
#: 服务器下发时在核心前面加了一张签过名的回执，以它开头
RECEIPT = b"AR03"

APP = "anna-v2"
GROUP = "472769968"
TIMEOUT = 8.0
#: 绑定时服务器要去取两张头像来核对，多等一会儿
BIND_TIMEOUT = 30.0
#: 连不上时隔多久再试（秒）
WAITS = (1.0, 3.0)
LIMIT = 16 * 1024 * 1024
#: 任务进程看到这个环境变量，就从标准输入读核心，不自己联网
ENV = "ANNA_CORE"
#: 核心要用到的外部模块。打包工具看不到核心的源码，要按这里把它们带进程序；打核心包的时候会核对有没有漏
NEEDS = ("abc", "argparse", "collections", "contextlib", "ctypes", "cv2", "dataclasses", "datetime", "enum", "importlib", "json", "maa.library", "math",
         "cryptography.exceptions", "cryptography.hazmat.primitives.asymmetric.ed25519", "secrets", "threading", "concurrent.futures", "struct", "numpy", "pathlib", "random", "re", "statistics", "sys", "time", "traceback", "typing")


class Refused(Exception):
    """不能开始。内容直接给用户看。`code` 是任务进程该用的退出码：2 是再试也一样，空的是可以再试。"""

    code: int | None = 2


class Offline(Refused):
    """没能完成验证，但不是被拒绝：断网、服务器出问题、网络被劫持。过一会儿可能就好了。"""

    code = None


class NotActivated(Refused):
    pass


class NotBound(Refused):
    pass


# ---------------------------------------------------------------- 设备密钥

class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _protect(data: bytes, encrypt: bool) -> bytes:
    """用当前 Windows 用户的密钥加密或解密，换一个用户、换一台电脑都解不开。"""
    buffer = ctypes.create_string_buffer(data, len(data))
    source, target = _Blob(len(data), ctypes.addressof(buffer)), _Blob()
    call = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):       # 1：不弹任何窗口
        raise ctypes.WinError()
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


def _folder() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "AnnaAssistant" / "license"


def device() -> Ed25519PrivateKey:
    """这台电脑的密钥，没有就生成一个。解不开的（重装过系统、换了用户）改名留底，重新生成。"""
    path = _folder() / "device.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            return Ed25519PrivateKey.from_private_bytes(_protect(path.read_bytes(), False))
        except PermissionError as problem:
            raise Refused(f"读不了设备密钥：{path}") from problem
        except (OSError, ValueError):
            path.replace(path.with_name(f"device.{int(time.time())}.bad"))
    fresh = path.with_name(secrets.token_hex(12))
    fresh.write_bytes(_protect(Ed25519PrivateKey.generate().private_bytes_raw(), True))
    try:
        fresh.rename(path)
    except FileExistsError:             # 另一个进程正好也在生成，用它那个
        fresh.unlink()
    return Ed25519PrivateKey.from_private_bytes(_protect(path.read_bytes(), False))


# ---------------------------------------------------------------- 和服务器说话

class _Straight(request.HTTPRedirectHandler):
    """不跟着跳转走：真的服务器从来不跳转。"""

    def redirect_request(self, *_args, **_kwargs):
        return None


class _Pinned(http.client.HTTPSConnection):
    """连上以后先看是不是我们的服务器，不是就断开，这时请求还没有发。"""

    def connect(self) -> None:
        super().connect()
        found = x509.load_der_x509_certificate(self.sock.getpeercert(binary_form=True)).public_key()
        if hashlib.sha256(found.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest() not in PINS:
            self.close()
            raise ssl.SSLError("连到的不是官方的激活服务器")


class _PinnedHandler(request.HTTPSHandler):
    def https_open(self, req):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE         # 不看机构，由 `_Pinned` 核对指纹
        return self.do_open(_Pinned, req, context=context)


def _post(address: str, body: bytes, timeout: float = TIMEOUT) -> bytes:
    sent = request.Request(address, body, {"Content-Type": "application/octet-stream"})
    try:
        with request.build_opener(_Straight, *([_PinnedHandler()] if PINS else [])).open(sent, timeout=timeout) as response:
            raw = response.read(LIMIT + 1)
    except error.HTTPError as problem:
        problem.close()
        raise Offline(f"激活服务器暂时用不了（{problem.code}），请过一会儿再试") from problem
    except (OSError, http.client.HTTPException) as problem:
        raise Offline("连不上激活服务器，请检查网络后再试") from problem
    if not raw or len(raw) > LIMIT:
        raise Offline("收到的不是正常回应，网络可能需要登录网页")
    return raw


def _exchange(address, body, timeout=TIMEOUT):
    server, op = address.rsplit("/", 1)
    def send(data):
        return _post(server + "/v3", data, timeout)
    try:
        return wire.exchange(send, Ed25519PublicKey.from_public_bytes(bytes.fromhex(VERIFY)), dict(op=op, **body))
    except (InvalidTag, InvalidSignature, ValueError, KeyError, TypeError) as problem:
        raise Offline("回应的签名不对或报文不完整，网络可能需要登录网页") from problem


def _server() -> str:
    # 只认 https；本机地址例外，给联测用
    if not (VERIFY and RELEASE_KEY and re.match(r"https://|http://127\.0\.0\.1[:/]", URL)):
        raise Refused("这份程序没有配置激活服务器，请下载官方完整包")
    if not re.fullmatch(r"v\d+\.\d+\.\d+", VERSION):
        raise Refused("开发版不能联网取任务核心，请下载官方完整包")
    return URL.rstrip("/")


def _key(keys: dict[str, str], default: str, kid) -> Ed25519PublicKey:
    """按编号挑公钥。编号本身没验过签，但能挑的都是这里写死的公钥，改了编号也骗不过去。"""
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(keys.get(kid, default) if isinstance(kid, str) else default))


def _ask(op: str, qq: str = "", code: str = "", timeout: float = TIMEOUT, *, challenge=None) -> tuple[dict, dict, X25519PrivateKey]:
    """问一次。返回 (验过签名的内容, 原始回应, 这一次的临时密钥)。"""
    server, key, share = _server(), device(), X25519PrivateKey.generate()
    mine, half = key.public_key().public_bytes_raw().hex(), share.public_key().public_bytes_raw().hex()
    stamp = int(time.time())
    for _ in range(2):
        nonce = challenge or secrets.token_hex(16)
        proof = key.sign(f"{APP}:{op}:{mine}:{stamp}:{nonce}:{VERSION}:{half}:{qq}:{code}".encode()).hex()
        reply = _exchange(f"{server}/{op}", dict(device=mine, stamp=stamp, nonce=nonce, release=VERSION, share=half, qq=qq, code=code, proof=proof), timeout)
        if reply.get("state") != "clock":
            break
        # 电脑的时间不准：用服务器的时间重新签。时间只是给服务器防重放的，本机不靠它判断什么
        stamp = reply["now"] if isinstance(reply.get("now"), int) else stamp
    else:
        raise Offline("电脑的时间不对，请在 Windows 设置里同步时间后再试")
    try:
        raw = bytes.fromhex(reply["payload"])
        said = json.loads(raw) if raw.startswith(b"{") else wire.decode(raw)       # 验签之前只看里面的密钥编号
        _key(VERIFY_KEYS, VERIFY, reply.get("kid") or said.get("kid")).verify(bytes.fromhex(reply["signature"]), raw)
        genuine = (said["app"], said["op"], said["device"], said["nonce"]) == (APP, op, mine, nonce)
    except (AttributeError, InvalidSignature, KeyError, TypeError, ValueError):
        genuine = False
    if not genuine:
        raise Offline("回应的签名不对，不是官方的激活服务器，没有开始")
    if said.get("state") == "blocked":
        raise Refused(f"这个账号的授权已停用，请在 QQ 群 {GROUP} 里联系管理员")
    if said.get("state") == "update":
        raise Refused(f"{VERSION} 已经停用，请更新到最新版本")
    return said, reply, share


def bind(qq: str, code: str) -> None:
    qq, code = re.sub(r"\s", "", qq), re.sub(r"[^A-Z0-9]", "", code.upper())
    if not re.fullmatch(r"[1-9]\d{4,11}", qq, re.ASCII):
        raise NotBound("QQ 号不对，请填自己的 QQ 号，只有数字")
    if not re.fullmatch(r"[A-HJ-NP-Z2-9]{12}", code):
        raise NotBound("授权码不对，请把机器人回你的整个授权码填进来")
    said, _, _ = _ask("bind", qq, "-".join((code[:4], code[4:8], code[8:])), BIND_TIMEOUT)
    if said["state"] != "active":
        raise NotBound(str(said.get("why") or "没有通过核对，请重新获取授权码"))


def fetch(waits=WAITS, sleep=time.sleep) -> bytes:
    """连不上时按 `waits` 再试几次。"""
    for wait in (*waits, None):
        try:
            said, reply, share = _ask("core")
            break
        except Offline:
            if wait is None:
                raise
            sleep(wait)
    if said["state"] != "active":
        raise NotActivated("这台电脑还没有激活。请重新打开安娜小助手，按提示激活")
    try:
        sealed = base64.b64decode(reply["core"], validate=True)
        if hashlib.sha256(sealed).hexdigest() != said["core"]:
            raise ValueError
        shared = share.exchange(X25519PublicKey.from_public_bytes(bytes.fromhex(said["share"])))
        key = HKDF(algorithm=SHA256(), length=32, salt=bytes.fromhex(said["nonce"]), info=b"anna-v2 core").derive(shared)
        core = ChaCha20Poly1305(key).decrypt(sealed[:12], sealed[12:], None)
    except (InvalidTag, KeyError, TypeError, ValueError) as problem:
        raise Offline("任务核心没有下载完整，请再试一次") from problem
    if "delivery" in said:
        raw = bytes.fromhex(reply["payload"])
        core = RECEIPT + len(raw).to_bytes(4, "big") + raw + bytes.fromhex(reply["signature"]) + core
    _opened(core)
    return core


# ---------------------------------------------------------------- 核心

def _opened(core: bytes) -> dict:
    """先验发布签名，再拆开。签名不对的绝不去读内容，所以密钥编号写在最前面，不写在内容里。"""
    try:
        if len(core) > LIMIT:
            raise ValueError
        delivery = None
        if core.startswith(RECEIPT):
            end = 8 + int.from_bytes(core[4:8], "big")
            raw, sig, core = core[8:end], core[end:end + 64], core[end + 64:]
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(VERIFY)).verify(sig, raw)
            receipt = wire.decode(raw)
            if (receipt.get("digest") != hashlib.sha256(core).hexdigest() or receipt.get("op") != "core"
                    or receipt.get("release") != VERSION or receipt.get("state") != "active"):
                raise ValueError
            delivery = receipt.get("delivery")
        kid = None
        if core.startswith(KID_MARK):
            start = len(KID_MARK) + 1
            end = start + int.from_bytes(core[start - 1:start])
            kid, core = core[start:end].decode("ascii", "replace"), core[end:]
        _key(RELEASE_KEYS, RELEASE_KEY, kid).verify(core[:64], core[64:])
    except (InvalidSignature, ValueError) as problem:
        raise Refused("任务核心的发布签名不对，没有运行。请在 QQ 群里告诉管理员") from problem
    found = marshal.loads(zlib.decompress(core[64:]))
    if (found["release"], found["magic"]) != (VERSION, importlib.util.MAGIC_NUMBER):
        raise Refused(f"任务核心是给 {found['release']} 用的，和这份程序对不上，请更新到最新版本")
    if delivery:
        found["delivery"] = delivery
    return found


class _Memory(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """从内存里导入核心的模块。取过的就丢掉。"""

    def __init__(self, modules: dict[str, bytes]) -> None:
        self._modules = modules

    def find_spec(self, name, _path=None, _target=None):
        return importlib.util.spec_from_loader(name, self, is_package=False) if name in self._modules else None

    def exec_module(self, module) -> None:
        exec(marshal.loads(self._modules.pop(module.__name__)), module.__dict__)       # noqa: S102  签名在 `_opened` 里验过


def install(core: bytes) -> str:
    """把核心接到导入系统上，之后 `import anna.game` 这些就有了。返回核心的提交号。"""
    found = _opened(core)
    global delivery_id
    delivery_id = found.get("delivery")
    sys.meta_path.insert(0, _Memory(dict(found["modules"])))
    return found["commit"]


def from_source() -> bool:
    """核心的源码就在旁边：开发和实测用的目录。"""
    return not getattr(sys, "frozen", False) and importlib.util.find_spec("anna.game") is not None


class Shared:
    """一轮任务共用的一份核心：第一次用到时才去取，取到了就一直用这一份，这一轮不再重复下载。"""

    def __init__(self, core: bytes | None = None) -> None:
        self._core = core

    def get(self) -> bytes:
        if self._core is None:
            self._core = b"" if from_source() else fetch()
        return self._core
