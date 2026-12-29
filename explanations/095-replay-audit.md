Kill the worker running partition 2 and kill its replacement on
the same task. e97fc5c requires exactly two repeats, even though the set of
repeated tasks has only one element.

## W6-09

[089](089-scaling.md) compared sets. Now collect the pid of each killed
attempt. Check distinct cardinality and identities against the targets.
Sort a list of the victims' non-cancelled stage/task pairs. This preserves
multiplicity for their lost outputs as well as unfinished attempts. Allow
zero victims in clean trials and two in fault trials. Compare the sorted
replays directly. This rule assumes map deaths before the next stage.

Reject too few available CPUs before pinning. Call check on every trial
so a missing cap is detected even without faults. Require two targets when
the seed requests injection. Read clean wall time from four.json to compute
fractional overhead. The time module's monotonic clock now measures the
direct comparison independently after the capped workers have exited.

Run `python3 -m unittest discover -s tests -p test_scaling.py -v`.
A local factory creates the eight fields of a log event, assigning pid
as the test attempt number and a real cap. Two deaths and one success
must return two identical pairs. A substituted pid, surplus success and
unlimited worker each trigger their own error. Why exclude cancellations
from both sides of this comparison?
