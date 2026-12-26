"""只走内存传输，验证双向封装、篡改和会话边界。"""
import unittest
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from anna import wire


class Transport(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.body = {"op":"bind","code":"AAAA-BBBB-CCCC","device":"11"*32,"stamp":123,"qq":"10001"}
        self.response = {"signature":"ff"*64,"payload":"00"*30}
        self.frames = []

    def send(self, packet):
        self.frames.append(packet)
        if packet.startswith(wire.HELLO):
            hello,self.session=wire.start(packet,self.key)
            return hello
        self.assertEqual(self.session.unwrap(wire.DATA,packet),self.body)
        return self.session.wrap(wire.REPLY,self.response)

    def test_round_trip(self):
        self.assertEqual(wire.exchange(self.send,self.key.public_key(),self.body),self.response)
        for word in (b"device",b"code",b"AAAA-BBBB-CCCC",b"10001"):
            self.assertNotIn(word,self.frames[1])
        with self.assertRaises(KeyError):
            self.session.unwrap(wire.DATA,self.frames[1])

    def test_forgery(self):
        for part,exc in [(0,InvalidSignature),(1,InvalidTag),(2,InvalidTag)]:
            self.frames.clear()
            def alter(packet):
                return packet[:-1]+bytes([packet[-1]^1])
            def send(frame):
                reply=self.send(alter(frame) if part==1 and len(self.frames)==1 else frame)
                return alter(reply) if (part==0 and len(self.frames)==1 or part==2 and len(self.frames)==2) else reply
            with self.assertRaises(exc):
                wire.exchange(send,self.key.public_key(),self.body)

    def test_different_sessions(self):
        wire.exchange(self.send,self.key.public_key(),self.body)
        packet=self.frames[1]
        self.send(self.frames[0])
        with self.assertRaises(ValueError):
            self.session.unwrap(wire.DATA,packet)
        with self.assertRaises(ValueError):
            self.session.unwrap(wire.REPLY,packet)

    def test_duplicate_or_truncated(self):
        data=wire.encode(self.body)
        for bad in (data+data,data[:-1],bytes([255])+data[1:]):
            with self.assertRaises(ValueError):
                wire.decode(bad)
