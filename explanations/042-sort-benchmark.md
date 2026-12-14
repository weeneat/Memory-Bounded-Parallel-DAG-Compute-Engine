# Explanation 042: benchmarking the sort against GNU sort

**Commit explained:** `f657291` "Benchmark milestone 3's sort against GNU sort" (commit 110). It adds
`bench/sort.py`, 49 lines.

## What it is for

**Milestone 3's check is a measurement:** "Sort a 1–2 GiB file with four workers capped at 128 MiB. The
output equals `LC_ALL=C gnusort` byte for byte. Record peak RSS per worker, run count and spilled
bytes."

**Milestone 6 wants `./bench.sh` to run "the 2 GiB sort" from a clean checkout.** So the check lives in
`bench/`, next to the word-count benchmark (explanation 012), not in a scratch probe under `work/`.

**Record 027 is its first run:** 25.26–25.42 s for 2 GiB, byte-identical to GNU sort every time.

## A concrete input, traced

`python3 -m bench.sort 64` sorts a 64 MiB log three times:

```
commit 9ab04cf; cpython 3.14.4; 4 CPUs; MemAvailable 5421 MiB; swap used 1741 MiB
input work/access-64MiB-seed7.csv: 67,451,445 bytes
gnusort          0.39 s; peak RSS 194.4 MiB
external_sort    0.58 s; 16 runs, 14,721,816 bytes spilled; peak RSS per worker 47.6, 48.0, 48.2, 48.4 MiB; same bytes as gnusort: True
gnusort          0.39 s; peak RSS 194.2 MiB
external_sort    0.57 s; 16 runs, 14,721,816 bytes spilled; peak RSS per worker 47.5, 47.8, 48.0, 48.3 MiB; same bytes as gnusort: True
...
```

**Each round does four things:**
1. **GNU sort writes `work/sort-bench.out`.** `digest` hashes it and deletes it.
2. **`external_sort` writes the same name.** Its `O_EXCL` would refuse the name if GNU sort's file
   were still there.
3. **Its digest is compared with GNU sort's.**
4. **The line reports time, runs, spilled bytes and each worker's peak.**

**This log is 64 MiB, so each map task is about 16 MiB.** That is under one spill limit of 51.2 MiB, so
each task spills once, into four ranges: 4 × 4 = 16 runs.

**The workers peak at 48 MiB rather than 66 MiB.** Each buffer holds only its task's 350,000 lines,
about 36 MB by the buffer's charge, before `finish`.

## The code, line by line

```python
GNU = ["gnusort", "-S", "256M", "-T", "work", "--parallel=4"]  # about the memory of the four workers
```

**The fair comparison is GNU sort under a similar memory limit.** The four workers' budgets total
256 MiB.
- **`-S 256M` sets GNU sort's main buffer.** Its peak RSS was 257.9 MiB in record 027.
- **`-T work` puts its temporary runs on ext4.** Its default is `$TMPDIR` or `/tmp`, which is RAM here.
  A trace shows them, named like ours with random suffixes and created exclusively:

  ```
  openat(AT_FDCWD, "work/sortPn6Gn3", O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC, 0600) = 4
  ```
- **`--parallel=4` matches the four workers.**

**`LC_ALL=C` is set in the child's environment.** In the C locale, lines compare as raw bytes, as
Python's `bytes` do. In a UTF-8 locale, GNU sort would order by collation rules, and the outputs would
differ.

```python
def digest(path):
    """Return the SHA-256 of the file at path and delete it, so that no two outputs crowd the page cache."""
    with open(path, "rb") as f:
        h = hashlib.file_digest(f, "sha256")
    os.unlink(path)
    return h.hexdigest()
```

**`hashlib.file_digest` (Python 3.11) hashes a binary file object.** It reads into a reused buffer of
262,144 bytes, as `strace` shows:

```
openat(AT_FDCWD, "work/trace-b.out", O_RDONLY|O_CLOEXEC) = 3
read(3, "2026-12-07T10:09:25Z,GET,/api/or"..., 262144) = 262144
...
unlink("work/trace-b.out")      = 0
```

**Why hash and delete instead of keeping GNU sort's output to `cmp` against?** At 2 GiB the input, our
output and a kept reference would be three 2.15 GB files, 6.4 GB, against 5.4 GiB of free memory.
- The page cache would evict the input between rounds, and every round would read it from the NVMe
  again.
- With digests, at most two of the three exist at once.

**SHA-256 is also what DESIGN.md's crash test compares.** It costs about 4 s per 2 GiB output at
0.54 GiB/s, outside the timed region.

```python
def gnusort(path, out):
    """Sort path into out with GNU sort in the C locale; return its seconds and its peak RSS in bytes."""
    t = time.perf_counter()
    child = subprocess.Popen([*GNU, "-o", out, path], env=dict(os.environ, LC_ALL="C"))
    _, status, usage = os.wait4(child.pid, 0)  # wait4, unlike wait, reports this child's own usage
    child.returncode = os.waitstatus_to_exitcode(status)
    assert child.returncode == 0, f"gnusort exited with {child.returncode}"
    return time.perf_counter() - t, usage.ru_maxrss * 1024
```

**`os.wait4(pid, 0)` waits for that child and returns its exit status and its own resource usage.**
`resource.getrusage(RUSAGE_CHILDREN)` instead sums or maximizes over every child reaped so far. The
trace (`work/bench-sort-trace-f657291.txt`) shows the difference:

```
gnusort via wait4: 0.410 s, its own peak RSS 194.1 MiB
after a 300 MiB child: `true` via wait4 reports 21.9 MiB; getrusage(RUSAGE_CHILDREN) reports 309.9 MiB, the largest child so far
```

`bench.sort` reaps the job's workers as well, so `RUSAGE_CHILDREN` would mix them with GNU sort.

**Why does even `true` report 21.9 MiB?** Linux carries a process's high-water RSS across `exec`.
- `subprocess` starts a child by `vfork` or `fork`, which runs in this Python process's memory until
  it calls `exec`.
- The kernel keeps that memory's high-water mark when the new program replaces it.
- So the floor of any child's `ru_maxrss` is the parent's RSS, about 22 MiB here. GNU sort's 257.9 MiB
  is far above it, so it is GNU sort's own.

**`os.waitstatus_to_exitcode` turns the raw status into an exit code.** A signal becomes its negative.

**Setting `child.returncode` tells `Popen` the child is reaped.** Otherwise its destructor would warn
that the process is "still running", and a later poll could reap a recycled pid.

**`env=dict(os.environ, LC_ALL="C")` copies the environment with one variable changed.**

```python
if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 2048
    path, out = f"work/access-{size}MiB-seed7.csv", "work/sort-bench.out"
    make_log(path, size * MiB)
    print(f"{machine_state()}\ninput {path}: {os.path.getsize(path):,} bytes")
```

**The size in MiB names the file,** so the 64 MiB smoke test and the 2 GiB check do not collide.

**`make_log` returns at once if the file is already long enough** (explanation 002).
- The same seed gives the same rows, so the 2 GiB log starts with the 256 MiB log's bytes. `cmp`
  confirmed it in record 027.
- Writing 2 GiB took 83 s.

**`machine_state` prints the commit, interpreter, CPUs and free memory.** That is what a perf record
must name.

```python
    for rep in range(3):
        seconds, rss = gnusort(path, out)
        reference = digest(out)
        print(f"gnusort        {seconds:6.2f} s; peak RSS {rss / MiB:.1f} MiB", flush=True)
        t = time.perf_counter()
        stats = external_sort(path, out, 4, budget=64 * MiB, cap=128 * MiB)
        seconds, same = time.perf_counter() - t, digest(out) == reference
```

**GNU sort and the job alternate, so heat affects both alike.** Record 027 saw GNU sort slow from 22.7
to 26.5 s as the package reached 86 °C.

**The reference is recomputed every round.** A wrong GNU sort run would show up as a changed digest,
not silently become the standard.

**`flush=True` sends each line now,** so `tee` shows progress during a three-minute run.

**The timed region is `external_sort` alone.** The digest runs after `seconds` is taken.

```python
        peaks = ", ".join(f"{peak / MiB:.1f}" for peak in sorted(stats["peaks"].values()))
        print(f"external_sort  {seconds:6.2f} s; {stats['runs']} runs, {stats['spilled']:,} bytes spilled; "
              f"peak RSS per worker {peaks} MiB; same bytes as gnusort: {same}", flush=True)
        assert same, "external_sort's output differs from gnusort's"
```

**The counters are the check's:** runs, spilled bytes, and peak RSS per worker in MiB.

**The `assert` stops the benchmark if the bytes ever differ.** A wrong sort's speed means nothing.

## How to verify it yourself

```sh
taskset -c 2-5 python3 -u -m bench.sort 64      # seconds
taskset -c 2-5 python3 -u -m bench.sort         # record 027: 83 s for the log once, then about 3 minutes
ls work/sort-bench.out work/dagrun-spill-* work/sort??????   # nothing should be left
```

## How it fits the project

**Record 027 ran this script for the check.**
- **The sort half of milestone 3's check passes:** 25.3 s, the same bytes as GNU sort, and workers at
  66–67 MiB however large the input.
- **The other half needs a combiner:** "with and without the combiner".

**Next comes the combiner for SUM, COUNT, MIN and MAX,** and an aggregate job. DESIGN.md checks the
aggregate against `awk | gnusort | uniq -c`.

## A question to reason through

1. Suppose `digest` did not delete the file, and `bench.sort` kept GNU sort's output as the reference.
   At 2 GiB, which file would the page cache evict first, and how would that change the job's
   measured time?
2. Why does `-T work` matter for a fair comparison? What would GNU sort's temporary files cost the
   machine if they went to `/tmp` here?
3. `wait4` reports `ru_maxrss` for a child that `exec`ed. Using the trace, explain why the smallest
   value it can report is about 22 MiB in this process, and when that would make a reported peak
   misleading.
