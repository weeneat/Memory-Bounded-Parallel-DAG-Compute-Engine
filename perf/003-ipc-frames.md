# Perf record 003: framed messages over socket pairs

> **Measured under load.** Seven stuck `ssh-add` processes kept about six of this host's CPUs busy
> during this record. [Record 007](007-quiet-host.md) re-measures its main results on a quiet host:
> absolute times about halved, and the before-and-after comparisons held.

| | |
| --- | --- |
| Measured code | `dagrun/ipc.py` at `2b9419b` "Frame pickled messages over stream sockets". The runs report HEAD `5ce855e`, whose `dagrun/` is identical |
| Command | `python3 -m bench.ipc`, run twice, with `bench/ipc.py` as committed alongside this record; raw output in `work/bench-ipc-2b9419b.txt` |
| Diagnostics | `work/ipc_breakdown_2b9419b.py` (phases of one transfer), `work/ipc_cpu_2b9419b.py` (cost per message in one process, bytecode), `strace -f -c` over 2,000 round trips |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4. The parent runs on CPU 2 and its forked children on CPU 4, a different physical core |
| State at start | MemAvailable 4,151 and 4,101 MiB; swap in use 17,609 MiB both times; load average 6.1–6.2 |
| Workloads | Round trips: the parent sends `("map", 3, path, start, end)`, a 68-byte frame, and a child sends it back, 10,000 times per timed call. Transfer: a child sends one 64 MiB bytes object per timed call |
| Repetitions | 7 timed calls after one warm-up call |

## What the code does

- **`send`** runs `pickle.dumps` (1.0 µs for the task tuple), packs the 4-byte length, concatenates
  it with the payload (0.19 µs; this copies the payload) and makes one `sendall`, which is one `sendto`
  system call for a small frame.
- **`receive`** makes one `recv(256 KiB)`. CPython allocates a 256 KiB bytes object, lets the kernel copy
  the data in, then shrinks the object to the bytes received. The data is appended to `pending` (a
  copy), `unpack_from` reads the length, `pickle.loads` reads a `memoryview` slice (0.88 µs, against
  0.61 µs from a bytes object) and `del` drops the frame from the front of `pending`.

The 256 KiB allocation is the expensive part. glibc serves an allocation of 128 KiB or more with its own
`mmap`, and the shrink and the later free cost a `mremap` and a `munmap`. `strace -f -c` over 2,000 round
trips counted 4,034 `mmap`, 4,000 `mremap` and 4,007 `munmap` calls: three per `recv` and six per round
trip. The whole run made 20,873 system calls, against 8,872 for the raw floor. With `RECV_SIZE` set to
64 KiB, the count matched the floor's 8,872 exactly. glibc normally raises its `mmap` threshold after
a large block is freed; it probably stays put here because each block was first shrunk to one page.

Specialized bytecode after 100,000 messages (`dis.dis(..., adaptive=True)`, full listing in
`work/ipc-cpu-2b9419b.txt`), on the path that a small message takes:

```
send, 23 instructions
14  RESUME_CHECK
16  LOAD_GLOBAL_MODULE (pickle); LOAD_ATTR_MODULE (dumps); PUSH_NULL; LOAD_FAST_BORROW (obj)
    LOAD_GLOBAL_MODULE (pickle); LOAD_ATTR_MODULE (HIGHEST_PROTOCOL); CALL_BUILTIN_FAST_WITH_KEYWORDS 2
    STORE_FAST (payload)
17  LOAD_FAST_BORROW (sock); LOAD_ATTR_METHOD_NO_DICT (sendall); LOAD_GLOBAL_MODULE (HEADER)
    LOAD_ATTR_METHOD_NO_DICT (pack); LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (payload); CALL_LEN
    CALL_METHOD_DESCRIPTOR_FAST 1; LOAD_FAST_BORROW (payload); BINARY_OP (+); CALL_NON_PY_GENERAL 1
    POP_TOP; LOAD_CONST_IMMORTAL (None); RETURN_VALUE

Receiver.receive, 80 instructions for one recv that completes one message
27  RESUME_CHECK
33  LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (sock); LOAD_ATTR_METHOD_NO_DICT (recv)
    LOAD_GLOBAL_MODULE (RECV_SIZE); CALL_NON_PY_GENERAL 1; STORE_FAST (data)
34  LOAD_FAST_BORROW (data); TO_BOOL; POP_JUMP_IF_TRUE
36  LOAD_FAST_BORROW (self); COPY; LOAD_ATTR_INSTANCE_VALUE (pending); LOAD_FAST_BORROW (data)
    BINARY_OP (+=); SWAP; STORE_ATTR_INSTANCE_VALUE (pending)
37  BUILD_LIST; STORE_FAST (messages)
38  LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending); CALL_LEN
    LOAD_GLOBAL_MODULE (HEADER); LOAD_ATTR (size); COMPARE_OP_INT (>=); POP_JUMP_IF_FALSE; NOT_TAKEN
39  LOAD_GLOBAL_MODULE (HEADER); LOAD_ATTR_METHOD_NO_DICT (unpack_from); LOAD_FAST_BORROW (self)
    LOAD_ATTR_INSTANCE_VALUE (pending); CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS 1
    UNPACK_SEQUENCE_TUPLE 1; STORE_FAST (size)
40  LOAD_GLOBAL_MODULE (HEADER); LOAD_ATTR (size); LOAD_FAST_BORROW (size); BINARY_OP_ADD_INT
    STORE_FAST (end)
41  LOAD_GLOBAL_BUILTIN (len); LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending); CALL_LEN
    LOAD_FAST_BORROW (end); COMPARE_OP_INT (<); POP_JUMP_IF_FALSE
43  LOAD_FAST_BORROW (messages); LOAD_ATTR_METHOD_NO_DICT (append); LOAD_GLOBAL_MODULE (pickle)
    LOAD_ATTR_MODULE (loads); PUSH_NULL; LOAD_GLOBAL_BUILTIN (memoryview); LOAD_FAST_BORROW (self)
    LOAD_ATTR_INSTANCE_VALUE (pending); CALL_NON_PY_GENERAL 1; LOAD_GLOBAL_MODULE (HEADER)
    LOAD_ATTR (size); LOAD_FAST_BORROW (end); BINARY_SLICE; CALL_BUILTIN_FAST_WITH_KEYWORDS 1
    CALL_LIST_APPEND 1; POP_TOP
44  LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending); LOAD_CONST_IMMORTAL (None)
    LOAD_FAST_BORROW (end); BUILD_SLICE 2; DELETE_SUBSCR; JUMP_BACKWARD_NO_JIT
38  (again, pending now empty: 8 instructions)
45  LOAD_FAST_BORROW (messages); RETURN_VALUE
```

- 103 instructions per message, against about 10 for the raw floor's `sendall(pickle.dumps(...))` and
  `pickle.loads(recv(...))`.
- `HEADER.size` stays a generic `LOAD_ATTR` three times per message: the specializer has no fast form
  for that descriptor on `struct.Struct`.
- The socket methods run through `CALL_NON_PY_GENERAL`, the slow path for C functions that take an
  argument tuple. Growing and trimming the `bytearray` (`BINARY_OP (+=)`, `DELETE_SUBSCR`) stays generic.

## Results

| Workload | Run 1 median [min–max] | Run 2 median [min–max] |
| --- | --- | --- |
| Round trip, ours | 52.86 µs [51.11–55.52] | 52.25 µs [51.34–54.43] |
| Round trip, raw floor | 22.75 µs [22.21–23.77] | 23.57 µs [21.19–23.96] |
| 64 MiB, ours | 184.9 ms [172.2–204.2], 0.36 GB/s | 183.7 ms [173.6–194.6], 0.37 GB/s |
| 64 MiB, raw `recv_into` a reused buffer | 17.15 ms [16.50–18.26], 3.91 GB/s | 17.89 ms [17.67–19.75], 3.75 GB/s |
| 64 MiB, raw `recv_into` a new buffer | 68.35 ms [65.37–69.68], 0.98 GB/s | 67.92 ms [58.40–71.79], 0.99 GB/s |

Round-trip times divide the median of a timed call by its 10,000 round trips; the brackets do the same
for its fastest and slowest call.

## Ideal on this host

- **Round trip:** the C program `bench/unix_limits.c` does the same exchange with no interpreter in
  **10.0 µs** (record 000): four system calls and two wake-ups of a process sleeping on another core.
- **64 MiB into a reused buffer:** the same program moves 64 MiB in **17.6 ms** (3.81 GB/s).
- **64 MiB into a new object (estimate):** the receiver must also fault in 16,384 new pages:
  67,108,864 B ÷ 1.88 GB/s = 35.7 ms. If that does not overlap the transfer, 17.6 + 35.7 = **53.3 ms**.

## Practical in CPython

- **Round trip:** the raw floor pickles the same objects and trusts one `recv` to hold one message,
  which small messages on an idle socket satisfy: 22.75–23.57 µs, 2.3× the ideal.
- **Transfer:** Python's `recv_into` loop matches C, 17.15–17.89 ms against 17.6 ms. Into a new
  buffer, which delivering a new object requires, it takes 67.92–68.35 ms, because `bytearray(n)`
  zero-fills every page before the transfer starts.

## Gap

| Comparison | Run 1 | Run 2 |
| --- | --- | --- |
| round trip: ours ÷ practical | 52.86 ÷ 22.75 = **2.32×** | 52.25 ÷ 23.57 = **2.22×** |
| round trip: ours ÷ ideal | 52.86 ÷ 10.0 = **5.3×** | 52.25 ÷ 10.0 = **5.2×** |
| 64 MiB: ours ÷ practical, new buffer | 184.9 ÷ 68.35 = **2.7×** | 183.7 ÷ 67.92 = **2.7×** |
| 64 MiB: ours ÷ practical, reused buffer | 184.9 ÷ 17.15 = **10.8×** | 183.7 ÷ 17.89 = **10.3×** |
| 64 MiB: ours ÷ ideal into a new object (estimate) | 184.9 ÷ 53.3 = **3.5×** | 183.7 ÷ 53.3 = **3.4×** |

## Where the time goes

**Round trip, 52.9 µs.** Changing only `RECV_SIZE` gave 53.58 µs at 256 KiB, against 31.19, 31.22 and
31.08 µs at 128 KiB, 64 KiB and 4 KiB (one scratch run, 7 × 10,000 round trips each). The 256 KiB
buffer therefore costs about 22 µs per round trip: two `recv` calls, each with three memory system
calls and a page fault. In one process, with no waiting, one message costs 22.56 µs at 256 KiB, 7.35 µs
at 64 KiB and 4.61 µs raw. The framing bytecode above costs the remaining 2.7 µs per message, or 5.5 µs
per round trip. That accounts for 5.5 of the 7.6–8.5 µs by which 64 KiB round trips (31.2 µs) still
trail the floor; the rest is unexplained.

**64 MiB, 193 ms in the phase run.** Medians of 7 transfers, timed from both sides:

| Phase | Time | Why |
| --- | --- | --- |
| child `pickle.dumps(BIG)` | 42.7 ms | writes 64 MiB into new memory |
| child header + payload concatenation | 43.7 ms | writes another 64 MiB into new memory |
| receiving, first bytes to last `recv` | 53.0 ms | 306 `recv` calls into new 256 KiB buffers, and `pending` grows to 64 MiB; the kernel floor is 17.6 ms |
| last `receive()`, mostly `pickle.loads` | 53.0 ms | a new 64 MiB bytes object (45.3 ms alone in one process) |

Each process took about 32,800 page faults per transfer (32,771 in the child, 32,892 in the parent).
At 2.18 µs each, the 65,663 faults explain about 143 ms of the 193 ms (an estimate). New memory, not
the socket, sets this speed.

## Next steps

1. **Receive into a reused buffer.** `recv_into` a buffer that lives as long as the `Receiver`, instead of
   `recv(256 KiB)`. That removes six system calls and two page faults per round trip; 64 KiB reads
   alone measured 31.2 µs against 53 µs.
2. **Read a large frame's body straight into its own buffer** once the header gives its size, and
   send a large payload with a second `sendall` instead of concatenating it. Together they skip the
   growth of `pending` and one 64 MiB copy into new memory (43.7 ms measured).
3. **Keep socket messages small.** `pickle.loads` must still build a new object: about 36 ms of page
   faults per 64 MiB. Bulk data goes through `/dev/shm` blocks in milestone 2, so messages carry
   descriptors only.

## Résumé impact

No new bullet: the framing is correct but 2.2–2.3× slower than raw sockets for small messages. The
methodology bullet now names system calls and page faults alongside bytecode, since this record traced
the gap through `strace` counts and fault accounting.
