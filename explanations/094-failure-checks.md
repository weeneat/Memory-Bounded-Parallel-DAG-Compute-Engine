Suppose attempt 7 wins a race originally assigned to attempt 2.
e103c31 expects files named for 7. A stale file named for 2 now fails the test.

## W6-08

Keep the Run object as well as comparing its output with run_local. Build
winner prefixes from the first three log fields and outcome, ignoring the
variable middle. The first two stages should have three and four winners,
and the disk prefix set must match exactly. Use each committed source
attempt in slot order when checking every child in parents. A cancelled
copy in the death test no longer counts as a successful map.

The sleeping attempt now creates an exclusive dummy partial and closes it
before sleeping. Its absence after the race demonstrates actual deletion,
even when the worker has yet to fill a real buffer.

[093](093-peer-failure.md) rejects an empty worker pool. Exercise that
guard through negative workers and check the message. The final test maps
a function that always exits its own worker directly with Linux status 3.
Expect the ninth death to exhaust the retry allowance, propagate the reason
and leave no running tasks. The fixture watchdog bounds waits and addCleanup
reaps the replacement processes and removes the directory.

Run `python3 -m unittest discover -s tests -p test_lineage.py -v`.
Why should a cancelled backup be absent from the winner set even if it
finished writing before its reply reached the coordinator?
