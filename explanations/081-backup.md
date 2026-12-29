Let maps 1 and 2 finish in 10 and 12 ms while map 0 sleeps for a
second. Their median is 11 ms. An idle worker can race map 0 after 22 ms.

## 3ba65a8 · W5-04

[080](080-recovery.md) handles death. Here the worker is still alive.
statistics computes a median from durations keyed by stage. finish adds
end minus start only on success. deadlines builds active pairs, requires
a sample, exactly one live copy and available parents, then yields absolute
monotonic times. This also prevents a backup from opening a retired file.

records filters elapsed deadlines and chains them after ordinary tasks.
zip still limits dispatch to idle sockets. With all workers busy or no
deadline, timeout stays None. Otherwise min picks the nearest wakeup,
subtracting now converts it to seconds and max clamps past times to zero.
Pool.answers passes that option to select. Linux epoll returns an empty
batch on timeout, giving the loop a chance to dispatch a backup.

Process death notices first since Pool already replaced those sockets.
Boolean sorting puts False first and preserves order among other replies.
A missing socket means an earlier winner cancelled that reply. A successful
attempt publishes once and cancel scans a snapshot for its remaining twin.
os.kill sends signal.SIGKILL to interrupt even a blocked call. replace
reaps before discard removes that attempt's files. This deliberate shutdown
leaves acknowledged, immutable runs available. A crash still follows 080.

Run `python3 -m unittest discover -s tests -p test_lineage.py -v`.
Only value 0 tries mkdir. Linux creates that directory atomically, so only
the first caller sleeps and the backup handles FileExistsError. Both emit
unit counts. Check all 3,000 units, cancellation of attempt 0, one commit
and no loser prefix. Why must the timeout be recomputed after a reply?
