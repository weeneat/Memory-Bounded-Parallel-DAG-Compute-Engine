# Perf record 010: `write()` with its lookups bound once

| | |
| --- | --- |
| Measured code | `dagrun/shm.py` at `a038f44` "Bind the block header's pack once"; benchmark `bench/shm.py` from `f59cbbe`, unchanged |
| Command | `taskset -c 3 python3 -m bench.shm`, run twice at `a038f44` (`work/bench-shm-a038f44.txt`) |
| Same-session ideal | `work/shm_write` from `bench/shm_write.c`, rerun on CPU 3 after the commit (`work/shm-write-c-a038f44.txt`) |
| Practical baseline | `one_loop` in the benchmark, as in [record 009](009-block-writer.md) |
| Diagnostics | 8 fresh processes, each timing 7abdb39's `write()` and the committed one side by side, with the clock sampled (`work/shm_write_processes_a038f44.py`, `work/shm-write-processes-a038f44.txt`); specialized bytecode (`work/dis_write_a038f44.py`, `work/dis-write-a038f44.txt`) |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3, at 4.61–4.70 GHz in the process experiment |
| State at start | Quiet: load average 0.28 before the runs and 0.36 before the process experiment. MemAvailable 4,073 and 4,089 MiB; swap in use 18,016 MiB |
| Workload | As in record 009: 2,176,388 rows, 102,681,169 bytes, of `work/access-256MiB-seed7.csv`, 7 timed calls per function, each creating, filling and deleting a segment of 1,701 blocks |

## What changed

`write()` keeps the buffer in a local and stores nothing back, since `+=` extends the same
`bytearray`. It reloads the local only after `flush()`. It calls `PACK` and compares with `FIT`: module
globals bound once from `HEADER`, instead of looking up `HEADER.pack` and `HEADER.size` on every row.

## Results

| Run | `BlockWriter` | `one_loop` |
| --- | --- | --- |
| 1 | **381.0 ms** [380.6–387.6], 175.0 ns a row, 257.0 MiB/s | 339.5 ms [336.0–342.4], 156.0 ns a row |
| 2 | **382.8 ms** [380.4–389.4], 175.9 ns a row, 255.8 MiB/s | 339.9 ms [337.4–343.3], 156.2 ns a row |

Record 009 measured 520.9 and 520.2 ms with the same command, so the writer is **1.36–1.37×**
faster (520.9 ÷ 381.0 and 520.2 ÷ 382.8).

**The same comparison inside one process.** Record 009 found that times differ by up to 8% between
processes, so the cleanest measure runs both versions in the same process. Eight fresh processes, 10 s
apart, timed 3 calls each of 7abdb39's `write()` (kept as a subclass), the committed one and `one_loop`:

| Function | Range of the 8 medians | Spread |
| --- | --- | --- |
| 7abdb39's `write()` | 542.4–571.4 ms | 5.3% |
| The committed `write()` | 389.5–396.9 ms | 1.9% |
| `one_loop` | 340.9–346.2 ms | 1.6% |

Old ÷ new, process by process: **1.37–1.46×, median 1.40×**, a 28.5% cut. The spread between
processes fell from 5.3% to 1.9%, nearly `one_loop`'s 1.6%, which supports record 009's reading that
the variation came from the Python work per row.

## Ideal and practical

- **Ideal: 50.5 ms** [49.0–64.2], 23.2 ns a row. `bench/shm_write.c` reran at this commit on CPU 3. The
  kernel-only pass took 21.5 ms [20.8–23.4] and deletion 7.1 ms [6.9–7.7], matching record 009's
  51.2, 21.4 and 7.0 ms. One repetition took 64.2 ms; the median does not move with it.
- **Practical: 339.5 and 339.9 ms**, `one_loop`, unchanged from record 009 within 0.6%.

## Gap

| | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| Run 1 | 381.0 ÷ 339.5 = **1.12×** | 381.0 ÷ 50.5 = **7.5×** | 339.5 ÷ 50.5 = 6.7× |
| Run 2 | 382.8 ÷ 339.9 = **1.13×** | 382.8 ÷ 50.5 = **7.6×** | 339.9 ÷ 50.5 = 6.7× |
| 8 processes | **1.14–1.15×** | **7.7–7.9×** | 6.8–6.9× |
| Record 009, for comparison | 1.54× | 10.2× | 6.6× |

The writer's own overhead above the fastest CPython fell from 84 ns a row to 19–20 ns (175.0 − 156.0
and 175.9 − 156.2). That is about what an empty method call costs, 14.4 ns (record 009), plus loading
`self.pending`.

## Bytecode

`dis.dis(BlockWriter.write, adaptive=True)` after 10,000 calls, CPython 3.14.4
(`work/dis-write-a038f44.txt`):

```
 30   LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending); STORE_FAST (pending)
 31   LOAD_GLOBAL_BUILTIN (len + NULL); LOAD_FAST_BORROW (pending); CALL_LEN 1
      LOAD_GLOBAL_BUILTIN (len + NULL); LOAD_FAST_BORROW (record); CALL_LEN 1; BINARY_OP_ADD_INT (+)
      LOAD_GLOBAL_MODULE (FIT); COMPARE_OP_INT (bool(>)); POP_JUMP_IF_FALSE (to L1); NOT_TAKEN
 32   LOAD_FAST_BORROW (self); LOAD_ATTR_METHOD_WITH_VALUES (flush + NULL|self); CALL_PY_EXACT_ARGS 0; POP_TOP
 33   LOAD_FAST_BORROW (self); LOAD_ATTR_INSTANCE_VALUE (pending); STORE_FAST (pending)
 34   L1: LOAD_FAST_BORROW (pending); LOAD_GLOBAL_MODULE (PACK + NULL); LOAD_GLOBAL_BUILTIN (len + NULL)
      LOAD_FAST_BORROW (record); CALL_LEN 1; CALL_BUILTIN_FAST 1; BINARY_OP (+=); STORE_FAST (pending)
 35   LOAD_FAST_BORROW_LOAD_FAST_BORROW (pending, record); BINARY_OP (+=); STORE_FAST (pending)
      LOAD_CONST_IMMORTAL (None); RETURN_VALUE
```

- **A row that fits runs 27 instructions**, against 37 at 7abdb39: `RESUME_CHECK` and lines 30, 31, 34
  and 35. Lines 32 and 33 run once a block.
- **No generic lookup is left.**
  - `LOAD_GLOBAL_MODULE (PACK + NULL)` reads, from the module's dictionary, a bound method made once at
    import. 7abdb39 had a generic `LOAD_ATTR (pack)` that made a new bound method on every row.
  - `FIT` is a plain int in the same dictionary.
  - No `STORE_ATTR` remains.
- **`pending += x` still stores the result back**, but into a local, `STORE_FAST`, which only replaces
  a slot of the frame. The object is the same one, so `self.pending` sees every append.
- **`LOAD_FAST_BORROW_LOAD_FAST_BORROW`** is a superinstruction: one dispatch pushes both locals.
- **The two `BINARY_OP (+=)` remain generic.** They are now the largest Python-level cost per row,
  shared with `one_loop`.

## Next steps

1. **Milestone 2 continues with the reader:** map one block's window and return its records. Its perf
   record gets the same treatment: a C ideal from mapping tmpfs pages and a practical baseline.
2. **A method that writes many records per call** could save the last 19–20 ns a row, 11%. Still
   deferred, as in record 009.

## Résumé impact

The hot-path bullet gains a third fix, measured here: shared-memory record writes 1.36–1.40× faster
(239 → 175 ns a row). The specialized bytecode showed CPython 3.12+ compiling calls on an imported
name without its method-call fast path, so every row looked the method up again.
