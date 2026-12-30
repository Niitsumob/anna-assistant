"""单次请求连接。两个仓库共用同一格式，字段顺序只能追加。"""
import hashlib
import secrets
import struct

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HELLO = b"\x03\x00"
DATA = b"\x03\x01"
REPLY = b"\x03\x02"
CONTEXT = b"anna/session/v3\0"
OPS = ("bind", "core", "tick")
STATES = ("active", "waiting", "blocked", "update", "refused", "clock")
FIELDS = ("op", "device", "stamp", "nonce", "release", "share", "qq", "code", "proof",
          "app", "state", "why", "exp", "now", "payload", "signature", "core", "delivery", "digest", "issued", "free")
ENUMS = {"op": OPS, "state": STATES}
NUMBERS = {"stamp", "exp", "issued", "now"}
MAX = 16 * 1024 * 1024


def encode(values):
    result = bytearray()
    for name, value in values.items():
        if name in ENUMS:
            data = bytes([ENUMS[name].index(value) + 1])
        elif name in NUMBERS:
            data = value.to_bytes(8, "big")
        elif name in ("payload", "signature"):
            data = bytes.fromhex(value)
        else:
            data = value.encode("utf8")
        result.extend(struct.pack(">BI", FIELDS.index(name) + 1, len(data)))
        result.extend(data)
    return bytes(result)


def decode(data):
    if len(data) > MAX:
        raise ValueError
    pos, values = 0, {}
    while pos < len(data):
        if len(data) - pos < 5:
            raise ValueError
        tag, n = struct.unpack_from(">BI", data, pos)
        pos += 5
        if not 1 <= tag <= len(FIELDS) or pos + n > len(data):
            raise ValueError
        name = FIELDS[tag - 1]
        if name in values:
            raise ValueError
        raw = data[pos:pos + n]
        pos += n
        if name in ENUMS:
            if n != 1 or not 1 <= raw[0] <= len(ENUMS[name]):
                raise ValueError
            values[name] = ENUMS[name][raw[0] - 1]
        elif name in NUMBERS:
            if n != 8:
                raise ValueError
            values[name] = int.from_bytes(raw, "big")
        elif name in ("payload", "signature"):
            values[name] = raw.hex()
        else:
            values[name] = raw.decode("utf8")
    return values


def public(key):
    return key.public_key().public_bytes_raw()


class Session:
    """握手签名绑定两端临时公钥和会话号。每个方向仅准一个包。"""
    def __init__(self, key, peer, transcript, sid):
        self.sid = sid
        self.salt = hashlib.sha256(CONTEXT + transcript).digest()
        shared = key.exchange(X25519PublicKey.from_public_bytes(peer))
        self.keys = {kind: HKDF(SHA256(), 32, self.salt, CONTEXT + kind).derive(shared) for kind in (DATA, REPLY)}

    def wrap(self, kind, values):
        raw = encode(values)
        size = len(raw).to_bytes(4, "big")
        # 小报文补至同一档，核心按块补齐。实际下载量依然可能被观察到。
        block = 1024 if len(raw) < 1020 else 16384
        padding = secrets.token_bytes((-(len(raw) + 4)) % block)
        iv = secrets.token_bytes(12)
        head = kind + self.sid + iv
        return head + ChaCha20Poly1305(self.keys.pop(kind)).encrypt(iv, size + raw + padding, self.salt + head)

    def unwrap(self, kind, packet):
        if not packet.startswith(kind + self.sid) or not 50 <= len(packet) <= MAX:
            raise ValueError
        head = packet[:30]
        plain = ChaCha20Poly1305(self.keys.pop(kind)).decrypt(head[-12:], packet[30:], self.salt + head)
        size = int.from_bytes(plain[:4], "big")
        if not 0 < size <= len(plain) - 4:
            raise ValueError
        return decode(plain[4:4 + size])


def start(hello, signer):
    if len(hello) != 34 or not hello.startswith(HELLO):
        raise ValueError
    key = X25519PrivateKey.generate()
    sid = secrets.token_bytes(16)
    answer = HELLO + sid + public(key)
    transcript = hello + answer
    return answer + signer.sign(CONTEXT + transcript), Session(key, hello[2:], transcript, sid)


def exchange(send, verify, values):
    key = X25519PrivateKey.generate()
    hello = HELLO + public(key)
    answer = send(hello)
    if len(answer) != 114 or not answer.startswith(HELLO):
        raise ValueError
    transcript = hello + answer[:50]
    verify.verify(answer[50:], CONTEXT + transcript)
    session = Session(key, answer[18:50], transcript, answer[2:18])
    return session.unwrap(REPLY, send(session.wrap(DATA, values)))
