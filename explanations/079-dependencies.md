Give three input ranges to two workers and group their 3,000 rows by key.
Reduce attempt 3 sees map attempts (0, 1, 2), even if 1 finished first.

## e9cebe3 · W5-02

In [077](077-stages-through-run.md) a socket identified a worker only until
replacement. Store the pid at dispatch so finish can pop the five fields even
after replacement. done adds the winning attempt to each socket/result pair.
parents saves the input IDs as an immutable tuple in parent then partition
order. Every shuffle partition can depend on every map, including empty outputs.

ready begins at the sink. Reversing topological order visits consumers first.
An unknown size demands its inputs immediately. Otherwise any slot absent
from both done and busy needs them. Set update takes the union for shared
stages. The forward pass skips everything outside this set and still waits
for all parents. A running reader already has a particular input snapshot.

finish removes the active assignment exactly once, records stage index, task,
attempt, saved Linux pid, monotonic interval and outcome, then returns the three
IDs. A failed active task now has a row before the exception escapes. Success
stores the attempt alongside its value for future readers.

Run `python3 -m unittest discover -s tests -p test_lineage.py -v`.
Check the failure outcome and the first reducer's exact parent tuple. The new
test removes committed map 1 after all four results arrive. Nothing is ready.
Removing reducer 0 next makes exactly map 1 ready. A forward-only scan would
rerun it in both cases. What changes if that reducer is still reading?
