"""Messages between processes: each a pickle behind a 4-byte length, sent over a stream socket.

A stream socket carries bytes, not messages: one recv() may return part of a message or several of
them. The length in front of each message, its frame header, tells the receiver where it ends.
"""

import pickle
import struct

HEADER = struct.Struct("!I")  # unsigned 32-bit length in network byte order: payloads under 4 GiB
RECV_SIZE = 256 * 1024  # each Receiver's buffer: the most bytes one recv_into() call returns


def send(sock, obj):
    """Pickle obj and send it as one frame, blocking until the kernel has taken every byte."""
    payload = pickle.dumps(obj, pickle.HIGHEST_PROTOCOL)
    sock.sendall(HEADER.pack(len(payload)) + payload)


class Receiver:
    """Cut the bytes arriving on one socket into whole messages."""

    def __init__(self, sock):
        self.sock = sock
        self.pending = bytearray()  # bytes received that do not yet make a whole frame
        # Reused by every call; a new 256 KiB object per recv() cost an mmap, mremap and munmap.
        self.buffer = memoryview(bytearray(RECV_SIZE))

    def receive(self):
        """Make one recv_into() call and return the messages it completed, possibly none.

        Call it when the socket is readable, so that recv_into() returns at once. Raises EOFError
        once the peer has closed its end.
        """
        received = self.sock.recv_into(self.buffer)
        if not received:
            raise EOFError(f"socket closed with {len(self.pending)} bytes of a frame pending")
        self.pending += self.buffer[:received]
        messages = []
        while len(self.pending) >= HEADER.size:
            (size,) = HEADER.unpack_from(self.pending)
            end = HEADER.size + size
            if len(self.pending) < end:
                break  # the rest of this frame has not arrived yet
            messages.append(pickle.loads(memoryview(self.pending)[HEADER.size:end]))
            del self.pending[:end]  # CPython just moves the bytearray's start forward
        return messages
