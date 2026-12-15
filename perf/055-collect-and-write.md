# Perf record 055: `collect` and `write` on forked workers

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `Dataset.collect`, `write`, `ROWS` and `_row` at `45b62f0` "Run collect and write on forked workers", loaded from `work/code-45b62f0` |
| Commands | From the repository root:<br>- **The API,** twice: `CODE=work/code-45b62f0 taskset -c 2-5 python3 -u work/api_probe_45b62f0.py` (`work/api-probe-45b62f0.txt`).<br>- **Pickling `Row`s:** `CODE=work/code-45b62f0 taskset -c 3 python3 -u work/row_pickle_probe_45b62f0.py` (`work/row-pickle-probe-45b62f0.txt`).<br>- **Rebuilding `Row`s:** the snippet in `work/row-rebuild-probe.txt`, run under `taskset -c 3` |
| Ideal | Record 054's 4-core ideal for the reference job, and the same rates plus perf/000's socket and memcpy rates and 20 ns an object for collecting rows: estimates except perf/000's |
| Practical baseline | **Write:** `run_stages` at the same commit called directly, with its records written by the same `csv.writer`, and record 054's hand-written tasks. **Collect:** a `multiprocessing` fork pool of 4 whose tasks return each error row's fields as a plain tuple, made into `Row`s in the coordinator with `Row._make`. All results were checked equal first |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4; CPUs 2–5, four distinct cores; spills on ext4 under `work/` |
| State | 2026-12-15 07:09:44: load 0.28, package 69 °C, MemAvailable 1,959 MiB; 839 tasks, and `top` showed nothing busy. At 07:10:51: load 1.99, package 89 °C |
| Workload | **`work/access-64MiB-seed7.csv`,** 1,400,000 rows, on 4 workers with a 64 MiB budget. <br>- **Write:** the reference job, `sort_by` included, written as 300 lines, 5,770 bytes. <br>- **Collect:** the 399,678 error rows, as `Row`s, then as tuples with `.map(tuple)`, then as `Row`s with `workers=0`. <br>**Method:** `gc.collect()` before each run; 7 runs per case, interleaved; every result dropped before the next run |

## Results

**Medians of 7, from two runs of the probe:**

| Case | Run 1 | Run 2 |
| --- | --- | --- |
| **Write: `Dataset.write` (ours)** | **361.98 ms** [357.44–369.69] | **370.54 ms** [363.40–386.12] |
| Write: `run_stages` + `csv.writer` | 365.16 ms [358.74–367.81] | 374.24 ms [368.71–375.20] |
| **Collect: `Row`s, 4 workers (ours)** | **1,270.33 ms** [1,266.97–1,283.18] | **1,289.82 ms** [1,282.62–1,298.69] |
| Collect: tuples, 4 workers | 637.76 ms [631.41–639.38] | 648.79 ms [639.77–658.61] |
| Collect: `Row`s, this process | 782.08 ms [770.79–817.89] | 802.85 ms [774.71–828.63] |
| Collect: practical, 4 processes | 658.50 ms [647.34–661.50] | 649.55 ms [643.57–660.08] |

**`write` costs nothing measurable over `run_stages`.** Its temporary directory, the walk to find the
input and `csv.writer` for 300 lines are within the runs' spread.

**Collecting `Row`s is the problem.**
- On 4 workers it takes twice as long as collecting the same rows as tuples.
- It takes 1.6 times as long as collecting them in this process.
- It takes 1.93–1.99 times as long as the practical.

## Where collecting `Row`s goes

**`work/row_pickle_probe_45b62f0.py` takes 100,000 error rows, one worker's share:**

| Step | `Row`s | Plain tuples |
| --- | --- | --- |
| `pickle.dumps` of 100,000, in each worker | 215.33 ms [213.24–216.82] | 68.85 ms [68.41–69.31] |
| `pickle.loads` of 4 × 100,000, in the coordinator | 609.58 ms [582.22–612.10] | 174.35 ms [167.01–177.11] |
| Pickled size of 100,000 | 6,920,086 bytes | 6,119,922 bytes |

**Each `Row` costs a Python call on both sides.**
- **Pickling:** `__reduce__` is a lambda that builds `(_row, (columns, fields))`, called once per row.
- **Unpickling:** `_row` is called once per row. It hashes the 5-tuple of columns to find the class, then
  calls `_make`.
- **Together:** 146 ms more in each worker, in parallel, and 435 ms more in the coordinator, in series.
  That is 581 ms, against the 632–641 ms measured between `Row`s and tuples on 4 workers.

**The coordinator's unpickling is serial,** so 4 workers lose to one process, which pickles nothing.

**Rebuilding `Row`s from plain tuples is cheaper** (`work/row-rebuild-probe.txt`, 400,000 rows):

| Way | Time |
| --- | --- |
| `map(Row._make, tuples)` | 132.77 ms |
| `map(functools.partial(tuple.__new__, Row), tuples)` | 95.61 ms |
| `list(map(tuple, rows))`, the worker's side | 73.21 ms |

`tuple.__new__(Row, fields)` is what `_make` calls, without `_make`'s Python frame and length check.

## Ideal on this host (estimates)

**Write:** record 054's 4-core ideal for the reference job, 24.01 ms. Writing 5,770 bytes adds under 0.1 ms.

**Collect the 399,678 error rows, 63.52 ms.** The rows' own bytes are 48.18 a line (67,451,445 ÷
1,400,000), 19.26 MB in all.

| Part | Time | Source |
| --- | --- | --- |
| Reading, parsing and filtering 1,400,000 rows on 4 cores | 8.62 ms | record 054's rates: 3.81 ms to read, 4.81 ms to parse and filter |
| Serializing 19.26 MB, in parallel | 0.60 ms | perf/000's 7.98 GB/s memcpy, across 4 cores |
| Sending it to the coordinator | 3.92 ms | perf/000's 4.91 GB/s AF_UNIX transfer |
| Copying it into objects there | 2.41 ms | perf/000's memcpy |
| Making 6 objects a row, a tuple and 5 strings | 47.96 ms | 20 ns an object (estimate) |

## Gap

| Case | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Write | 361.98 / 370.54 ms | 24.01 ms | 15.1× / 15.4× | 365.16 / 374.24 ms, `run_stages` direct; record 054's 229.81–232.28 ms by hand | **0.99×** against `run_stages` |
| Collect `Row`s | 1,270.33 / 1,289.82 ms | 63.52 ms | 20.0× / 20.3× | 658.50 / 649.55 ms | **1.93× / 1.99×** |

## Decision

**Send a last stage's `Row`s as plain tuples.**
- **When:** a worker's records are all `Row`s of one class.
- **How:** it sends the class's columns and plain tuples. The coordinator rebuilds the rows with
  `functools.partial(tuple.__new__, Row)`.
- **In-process runs stay as they are,** since nothing is pickled there.

**Expected cost, from the steps above (an estimate):** close to the tuples' 638–649 ms, plus about 96 ms
of rebuilding in the coordinator and about 18 ms of `tuple()` in each worker, so about 750 ms.

**The coordinator's serial unpickling stays the floor** for any job that collects many records.
