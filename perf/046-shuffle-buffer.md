# Perf record 046: spilling a stage's pairs by hash partition

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `ShuffleBuffer` at `4650f00` "Spill a stage's pairs by hash partition", loaded from `work/code-4650f00` |
| Command | From the repository root: `CODE=work/code-4650f00 taskset -c 3 python3 -u work/shufflebuffer_probe_4650f00.py` (`work/shufflebuffer-probe-4650f00.txt`) |
| Ideal | C placing each pair (record 045's estimate), charging it (2 ns, an estimate), sorting each partition (CPython's measured C sort), serializing at memcpy speed (perf/000) and compressing with zlib (measured) |
| Practical baseline | The same runs as one spill, written by an inline loop with no charge: `crc32(k.encode()) % 4` into four lists, a stable sort of each by key, and `write_run` with the same block guess. Its runs were checked equal to ours |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs written to ext4 under `work/` |
| State | 2026-12-15 03:05:45: load 0.45, package 65 °C, MemAvailable 3,876 MiB, and `top` showed nothing busy. At 03:05:47: load 0.45, package 82 °C |
| Workload | **The reference job's map output:** the 99,375 `(path, 1)` pairs of the error rows of `work/access-16MiB-slice.csv`, keys 13.2 characters on average, into 4 partitions. One spill writes 44 blocks: 2,806,270 bytes marshalled, 29,384 compressed. With a 1 MiB budget the buffer writes 88 runs. Each run goes to a fresh directory, removed afterwards. `gc.collect()` before each run; 7 runs, interleaved |

## Results

| Case | Time | A pair |
| --- | --- | --- |
| **One spill, 64 MiB budget (ours)** | **73.07 ms [72.17–77.94]** | **735.3 ns** |
| Many spills, 1 MiB budget, 88 runs (ours) | 76.84 ms [76.04–79.93] | 773.2 ns |
| `extend` alone, nothing spilled (ours) | 24.81 ms [24.32–25.60] | 249.7 ns |
| Practical: inline, one spill | 41.62 ms [40.95–45.04] | 418.8 ns |
| Sorting the 4 partitions (C) | 5.90 ms [5.76–8.52] | 59.3 ns |
| Marshalling the 44 blocks (C) | 8.91 ms [8.54–9.76] | 89.6 ns |
| Compressing them, zlib level 1 (C) | 3.10 ms [3.02–3.42] | 31.2 ns |

**No case ran a collection.** The pairs existed before each run, so holding them tracks no new objects.

## Where the time goes

**Ours is 31.45 ms slower than the practical** (73.07 − 41.62). Almost all of that is two things:
1. **The charge: 24.81 ms, 250 ns a pair.** For each pair, `extend` does the following:
   - calls `getsizeof` twice;
   - adds the constant;
   - reads `self.held`, `self.limit` and `self.pairs` to test the limit;
   - appends;
   - adds to `self.held`.

   All of it runs as bytecode, once per pair. The practical charges nothing.
2. **Placing through `place`: about 3.8 ms.** That is record 045's 38 ns a key over the inline `crc32`,
   for 99,375 keys.

**What remains, about 3 ms, is the `defaultdict` and the extra list per spill.**

**Spilling 88 runs instead of 4 costs 3.77 ms more** (76.84 − 73.07): about 45 µs for each of the 84
extra runs. Each is a file created, written and closed, with its own small blocks.

**The sorted runs compress 95×.** A partition's pairs sorted by key repeat each key many times in a
row, which zlib's matching removes. The 2.8 MB of marshalled pairs become 29 KB on disk.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Placing 99,375 keys | 0.79 ms | Record 045: crc32 at 4.50 GB/s and 5 ns a key (estimate) |
| Charging them | 0.20 ms | 2 ns a pair (estimate) |
| Sorting the 4 partitions | 5.90 ms | CPython's C sort, measured above: an upper bound for the ideal |
| Serializing 2,806,270 bytes | 0.35 ms | memcpy at 7.98 GB/s (perf/000) |
| Compressing them | 3.10 ms | zlib level 1, measured above |
| **Total** | **10.3 ms** | |

## Gap

| Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- |
| 73.07 ms | 10.3 ms | 7.1× | 41.62 ms | 1.76× |

## Decision

**Charge pairs in batches, as `SpillBuffer` charges its records.**
1. Take up to 1,024 pairs at a time from the iterator.
2. Charge the whole batch with C-level sums: `sum(map(getsizeof, map(KEY, batch)))`, and the same for
   values.
3. Test the limit once per batch, and append the batch with one `list` extend.

**A batch can carry the buffer past its limit by one batch's charge,** about 180 KB for these pairs.
That fits the 20% the buffer leaves free of its budget.

**Placing stays a call until a record shows it matters.**
