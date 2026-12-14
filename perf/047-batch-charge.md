# Perf record 047: charging a shuffle buffer's pairs in batches

| | |
| --- | --- |
| Measured code | `dagrun/shuffle.py` `ShuffleBuffer.extend` at `486940a` "Charge a shuffle buffer's pairs in batches", against `4650f00`, from `work/code-486940a` and `work/code-4650f00` |
| Commands | From the repository root, record 046's probe on each version in turn, twice, in the order old, new, old, new: `CODE=work/code-<commit> taskset -c 3 python3 -u work/shufflebuffer_probe_4650f00.py` (`work/shufflebuffer-ab-486940a.txt`). Then the charge's parts: `CODE=work/code-486940a taskset -c 3 python3 -u work/charge_parts_486940a.py` (`work/charge-parts-486940a.txt`) |
| Ideal | Record 046's: 10.3 ms (estimate) |
| Practical baseline | Record 046's inline partition, sort and `write_run`, measured again in each run |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3, runs written to ext4 under `work/` |
| State | 2026-12-15 03:11:23: load 0.64, package 68 °C, MemAvailable 2,646 MiB (the user's programs had taken about 1.2 GiB since record 046), and `top` showed nothing busy. At 03:11:34: load 0.70, package 86 °C. Breakdown at 03:12:06: load 0.39, 68 °C |
| Workload | Record 046's: the reference job's 99,375 map output pairs into 4 partitions. 7 runs per case in each of the four runs. Breakdown: the same pairs in batches of 1,024, 7 runs, interleaved |

## Results

**Medians, each run's 7:**

| Case | `4650f00`, round 1 | `4650f00`, round 2 | `486940a`, round 1 | `486940a`, round 2 |
| --- | --- | --- | --- | --- |
| **One spill, 64 MiB (ours)** | 74.01 ms | 74.81 ms | **65.75 ms** | **66.99 ms** |
| Many spills, 1 MiB (ours) | 77.35 ms (88 runs) | 77.39 ms | 69.79 ms (100 runs) | 70.71 ms |
| `extend` alone (ours) | 24.56 ms | 25.34 ms | 16.63 ms | 16.68 ms |
| Practical (unchanged code) | 42.01 ms | 43.00 ms | 45.26 ms | 44.30 ms |

**Batching saved 8.0 ms of the 74–75, on average:** `extend` went from 247–255 ns a pair to 167–168.

**The practical's runs moved by up to 8%, though its code is the same in all four.** That is the
machine's noise in this session; the old-against-new difference is larger and holds in both rounds.

**With a 1 MiB budget the buffer now writes 100 runs instead of 88.**
- It spills before taking a batch that would pass the limit.
- So each spill holds whole batches: four of 1,024 pairs, about 729 KB of the 839 KB limit.
- Before, it filled the limit pair by pair: about 4,712 pairs.
- With the default 64 MiB budget the difference is one batch in 300.

## Where the rest of the charge goes

**The breakdown, over the same 99,375 pairs in batches of 1,024:**

| Part | Time | A pair |
| --- | --- | --- |
| Cutting batches with `list(islice(...))` | 1.730 ms [1.684–2.487] | 17.4 ns |
| `map(KEY, batch)`, summed as `len` | 1.757 ms [1.730–1.994] | 17.7 ns |
| `getsizeof` over keys | 7.770 ms [7.731–8.642] | 78.2 ns |
| `getsizeof` over values | 7.494 ms [7.360–8.360] | 75.4 ns |
| **Both, as `extend` charges** | **15.189 ms [14.999–15.265]** | **152.8 ns** |
| `getsizeof` of every 128th pair, scaled to the batch | 0.265 ms [0.245–0.278] | 2.7 ns |
| `getsizeof` over the keys, no batches | 6.930 ms [6.898–7.053] | 69.7 ns |
| `len` over the keys, no batches | 1.191 ms [1.169–1.217] | 12.0 ns |

**Almost all of `extend`'s 167 ns a pair is the two `getsizeof` calls,** 152.8 ns.
- `sys.getsizeof` is not a field read. It looks up the object's `__sizeof__` method by name, calls it,
  and adds the collector's header if the type has one.
- That costs about 70 ns, against 12 ns for `len`.

## Gap

| Measured | Ideal (est.) | × ideal | Practical, same run | × practical |
| --- | --- | --- | --- | --- |
| 65.75 ms (round 1) | 10.3 ms | 6.4× | 45.26 ms | 1.45× |
| 66.99 ms (round 2) | 10.3 ms | 6.5× | 44.30 ms | 1.51× |

## Decision

**Keep charging every pair.**
- **A sample would save about 15 ms.** Every 128th pair, scaled, costs 2.7 ns a pair instead of 152.8.
- **But the charge is what keeps a worker under its memory cap.** Eight samples a batch would miss a
  single large value, and that value is exactly the case the cap exists for.
- **The cost buys a bound that holds for any pair.**
