"""Messages between processes: each a pickle behind a 4-byte length, sent over a stream socket.

A stream socket carries bytes, not messages: one recv() may return part of a message or several of
them. The length in front of each message, its frame header, tells the receiver where it ends.
"""

import pickle
import struct

HEADER = struct.Struct("!I")  # unsigned 32-bit length in network byte order: payloads under 4 GiB
RECV_SIZE = 256 * 1024  # the most bytes one recv() call returns


def send(sock, obj):
    """Pickle obj and send it as one frame, blocking until the kernel has taken every byte."""
    payload = pickle.dumps(obj, pickle.HIGHEST_PROTOCOL)
    sock.sendall(HEADER.pack(len(payload)) + payload)


class Receiver:
    """Cut the bytes arriving on one socket into whole messages."""

    def __init__(self, sock):
        self.sock = sock
        self.pending = bytearray()  # bytes received that do not yet make a whole frame

    def receive(self):
        """Make one recv() call and return the messages it completed, possibly none.

        Call it when the socket is readable, so that recv() returns at once. Raises EOFError once
        the peer has closed its end.
        """
        data = self.sock.recv(RECV_SIZE)
        if not data:
            raise EOFError(f"socket closed with {len(self.pending)} bytes of a frame pending")
        self.pending += data
        messages = []
        while len(self.pending) >= HEADER.size:
            (size,) = HEADER.unpack_from(self.pending)
            end = HEADER.size + size
            if len(self.pending) < end:
                break  # the rest of this frame has not arrived yet
            messages.append(pickle.loads(memoryview(self.pending)[HEADER.size:end]))
            del self.pending[:end]  # CPython just moves the bytearray's start forward
        return messages
