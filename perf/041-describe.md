# Perf record 041: printing a plan

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `describe` and `Dataset.explain` at `1b020c9` "Print a plan's stages", loaded from `work/code-1b020c9` |
| Command | From the repository root: `CODE=work/code-1b020c9 taskset -c 3 python3 -u work/describe_probe_1b020c9.py` (`work/describe-probe-1b020c9.txt`) |
| Ideal | Formatting the text in C at about 1 ns a character plus 20 ns a line (an estimate) |
| Practical baseline | A hand-written formatter that gives the same text: one loop that numbers the stages as it goes, list comprehensions inside `join`, and string concatenation |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 02:16:22: load 0.36, package 67 °C, MemAvailable 4,109 MiB. At 02:16:35: load 0.51, package 86 °C |
| Workload | DESIGN's reference job: 3 stages, 142 characters. Record 040's plan with a node read through two shuffles: 5 stages, 216 characters. 7 runs of 20,000 calls each, interleaved |

## Results

| Plan | `explain()` (ours) | `describe(plan)` (ours) | `stages(sink)` | Practical |
| --- | --- | --- | --- | --- |
| Reference job, 3 stages | 22.38 µs [22.09–22.57] | **3.22 µs [3.18–3.31]** | 16.50 µs [16.34–16.76] | 1.71 µs [1.68–1.74] |
| Two shuffles, 5 stages | 25.03 µs [24.92–25.51] | **5.22 µs [5.18–5.27]** | 16.73 µs [16.68–16.83] | 2.68 µs [2.66–2.74] |

**`explain` is `stages` plus `describe`.** Most of it is planning, and most of that is `order`'s
`graphlib` (records 035 and 040).

**`describe` costs about 1 µs a stage, 1.88–1.95× the practical.** Its extra work per stage, read
from the code rather than measured part by part:
- **It builds a dict literal,** `{None: "", "hash": ", hash shuffle"}`, and calls its `get`.
- **It calls `Stage.__repr__`,** a Python method, through `{stage!r}`.
- **It feeds `join` generator expressions,** which cost more than list comprehensions for a few items.
- **It numbers the stages in a comprehension before the main loop,** rather than as it goes.

## Ideal on this host (estimates)

**At 1 ns a character and 20 ns a line:**
- 142 + 3 × 20 ≈ 0.20 µs for the reference job;
- 216 + 5 × 20 ≈ 0.32 µs for the five stages.

## Gap

| Plan | Measured `describe` | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Reference job, 3 stages | 3.22 µs | 0.20 µs | 16× | 1.71 µs | 1.88× |
| Two shuffles, 5 stages | 5.22 µs | 0.32 µs | 16× | 2.68 µs | 1.95× |

**No change.** A plan is printed once, by a person. Its microseconds matter only as a share of
`explain`, which planning dominates.
