Suppose partition 1 writes B before partition 0 writes A.
1009e96 still produces A then B and never gathers either row into the coordinator.

## W5-08

The previous gather in 072 made output size a memory limit. Dataset.write
now imports run_stages locally to break the module cycle and accepts an
attempt log. The temporary directory beside the output keeps rename on one
filesystem. max gives local mode one partition. Pass write=True and the log
to a fresh plan. Mark only its last stage before forking.

csv moves into execute and the unused operator import leaves dag. run_task
checks the flag with a false default for standalone stages. The unique attempt
prefix from 077 gains -part, which 080 already knows how to remove. Exclusive
text creation rejects collisions. UTF-8 and newline="" preserve CSV quoting
and explicit LF. writerows pulls the fused iterator. Closing flushes before
the one-element path list goes back. Ordinary collection still returns rows.

The coordinator creates joined exclusively. For each winning part in task
order, open in binary mode. sendfile uses the two descriptors and advances
the source offset with None. Repeat up to 1 GiB per call because short copies
are legal. Zero means EOF. After close, replace the directory entry atomically.
This replaces the inode and its mode, and gives no power-loss guarantee.

Run `python3 -m unittest discover -s tests -p test_execute.py -v`. A local
class cannot be pickled, but its string contains a comma. Write it locally
and on workers, inject division by zero, and read all 9,000 quoted lines
from the preceding success. Why keep joined off the final path until close?
