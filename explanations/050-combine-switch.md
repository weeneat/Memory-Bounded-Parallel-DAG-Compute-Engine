# Explanation 050: switching the combiner off

**Commit explained:** `f1c7d20` "Let the aggregate job run without its combiner" (commit 128).
- **`dagrun/aggregate.py`:** `combine`, a keyword argument that chooses the map task's buffer.
- **`tests/test_aggregate.py`:** runs every op both ways, and adds one test.

## Why it exists

**Milestone 3's check asks for each measurement "with and without the combiner."**
- `PairBuffer` (explanation 049) is the "without".
- This commit lets the same job, `aggregate`, use it.

## A concrete input, traced

**Counting rows per path in the 64 MiB log (1,400,000 rows) on four workers, both ways**
(`work/switch-trace-f1c7d20.txt`; the host had 1.4 GB free while calibre ran, so the times are rough):

```
combine=True:  0.14 s, 16 runs, 7,064 bytes spilled, peaks [13.6, 13.8, 14.2, 14.4] MiB
combine=False: 0.68 s, 32 runs, 377,737 bytes spilled, peaks [51.4, 51.7, 51.8, 52.9] MiB
same output: True
```

**With the combiner:**
- each map task folds its 350,000 rows into at most 300 entries;
- it spills once, at its end, one run per partition: 4 × 4 = 16 runs.

**Without it:**
- each map task holds `(path, 1)` pairs at about 174 bytes each, counting the 14-byte key;
- 350,000 pairs would cost 61 MB, past the 64 MiB budget's 80% limit of 51.2 MiB;
- so each task spills once in the middle and once at its end: 2 × 4 × 4 = 32 runs.

**The runs differ by a factor of 53 in bytes (377,737 ÷ 7,064).**
- The pair runs are long stretches of identical `(path, 1)` pairs, which zlib squeezes hard. Even so,
  they come to 53 times the combiner's 300 partials per task.
- The worker peaks differ by 38 MiB: a buffer full of pairs against one of 300 entries.

**The two outputs are byte for byte the same.** The reduce folds a key's ones into the same count
whether they arrive as one partial or as 4,665 pairs.

## The code, line by line

```python
def map_task(path, start, end, prefix, budget, *, partitions, fold, key, value, combine):
    ...
    buffer = (CombineBuffer(prefix, budget, partitions, fold) if combine
              else PairBuffer(prefix, budget, partitions))
```

**A conditional expression picks the buffer.**
- The rest of the task is unchanged, because both buffers take the same `extend` and `spill` calls
  and keep `runs` the same way.
- `PairBuffer` takes no fold: it never folds.

**The parentheses let the expression span two lines.** One line would pass the 109-character width.

```python
def aggregate(path, out, workers, key, op, value=None, *, combine=True, budget=64 << 20, cap=None,
              spill_dir=None):
    ...
    maps = functools.partial(map_task, partitions=workers, fold=FOLDS[op], key=key, value=value,
                             combine=combine)
```

**`combine` defaults to `True`,** since a fold that can be combined should be.

**It is keyword-only, after `*`.** A call must say `combine=False`, which reads as what it means.

**The partial carries it to every map task.**

**The reduce is not told: `fold_runs` folds whatever runs it gets.**
- From the combiner, each run holds a key at most once.
- From the pairs, a run holds every pair of that key in its spill.

## The tests

**`test_each_op_folds_a_field_by_key_as_one_pass_over_the_rows_would`** now loops over
`itertools.product(FOLDS.items(), (True, False))`, eight jobs.
- **Each output must equal the plain loop's dict,** in hash-partition order.
- **The input's keys cycle,** so both buffers spill more than twice per map task.
- **Afterwards only the input and the eight outputs may remain.**

**`test_a_budget_that_holds_every_key_spills_once_with_the_combiner_and_more_without`** uses a budget
of 80,000 bytes, with a limit of 64,000:
- **300 keys at about 184 bytes each make 55,200, so the combiner fits them all.** It spills only at
  each task's end: `3 × 3 = 9` runs.
- **1,000 pairs at about 174 bytes each make 174,000, so the pair buffer spills twice in the
  middle:** 27 runs.
- **The first test could not tell the buffers apart.** With cycling keys, a 200-key combiner and a
  211-pair buffer write nearly the same runs. So the seeded bugs that inverted or ignored the switch
  passed it.
- **This test catches both.**

## How to verify it yourself

```sh
python3 -m unittest tests.test_aggregate -v
python3 -c "
from dagrun.aggregate import aggregate
for c in (True, False):
    s = aggregate('work/access-64MiB-seed7.csv', f'work/c{c}.csv', 4, 2, 'count', combine=c)
    print(c, s['runs'], s['spilled'])"
cmp work/cTrue.csv work/cFalse.csv && rm work/cTrue.csv work/cFalse.csv
```

## How it fits the project

**Next is `bench/aggregate.py`, milestone 3's last measurement:**
- count the 2 GiB log's rows per path both ways, on four workers capped at 128 MiB;
- compare each result with `awk | gnusort | uniq -c`;
- record time, peak RSS per worker, runs and spilled bytes.

## Questions to reason through

1. The pair runs compressed to 377,737 bytes, though they hold 1,400,000 pairs. Why does zlib do so
   well on them, and would a SUM of the ms field compress as well?
2. Without the combiner, each map task spilled once in the middle. Name the smallest budget at which it
   would not have spilled before its end, and what each worker's peak would then be.
3. `combine` is a job option, not chosen by the engine. In milestone 4, when could the planner turn it
   on by itself, and when must it stay off?
