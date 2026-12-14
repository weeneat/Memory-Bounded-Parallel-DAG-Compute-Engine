# Perf record 045: placing keys in hash partitions

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `place` at `200ce94` "Place keys in hash partitions the same in every process", loaded from `work/code-200ce94` |
| Command | From the repository root: `CODE=work/code-200ce94 taskset -c 3 python3 -u work/place_probe_200ce94.py` (`work/place-probe-200ce94.txt`) |
| Ideal | C computing crc32 over each key at the measured 4.50 GB/s, plus 5 ns a key for the call, the modulo and storing the result (an estimate) |
| Practical baseline | An inline comprehension that gives the same partitions for `str` keys: `[crc32(k.encode()) % 4 for k in keys]`, with `crc32` bound to a global name |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 03:01:57: load 0.34, package 66 °C, MemAvailable 3,872 MiB. `top` showed one of the user's Firefox content processes at 18% of a core; the probe ran pinned to CPU 3, and each case's slowest run is at most 9.0% over its median. At 03:01:58: load 0.34, package 74 °C |
| Workload | **The reference job's map output keys:** the paths of the 99,375 error rows of `work/access-16MiB-slice.csv`, 13.2 characters on average, 300 distinct. Four partitions, all used. 99,375 `int` keys from 1,000,000 up. 64 MiB of random bytes for `crc32`'s C speed. `gc.collect()` before each run; 7 runs, interleaved |

## Results

| Case | Time | A key |
| --- | --- | --- |
| **`place(key, 4)`, `str` keys (ours)** | **14.542 ms [14.425–15.173]** | **146.3 ns** |
| Practical: `crc32(k.encode()) % 4` inline | 10.764 ms [10.723–11.461] | 108.3 ns |
| `hash(k) % 4`, for scale | 6.251 ms [6.214–6.281] | 62.9 ns |
| `place(key, 4)`, `int` keys (ours) | 18.226 ms [18.022–19.869] | 183.4 ns |
| `crc32` of 64 MiB in C | 14.900 ms [14.838–15.257] | 4.50 GB/s, 0.22 ns a byte |

## Where the time goes

**`place` costs 38.0 ns a key more than the practical** (146.3 − 108.3).
- That is a Python function call, and `str(key)`.
- For a `str`, `str` returns the key itself, so the call costs a lookup and a C call, but no copy.

**The practical's 108.3 ns is mostly objects and calls:**
- `k.encode()` makes a new `bytes` of 13 bytes;
- `crc32` and `% 4` are two more C calls;
- the result is stored in a list.

**Hashing the bytes themselves takes 13.2 × 0.22 ≈ 2.9 ns.**

**`int` keys cost 37.1 ns more than `str` keys,** since `str(1000000)` builds a new string.

**`hash()` is 2.3× faster than `place`, but cannot be used.** A `str`'s hash changes with the
interpreter's seed (PROGRESS entry 169).

## Ideal on this host (estimates)

**Per key:** 13.2 bytes ÷ 4.50 GB/s = 2.9 ns, plus 5 ns (estimate) = 7.9 ns.

**For 99,375 keys:** 99,375 × 7.9 ns = 0.79 ms.

## Gap

| Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- |
| 14.542 ms | 0.79 ms | 18.4× | 10.764 ms | 1.35× |

## Decision

**Keep `place` a function for now.** A shuffle buffer calls it once per pair when it spills. On this
workload that is 14.5 ms, against 183 ms for the fused stage that makes the pairs (record 044).

**If a later record shows the spill matters,** the buffer can inline the practical for `str` keys and
save 38 ns a pair.
