Split 9,000 rows with thirteen paths across two workers. Each emits
thirteen partials. Reducers write thirteen totals altogether.

## f751523 · W6-01

[082](082-partials.md) explains why the maps produce 26 records. ShuffleBuffer
starts count at zero and adds each batch length once before charging it.
run_task accepts an optional dictionary. None makes a private one. Initialize
shared, runs and spilled to zero. On CSV output bind writerow once. enumerate
starts at one and leaves count zero for empty input. For collected lists
take len before packing. For shuffles take buffer.count and distinguish tuple
descriptors from filenames, summing rounded shared bytes separately from
disk counts and compressed bytes.

collections.namedtuple makes Report picklable by name. work passes an
empty dict into run_task, finishes optional Row packing and wraps the value
only for the shared pool. resource supplies Linux ru_maxrss in KiB, converted
to bytes, and the actual soft RLIMIT_AS. Peak is cumulative per process.
Standalone tasks still return their plain value.

Run recognizes Report, unpacks it and passes metrics to finish. A custom
worker or missing reply gets an empty dict. The log inserts that dictionary
before outcome so negative indexing still works. The timing test ignores
both trailing fields with star unpacking.

Run `python3 -m unittest discover -s tests -p test_execute.py -v`.
Pass a list to write, select committed maps, verify the 26 partials, nonzero
shared bytes and zero runs, then sum only committed terminal records. Why
would adding each attempt's peak overestimate the job's memory?
