# 85c2fda · End each run with a zero length

Delete the last four bytes from a completed run. What happens after its last record?

Chapter 092 · [Reading order](INDEX.md) · `85c2fdaabbeddd91e92ed812d41f6a027f12ac3e`  
Parent `327dd710669f2b7fd09e8a50cff2120c81737d9b` · [Explain the runs](091-327dd710669f.md)

## Follow the change

Reserve a zero compressed length as END. Even an empty run must contain the marker. Now a read returning zero to three bytes cannot be a complete header and raises EOFError. A full nonzero header still hands its payload to the original decoder.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 995 records the decision and the checks available at this point.

> **End each run with a zero length.**
> - `write_run` writes `END`, a zero length, after the last block. No block compresses to nothing, so
>   a zero length cannot be a block.
> - `read_run` stops at `END`, and raises `EOFError` if the file ends before it.
> - Before, a run cut exactly at a block boundary read as a shorter run, without an error.
>
> Decision: a marker, so that a run checks itself wherever it is read. Rejected:
> - passing each run's size to the reader, which every caller would have to carry and check;
> - a count of blocks in a header, which `write_run` would have to seek back and fill in.
>
> Verified: 47 tests pass. The truncation test now cuts four ways:
> - inside the marker;
> - at the marker;
> - inside the last block;
> - at an inner block boundary.
>
> All five seeded bugs are caught, among them a reader that checks only for a clean end.

## Boundary to check

Try cutting immediately before the marker as well as inside a block. Valid looking blocks no longer suffice. An inserted zero header can still masquerade as an early end, so this detects truncation without authenticating the file.

There is no new performance record in this commit.

## Where to read the diff

- `dagrun/shuffle.py` — Execution path · `write_run` (19–27), `read_run` (30–37). Child lines 4–5, 15, 26, 33–35 · parent lines 4–5, 31.
- `tests/test_shuffle.py` — Regression cases · `test_a_run_is_never_overwritten_and_no_records_make_an_empty_one` (32–36), `test_a_run_cut_anywhere_raises_rather_than_ending_early` (38–48). Child lines 8, 33, 38–48 · parent lines 8, 33, 38–42.
- `PROGRESS.md` — Decision and evidence for entry 92 at line 995. Child lines 995–1011.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Child lines 106.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv '85c2fdaabbeddd91e92ed812d41f6a027f12ac3e:dagrun/shuffle.py' | nl -ba | sed -n '31,37p'
```

~~~~text
  31      """Yield the records of the run at path in order, decompressing one block at a time."""
  32      with open(path, "rb") as f:
  33          while (header := f.read(LENGTH.size)) != END:
  34              if len(header) < LENGTH.size:
  35                  raise EOFError(f"the run {path} ends without its end marker")
  36              (length,) = LENGTH.unpack(header)
  37              yield from marshal.loads(zlib.decompress(f.read(length)))
~~~~

## What would catch a regression?

`tests/test_shuffle.py` lines 42–48

Truncation inside compressed bytes and truncation between complete blocks reach different checks. Consuming the iterator forces both kinds of failure to surface.

```python
cases = {"in the end marker": (size - 1, EOFError), "at the end marker": (size - 4, EOFError),
        "in the last block": (size - 5, zlib.error), "at the first block's end": (first, EOFError)}
for where, (length, error) in cases.items():
    with self.subTest(where):
        os.truncate(self.path, length)
        with self.assertRaises(error):
            list(read_run(self.path))
```

## Hindsight

Detecting the end of one run is only the storage primitive. [Chapter 95](095-d0982fbc1c55.md) decides when a growing set of records has to become a run in the first place.

For a line-by-line example, see [walkthrough 036](../../explanations/036-end-marker.md) in the original series.

**Next in the history** · [Record the end marker's cost](093-241bd8d1d1d8.md).

## Predict and transfer

1. Delete the last four bytes from a completed run. What happens after its last record?
2. How many bytes should an empty run occupy?

### Answer key

1. The old reader accepted an ordinary end of file. Now it expects an explicit zero length and raises `EOFError` when the next header is missing.
2. Four. Its terminator distinguishes a successful empty write from a worker dying after creating the file.

<!-- project-explain: 85c2fdaabbeddd91e92ed812d41f6a027f12ac3e -->
