# Perf record 043: a fused stage

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `fuse` at `14827e2` "Fuse a stage's narrow operators", loaded from `work/code-14827e2` |
| Commands | From the repository root: `CODE=work/code-14827e2 taskset -c 3 python3 -u work/fuse_probe_14827e2.py` (`work/fuse-probe-14827e2.txt`) and `... work/fuse_parts_14827e2.py` (`work/fuse-parts-14827e2.txt`) |
| Ideal | Record 036's for the same work: reading and parsing at 8.75 ns a row (perf/000, measured in C), then filtering and projecting at 5 ns a row (an estimate) |
| Practical baseline | One comprehension over the split lines, with no `Row`s and no calls of the user's functions: `[(f[2], 1) for f in (line.split(",") for line in lines if line) if f[3].startswith("5")]` |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | Main probe: 2026-12-15 02:24:16, load 0.13, package 65 °C, MemAvailable 4,090 MiB, and `top` showed nothing busy; at 02:24:32, load 0.33, 88 °C. Breakdown: 02:25:55, load 0.21, 68 °C; at 02:26:01, load 0.36, 89 °C |
| Workload | **DESIGN's reference job on `work/access-16MiB-slice.csv`:** 16,777,199 bytes, 348,218 rows. Stage 1, `read_csv → filter → map`, gives 99,375 records. Stage 2's reduce folds 300 groups of 99,375 values. **Main probe:** 7 runs, interleaved. Each stage-1 variant reads and splits the file itself. `gc.collect()` runs before each run, `gc.callbacks` time the collections inside it, and the output is freed after the clock stops. One more pass under `tracemalloc` gives peak memory. **Breakdown:** pre-split lines, each variant consumed by `deque(maxlen=0)`, 7 runs, interleaved |

## Results

| Stage 1, from the file | Time | Collections in the median run | Peak memory |
| --- | --- | --- | --- |
| Read and split only | 23.93 ms [23.47–26.45] | 0 | 48.2 MiB |
| **`fuse` (ours)** | **198.20 ms [197.79–200.54]** | **0** | **48.2 MiB** |
| `run_local` (the oracle) | 321.92 ms [305.81–329.06] | 174, 69.19 ms in them | 149.2 MiB |
| The same steps as lists, with `_make` | 292.06 ms [285.46–303.41] | 174, 66.67 ms in them | 149.1 MiB |
| A hand-written generator of the same steps | 193.10 ms [187.84–194.03] | 0 | 48.2 MiB |
| Practical, no `Row`s | 105.28 ms [103.48–107.30] | 0 | 48.2 MiB |

**Stage 2's reduce is the same speed fused** as `run_local`'s list: 1.25 ms [1.24–1.32] against 1.24 ms
[1.24–1.25]. Record 037 measured the same 1.24 ms and gave its gaps.

## Where the time goes

**Fusion saves 93.9 ms against the same steps as lists** (292.06 − 198.20).
- **66.7 ms of that is garbage collection.**
  - The lists keep 348,218 `Row`s alive. A namedtuple is tracked by the collector, so the young count
    passes the threshold of 2,000 every 2,000 rows: 348,218 ÷ 2,000 = 174 collections.
  - The fused stage frees each `Row` before it makes the next, so the count never grows.
  - Its output tuples, `(str, int)`, are not tracked when they are created (gh-139951, 3.14.1).
- **The other 27.2 ms is building and filling the two lists.** Each later pass then reads the `Row`s
  back, about 100 MiB of them with their strings, more than any cache holds.

**The fused stage's peak memory is the read's own, 48.2 MiB.** It comes at the split, while two things
are alive at once:
- the 16 MiB text, decoded;
- the list of lines, which keeps 32.1 MiB once the text is freed.

**The lists' peak comes at their end, 149.1 MiB.** That is the lines, 12.0 MiB of output, at least
3.4 MiB of list slots and about 101 MiB of `Row`s and their strings, all alive together.

**Chaining the builtins costs little.** The hand-written generator is 5.1 ms faster than `fuse`
(193.10 ms against 198.20), about 15 ns a row. The breakdown below finds about 44 ns a row in
`fuse`'s own lookup of `_make`; the generator looks `Row` up as a global, which is cheaper.

**Breakdown from the lines (348,218 rows):**

| Steps | Time | A row | This step |
| --- | --- | --- | --- |
| Split each line | 56.09 ms [54.98–58.07] | 161.1 ns | 161.1 ns |
| + `Row._make`: `fuse` of `read_csv` alone | 136.93 ms [135.38–140.87] | 393.2 ns | 232.2 ns |
| + `filter` | 159.87 ms [158.75–160.95] | 459.1 ns | 65.9 ns |
| + `map`, on 99,375 of the rows | 165.71 ms [164.50–167.11] | 475.9 ns | 16.8 ns; 58.9 ns a mapped row |

**Two other ways to parse give identical `Row`s:**

| Parse | Time | A row | Over split alone |
| --- | --- | --- | --- |
| `_make` looked up once, outside the generator | 121.67 ms [120.06–123.65] | 349.4 ns | 188.3 ns |
| `map(make, map(str.split, filter(None, lines), repeat(",")))` | 120.86 ms [118.77–122.10] | 347.1 ns | 186.0 ns |

**`fuse`'s parse looks up `head.args["row"]._make` for every row:**
1. It loads `head` from the closure.
2. It gets `args` from the instance.
3. It looks `"row"` up in that dict.
4. It binds the classmethod `_make` to `Row`, making a new method object.

**Looking it up once saves 15.3 ms,** 43.8 ns a row, 7.7% of the stage. Dropping the generator as well
saves only 0.8 ms more.

**The other 186 ns of a parse are `_make` itself.**
- It is a Python function (`collections/__init__.py`, lines 453–458 in 3.14): a frame, then
  `tuple.__new__(cls, fields)`, then a length check.
- For a subclass of `tuple`, `tuple.__new__` builds a plain tuple first, then a tracked instance.
- Freeing a `Row` takes the slower path that subclasses take.

## Ideal on this host (estimates)

| Part | Time | Source |
| --- | --- | --- |
| Reading and parsing 348,218 rows | 3.05 ms | 348,218 × 8.75 ns. perf/000 measured C reading and parsing 64 KiB blocks of log rows at 8.7–8.8 ns a row |
| Filtering and projecting | 1.74 ms | 348,218 × 5 ns (estimate) |
| **Total** | **4.79 ms** | |

## Gap

| Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- |
| 198.20 ms | 4.79 ms | 41.4× | 105.28 ms | 1.88× |

**The practical builds no `Row`s and calls no user functions,** so most of the 1.88× is the API's:
- 232 ns a row to make a `Row`;
- 66 ns a row to call the filter.

## Decision

**Keep the lazy chain.** Against `run_local`'s lists, it is:
- 1.62× faster (321.92 ÷ 198.20);
- free of collections;
- 101 MiB lighter at its peak, since it never holds more than one `Row`.

A hand-written generator would gain 5.1 ms at most.

**Next, look `_make` up once per stage instead of once per row,** in its own commit. It should save
about 15 ms of the 198.
