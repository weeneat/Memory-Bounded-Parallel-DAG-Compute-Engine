# Explanation 041: checking the budget against the cap

**Commit explained:** `1cf9f59` "Check the sort's budget against the worker cap" (commit 107).
- It moves `vm_size` from `tests/test_workers.py` into `dagrun/workers.py`.
- `external_sort` now refuses a budget that cannot fit under the cap.
- It adds one test to `tests/test_sort.py`.

## What it is for

**DESIGN.md, "Estimate buffer memory from a fixed budget":** "Fix the buffer budget in configuration and
check it at startup against the cap minus the worker's baseline."

**The cap is `RLIMIT_AS`, a limit on the whole address space** (explanation 021). A worker does not start
empty. `fork` gives it a copy of the coordinator's mappings: the interpreter, its modules and its heap.
They count against the cap from the first instruction.

**So a budget can be impossible before the job starts.** Suppose the coordinator maps 28 MiB and the cap
is 128 MiB. A 120 MiB budget would make the first large spill fail with `MemoryError` in every worker,
seconds or minutes in.

**The check turns that into an immediate `ValueError` that names the numbers,** before any file or
process exists.

## A concrete input, traced

`work/budget_trace_1cf9f59.py` (`work/budget-trace-1cf9f59.txt`) prints its own memory figures. It forks
a child to read the child's, then runs the job at the edge of what the check allows:

```
VmPeak:	   27472 kB
VmSize:	   27472 kB
VmHWM:	   16292 kB
VmRSS:	   16292 kB
/proc/self/statm: ['6868', '4073'] pages of 4,096 bytes: size, resident
vm_size() = 28,131,328 bytes; a 128 MiB cap leaves 106,086,400 bytes for the budget
a child forked now starts with 28,131,328 bytes mapped
budget 106,086,401: ValueError: budget 106,086,401 exceeds cap 134,217,728 less the 28,131,328 bytes mapped here; files ['input']
budget 106,086,400: ran; each worker's RLIMIT_AS: [134217728]; files ['input', 'out']
```

**Line by line:**
1. **`VmSize` is the address space: 27,472 kB.** The kernel's "kB" means KiB, so that is
   27,472 × 1,024 = 28,131,328 bytes. `statm` gives the same number in pages: 6,868 × 4,096.
2. **`VmRSS` is what is resident in RAM: 16,292 kB.** It is smaller, because much of the address space
   is mapped but never touched, such as unread parts of shared libraries.
3. **The cap leaves 134,217,728 − 28,131,328 = 106,086,400 bytes for the budget.**
4. **A child forked at that moment reports exactly 28,131,328 bytes.** `fork` copies the parent's
   mappings, so the child has the same address space. The pages themselves are shared,
   copy-on-write, until one side writes them.
5. **One byte over is refused.** The directory holds only `input`, so no output, spill directory or
   worker was made.
6. **Exactly the limit runs.** Each worker reports its `RLIMIT_AS` as 134,217,728, so the cap reached
   them.

## The code, line by line

### `dagrun/workers.py`

```python
def vm_size():
    """Return the bytes of address space this process has mapped: what RLIMIT_AS limits, and what a
    worker forked now starts with."""
    with open("/proc/self/status") as f:
        return next(int(line.split()[1]) * 1024 for line in f if line.startswith("VmSize:"))
```

**`/proc/self/status` is a text file that the kernel generates on each read.** `/proc/self` is the
process reading it. The line looks like `VmSize:\t   27472 kB`.

**Parsing it:**
- `split()` with no argument splits on any run of whitespace, tabs included. It gives
  `["VmSize:", "27472", "kB"]`.
- `[1]` is the number of KiB, and `* 1024` makes it bytes.

**`next(generator)` returns the first match and stops reading.** Record 026's `strace` shows one `read`
of 1,552 bytes; `VmSize` is the 19th line.

**The function moved here from the worker tests,** which used it to test the cap (explanation 021). It
now belongs to the engine, beside `start_worker`, which applies the cap. The tests import it.

**Why the status file and not `statm`?** Record 026 measured 15.82 µs against 2.82 µs for raw `statm`.
That is 13 µs once per job, 0.0007% of it. The status file names its field; `statm`'s first number
does not.

### `dagrun/sort.py`

```python
from dagrun.workers import vm_size
```

```python
    Each map task spills past 80% of budget bytes. A forked worker starts with this process's address
    space, so budget must fit in cap, the limit on each worker's, less that. ...
```

The docstring now states the rule a caller must satisfy.

```python
    if cap is not None and budget > cap - (mapped := vm_size()):  # checked before anything is made
        raise ValueError(f"budget {budget:,} exceeds cap {cap:,} less the {mapped:,} bytes mapped here")
```

**`and` short-circuits.** Without a cap there is nothing to check, and `vm_size` is not called.

**`(mapped := vm_size())` is an assignment expression,** the "walrus" (PEP 572, Python 3.8). It binds
`mapped` and yields the value within the condition. The message then reports the exact number the
comparison used, not a second reading that could differ.

**`ValueError` is Python's convention for an argument of the right type but an unacceptable value.**
Here it is the combination of `budget` and `cap` with this process's state.

**The check is the first statement.** It comes before `os.open(out, ...)`, so a refused job leaves no
empty output file behind. The trace's `files ['input']` shows it, and a test checks it.

## Necessary, not sufficient

**The check guarantees only that the budget fits beside the baseline.** A worker also needs memory for:
- the block it is reading;
- the sort's temporary memory;
- the slices it writes;
- during the reduce stage, one block from each run.

**DESIGN.md's answer is the 80% rule.** The buffer spills at 80% of the budget, leaving 20% for
everything else.

**Record 026 tested that answer.** It ran the job on the 256 MiB log at budgets up to the largest the
check allowed:
- **Every one ran under the 128 MiB cap.**
- **A worker's peak address space was its baseline plus 1.00–1.05 times its spill limit.**
- **At the largest budget, 99.2 MiB, workers peaked at 108.3–109.3 MiB.** That left 19 MiB under the
  cap.

**Record 026 also shows why the baseline is measured rather than assumed.** Its probe imported `json`,
`subprocess` and `timeit`, and mapped 30.2 MB. A lighter interpreter maps 28.0 MB. Limits computed
from the lighter one were refused in the heavier one.

## The tests, line by line

```python
from dagrun.workers import vm_size
...
def limit(task):  # the job's handler, reporting the worker's address-space cap in place of its peak RSS
    result, pid, _ = run(task)
    return result, pid, resource.getrlimit(resource.RLIMIT_AS)[0]
```

**A replacement for the job's handler.** It runs the task as `run` would, then reports the worker's
soft address-space limit where the peak RSS would go.

**Inside `limit`, `run` is the test module's own name for the original function,** bound by
`from dagrun.sort import ... run`. Patching `dagrun.sort.run` rebinds the name in `dagrun.sort` only.
So `limit` calls the original, not itself.

**The handler is never pickled.** `Pool(run, ...)` hands it to `fork`, and each worker inherits it.
Unlike `fail` in explanation 040, it does not need a name a worker can import.

```python
    def test_the_budget_must_fit_under_the_cap_less_what_the_coordinator_maps(self):
        out, cap = os.path.join(self.dir, "out"), vm_size() + (64 << 20)
        with self.assertRaisesRegex(ValueError, "exceeds cap"):
            external_sort(self.path, out, 3, budget=(64 << 20) + 1, cap=cap)
        self.assertEqual(os.listdir(self.dir), ["input"])  # refused before anything was made
```

**The cap leaves the test process 64 MiB of room, so a budget one byte larger is refused.**

**The test is independent of how much the test process maps.** That depends on which tests ran before;
measuring it is the point.

**Small drift is harmless.** If `vm_size()` grew between the test's reading and the job's, the room
would shrink and the budget would still be refused.

```python
        with mock.patch("dagrun.sort.run", limit):
            stats = external_sort(self.path, out, 3, budget=100_000, cap=cap)
        self.assertEqual(set(stats["peaks"].values()), {cap})  # and the workers ran under the cap
```

**A budget that fits runs, and every worker reports the cap as its limit.** This is the only test in
which `external_sort` gets a cap. A seeded bug that passed `None` to the pool failed here.

**`tests/test_workers.py` now imports `vm_size`.** Its capped-reader test still uses it to set a cap a
little above the process's size (explanation 022).

## Seeded bugs

| Bug | Caught by |
| --- | --- |
| Comparing the budget with the whole cap, ignoring what is mapped | the budget test: 64 MiB + 1 byte fits under 64 MiB + the mapping |
| The check moved after `os.open` | the budget test: `out` exists after the refusal |
| The cap not passed to the pool | the budget test: workers report no limit |
| The check skipped | the budget test |
| The spill limit, 80% of the budget, compared instead | the budget test |
| `vm_size` in KiB | the capped-reader test in `test_workers.py` |
| `vm_size` reading `VmRSS` | the capped-reader test |

**All seven are caught.** The first run of the fifth was reported as caught by the module `test_sort`
rather than by a test.
- **Cause:** the scratch mutation tool had kept the input's final newline as part of the last bug's
  replacement. That split a line of `dagrun/sort.py`, so the module did not import.
- **Fix:** the tool now strips that newline. Rerun, the bug failed the budget test.
- **Earlier runs were not affected.** Their last bug's extra newline fell between lines or inside
  brackets, where Python ignores it, and every one was reported by a test's name.

## How to verify it yourself

```sh
python3 -m unittest tests.test_sort tests.test_workers -v
python3 work/budget_trace_1cf9f59.py
python3 -u work/budget_probe_1cf9f59.py            # record 026: about a minute
EDGE=1 python3 -u work/budget_probe_1cf9f59.py     # the largest allowed budget, and one byte more
```

## How it fits the project

**Milestone 3 now has every piece:**
- runs and their end marker;
- the spill buffer;
- the merge;
- the tasks;
- the job;
- the startup check.

**What remains:** the milestone's check, a 2 GiB log sorted by four workers capped at 128 MiB and
compared with `gnusort`, and the combiner.

## A question to reason through

1. DESIGN.md records that a worker "forked after the coordinator had mapped a 256 MiB segment started
   at 289 MiB, above its cap, and could allocate nothing". If that coordinator called
   `external_sort(..., cap=128 << 20)`, what would happen, and why is that better than forking the
   workers?
2. The check compares the whole `budget`, not the 80% at which the buffer spills. What must fit in the
   other 20%? Use record 026's peaks to say how much of it the job used.
3. `vm_size` reads `VmSize`, not `VmRSS`. Which one does `RLIMIT_AS` limit? Give a budget that a check
   on `VmRSS` would wrongly accept, using the trace's numbers.
