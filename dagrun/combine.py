"""The map side of a keyed fold: pairs held as partials by key, or unfolded, spilled as sorted runs."""

import functools
import heapq
import itertools
import operator
import zlib

from dagrun.shuffle import read_run, write_run

# What a held entry costs beyond its key's length, measured at 148-168 bytes for 0.1-2 million keys: its
# dict slot, the key's object header, a float or an int below 2**60, and 28-36 bytes while it spills
ENTRY = 170
# What a held unfolded pair costs beyond its key's length, measured at 125-157 bytes for 0.1-1 million
# pairs: its tuple, the key's object header, an int partial, its list slot and 8 bytes while it spills
PAIR = 160


def bound(pair):
    """At least a pair's marshalled length less PREFIX, if its partial is a float or an int below 2**60."""
    return len(pair[0]) + 18  # 5 bytes for the tuple, 5 for the key's header, 5 to 13 for the partial


class CombineBuffer:
    """A map task's partials by key, folded as pairs arrive by an associative and commutative fold, such
    as operator.add, min or max, and spilled before they pass 80% of budget bytes."""

    def __init__(self, prefix, budget, partitions, fold):
        self.prefix, self.limit, self.partitions, self.fold = prefix, budget * 4 // 5, partitions, fold
        self.entries, self.held, self.runs = {}, 0, []  # runs: (partition, path, size), in spill order

    def extend(self, pairs):
        """Fold each (key, value) into its partial, first spilling if a new key would pass the limit."""
        entries, fold = self.entries, self.fold
        for key, value in pairs:
            if key in entries:  # a fold replaces a partial, so it charges nothing
                entries[key] = fold(entries[key], value)
                continue
            if self.held + len(key) + ENTRY > self.limit and entries:
                self.spill()  # it clears entries in place, so the local name still holds the buffer
            entries[key] = value
            self.held += len(key) + ENTRY

    def spill(self):
        """Write the partials, sorted by key, as one run per hash partition, and drop them. A map task
        calls it once more at its end; with nothing held, it writes nothing."""
        entries, parts = self.entries, [[] for _ in range(self.partitions)]
        for key in entries:  # crc32, unlike hash(), is the same in every process; a key costs 8 bytes here
            parts[zlib.crc32(key) % self.partitions].append(key)
        for partition, keys in enumerate(parts):
            if keys:  # one partition's pairs exist at a time
                keys.sort()
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, [(k, entries[k]) for k in keys], bound)))
        entries.clear()
        self.held = 0


class PairBuffer:
    """A map task's (key, value) pairs, held as they come, unfolded, as a job without a combiner holds
    them, and spilled like a CombineBuffer's partials, equal keys in the order they came."""

    def __init__(self, prefix, budget, partitions):
        self.prefix, self.limit, self.partitions = prefix, budget * 4 // 5, partitions
        self.pairs, self.held, self.runs = [], 0, []  # runs: (partition, path, size), in spill order

    def extend(self, pairs):
        """Hold each pair, first spilling if it would take the charge past the limit."""
        for pair in pairs:
            if self.held + len(pair[0]) + PAIR > self.limit and self.pairs:
                self.spill()
            self.pairs.append(pair)
            self.held += len(pair[0]) + PAIR

    def spill(self):
        """Write the pairs as one run per hash partition, sorted by key, and drop them."""
        parts = [[] for _ in range(self.partitions)]
        for pair in self.pairs:
            parts[zlib.crc32(pair[0]) % self.partitions].append(pair)
        self.pairs.clear()
        for partition, pairs in enumerate(parts):
            if pairs:
                pairs.sort(key=operator.itemgetter(0))  # stable: equal keys keep the order they came in
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, pairs, bound)))
        self.held = 0


def fold_runs(paths, fold):
    """Yield (key, partial) for each key of the sorted runs at paths, in key order. A key's partials fold
    in the order of paths, so the same runs give the same result, even for a float sum."""
    first = operator.itemgetter(0)
    merged = heapq.merge(*map(read_run, paths), key=first)  # equal keys come from earlier runs first
    for key, group in itertools.groupby(merged, first):
        yield key, functools.reduce(fold, map(operator.itemgetter(1), group))
