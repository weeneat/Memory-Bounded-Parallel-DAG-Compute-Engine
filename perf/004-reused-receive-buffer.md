# Perf record 004: a reused receive buffer

> **Measured under load.** Seven stuck `ssh-add` processes kept about six of this host's CPUs busy
> during this record. [Record 007](007-quiet-host.md) re-measures its main results on a quiet host:
> absolute times about halved, and the before-and-after comparisons held.

| | |
| --- | --- |
| Measured code | `dagrun/ipc.py` at `6946f85` "Receive frames into a reused buffer" |
| Command | `python3 -m bench.ipc`, run twice; raw output in `work/bench-ipc-6946f85.txt` |
| Same-session ideals | `work/unix_limits` (from `bench/unix_limits.c`): `work/unix-limits-6946f85.txt` and, for call sizes, `work/unix-limits-call-size.txt` |
| Diagnostics | `strace -f -c` over 2,000 round trips (`work/strace-ipc-6946f85.txt`); the phase run and the in-process run of record 003, repeated (`work/ipc-breakdown-6946f85.txt`, `work/ipc-cpu-6946f85.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; parent on CPU 2, children on CPU 4 |
| State at start | MemAvailable 4,022 and 4,073 MiB; swap in use 17,609 MiB both times; load average 6.0–6.2 |
| Workloads | As in record 003: 10,000 round trips of a 68-byte task frame per timed call, and one 64 MiB message per timed call |
| Repetitions | 7 timed calls after one warm-up call |

## What changed

`receive` used to call `recv(256 KiB)`, so CPython allocated a 256 KiB bytes object on every call and
glibc mapped, shrank and unmapped it. Now each `Receiver` allocates one 256 KiB `bytearray`, and
`recv_into` fills a `memoryview` of it; `pending` receives a copy of only the bytes that arrived.
`strace -f -c` over 2,000 round trips counted 8,875 system calls, against 8,874 for the raw floor and
20,873 at `2b9419b`. `mremap` disappeared, and there were 35 `mmap` and 8 `munmap` calls in all, not 4,000 each.

The cost moved into bytecode. `receive` runs 85 instructions per message instead of 80:

```
35  LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (sock); LOAD_ATTR_METHOD_NO_DICT (recv_into)
    LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (buffer); CALL_NON_PY_GENERAL 1
    STORE_FAST (received)
36  LOAD_FAST_BORROW (received); TO_BOOL_INT; POP_JUMP_IF_TRUE
38  LOAD_FAST_BORROW (self); COPY; LOAD_ATTR_INSTANCE_VALUE (pending); LOAD_FAST_BORROW (self)
    LOAD_ATTR_INSTANCE_VALUE (buffer); LOAD_CONST_IMMORTAL (None); LOAD_FAST_BORROW (received)
    BINARY_SLICE; BINARY_OP (+=); SWAP; STORE_ATTR_INSTANCE_VALUE (pending)
```

- Line 35 loads `self.buffer`: 7 instructions instead of 6.
- Line 36's truth test now specializes to `TO_BOOL_INT`, because `recv_into` returns an int. The old
  test on a bytes object stayed a generic `TO_BOOL`.
- Line 38 builds a `memoryview` slice (`BINARY_SLICE`) before appending: 11 instructions instead of 7.
- `send` and the rest of `receive` match the listing in record 003.

Space: each `Receiver` now holds 256 KiB for its lifetime. `bytearray(RECV_SIZE)` zero-fills it when
created, faulting in 64 pages once: 64 × 2.18 µs ≈ 0.14 ms (estimate). A coordinator with four workers
holds 1 MiB of receive buffers.

## Results

| Workload | Run 1 median [min–max] | Run 2 median [min–max] | Record 003 medians |
| --- | --- | --- | --- |
| Round trip, ours | 31.70 µs [30.26–35.28] | 31.09 µs [30.32–31.36] | 52.25–52.86 µs |
| Round trip, raw floor | 22.48 µs [21.45–23.16] | 22.49 µs [21.93–23.49] | 22.75–23.57 µs |
| 64 MiB, ours | 181.8 ms [166.1–203.0] | 184.8 ms [171.7–194.1] | 183.7–184.9 ms |
| 64 MiB, raw into a reused buffer | 17.40 ms [16.59–19.34] | 15.70 ms [15.41–17.45] | 17.15–17.89 ms |
| 64 MiB, raw into a new buffer | 65.46 ms [56.67–84.22] | 68.65 ms [67.52–92.78] | 67.92–68.35 ms |

Round trips are 1.7× faster: 52.86 ÷ 31.70 = 1.67 and 52.25 ÷ 31.09 = 1.68, comparing medians across
the two sessions. The raw floor did not move, so the host was in a similar state. The 64 MiB message
did not change. In one process, with no waiting, a message now costs 7.90–8.37 µs, against 22.56 µs at
`2b9419b` and 4.84–5.28 µs raw.

## Ideal on this host

The C program ran again in this session, minutes after the benchmark:

- **Round trip:** **9.09 µs** [8.30–11.07], one run of 7 × 100,000 round trips. Record 000 lists 10.0 µs
  from an earlier session.
- **64 MiB into a reused buffer:** **16.74 ms** [16.70–17.85], one run of 7 transfers. Capping each call at
  256 KiB or at 64 MiB gave medians of 16.09 and 17.37 ms, within the run-to-run spread, so the call size
  does not matter. Record 000's 17.6 ms came from an earlier session; the limit drifts about 10% with the
  host's load. That drift explains why raw Python's 15.70 ms in run 2 beat both C figures.
- **64 MiB into a new object (estimate):** 16.74 + 35.7 ms of first-touch faults = **52.4 ms**.

## Practical in CPython

Unchanged code, so unchanged reasoning (record 003): 22.48–22.49 µs per round trip; 15.70–17.40 ms for
64 MiB into a reused buffer and 65.46–68.65 ms into a new one.

## Gap

| Comparison | Run 1 | Run 2 |
| --- | --- | --- |
| round trip: ours ÷ practical | 31.70 ÷ 22.48 = **1.41×** | 31.09 ÷ 22.49 = **1.38×** |
| round trip: ours ÷ ideal | 31.70 ÷ 9.09 = **3.5×** | 31.09 ÷ 9.09 = **3.4×** |
| 64 MiB: ours ÷ practical, new buffer | 181.8 ÷ 65.46 = **2.8×** | 184.8 ÷ 68.65 = **2.7×** |
| 64 MiB: ours ÷ ideal into a new object (estimate) | 181.8 ÷ 52.4 = **3.5×** | 184.8 ÷ 52.4 = **3.5×** |

Against record 000's 10.0 µs, the round-trip ratio is 3.2× and 3.1×. At `2b9419b` it was 2.2–2.3× the
practical time and 5.2–5.3× the ideal.

## Where the remaining time goes

**Round trip.** Ours trails the raw floor by 9.2 and 8.6 µs. In one process, ours costs 3.06–3.09 µs
more per message than raw, or 6.1–6.2 µs per round trip. That covers the framing bytecode, the slice
and the `bytearray` append and trim. The remaining 2.4–3.1 µs is unexplained (an estimate).

**64 MiB, 192.7 ms in the phase run.** The phases match record 003. The child spends 88.1 ms before the
first byte leaves (`pickle.dumps` 42.7 ms, concatenation 43.6 ms). Receiving takes 52.6 ms: about
16.7 ms of transfer plus about 36 ms of faults while `pending` grows to 64 MiB (an estimate from the
first-touch rate). The last `receive()` takes 51.6 ms, mostly `pickle.loads` building a new 64 MiB
object. The parent took 32,770 faults, 122 fewer than before, so per-call allocation was never this
workload's problem.

## Next steps

1. **Start the vertical slice's worker loop.** The control path now costs 31 µs a round trip, so a
   task of even a few milliseconds spends under 2% of its time on messages (an estimate).
2. **Large frames, later.** Each new 64 MiB object still costs about 36 ms of page faults on the
   receiver, and the sender writes two 64 MiB copies before the first byte leaves. Milestone 2 moves
   bulk data to `/dev/shm`, so socket messages should stay small.

## Résumé impact

The optimization bullet can now cite both fixes: round trips 1.7× faster (52 → 31 µs) after `strace`
showed glibc mapping and unmapping a 256 KiB buffer on every `recv()`.
