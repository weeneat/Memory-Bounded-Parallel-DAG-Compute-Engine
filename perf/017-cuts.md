# Perf record 017: cutting a list of records into blocks

| | |
| --- | --- |
| Measured code | `dagrun/shm.py`'s `cuts` at `b3f5872` "Cut a list of records into blocks". Nothing calls it yet: the next commit's `write(records)` will |
| Command | `taskset -c 3 python3 work/cuts_probe_b3f5872.py`, three times; the third run also printed the bytecode (`work/cuts-probe-b3f5872.txt`, `work/dis-cuts-b3f5872.txt`) |
| Ideal | Reading every row's object and pointer once from DRAM at perf/000's 17.78 GB/s (an estimate) |
| Practical baseline | `sum(map(len, rows))`: every length, read once in C. No cut can do less, since a block's size needs every one of its records' lengths |
| Other variants | The same slices with the answer known: one slice and one `sum(map(len, ...))` a block, without stepping. A Python loop over every row, as record 015 timed |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPU 3 |
| State at start | 16:29:44: load 0.15, package 70 °C, MemAvailable 6,070 MiB, swap in use 1,798 MiB, nothing busy in `top`. The three runs followed one another |
| Workload | The 2,176,388 log rows of records 009–016, 102,681,169 bytes, cut into 1,734 blocks of 1,255.1 rows on average. Every row is a separate `bytes` object: 1,357,738 of 80 bytes and 818,650 of 96 bytes, 187,209,440 bytes in all, behind a list of 17,411,104 bytes of pointers |

## What it does

`cuts(records)` yields `(start, end, length)` for consecutive slices of `records`. Each slice is the most
records that one block holds, and `length` is the exact size marshal's format 2 will give it.
- Each slice starts from a guess: as many records as the previous slice held.
- One `sum(map(len, records[start:end]))` sizes the guess in C.
- Python then steps one record at a time: forward while the next record fits, back while the slice is
  too long.

The probe checks that it cuts exactly where a loop over every row does. It also checks that the blocks'
lengths add up to all the rows' bytes plus 5 bytes a row and 5 a block.

## Results

Seven interleaved calls of each variant per run. A call runs the whole list; `cuts` is drained by a
`collections.deque` of length 0, so no Python loop consumes it:

| Variant | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| `cuts` | **45.0 ms** [43.1–45.7], 20.7 ns a row | **43.6 ms** [43.1–45.6], 20.0 ns a row | **44.0 ms** [43.4–44.7], 20.2 ns a row |
| `sum(map(len, rows))`, practical | 26.0 ms [25.4–29.5], 11.9 ns a row | 27.1 ms [25.5–33.2], 12.5 ns a row | 25.9 ms [25.6–28.7], 11.9 ns a row |
| Known slices, no stepping | 42.7 ms [42.0–45.5], 19.6 ns a row | 42.7 ms [42.3–47.0], 19.6 ns a row | 43.2 ms [42.3–46.7], 19.8 ns a row |
| A loop over every row | 136.1 ms [135.2–137.3], 62.5 ns a row | 136.3 ms [135.0–137.7], 62.6 ns a row | 134.8 ms [133.7–135.5], 61.9 ns a row |

- **`cuts` is 3.0–3.1× faster than a loop over every row:** 136.1 ÷ 45.0, 136.3 ÷ 43.6 and 134.8 ÷ 44.0.
- **Stepping looked up 6,133 single records, 3.5 a block.** That is one lookup in 355 rows.
- **The guess comes within a few rows of every cut,** so stepping costs only 0.8–2.3 ms. That is `cuts`
  less the known slices: 45.0 − 42.7, 43.6 − 42.7 and 44.0 − 43.2.
- **`cuts` allocates at most 11,160 bytes at once,** under `tracemalloc`: about one block's slice of
  8-byte pointers, freed before the next.

## Ideal on this host

- **Work:** a C loop reading each row's length from its object needs:
  - each row's object, 187,209,440 bytes;
  - the list's pointers, 17,411,104 bytes.

  That is 204,620,544 bytes in all, far more than the 12 MiB L3, so they come from DRAM.
- **Rate:** perf/000 measured one core reading DRAM at 17.78 GB/s [17.32–17.95].
- **Calculation:** 204,620,544 ÷ 17.78 GB/s = **11.5 ms**, 5.3 ns a row (an estimate).
  - The estimate assumes the prefetchers stream the rows' whole span, as they do for sequential
    scans.
  - Fetching only the 64-byte line that holds each row's length would move 2,176,388 × 64 +
    17,411,104 = 156,699,936 bytes, 8.8 ms (an estimate).
- **No C pass was run for this record.**

## Gap

| Run | Ours ÷ practical | Ours ÷ ideal | Practical ÷ ideal |
| --- | --- | --- | --- |
| 1 | 45.0 ÷ 26.0 = **1.73×** | 45.0 ÷ 11.5 = **3.9×** | 26.0 ÷ 11.5 = 2.3× |
| 2 | 43.6 ÷ 27.1 = **1.61×** | 43.6 ÷ 11.5 = **3.8×** | 27.1 ÷ 11.5 = 2.4× |
| 3 | 44.0 ÷ 25.9 = **1.70×** | 44.0 ÷ 11.5 = **3.8×** | 25.9 ÷ 11.5 = 2.3× |

## Where the time goes

**The slice for each block: 15.6–17.3 ms, 7.2–7.9 ns a row.** This is the known slices less the
practical (42.7 − 27.1 and 43.2 − 25.9). `records[start:end]` builds a new list of the block's pointers.
- **It adds one to each row's reference count.** That is a write to the row's object, and the first
  touch of a row that is not in any cache.
- **Freeing the slice subtracts it again.**
- **`map` iterating the slice does the same a second time,** though by then the block's rows,
  about 110 KB, are in L2.

The practical pass touches each row only once, on its way through `map`.

**Stepping and the generator: 0.8–2.3 ms.** After warming, every instruction of `cuts` is specialized
(`work/dis-cuts-b3f5872.txt`). One step forward runs lines 25–27:

```
  25   L3:     LOAD_FAST_BORROW         3 (end)
               LOAD_GLOBAL_BUILTIN      1 (len + NULL)
               LOAD_FAST_BORROW         0 (records)
               CALL_LEN                 1
               COMPARE_OP_INT          18 (bool(<))
               POP_JUMP_IF_FALSE       91 (to L4)
               NOT_TAKEN
               LOAD_FAST_BORROW         4 (length)
               LOAD_GLOBAL_MODULE       4 (PREFIX)
               BINARY_OP_ADD_INT        0 (+)
               LOAD_GLOBAL_BUILTIN      1 (len + NULL)
               LOAD_FAST_BORROW_LOAD_FAST_BORROW 3 (records, end)
               BINARY_OP_SUBSCR_LIST_INT 26 ([])
               CALL_LEN                 1
               BINARY_OP_ADD_INT        0 (+)
               LOAD_GLOBAL_MODULE      10 (BLOCK)
               COMPARE_OP_INT          58 (bool(<=))
               POP_JUMP_IF_FALSE       47 (to L4)
               NOT_TAKEN

  26           LOAD_FAST_BORROW         4 (length)
               LOAD_GLOBAL_MODULE       4 (PREFIX)
               LOAD_GLOBAL_BUILTIN      1 (len + NULL)
               LOAD_FAST_BORROW_LOAD_FAST_BORROW 3 (records, end)
               BINARY_OP_SUBSCR_LIST_INT 26 ([])
               CALL_LEN                 1
               BINARY_OP_ADD_INT        0 (+)
               BINARY_OP_ADD_INT       13 (+=)
               STORE_FAST               4 (length)

  27           LOAD_FAST_BORROW         3 (end)
               LOAD_SMALL_INT           1
               BINARY_OP_ADD_INT       13 (+=)
               STORE_FAST               3 (end)
               JUMP_BACKWARD_NO_JIT   106 (to L3)
```

- **A step forward runs 33 instructions,** and fetches the row twice with `BINARY_OP_SUBSCR_LIST_INT`.
- **A loop over every row runs 18 instructions per row and makes three new `int`s:** `end`,
  `size + n` and the new `size`, all above 256. That is why it costs 62 ns a row. `cuts` runs its
  33-instruction step about 3.5 times a block, once in 355 rows.
- **The rest of each block runs once:**
  - the guess, lines 23–24: `min`, `BINARY_SLICE` and the calls of `sum` and `map`;
  - the check that ends the backward loop, line 28;
  - the `yield`;
  - the next start.

**Why the practical is 2.3× the ideal: reference counts (an interpretation).**
- **The C pass would only read.**
- **The list iterator adds one to each row's reference count, and `map` subtracts it after calling
  `len`.** So every line of the 187 MB span becomes dirty and is written back to DRAM. That is about
  twice the traffic.
- **Each row also costs three C calls:** the list iterator, `len` and `sum`'s addition.

## What it means for the writer

- **Cutting costs 20 ns of the practical writer's 53 ns a row** (record 016).
- **Cutting is the writer's first touch of each row,** so `marshal.dumps` then reads the block's rows
  from L2, not DRAM.
- **Slicing twice:** the next commit's `write(records)` slices each block a second time for
  `marshal.dumps`. That second slice finds its rows in L2. Record 018 will measure what it costs.

## Next steps

1. **`write(records)`, cut by `cuts`,** replacing `write(record)`: record 016's practical, 116 ms
   against 300 ms.
2. **Cut the queue's lists the same way,** and rerun the transfer benchmark for milestone 2's check.
3. **Reap the producer in `bench/transfer.py`'s `transfer()` when the consumer fails.**

## Résumé impact

None yet: nothing calls `cuts`. The writer's commit will carry its effect.
