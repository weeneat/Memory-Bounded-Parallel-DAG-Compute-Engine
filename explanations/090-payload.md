Read abc then def on separate lines with a five-byte target.
b7acfa2 returns [b'abc', b'de']. The line separators take no payload space.

## W6-04

The IPC comparison in 019 read 100 MiB before splitting. payload opens in
binary mode and reads an extra tenth plus 1,024 bytes for separators.
Sum the byte lengths and subtract the request. Negative means short input.
Pop whole trailing rows while the excess covers them, including a possible
empty final row. If excess remains, trim just that suffix. Skipping a zero
slice avoids [:-0], which would empty the last row.

load requests exactly 100 MiB. Compute an expected count once before the
clock. For each repetition of both methods compare the first two returned
fields with scaled count and size. Raise before printing any invalid rate.
This verifies counts and producer payload size, not every received byte.

For sort, shutil.which prefers gnusort and otherwise uses sort on systems
where that is GNU. digest initializes SHA-256, reads one MiB until empty
and updates the same object to avoid the newer file_digest API. Both sort
and aggregate read an optional second positional repetition count, keeping
three by default.

Run `python3 -m unittest discover -s tests -p test_bench_transfer.py -v`.
NamedTemporaryFile cleans up automatically. Flush before reopening by name.
Check a fragment, exact fit and insufficient input. Why time after loading?
