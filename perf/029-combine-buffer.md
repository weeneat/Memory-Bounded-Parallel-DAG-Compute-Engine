# Perf record 029: folding and spilling partials

| | |
| --- | --- |
| Measured code | `dagrun/combine.py` `CombineBuffer.extend` and `spill` at `e812b46` "Fold partials by key on the map side", loaded from `work/code-e812b46` (`git archive e812b46 dagrun`) |
| Commands | From the repository root: `CODE=work/code-e812b46 taskset -c 3 python3 -u work/combine_probe_e812b46.py` (`work/combine-probe-e812b46-quiet.txt`), then `work/combine_misses_e812b46.py` (`work/combine-misses-e812b46.txt`) and `work/combine_variants_e812b46.py` (`work/combine-variants-e812b46.txt`) the same way |
| Ideal | Folding: perf/000's word count in C, 17.3 ns a word (estimate). Spilling: zlib and crc32 measured on the same bytes, plus record 022's C sort ratio and perf/000's framing and copy rates (estimates) |
| Practical baseline | The cheapest of several CPython folds and spills that give the same partials and byte-identical runs |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 22:13:49: load 0.11, package 68 °C, MemAvailable 1,454 MiB. At 22:12:49 `top` showed only itself; calibre's conversions had ended, other programs held 7,430 MiB in swap, and `vmstat` showed no swapping in or out. 22:14:59: load 0.77, package 91 °C. The misses probe started at 22:15:46 (load 0.36), the variants probe at 22:16:16 (75 °C, ending at 90 °C) |
| Workload | Folding: the first 100 MiB of `work/access-256MiB-seed7.csv` as 2,176,388 `(path, ms)` pairs of 300 keys, built beforehand; then 1,000,000 pairs of distinct 19-byte keys. Spilling: 1,000,000 distinct 19-byte keys `/api/orders/%07d` with int partials 1,000–1,999, four partitions. Each case 7 times, interleaved |

**An earlier run at 21:42 is discarded.** Calibre's conversions then held 3.5 GB and most CPUs, and its
`extend` times ranged 246–330 ms (`work/combine-probe-e812b46.txt`).

## Folding

| Fold over the 2,176,388 log pairs | Median [range] | A pair |
| --- | --- | --- |
| **`extend`, `operator.add` (ours)** | **239.4 ms [238.4–241.0]** | **110.0 ns** |
| `extend`, `min` | 243.0 ms [241.1–244.9] | 111.6 ns |
| `extend`, `max` | 243.6 ms [242.4–244.9] | 111.9 ns |
| `try`/`except KeyError`, `operator.add` | 190.2 ms [188.1–196.9] | 87.4 ns |
| `try`/`except KeyError`, `min` | 192.8 ms [192.2–193.6] | 88.6 ns |
| SUM only: `entries.get(key, 0) + value` | 183.1 ms [182.3–183.4] | 84.1 ns |
| COUNT only: `collections.Counter` over the keys, in C | 149.3 ms [148.1–150.6] | 68.6 ns |

**`extend` makes three hash probes for each pair that folds:**
- `CONTAINS_OP` for `key in entries`;
- `BINARY_OP ([])` to read the partial;
- `STORE_SUBSCR` to replace it.

```
 25           LOAD_FAST_BORROW_LOAD_FAST_BORROW 66 (key, entries)
              CONTAINS_OP              0 (in)
              POP_JUMP_IF_FALSE       20 (to L2)
              NOT_TAKEN
 26           LOAD_FAST_BORROW         3 (fold)
              PUSH_NULL
              LOAD_FAST_BORROW_LOAD_FAST_BORROW 36 (entries, key)
              BINARY_OP               26 ([])
              LOAD_FAST_BORROW         5 (value)
              CALL                     2
              LOAD_FAST_BORROW_LOAD_FAST_BORROW 36 (entries, key)
              STORE_SUBSCR
```

**`try`/`except` drops the first probe.** In CPython 3.11 and later, a `try` costs nothing until it
raises. Its folds are 22.6 ns cheaper each: 110.0 − 87.4.

**After the first of the seven runs, no probe hashes:** a `bytes` object caches its hash, so the
timed runs reuse it, for every variant alike.
- In a map task each key is a new object from `split`, so its first probe hashes it.
- A probe compares the stored key by identity first. These keys are other objects with the same bytes,
  so it compares the bytes too.

**`min` and `max` cost 1.6–1.9 ns more than `operator.add`.**
- All three are C functions behind the same `CALL`.
- `min` and `max` run a general loop over their arguments, with checks for `key=` and `default=`.

## Folding when every key is new

**The opposite workload:** 1,000,000 pairs whose keys are all distinct.

| Variant | Log pairs, 300 keys | Distinct keys |
| --- | --- | --- |
| `in`, then get and set (ours) | 243.0 ms [241.3–245.7], 111.6 ns | **145.7 ms [139.4–150.8]**, 145.7 ns |
| `try`/`except KeyError` | **194.4 ms [192.6–196.4]**, 89.3 ns | 247.3 ms [243.4–249.7], 247.3 ns |
| `entries.get(key, MISSING)`, then set | 226.7 ms [226.4–228.0], 104.1 ns | 163.5 ms [158.9–165.0], 163.5 ns |

(`work/combine-variants-e812b46.txt`; the separate misses probe gave ours 145.1 ms and `try` 248.8 ms.)

**Raising and catching a `KeyError` costs about 100 ns:** 247.3 − 145.7 = 101.6 ns more for each new key.

**So the fastest fold depends on the fraction m of pairs that bring a new key:**
- `try` beats `in` while 22.3 × (1 − m) > 101.6 × m, that is while m < 22.3 / 123.9 = 18.0%;
- `get` with a sentinel beats `in` while 7.5 × (1 − m) > 17.8 × m, that is while m < 29.6%.

**The combiner pays off when keys repeat,** so on its best inputs `try` would save about a fifth of
`extend`. Right after each spill, though, every key is new again. A key per row, such as a request ID,
makes m close to 1, where `try` takes 1.70× as long.

**`in` is never the slowest of the three, and stays within 1.26× of the fastest on either workload.** It
stays.

## Spilling: where the time goes

**All three spills wrote the same 4 runs, 4,877,489 bytes, byte for byte.**

| Spill of 1,000,000 keys | Median [range] | A key |
| --- | --- | --- |
| **ours: keys first, one partition's pairs at a time** | **1,204.2 ms [1,195.7–1,219.0]** | **1,204 ns** |
| every pair at once from `items()`, sorted per partition | 2,295.3 ms [2,287.2–2,324.6] | 2,295 ns |
| `sorted(entries)` once, then dealt out in order | 1,167.6 ms [1,158.4–1,173.5] | 1,168 ns |

**`items()` costs 1.9× as much.**
- Sorting tuples compares each pair through tuple comparison before it reaches the `bytes`.
- It also builds all 1,000,000 tuples before the first run is written.

**Our spill's parts, timed alone on the same buffer:**

| Part | Median [range] | A key |
| --- | --- | --- |
| Dealing the keys into partitions by `crc32` | 179.5 ms [165.4–181.5] | 180 ns |
| Sorting the four partitions | 318.9 ms [316.4–321.2] | 319 ns |
| Building the `(key, partial)` pairs | 330.0 ms [327.0–334.5] | 330 ns |
| `write_run` of the four runs | 337.8 ms [319.8–341.3] | 338 ns |
| Sum | 1,166.2 ms | |

**The whole spill is 38 ms more than its parts.** That is mostly `entries.clear()`, which frees
1,000,000 keys and partials: about 38 ns each (an estimate, since `clear` was not timed alone).

**Building the pairs costs 330 ns a key, far more than a lookup and a tuple.**
- The keys arrive in byte order, but the dict holds them in arrival order.
- So each lookup lands on a random slot of a 1,000,000-entry table, and on a key object far from the
  last.
- Both miss the caches.

## Ideal on this host

**Folding (estimate).**
- **The ceiling:** perf/000's word count in C, 17.3 ns a word, makes one hash-table update a word over
  43,327 keys. It is the nearest measured ceiling to a fold per pair.
- **The ideal:** 2,176,388 × 17.3 ns = **37.7 ms**.

**Folding when every key is new (estimate, a lower bound).**
- **What the entries need:** about 35 MB at the least: 19 MB of keys, 8 MB of partials, 8 MB of index.
- **Touching that much new memory:** at perf/000's first-touch rate, 2.83 GB/s, it takes 12.4 ms.
- **Hashing the keys:** crc32 does it in 4.5 ms (measured).
- **The bound:** 16.9 ms. It leaves out the cache misses of random probes, which perf/000 does not
  measure.

**Spilling (estimate).**

| Part | Time | Source |
| --- | --- | --- |
| crc32 over all 19,000,000 key bytes | 4.5 ms [4.3–4.5] | measured, one call |
| Sorting the partitions in C | 318.9 ÷ 1.31 = 243.4 ms | record 022: CPython's sort took 1.31× a C sort of the same lines (estimate) |
| Framing 1,000,000 pairs into blocks | 1,000,000 × 10.5 ns = 10.5 ms | perf/000's C packing (estimate) |
| zlib level 1 on the spill's 644 blocks, 34,003,220 bytes | 109.3 ms [107.5–110.3] | measured |
| Copying 4,877,489 bytes into the page cache | 4,877,489 B ÷ 7.98 GB/s = 0.6 ms | perf/000's memcpy (estimate) |
| **Total** | **368.3 ms** | |

## Practical in CPython

- **Folding:** `try`/`except KeyError`, the cheapest general fold on the log's pairs: 190.2 ms. The SUM
  and COUNT specializations are faster, 183.1 and 149.3 ms, but fold one op only.
- **Folding when every key is new:** ours, the cheapest of the three.
- **Spilling:** `sorted(entries)` once, dealt out in order: 1,167.6 ms. One sort of 1,000,000 keys beat
  four sorts of 250,000, since the partitions still need the crc32 pass. It writes identical runs.

## Gap

| Workload | Measured | Ideal | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Fold 2,176,388 log pairs, `add` | 239.4 ms | 37.7 ms (est.) | 6.36× | 190.2 ms | 1.26× |
| The same, `min` | 243.0 ms | 37.7 ms (est.) | 6.45× | 192.8 ms | 1.26× |
| Fold 1,000,000 new keys | 145.7 ms | ≥ 16.9 ms (est.) | ≤ 8.6× | 145.7 ms | 1.00× |
| Spill 1,000,000 keys | 1,204.2 ms | 368.3 ms (est.) | 3.27× | 1,167.6 ms | 1.03× |

**The folding gap to the ideal is the interpreter's.** Each pair runs 16 instructions: unpacking a tuple,
three probes and a call. CPython's dispatch and reference counting cost about 110 ns where C needs
17 ns.

**The spill's gap is Python work with no C counterpart:**
- dealing and building pairs, 510 ms;
- `write_run`'s Python-level cutting and marshalling of tuples, 338 − 120 = 218 ms;
- the sort's 75 ms.

A spill costs 1.2 µs a held key, against a fold's 0.11 µs a pair. With 300 keys and millions of pairs,
the spill is rare enough not to matter.
