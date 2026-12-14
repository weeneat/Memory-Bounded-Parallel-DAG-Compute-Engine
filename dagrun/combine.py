"""The map-side combiner: partial aggregates by key, spilled as sorted runs of (key, partial) pairs."""

import zlib

from dagrun.shuffle import write_run


def bound(pair):
    """At least a pair's marshalled length less PREFIX, if its partial is a float or an int below 2**60."""
    return len(pair[0]) + 18  # 5 bytes for the tuple, 5 for the key's header, 5 to 13 for the partial


class CombineBuffer:
    """A map task's partials by key, folded as pairs arrive by an associative and commutative fold, such
    as operator.add, min or max."""

    def __init__(self, prefix, partitions, fold):
        self.prefix, self.partitions, self.fold = prefix, partitions, fold
        self.entries, self.runs = {}, []  # runs: (partition, path, size), in spill order

    def extend(self, pairs):
        """Fold each (key, value) into its key's partial."""
        entries, fold = self.entries, self.fold
        for key, value in pairs:
            if key in entries:
                entries[key] = fold(entries[key], value)
                continue
            entries[key] = value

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
