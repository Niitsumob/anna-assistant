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
import socket
import ssl
import sys
import time
import zlib
from ctypes import wintypes
from pathlib import Path
from urllib import error, parse, request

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
#: 上面那个名字指向的地址。有的电脑把名字解析错了（hosts 被改、DNS 坏了），连不上时直接连它。换服务器要一起改
SPARE = "103.242.2.128"
#: 备用服务器：平常那台连不上、出了问题时问它。不走系统代理，证书照样核对。空的就是没有
RELAY = "an2.sixarea.top"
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
#: 同一轮里上一次联网确认的回执，用这个环境变量交给下一个任务进程
KEPT = "ANNA_KEPT"
#: 打开软件时那次验证带回来的免验证时段，用这个环境变量交给任务进程
FREE = "ANNA_FREE"
#: 任务进程用这个退出码表示「联系不上服务器」：不算任务失败，等网好了接着做
CUT = 31
#: 核心要用到的外部模块。打包工具看不到核心的源码，要按这里把它们带进程序；打核心包的时候会核对有没有漏
NEEDS = ("abc", "argparse", "collections", "contextlib", "ctypes", "cv2", "dataclasses", "datetime", "enum", "importlib", "json", "maa.library", "math",
         "cryptography.exceptions", "cryptography.hazmat.primitives.asymmetric.ed25519", "secrets", "threading", "concurrent.futures", "struct", "numpy", "pathlib", "random", "re", "statistics", "sys", "time", "traceback", "typing")


class Refused(Exception):
    """不能开始。内容直接给用户看。`code` 是任务进程该用的退出码：2 是再试也一样，`CUT` 是等网好了再试。"""

    code: int | None = 2


class Offline(Refused):
    """没能完成验证，但不是被拒绝：断网、服务器出问题、网络被劫持。过一会儿可能就好了。"""

    code = CUT


class Unreachable(Offline):
    """根本没连上服务器。值得用 `netcheck` 查一查是哪里不通。"""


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


class Impostor(ssl.SSLError):
    """连上了，但是对方拿出来的证书不是我们的。`maker` 是证书上写的签发者，杀毒软件、抓包工具一般写自己的名字。"""

    maker = ""


def _maker(certificate: x509.Certificate) -> str:
    for kind in (x509.NameOID.ORGANIZATION_NAME, x509.NameOID.COMMON_NAME):
        for found in certificate.issuer.get_attributes_for_oid(kind):
            if text := " ".join(str(found.value).split())[:40]:
                return text
    return ""


class _Pinned(http.client.HTTPSConnection):
    """连上以后先看是不是我们的服务器，不是就断开，这时请求还没有发。"""

    def connect(self) -> None:
        super().connect()
        found_in = x509.load_der_x509_certificate(self.sock.getpeercert(binary_form=True))
        found = found_in.public_key()
        if hashlib.sha256(found.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest() not in PINS:
            self.close()
            problem = Impostor("连到的不是官方的激活服务器")
            problem.maker = _maker(found_in)
            raise problem


def _link(to: str = "") -> type[_Pinned]:
    """`to` 不是空的就改连这个地址（`SPARE` 或 `RELAY`）。别的都一样，证书照样核对。"""
    if not to:
        return _Pinned

    class Other(_Pinned):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self._create_connection = lambda address, *rest, **more: socket.create_connection((to, address[1]), *rest, **more)
    return Other


def _context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE         # 不看机构，由 `_Pinned` 核对指纹
    return context


class _PinnedHandler(request.HTTPSHandler):
    def __init__(self, link: type[_Pinned] = _Pinned) -> None:
        super().__init__()
        self._link = link

    def https_open(self, req):
        return self.do_open(self._link, req, context=_context())


def knock(host: str, port: int, timeout: float, to: str = "") -> int:
    """不经过代理，直接连服务器、核对证书、问一句。返回回应的状态码。什么内容都不带。`to` 是改连哪个地址，见 `_link`。"""
    link = _link(to)(host, port, timeout=timeout, context=_context())
    try:
        link.request("GET", "/")
        return link.getresponse().status
    finally:
        link.close()


def knock_as_usual(address: str, timeout: float) -> int:
    """和平时一样连（有系统代理就经过它），问一句。返回回应的状态码。"""
    try:
        with request.build_opener(_Straight, _PinnedHandler()).open(address, timeout=timeout) as response:
            return response.status
    except error.HTTPError as problem:
        problem.close()
        return problem.code


#: Windows 的错误号：没有网、到不了；被本机的防火墙拦住
NO_NETWORK, BLOCKED = (10050, 10051, 10065), 10013


def proxy(address: str) -> str:
    """去这个地址要经过的系统代理（主机:端口），不走代理是空的。账号密码不带出来。"""
    try:
        parts = parse.urlsplit(address)
        used = "" if request.proxy_bypass(parts.hostname or "") else request.getproxies().get(parts.scheme, "")
        found = parse.urlsplit(used if "://" in used else f"//{used}")
        return f"{found.hostname}:{found.port}" if found.hostname and found.port else found.hostname or ""
    except (OSError, ValueError):
        return ""


def why(problem: BaseException, port: int) -> str:
    """不看代理的话，连不上是什么原因、该怎么办，写给用户看。"""
    cause = _cause(problem)
    number = getattr(cause, "winerror", None) or getattr(cause, "errno", None)
    if isinstance(cause, socket.gaierror):
        return "找不到服务器的地址。看看电脑能不能上网；能上网的话，换成手机热点试试"
    if number in NO_NETWORK:
        return "电脑现在没有联网。连上网再试"
    if number == BLOCKED or isinstance(cause, PermissionError):
        return "被防火墙或者杀毒软件拦住了。把安娜小助手加进它们的信任名单"
    if isinstance(cause, ssl.SSLError) and not isinstance(cause, ssl.SSLEOFError):
        return "加密连接被别的软件换掉了。关掉加速器、VPN，还有杀毒软件里检查加密网页的功能"
    if isinstance(cause, TimeoutError):
        return f"服务器一直没有回应，多半是现在的网络不让连 {port} 端口。换成手机热点试试"
    if isinstance(cause, ConnectionRefusedError):
        return "服务器没有接，可能正在重启。过几分钟再试，一直这样就换成手机热点试试"
    if isinstance(cause, (ConnectionError, http.client.HTTPException, ssl.SSLEOFError)):
        return "连接中途被断开了，多半是杀毒软件、加速器或者现在的网络拦的。关掉它们，或者换成手机热点试试"
    return "请检查网络后再试"


def _cause(problem: BaseException) -> BaseException:
    return problem.reason if isinstance(problem, error.URLError) and isinstance(problem.reason, BaseException) else problem


def mark(problem: BaseException) -> str:
    """错误的代号，截图发来就能看出是哪一种。"""
    cause = _cause(problem)
    return str(getattr(cause, "winerror", None) or (cause.errno if isinstance(cause, socket.gaierror) else 0) or type(cause).__name__)


def _why(address: str, problem: BaseException) -> str:
    text = why(problem, parse.urlsplit(address).port or 443)
    if used := proxy(address):
        text += f"。电脑还设了代理（{used}），也可能和它有关，用不到就关掉"
    return f"连不上激活服务器：{text}（{mark(problem)}）"


def _ours(address: str) -> bool:
    """是我们的服务器，而且有指纹可核对：这样的才能换一个地址连。"""
    return bool(PINS) and parse.urlsplit(address).hostname == parse.urlsplit(URL).hostname


def relayed(address: str) -> bool:
    """这个地址有没有备用线路。"""
    return bool(RELAY) and _ours(address)


def astray(address: str) -> bool:
    """这台电脑上，服务器的名字解析不出来，或者解析成了别的地址。别家的网址、没有指纹可核对的不管。"""
    parts = parse.urlsplit(address)
    if not SPARE or not _ours(address):
        return False
    try:
        return SPARE not in {found[4][0] for found in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return True


#: 上次经过系统代理没连上，这次先直接连
_direct = False
#: 上次是改连这个地址才通的（`SPARE` 或 `RELAY`），这次先连它。空的是平常那样连
_spare = ""


def _ways(address: str):
    """依次可以试的路：(绕不绕过代理, 改连哪个地址)。前一条没连上才会来问下一条。"""
    first = _spare
    if first:
        yield True, first
    yield from ((_direct, ""), (not _direct, "")) if proxy(address) else ((False, ""),)
    if first != SPARE and astray(address):
        yield True, SPARE
    if first != RELAY and relayed(address):
        yield True, RELAY


def _broken(address: str, direct: bool, to: str) -> None:
    """这条路连上了，但是半路断了：下一次换一条。经过代理的下次直接连，直接连的下次走备用线路，备用线路的下次照平常那样连。"""
    global _direct, _spare
    through = bool(proxy(address)) and not direct
    _direct, _spare = _direct if to else through, RELAY if not (to or through) and relayed(address) else ""


def _open(address: str, body: bytes, timeout: float):
    """平常的路连不上就换一条：有系统代理的绕过它（反过来也一样），名字解析错了的直接连 `SPARE`，再不行走备用线路。哪条路通就一直用哪条。"""
    global _direct, _spare
    trouble, real = None, False             # 直接连 `SPARE` 是怎么断的，比名字解析错了那条路上的说得准
    for direct, to in _ways(address):
        sent = request.Request(address, body, {"Content-Type": "application/octet-stream"})       # 走过代理的会被改掉地址，不能接着用
        opener = request.build_opener(_Straight, *([request.ProxyHandler({})] if direct else []),
                                      *([_PinnedHandler(_link(to))] if PINS else []))
        try:
            answer = opener.open(sent, timeout=timeout)
        except error.HTTPError as problem:  # 已经连到服务器了
            if problem.code in (502, 503, 504) and relayed(address):     # 可是它自己出了问题，没收下请求：换备用线路
                problem.close()
                trouble = trouble if real else problem
                real = True
                continue
            _direct, _spare = _direct if to else direct, to
            raise
        except error.URLError as problem:   # 还没连上，请求没发出去，换一条路再发不会重复
            if trouble is None or to == SPARE or not (real or to):        # 备用线路为什么不通，用户不用管
                trouble, real = problem, to == SPARE
        except (OSError, http.client.HTTPException):    # 请求可能已经到了，服务器不收第二遍，留到下一次再换
            _broken(address, direct, to)
            raise
        else:
            _direct, _spare = _direct if to else direct, to
            return answer
    raise trouble


def _post(address: str, body: bytes, timeout: float = TIMEOUT) -> bytes:
    try:
        with _open(address, body, timeout) as response:
            try:
                raw = response.read(LIMIT + 1)
            except (OSError, http.client.HTTPException):
                _broken(address, _direct, _spare)
                raise
    except error.HTTPError as problem:
        problem.close()
        raise Offline(f"激活服务器暂时用不了（{problem.code}），请过一会儿再试") from problem
    except (OSError, http.client.HTTPException) as problem:
        raise Unreachable(_why(address, problem)) from problem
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


def online(timeout: float = 5.0) -> bool:
    """服务器现在用得了吗。只问一声，什么内容都不带。"""
    try:
        with _open(_server() + "/v3", b"", timeout):
            return True
    except error.HTTPError as problem:      # 空的请求它不收，不过说明它在
        problem.close()
        return problem.code < 500
    except (OSError, http.client.HTTPException, Refused):
        return False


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


#: 上一次取到的核心，和服务器给的免验证时段：(核心, 交给任务进程的回执, 服务器的时间减去本机开机的时间, [(开始, 结束)])
_lately: tuple[bytes, str, float, list[tuple[int, int]]] | None = None


def forget() -> None:
    global _lately
    _lately = None


def _remember(core: bytes, said: dict, reply: dict, began: float) -> None:
    """时段是服务器签过名的，核心自己还会再核对一遍。没有设时段的什么都不记。"""
    global _lately
    try:
        spans = [tuple(map(int, one.split("-"))) for one in said["free"].split(",")]
        if any(len(one) != 2 for one in spans):
            raise ValueError
        _lately = core, f"{began}|{said['nonce']}|{reply['payload']}|{reply['signature']}", said["issued"] - began, spans
    except (AttributeError, KeyError, TypeError, ValueError):
        _lately = None


def _free_now() -> bytes | None:
    """正在免验证时段里：返回上一次取到的核心。时间从开机算，改电脑的时间没有用。"""
    if _lately is not None:
        core, _, ahead, spans = _lately
        if any(start <= time.monotonic() + ahead < end for start, end in spans):
            return core
    return None


def fetch(waits=WAITS, sleep=time.sleep) -> bytes:
    """连不上时按 `waits` 再试几次。"""
    for wait in (*waits, None):
        began = time.monotonic()
        try:
            said, reply, share = _ask("core")
            break
        except Offline:
            if wait is None:
                raise
            sleep(wait)
        except Refused:
            forget()
            raise
    if said["state"] != "active":
        forget()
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
    _remember(core, said, reply, began)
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


#: 任务进程从 `KEPT`、`FREE` 收到的回执，核心来核对。没有就是空的
kept = free = ""


class Shared:
    """一轮任务共用的一份核心：第一次用到时才去取，取到了就一直用这一份，这一轮不再重复下载。免验证时段里用打开软件时取的。"""

    def __init__(self, core: bytes | None = None) -> None:
        self._core = core
        self.kept = ""                      # 这一轮最近一次联网确认的回执

    def keep(self, kept: str) -> None:
        """空的是被拒绝了：回执和免验证时段都作废。"""
        self.kept = kept
        if not kept:
            forget()

    @property
    def notes(self) -> dict[str, str]:
        """交给任务进程的两张回执：环境变量名 → 内容。"""
        return {KEPT: self.kept, FREE: _lately[1] if _lately else ""}

    def get(self) -> bytes:
        if self._core is None:
            self._core = b"" if from_source() else _free_now() or fetch()
        return self._core
