"""In-memory SAUC peer shared by protocol and meeting lifecycle tests."""
import gzip
import json
from queue import Empty, Queue
import struct
import threading


def packet(payload, *, last=False):
    data = json.dumps(payload).encode()
    return bytes((0x11, 0x92 if last else 0x90, 0x10, 0)) + struct.pack(">I", len(data)) + data


class MockSocket:
    def __init__(self):
        self.incoming = Queue()
        self.sent = []
        self.final = packet({"result": {}}, last=True)
        self.closed = False
        self.nonfinal_audio = threading.Event()

    def settimeout(self, timeout):
        assert 0 < timeout <= 2

    def recv(self):
        try:
            data = self.incoming.get(timeout=0.2)
        except Empty:
            raise TimeoutError
        if isinstance(data, Exception):
            raise data
        return data

    def send_binary(self, raw):
        self.sent.append(raw)
        if raw[1] == 0x21:
            self.nonfinal_audio.set()
        if raw[1] == 0x23 and self.final is not None:
            self.incoming.put(self.final)

    def close(self):
        self.closed = True
        self.incoming.put(b"")

    def audio(self):
        return b"".join(gzip.decompress(frame[12:]) for frame in self.sent[1:])
