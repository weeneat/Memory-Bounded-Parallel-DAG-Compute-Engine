Let attempt s0t1a1 end with three small partitions. In d5a01e5 each
gets its own segment named dagrun-PID-s0t1a1-Q. Attempt 16 writes disk runs.

## W5-07

[083](083-shared-tail.md) supplies the bounded writer. run_stages enters
owned before opening the pool so exit reaps all writers before sweeping.
partial binds the coordinator prefix in the inherited handler. work defaults
to disk, checks the numeric attempt suffix after the last a, and appends
only the basename to keep directory separators out of shared memory.
run_task forwards that optional name only to the final spill.

ShuffleBuffer.spill starts with a 4 MiB allowance. When both a segment name
and space remain, call shared_run with a partition suffix. errno.ENOSPC means
tmpfs is full, so fall through to compression. Propagate other I/O errors.
Success expands the descriptor tuple and rounded size into the existing
three-field run entry, deducts the size and skips disk. Earlier spills and
a tail too large for the allowance use the original write_run branch.

discard now globs SHM with this coordinator pid and the exact attempt prefix.
This handles death during a write even when no descriptors arrived. The
retirement rule from 080 still protects readers. Sixteen fixed slots bound
one job. Concurrent coordinators share Linux tmpfs capacity.

Run `python3 -m unittest discover -s tests -p test_execute.py -v`.
Each reducer checks its parent pid's map prefix while processing a group.
All thirteen paths must see a segment and the parent must see none after
collect. What would go wrong if the pool closed after the final sweep?
