# Perf record 044: `_make` looked up once per partition

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `fuse` at `ef5fda1` "Look _make up once per partition", against `14827e2`, from `work/code-ef5fda1` and `work/code-14827e2` |
| Command | From the repository root, record 043's two probes on each version in turn, twice, in the order old, new, old, new: `CODE=work/code-<commit> taskset -c 3 python3 -u work/fuse_probe_14827e2.py`, then `... work/fuse_parts_14827e2.py` (`work/fuse-ab-ef5fda1.txt`) |
| Ideal | Record 043's: 4.79 ms (estimate) |
| Practical baseline | Record 043's comprehension that builds no `Row`s, measured again in each run |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 02:30:35: load 0.29, package 65 °C, MemAvailable 4,062 MiB, and `top` showed nothing busy. At 02:32:03: load 0.94, package 94 °C. The alternating order keeps any slowdown from heat out of the old-against-new comparison: the two runs of each version agree within 1.4% |
| Workload | Record 043's: the reference job's first stage on the 16 MiB slice, 348,218 rows in, 99,375 records out. 7 runs per case in each of the four runs |

## Results

**Medians, each run's 7:**

| Case | `14827e2`, round 1 | `14827e2`, round 2 | `ef5fda1`, round 1 | `ef5fda1`, round 2 | Old ÷ new |
| --- | --- | --- | --- | --- | --- |
| **`fuse`, from the file** | 199.89 ms | 201.49 ms | **183.34 ms** | **185.84 ms** | 1.08–1.09× |
| Parse alone, from the lines | 137.22 ms | 137.34 ms | 122.06 ms | 122.56 ms | 1.12× |
| `run_local` (unchanged code) | 324.84 ms | 331.69 ms | 328.83 ms | 322.80 ms | — |
| Practical (unchanged code) | 104.83 ms | 107.98 ms | 105.71 ms | 105.91 ms | — |

**The prediction held.**
- **The parse lost 15.16 and 14.78 ms in the two rounds:** 43.5 and 42.4 ns a row. Record 043
  predicted 15.3 ms, 43.8 ns, from a hand-written copy of the new parse.
- **The whole stage lost 16.55 and 15.65 ms.**

**`run_local` and the practical did not change.** That shows the machine held steady across the four
runs.

## Gap

| Measured | Ideal (est.) | × ideal | Practical, same run | × practical |
| --- | --- | --- | --- | --- |
| 183.34 ms (round 1) | 4.79 ms | 38.3× | 105.71 ms | 1.73× |
| 185.84 ms (round 2) | 4.79 ms | 38.8× | 105.91 ms | 1.75× |

**What is left over the practical is the API's.**
- **Making each `Row` costs about 188 ns.** That is `_make`'s frame, `tuple.__new__` for a subclass,
  and its freeing.
- **Calling the user's filter costs about 70 ns a row.**

**Neither can go while the user's functions take `Row`s.** Record 043 found that a hand-written
generator gains at most 5 ms.

## Decision

**Keep it.**

**The next work is running stages on partitions, not the parse.** On four workers, the parse runs in
parallel and the shuffle decides the speed.
