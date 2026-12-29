Take 2,000 sorted (i, 100 bytes) pairs. A 64 KiB allowance runs out
after the first block. With 512 KiB the same name succeeds and all pairs return.

## 7519c6d · W5-06

[080](080-recovery.md) relied on immutable runs. Here BlockWriter creates an
exclusive segment. keep starts false so even an exception enters cleanup.
Start at zero, try at most 1,024 entries and bind their version-2 marshal
bytes with :=. If those exceed BLOCK, halve the slice with integer division.
A singleton that cannot fit requests disk. So does any end beyond allowance.

put writes at a page-aligned offset and rounds the next offset up. Advance to
the first unwritten pair. Only after the last put mark success and return an
immutable descriptor tuple plus rounded occupancy. finally closes the file
descriptor on every exit. os.unlink removes failed segments from SHM.

The read_run generator distinguishes tuples from disk paths. Each read_block
maps and decodes one window. yield from flattens its records and return stops
before the regular file branch. Existing heap merges can mix both kinds.

Run `python3 -m unittest discover -s tests -p test_shuffle.py -v`. The test
imports ownership and block helpers locally, builds the pairs, enters owned
for cleanup and checks that failure leaves the name free. On retry it checks
multiple blocks' worth of space, each length and the complete sequence.
Why charge the aligned offset even though no padding bytes were serialized?
