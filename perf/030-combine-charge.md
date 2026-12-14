# Perf record 030: charging combiner entries

| | |
| --- | --- |
| Measured code | `dagrun/combine.py` at `24a2ede` "Charge each combiner entry against a budget", against `e812b46` before it, loaded from `work/code-24a2ede` and `work/code-e812b46` |
| Command | From the repository root: `taskset -c 3 python3 -u work/charge_probe_24a2ede.py` (`work/charge-probe-24a2ede.txt`; bytecode in `work/charge-dis-24a2ede.txt`) |
| Ideal | Record 029's, plus an add and a compare in C for each new key (estimate) |
| Practical baseline | `24a2ede`'s loop with `held`, `limit` and `ENTRY` in local variables, the cheapest variant tried |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 22:26:20: load 0.03, package 67 °C, MemAvailable 1,681 MiB; other programs held 7.4 GiB in swap without paging. 22:27:06: load 0.64, package 87 °C |
| Workload | Timing: record 029's 2,176,388 log pairs of 300 keys, and 1,000,000 pre-built pairs of distinct 19-byte keys, into a buffer with a budget of 2⁴⁰ bytes, which never spills. Each code ran in three alternating processes of 7 runs each. Memory: 2,000,000 distinct 19-byte keys, made as they arrive, into budgets of 8, 16, 32 and 64 MiB, each in a fresh process |

## Timing: folds cost the same, new keys 90 ns more

| Process | Log pairs, `e812b46` | Log pairs, `24a2ede` | Distinct keys, `e812b46` | Distinct keys, `24a2ede` | Distinct, `held` in a local |
| --- | --- | --- | --- | --- | --- |
| 1 | 235.8 ms | 237.7 ms | 125.8 ms | **215.7 ms** | 196.2 ms |
| 2 | 239.5 ms | 242.1 ms | 126.8 ms | **215.6 ms** | 197.7 ms |
| 3 | 244.2 ms | 248.1 ms | 124.5 ms | **219.7 ms** | 198.2 ms |
| Range of all 21 runs | 233.8–278.5 ms | 236.0–280.2 ms | 119.9–149.6 ms | 209.3–267.3 ms | 190.4–206.2 ms |

**The slowest run of each process is its first.** That run hashes each key once: a new `bytes` object
caches its hash only after the first use.

**On the log's pairs the charge adds 1.9–3.9 ms, 0.9–1.8 ns a pair.**
- That is inside the spread of either version.
- Both drifted up as the package heated.
- A fold never reaches the charge: it `continue`s first. The 300 new keys pay 90 ns each, 0.03 ms in
  all.

**With every key new, the charge adds 88.8–95.2 ns a key:** 70–76% more than `e812b46`'s 124.5–126.8 ms.

**Its bytecode explains it.** A new key now runs 23 more instructions before it is stored:

```
 32   L2:     LOAD_FAST_BORROW         0 (self)
              LOAD_ATTR                4 (held)
              LOAD_GLOBAL              7 (len + NULL)
              LOAD_FAST_BORROW         4 (key)
              CALL                     1
              BINARY_OP                0 (+)
              LOAD_GLOBAL              8 (ENTRY)
              BINARY_OP                0 (+)
              LOAD_FAST_BORROW         0 (self)
              LOAD_ATTR               10 (limit)
              COMPARE_OP             148 (bool(>))
              POP_JUMP_IF_FALSE       25 (to L3)
 ...
 35           LOAD_FAST_BORROW         0 (self)
              COPY                     1
              LOAD_ATTR                4 (held)
              LOAD_GLOBAL              7 (len + NULL)
              LOAD_FAST_BORROW         4 (key)
              CALL                     1
              LOAD_GLOBAL              8 (ENTRY)
              BINARY_OP                0 (+)
              BINARY_OP               13 (+=)
              SWAP                     2
              STORE_ATTR               2 (held)
```

That is 12 instructions on line 32 while the test is false, and 11 on line 35.

**What those instructions cost:**
- **Two `len` calls.**
- **Three new int objects:** `held + len(key)`, that plus `ENTRY`, and the new `held`. CPython keeps
  shared objects only for ints from −5 to 256, and `held` soon passes 256. Only `len(key) + ENTRY`,
  189, is shared.
- **Two attribute loads and a store on `self`.**

**Keeping `held`, `limit` and `ENTRY` in local variables saves 17.9–21.5 ns a new key.**
- Locals are read by slot, where `self.held` goes through the instance and `ENTRY` through the module's
  globals.
- `held` must then be stored back before each spill and at the end.
- On the log's pairs it changes nothing: 240.3–245.8 ms.

## Memory: the peak stays at 80% of the budget

| Budget | Peak over the start | Share of the budget | Spills | Runs | Time | A key |
| --- | --- | --- | --- | --- | --- | --- |
| 8 MiB | 6.5 MiB | 81.6% | 57 | 228 | 1.92 s | 960 ns |
| 16 MiB | 13.1 MiB | 81.7% | 29 | 116 | 2.07 s | 1,033 ns |
| 32 MiB | 25.7 MiB | 80.3% | 15 | 60 | 2.38 s | 1,191 ns |
| 64 MiB | 50.6 MiB | 79.1% | 8 | 32 | 2.61 s | 1,306 ns |

**How the peak was read:**
- `VmHWM` was reset to `VmRSS` through `/proc/self/clear_refs` just before `extend`.
- It was read after the final spill, so the peak includes every spill's sorting and pairs.
- `VmSwap` stayed 0.

**The buffer spills when its charge would pass 80% of the budget,** and `ENTRY` (170) is the largest
cost measured per entry, spill included. So the charge tracks the real memory closely, and the peak
lands at 80% of the budget.
- The remaining fifth is headroom for memory the charge does not count, such as the input block a
  map task is splitting.
- At 8 and 16 MiB the peak is 1.6–1.7 points over 80%. Probably a spill's fixed costs, such as the four
  partition lists and zlib's state of about 256 KiB, are a larger share of a small budget.

**A key costs more with a larger budget,** 960 ns at 8 MiB and 1,306 ns at 64 MiB.
- Larger spills sort more keys each, `n log n`.
- A larger dict misses the caches more.

## Ideal on this host

**Log pairs (estimate):** record 029's 37.7 ms. The charge adds 300 C additions, nothing measurable.

**Distinct keys (estimate, a lower bound):**
- record 029's 16.9 ms, for touching the entries' memory and hashing the keys;
- plus 1,000,000 × 1 ns for an add and a compare in C, 1.0 ms;
- total 17.9 ms.

## Practical in CPython

- **Log pairs:** ours, 237.7–248.1 ms. The local-variable loop was no faster, 240.3–245.8 ms.
- **Distinct keys:** the local-variable loop, 196.2–198.2 ms.

## Gap

| Workload | Measured at `24a2ede` | Ideal | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Fold 2,176,388 log pairs | 237.7–248.1 ms | 37.7 ms (est.) | 6.3–6.6× | 237.7–248.1 ms | 1.00× |
| Charge 1,000,000 new keys | 215.6–219.7 ms | ≥ 17.9 ms (est.) | ≤ 12.0–12.3× | 196.2–198.2 ms | 1.09–1.11× |

**The local-variable loop would save 9–11% on new keys, about 20 ns of a key's 960–1,306 ns with its
spills.** That is 1.5–2% of the distinct-key path. The combiner's own workloads, with keys that
repeat, gain nothing. It is left out to keep `extend` as plain as `spill`.
