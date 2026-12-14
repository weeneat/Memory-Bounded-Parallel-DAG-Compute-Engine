# Explanation 004: framed messages over stream sockets

**Commit explained:** `2b9419b` "Frame pickled messages over stream sockets" (commit 8). It added
`dagrun/ipc.py`, with `send` and `Receiver`, and `tests/test_ipc.py`, which has not changed since.
`Receiver.receive` was rewritten to use one reused buffer in `6946f85` (see
[006](006-reused-receive-buffer.md)). `send` and the parsing loop are unchanged.

## The problem

The coordinator and its workers are separate processes, so they cannot share Python objects. They
talk over **sockets**: the coordinator sends a task such as `("map", 3, "access.csv", 0, 4096)` and
the worker sends back a result. A stream socket (`SOCK_STREAM`) carries a sequence of bytes, not
messages. If a worker sends two 24-byte replies, the coordinator's `recv` may return all 48 bytes at
once, or 5 bytes, or 23. Something must mark where each message ends. This commit puts a **frame
header** in front of each message: its length, in 4 bytes.

## A concrete input, traced

### Sending `"hello"`

```python
def send(sock, obj):
    payload = pickle.dumps(obj, pickle.HIGHEST_PROTOCOL)
    sock.sendall(HEADER.pack(len(payload)) + payload)
```

1. `pickle.dumps("hello", 5)` turns the string into 20 bytes. `pickletools.dis` shows what they mean:
   ```
   \x80\x05                      PROTO 5             this pickle uses protocol 5
   \x95\x09\x00\x00\x00\x00\x00\x00\x00   FRAME 9    pickle's own 8-byte length of what follows
   \x8c\x05hello                 SHORT_BINUNICODE    a string of 5 UTF-8 bytes
   \x94                          MEMOIZE             remember it, in case it appears again
   .                             STOP                the object is complete
   ```
2. `HEADER.pack(20)` gives `b"\x00\x00\x00\x14"`, 20 as an unsigned 32-bit integer, most significant
   byte first.
3. `+` joins the two into a new 24-byte `bytes` object. That copies the payload once (see the cost
   note below).
4. `sock.sendall(...)` calls `send(2)` until the kernel has accepted all 24 bytes.

### Receiving it one byte at a time

`test_a_message_completes_with_its_last_byte_and_one_recv_can_complete_two` sends the 48 bytes of
`frame("hello") + frame([1, 2])` one byte at a time, and calls `receive()` after each byte:

```python
def receive(self):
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
```

- **Bytes 0–2:** each call appends 1 byte to `pending`. Fewer than 4 bytes means the header itself is
  incomplete, so the `while` does not run and the call returns `[]`.
- **Byte 3:** `pending` holds the whole header. `unpack_from` reads `size = 20`, so `end = 24`. Only 4
  bytes are present, so `break`, and the call returns `[]`.
- **Bytes 4–22:** the same, `[]` each time.
- **Byte 23:** `pending` holds 24 bytes = `end`. `memoryview(self.pending)[4:24]` is a **view** of the
  20 payload bytes: it points into `pending` without copying them, and `pickle.loads` reads straight
  from it. The result is `"hello"`. `del self.pending[:24]` empties `pending`, the loop ends, and the
  call returns `["hello"]`.
- **Bytes 24–47:** the second frame completes on byte 47 and returns `[[1, 2]]`.

The test checks that the only calls that returned anything were calls 23 and 47. It then sends all
48 bytes at once: one `recv` returns both frames, the `while` loop runs twice, and the call returns
`["hello", [1, 2]]`.

## Line by line, and the concepts behind it

- **`HEADER = struct.Struct("!I")`** compiles the format once. `!` means network byte order, which is
  big-endian and fixed whatever the CPU. `I` is an unsigned 32-bit integer, so a payload must be
  under 4 GiB. `HEADER.size` is 4.
- **`pickle.HIGHEST_PROTOCOL`** is 5 in Python 3.8+. It is the most compact protocol and has the
  `FRAME` opcode, which lets the unpickler read in large pieces. Pickle can serialize almost any
  Python object. It can also run arbitrary code while unpickling, which is acceptable here because
  only our own processes send to these sockets.
- **`sendall`** exists because `send(2)` may accept only part of the data when the kernel's buffer
  is nearly full. `sendall` loops until every byte is taken, and blocks while the buffer is full.
- **`RECV_SIZE = 256 * 1024`** is the most one `recv` returns. A bigger message simply takes several
  `receive()` calls.
- **One `recv` per call** is a deliberate rule. The coordinator will wait on many sockets at once
  and call `receive()` only on a socket the kernel reports as readable. One `recv` on a readable
  socket returns at once. A second one could block until the peer sends more, and that would stall
  the whole coordinator. So `receive()` may return no messages, one or several.
- **`if not data: raise EOFError`** handles the peer closing its end: `recv` then returns `b""`. The
  message counts the pending bytes, so a crash in the middle of a frame is visible.
- **`self.pending = bytearray()`** is a mutable buffer. `+=` appends in place, and CPython
  over-allocates, so repeated appends are cheap on average.
- **`del self.pending[:end]`** looks like it shifts the remaining bytes to the front, but CPython's
  `bytearray` keeps an internal start offset and simply moves it forward. Measured on this host: 46–50 ns
  per `del b[:24]` on 1 MiB and on 64 MiB, against 20,733 ns for `del b[1:25]` from the middle of
  1 MiB, which must move the rest.

## Concepts: socket pairs and kernel buffers

`socket.socketpair()` makes two connected `AF_UNIX` stream sockets: whatever one sends, the other
receives. Data passes through kernel memory and never touches a network. Each socket has a send
buffer of 212,992 bytes on this host (`/proc/sys/net/core/wmem_default`). A non-blocking `send` loop
fit 180,224 bytes in before it would block, because the kernel also counts its own overhead per
packet. A sender blocks once the buffer is full, until the receiver reads. So
`test_messages_bigger_than_the_socket_buffer_arrive_whole_and_in_order` sends its 5 MB message from a
**thread**: sent from the test's own thread, it would block forever. The thread is a `daemon`, so a
failing test cannot keep Python from exiting, and `self.b.settimeout(5)` turns a lost byte into a
`socket.timeout` failure instead of a hang.

## The tests and the bugs they catch

The four tests check the byte format, large messages in order, completion on the last byte with
several frames per `recv`, and end of file inside a frame. Six seeded bugs were each caught
(PROGRESS.md, commits 8 and 13):

1. `self.pending = bytearray(data)`, which drops the bytes of a partial frame.
2. `del self.pending[:size]`, which leaves 4 bytes behind.
3. A little-endian header (`"<I"`).
4. Ignoring end of file, which spins forever.
5. Parsing only one message per `recv`.
6. Waiting for one byte more than the frame (`<=`).

## Cost

On the quiet host (record 007), one round trip of a 68-byte task frame took 26.5 µs, against 10.2 µs
for raw `send`/`recv` of the same pickle in Python and 3.88 µs in C. `strace` later showed where much
of the gap came from. For every `sock.recv(256 KiB)`, CPython allocates a 256 KiB `bytes` object.
glibc serves an allocation that large with a fresh `mmap`; CPython then shrinks it to the bytes that
arrived (`mremap`) and frees it (`munmap`). That made 20,873 system calls over 2,000 round trips,
against 8,874 for the raw floor: three extra calls per `recv`, two `recv`s per round trip.
[006](006-reused-receive-buffer.md) removes them.

## How to verify it yourself

```sh
python3 -m unittest tests.test_ipc -v
python3 -c "
import socket; from dagrun.ipc import Receiver, send
a, b = socket.socketpair(); send(a, {'gamma': 2}); print(Receiver(b).receive())"
```

## How it fits the project

Every message in the engine uses this format: tasks to workers, results back, and later the
shuffle's control messages. The 4-byte length is why a worker can answer a 3 MB result and the
coordinator still gets it whole, as `tests/test_scheduler.py` checks.

## A question to reason through

Why does `receive()` not simply call `recv(4)` for the header and then `recv(size)` for the payload?
Think of what each call may return, and of a coordinator with four workers.

**Answer, to check after trying:** `recv(4)` may return 1–3 bytes, and `recv(size)` may return part of
the payload, so both would need loops. Each extra `recv` may also block. The coordinator calls
`receive()` because the kernel reported one byte or more waiting, not a whole frame. A blocking second
call would stop it from serving the other three workers until this one sent the rest.
