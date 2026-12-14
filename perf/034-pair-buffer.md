# Perf record 034: holding pairs without a combiner

| | |
| --- | --- |
| Measured code | `dagrun/combine.py` `PairBuffer` at `4b9ff81` "Hold a map task's pairs without a combiner", loaded from `work/code-4b9ff81` |
| Command | From the repository root: `CODE=work/code-4b9ff81 taskset -c 3 python3 -u work/pairs_probe_4b9ff81.py` (`work/pairs-probe-4b9ff81.txt`) |
| Ideal | Holding: CPython's own C loop over the same pairs, `list.extend`, measured, plus an add and a compare a pair (estimate). Spilling: zlib and crc32 measured on the same bytes, record 022's C sort ratio, and perf/000's framing and copy rates (estimates) |
| Practical baseline | The cheapest CPython variants found that hold the same pairs, charge the same bytes and write byte-identical runs |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 01:29:23: load 0.46, package 69 °C, MemAvailable 3,481 MiB; nothing paged. 01:30:25: load 0.92, package 78 °C |
| Workload | Record 029's 2,176,388 log pairs of 300 keys, `(path, ms)`, built beforehand. Holding: a budget of 2⁴⁰ bytes, so nothing spills. Spilling: all of them at once into four partitions, 4 runs of 6,023,580 bytes in all. Each case 7 times, interleaved |

## Holding

| Variant | Median [range] | A pair |
| --- | --- | --- |
| **`extend` (ours)** | **217.1 ms [214.1–218.3]** | **99.7 ns** |
| `held`, `limit`, `PAIR` and `append` in locals | 179.3 ms [178.3–179.5] | 82.4 ns |
| `list.extend`, in C, charging nothing | 21.8 ms [21.3–25.8] | 10.0 ns |

**Ours costs 17.3 ns a pair more than the locals,** for the lookups it repeats on every pair:
- `self.held`, loaded twice and stored once, and `self.limit`;
- `self.pairs`, then its `append` method;
- the global `PAIR`, twice.

The `and self.pairs` test runs only when the limit would be passed.

**`list.extend` copies the pointers in C** and touches each tuple once, for its reference count. It is
what holding costs without the per-pair Python loop that the charge needs.

**`PairBuffer.extend` costs about what `CombineBuffer.extend` costs a pair,** 99.7 against record
029's 110.0 ns.
- A pair costs one charge, where a fold costs three probes and a call.
- The difference is in the spills. The combiner spills its 300 entries once per task. The pair buffer
  spills every pair, every 310,000 pairs or so at a 64 MiB budget.

## Spilling

**All three spills wrote the same 4 runs, byte for byte.**

| Variant | Median [range] | A pair |
| --- | --- | --- |
| **ours: deal by `crc32`, then sort each partition** | **1,536.1 ms [1,527.7–1,558.7]** | **705.8 ns** |
| deal through a dict of each key's partition list | 1,409.0 ms [1,392.2–1,428.6] | 647.4 ns |
| one stable sort of every pair, then deal | 1,840.7 ms [1,812.8–1,872.1] | 845.7 ns |

**The dict variant calls `crc32` once per key, not once per pair.**
- With 300 keys, each pair costs a dict lookup instead of a C call, a modulo and an index.

**One sort of every pair is the slowest,** likely for two reasons:
- **More comparisons.** A sort of n pairs makes about n log₂ n: 45.8 million for 2,176,388 pairs, against
  4 × 10.4 = 41.5 million for four partitions of about 544,000.
- **Poor locality.** It deals the pairs in key order, visiting them out of their order in memory.

**Our spill's parts, timed alone:**

| Part | Median [range] | A pair |
| --- | --- | --- |
| Dealing the pairs by `crc32` | 352.5 ms [336.2–356.4] | 161.9 ns |
| Sorting the four partitions by key | 522.8 ms [518.9–524.7] | 240.2 ns |
| `write_run` of the four runs | 721.6 ms [714.9–761.5] | 331.6 ns |
| Sum | 1,596.9 ms | |

**The parts sum to 4% more than the whole spill.** Timed apart, they meet different cache and allocator
states. For instance, the whole spill frees the big list's 17 MB of pointers before it sorts. They
still show the shares: writing 45%, sorting 33%, dealing 22%.

## Ideal on this host

**Holding (estimate):**
- `list.extend`'s measured 21.8 ms, the C floor for visiting these 2,176,388 objects;
- plus 1 ns a pair for the charge's add and compare in C, 2.2 ms;
- total **24.0 ms**.

**Spilling (estimate):**

| Part | Time | Source |
| --- | --- | --- |
| crc32 over all 28,801,288 key bytes | 6.6 ms [6.5–7.9] | measured, one call |
| Sorting the partitions in C | 522.8 ÷ 1.31 = 399.1 ms | record 022's ratio (estimate; an upper bound here, since 300 keys could be bucketed rather than compared) |
| Framing 2,176,388 pairs into blocks | 2,176,388 × 10.5 ns = 22.9 ms | perf/000's C packing (estimate) |
| zlib level 1 on the spill's 1,205 blocks, 61,453,133 bytes | 163.2 ms [162.2–166.5] | measured |
| Copying 6,023,580 bytes into the page cache | 6,023,580 B ÷ 7.98 GB/s = 0.8 ms | perf/000's memcpy (estimate) |
| **Total** | **592.6 ms** | |

## Practical in CPython

- **Holding:** the loop with locals, 179.3 ms.
- **Spilling:** dealing through a dict of each key's partition, 1,409.0 ms.

## Gap

| Workload | Measured | Ideal | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Hold 2,176,388 pairs | 217.1 ms | 24.0 ms (est.) | 9.0× | 179.3 ms | 1.21× |
| Spill them | 1,536.1 ms | ≤ 592.6 ms (est.) | ≥ 2.59× | 1,409.0 ms | 1.09× |

**The pair buffer is the baseline the combiner is measured against,** not a path to tune.
- Both cheaper variants make it more complicated.
- Neither changes what record 032 measures: without a combiner, every row is held, sorted and written,
  for 705.8 ns of spilling a pair. Folding a pair costs 110 ns.

The variants stay in this record.
