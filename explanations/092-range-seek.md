With last keys [0, 1, 2, 2], a lower bound of 2 needs the
third block, including any tail of key 1 there. 5712f52 skips blocks one and two.

## W6-06

[050](../perf/050-range-reader.md) measured repeated prefix reads. A
keyword-only flag leaves ordinary runs compatible. write_run builds an
index list. Before each indexed block record its final pair's key and the
current file position of its length header. After END append the marshalled
list and its four-byte size. tell counts this trailer too. Sequential readers
still stop at END.

seek_range uses offsets relative to SEEK_END twice. Read and unpack the
single length, step back by trailer plus length word, decode the index
and bisect_left over KEY. Searching for the first maximum at least low
keeps every tie. An insertion point past the list means no records.
Otherwise seek to that header and return true.

read_run takes an optional lower bound. Only .range disk files seek.
A false result ends that generator. ShuffleBuffer uses the sample stride
to name and index these files and records the returned byte count.
range_of passes low into each reader before the stable heap merge.
dropwhile still filters the first partial block precisely.

Run `python3 -m unittest discover -s tests -p test_shuffle.py -v`.
The test writes 12,000 pairs in a temporary file, corrupts the first
compressed block after its header and still retrieves all 4,000 twos and
nothing above them. Why would bisect_right lose some twos?
