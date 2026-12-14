# Explanation 002: how the project measures itself

**Commits explained:**
- `560ab66` "Add a benchmark harness with a seeded access log" (commit 4) added `bench/harness.py` and
  `tests/test_bench_harness.py`.
- `b628ba8` "Record host ceilings and the perf of input splits" (commit 5) added `bench/splits.py`,
  along with perf records 000 and 001.

Neither file has changed since.

## Why a harness

Every engine commit ends with a perf record that compares a measured time with two others. The
**ideal** comes from this machine's limits, such as how fast it copies memory. The **practical** time
comes from the cheapest Python code that does the same work. Those comparisons only mean something if
every run uses the same input and states the conditions it ran under. `bench/harness.py` provides
three things for that: a description of the machine's state, a reproducible input file, and repeated
timing.

## A concrete input, traced: `make_log(path, 100_000)`

1. `os.path.exists(path)` is false the first time, so it generates data. A second call with a file at
   least 100,000 bytes long returns at once. That is why the 256 MiB log is generated only once and
   then reused from `work/`.
2. `rng = random.Random(seed)` creates a **private** random number generator seeded with 7. The same
   seed always produces the same sequence. A private generator is unaffected by any other code that
   calls `random.random()`.
3. `paths` holds 300 strings: `/api/orders/0` … `/api/items/99`.
4. The loop builds 10,000 rows per batch. Each row is an f-string such as
   `2026-12-07T10:09:25Z,GET,/api/orders/37,503,1098\n`. `:02d` pads a number to two digits, and the
   status list repeats 200 three times, so 200 is the most common status.
5. `"".join(rows).encode()` turns the batch into one `bytes` object, and `f.write` returns the number of
   bytes written. One batch is about 480,000 bytes, already past 100,000, so the loop stops after one
   batch. The file holds *at least* `size` bytes, always whole rows.

`tests/test_bench_harness.py` generates two files with the same seed and checks that they are
identical, at least 100,000 bytes long, end with `\n` and have five comma-separated fields on every row.

## `machine_state()`

```python
with open("/proc/meminfo") as f:
    kib = {line.split(":")[0]: int(line.split()[1]) for line in f}
```

`/proc/meminfo` is a file that the kernel generates when it is read. Lines look like
`MemAvailable:    4171136 kB`. The dict comprehension maps each name to its number of KiB.
**MemAvailable** estimates how much memory can be used without swapping. **SwapTotal − SwapFree** is the
swap in use. This laptop has had about 17 GiB swapped out throughout, which every record reports.

`subprocess.run(["git", ...], capture_output=True, text=True)` runs git and returns its output as a
string. `git diff --quiet HEAD -- dagrun` exits with status 1 when `dagrun/` has uncommitted changes, so
the output warns when a measurement does not match any commit.

`len(os.sched_getaffinity(0))` counts the CPUs this process may run on. Under `taskset -c 2` it is 1,
which is why benchmark output says "1 CPUs" on a 12-thread machine.

## `bench(label, fn, reps, nbytes=0)`

```python
times = timeit.repeat(fn, setup="gc.enable()", repeat=reps, number=1)
```

`timeit.repeat` calls `fn` once per repetition (`number=1`) and returns the seconds each call took. By
default `timeit` turns off the garbage collector while timing. `setup="gc.enable()"` turns it back on,
because the engine allocates many objects and the collector runs in real use. The function prints the
median, min and max, and returns all times so the caller can derive per-line or per-task numbers.
The **median** is the headline because one disturbed run moves it less than it moves the mean.

## `bench/splits.py`: ceiling, floor and ours

- **`os_ceiling`** opens the file unbuffered (`buffering=0` gives a raw `FileIO`) and calls
  `readinto(buf)` with one reused 128 KiB `bytearray`. Each call is one `read` system call that copies
  page-cache data into the buffer, with no new objects. No reader can do less work, so this is close to
  the ideal: 23.7–24.6 ms for 256 MiB on the quiet host.
- **`python_floor`** is `for _ in f` over a `BufferedReader`. CPython builds one `bytes` object per line
  in C, so this is the cheapest way to get lines in Python: the practical time.
- **`ours`** splits the file into 4 ranges and reads every line of each, as 4 map tasks would.
- The main block counts lines with `iter(lambda: f.read(CHUNK), b"")`. Called with two arguments,
  `iter` calls the function until it returns the sentinel `b""`, here end of file. That gives the
  per-line figures.
- `fn()` runs once before timing. That loads the file into the page cache and warms up the
  interpreter's specialized bytecode, so all 7 timed calls measure the same thing.

## How to verify it yourself

```sh
python3 -m unittest tests.test_bench_harness -v
python3 -c "from bench.harness import machine_state; print(machine_state())"
taskset -c 2 python3 -m bench.splits
```

## How it fits the project

Every later benchmark (`bench/ipc.py`, `bench/workers.py`, `bench/scheduler.py`) uses `bench` and
`machine_state`. The C programs in `bench/` measure what Python cannot show, the kernel's own cost.
Record 007 shows why stating the machine state matters: stuck background processes had doubled many
timings, and the before-and-after comparisons survived only because each record compared runs from one session.

## A question to reason through

Suppose the warm-up call were removed and the 256 MiB file were not in the page cache. What would the
first timed call of `os_ceiling` measure, and how long would it take?

**Answer, to check after trying:** it would read from the NVMe drive rather than from RAM. At the
measured 2.17 GB/s, 268,842,039 bytes take about 124 ms, against about 24 ms from the page cache. One
cold call among 7 would not move the median much, but it would stretch the max. The warm-up call keeps
the spread honest.
