Suppose worker A wrote maps 0 and 2, B wrote map 1, and A dies
inside reducer 0 while B reads reducer 1. In 4545d9d, W5-03, B can finish.
Only maps 0 and 2 must run again before a fresh reducer 0 can start.

[079](079-dependencies.md) records B's exact input attempts. The new retired
dictionary holds missing attempts and their stage and task. deaths starts at
zero. discard uses pathlib to match files by stage, task and attempt with a
trailing dash so a1 cannot delete a10. unlink removes the directory entry.

died first logs and removes any running attempt's partial files. Pool has
already reaped the writer (075). The loop excludes terminal records because
their complete frames now belong to the parent. list copies each dictionary
before deletions. Socket identity distinguishes generations even when Linux
reuses a descriptor number. Removing the slot makes the reverse walk see a
hole. Keeping its coordinates lets reclaim find the files later. After eight
deaths a ninth ends the job to bound repeated crashes.

reclaim collects parent IDs of all live readers. Dictionary keys minus that
set gives a safe snapshot to pop and unpack into discard. An open file would
survive unlink on Linux, but a lazy generator might still need to open it.

A broken pipe or reset during dispatch needs replacement here. Break to
recompute readiness against the changed inputs. A None attempt from answers
already has a replacement, so continue after bookkeeping. Reclaim once per
batch to account for simultaneous replies.

Run `python3 -m unittest discover -s tests -p test_lineage.py -v`. The new
mapper after reduction checks a temporary marker and creates it before
SIGKILLing itself. Two readers could both pass that check. The assertion
accepts either, compares sorted sums with the fault-free local fold and
requires exactly one surviving completion per map. Why would deleting every
descendant of a lost map waste work?
