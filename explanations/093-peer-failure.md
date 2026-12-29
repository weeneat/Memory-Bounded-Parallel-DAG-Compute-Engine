A mapper creates a directory on row 0 and sleeps 150 ms. Its
backup sees FileExistsError. In 9a719b5 the original still returns all 3,000 keys.

## W6-07

[081](081-backup.md) launched the race. no_backup starts empty.
deadlines skips marked pairs because the original deadline is already
past and would otherwise trigger another failing copy on every pass.

records rejects an empty pool before it can spin forever. The former loop
moves into schedule. Returning inside try still runs finally. Snapshot
active assignments, cancel each pair and reclaim unpinned retired files.
A second cancellation of the same pair finds nothing. Check membership
before signalling because Pool.answers can already have reaped a dead
worker in a batch. A reused Linux pid could refer to another process.

On an unsuccessful reply finish logs the error and returns the coordinates.
discard drops that prefix. any checks the remaining assignments' first
two fields. A matching sibling keeps the task alive with no further
speculation. Otherwise propagate the original traceback as TaskFailed.
A None attempt already took the earlier worker death branch.

Run `python3 -m unittest discover -s tests -p test_lineage.py -v`.
The first new test forces a mkdir collision, verifies the length and
requires one failure followed by one commit. The other raises on row
zero while the other worker sleeps per row. Expect the original error,
an empty active map and both outcomes. Before the fix the first test
raised and the second retained a socket. Why record the failed attempt
even when the job ultimately succeeds?
