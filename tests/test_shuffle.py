import ast
import itertools
import operator
import os
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
import zlib

from dagrun.shm import BLOCK
from dagrun.dag import group_local, join_local
from dagrun.shuffle import (END, HELD, LENGTH, OVERHEAD, ShuffleBuffer, SpillBuffer, group_runs, join_groups,
                            merge_runs, place, range_of, read_run, write_lines, write_run)


def block_sizes(path):  # each block's marshalled length, read from the run's own layout
    with open(path, "rb") as f:
        return [len(zlib.decompress(f.read(LENGTH.unpack(header)[0])))
                for header in iter(lambda: f.read(LENGTH.size), END)]


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "run")

    def test_a_run_reads_back_its_records_in_order_and_is_compressed(self):
        records = sorted(b"2026-12-07T10:%02d:%02dZ,GET,/api/items/%d" % (i % 60, i % 37, i % 101)
                         for i in range(20_000)) + [b"z" * (2 * BLOCK)]  # and one longer than a block
        size = write_run(self.path, records)
        self.assertEqual(size, os.path.getsize(self.path))
        self.assertLess(size, sum(map(len, records)) / 4)
        self.assertEqual(list(read_run(self.path)), records)

    def test_reading_holds_one_block_of_records_at_a_time(self):
        write_run(self.path, [b"%020d" % i for i in range(200_000)])  # about 11 MB as bytes objects
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(sum(1 for _ in read_run(self.path)), 200_000)
        self.assertLess(tracemalloc.get_traced_memory()[1], 1 << 20)

    def test_a_run_is_never_overwritten_and_no_records_make_an_empty_one(self):
        self.assertEqual(write_run(self.path, []), LENGTH.size)  # the end marker alone
        with self.assertRaises(FileExistsError):
            write_run(self.path, [b"other"])
        self.assertEqual(list(read_run(self.path)), [])

    def test_a_run_cut_anywhere_raises_rather_than_ending_early(self):
        size = write_run(self.path, [b"%d" % i for i in range(10_000)])
        with open(self.path, "rb") as f:
            first = LENGTH.size + LENGTH.unpack(f.read(LENGTH.size))[0]  # where the second block starts
        cases = {"in the end marker": (size - 1, EOFError), "at the end marker": (size - 4, EOFError),
                "in the last block": (size - 5, zlib.error), "at the first block's end": (first, EOFError)}
        for where, (length, error) in cases.items():
            with self.subTest(where):
                os.truncate(self.path, length)
                with self.assertRaises(error):
                    list(read_run(self.path))


    def test_runs_merge_into_one_sorted_stream_holding_a_block_of_each(self):
        rows = [b"%07d" % (i * 7919 % 300_000) for i in range(300_000)]
        paths = [f"{self.path}{i}" for i in range(4)]
        for i, path in enumerate(paths[:3]):
            write_run(path, sorted(rows[i::3] + rows[:1_000]))  # each also holds the first 1,000 rows
        write_run(paths[3], [])
        expected = sorted(rows + rows[:1_000] * 3)[:3_003]
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(list(itertools.islice(merge_runs(paths), 3_003)), expected)
        self.assertLess(tracemalloc.get_traced_memory()[1], 2 << 20)  # the merge holds three blocks
        self.assertEqual(sum(1 for _ in merge_runs(paths)), 303_000)

    def test_lines_are_written_in_batches_to_a_new_file(self):
        rows = (b"%d" % i for i in range(10_000))  # more than two batches, from a generator
        self.assertEqual(write_lines(self.path, rows), 38_890 + 10_000)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"".join(b"%d\n" % i for i in range(10_000)))
        with self.assertRaises(FileExistsError):
            write_lines(self.path, [b"other"])
        self.assertEqual(write_lines(self.path + "empty", []), 0)
        self.assertEqual(write_lines(self.path + "list", [b"x"] * 5_000), 10_000)  # a list is read once too

    def test_a_run_of_pairs_fills_its_blocks_by_the_size_it_is_given(self):
        pairs = ([(b"/api/orders/%07d" % i, i) for i in range(10_000)]  # 34 bytes each in marshal format 2,
                 + [(b"/api/orders/%07d/" % i + b"x" * 40, i) for i in range(10_000, 20_000)])  # then 75
        write_run(self.path, pairs, lambda pair: len(pair[0]) + 10)
        self.assertEqual(list(read_run(self.path)), pairs)
        sizes = []
        with open(self.path, "rb") as f:
            while (header := f.read(LENGTH.size)) != END:
                sizes.append(len(zlib.decompress(f.read(LENGTH.unpack(header)[0]))))
        self.assertTrue(all(BLOCK - 75 < size <= BLOCK for size in sizes[:-1]))  # full, and never over
        self.assertEqual(sum(sizes), 5 * len(sizes) + (34 + 75) * 10_000)  # a list's 5 bytes, then its pairs


class SpillBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "s0m0a0")

    def test_held_records_spill_sorted_before_they_pass_80_percent_of_the_budget(self):
        rows = [b"%06d" % (i * 7919 % 10_000) for i in range(10_000)]  # 0 to 9999, shuffled
        buffer = SpillBuffer(self.prefix, (6 + OVERHEAD) * 1_000 * 5 // 4)  # holds 1,000 such rows
        for i in range(0, len(rows), 100):
            buffer.extend(rows[i:i + 100])
            self.assertLessEqual(buffer.held, buffer.limit)
        runs = buffer.finish()
        self.assertEqual([len(list(read_run(path))) for _, path, _ in runs], [1_000] * 10)
        for _, path, size in runs:
            self.assertEqual(size, os.path.getsize(path))
            self.assertEqual(list(read_run(path)), sorted(read_run(path)))
        self.assertEqual(sorted(r for _, path, _ in runs for r in read_run(path)), sorted(rows))

    def test_each_spill_writes_one_run_per_range_partition_that_has_records(self):
        self.assertEqual(SpillBuffer(self.prefix, 1 << 20).finish(), [])
        buffer = SpillBuffer(self.prefix, 1 << 20, [b"b", b"d"])
        buffer.extend([b"d", b"a", b"c", b"b", b"e", b"a"])
        buffer.spill()
        buffer.extend([b"c"])
        self.assertEqual([(p, list(read_run(path))) for p, path, _ in buffer.finish()],
                         [(0, [b"a", b"a"]), (1, [b"b", b"c"]), (2, [b"d", b"e"]), (1, [b"c"])])


class PlaceTest(unittest.TestCase):
    def test_a_key_s_partition_is_the_same_in_every_process_unlike_its_hash(self):
        keys = [f"/api/items/{i}" for i in range(20)] + [7, -3, 2.5, ("/api/users", 1), b"raw"]
        code = (f"from dagrun.shuffle import place; keys = {keys!r}\n"
                "print(([place(key, 4) for key in keys], [hash(key) % 4 for key in keys]))")
        root, runs = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), []
        for seed in ("1", "2"):  # a fresh interpreter each time, with its own seed for hash()
            out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True,
                                 env={**os.environ, "PYTHONHASHSEED": seed}, check=True).stdout
            runs.append(ast.literal_eval(out))
        self.assertEqual(runs[0][0], runs[1][0])
        self.assertEqual(runs[0][0], [place(key, 4) for key in keys])
        self.assertEqual(sorted(set(runs[0][0])), [0, 1, 2, 3])  # all four partitions get keys
        self.assertNotEqual(runs[0][1], runs[1][1])  # a str's hash() depends on the process's seed


class ShuffleBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "s1t0")

    def test_pairs_spill_by_hash_partition_sorted_by_key_in_the_order_they_came(self):
        pairs = [(f"/api/items/{i * 7 % 300:03d}", -i) for i in range(10_000)]  # a key's values fall
        costs = {sys.getsizeof(key) + sys.getsizeof(value) + HELD for key, value in pairs}
        buffer = ShuffleBuffer(self.prefix, costs.pop() * 1_000 * 5 // 4, 4)  # holds 1,000 pairs
        for i in range(0, len(pairs), 100):
            buffer.extend(pairs[i:i + 100])  # one batch each
        buffer.spill()
        self.assertEqual((costs, len(buffer.runs), buffer.sample), (set(), 40, []))  # one cost; ten spills
        for n, (partition, path, size) in enumerate(buffer.runs):
            came = [pair for pair in pairs[n // 4 * 1_000:][:1_000] if place(pair[0], 4) == partition]
            self.assertEqual((partition, list(read_run(path)), size),
                             (n % 4, sorted(came, key=operator.itemgetter(0)), os.path.getsize(path)))

    def test_one_call_charges_its_pairs_in_batches_and_spills_between_them(self):
        pairs = [(f"/api/items/{i % 10}", 1_000 + i) for i in range(2_500)]
        cost = sys.getsizeof(pairs[0][0]) + sys.getsizeof(pairs[0][1]) + HELD
        buffer = ShuffleBuffer(self.prefix, cost * 1_000 * 5 // 4, 1)  # its limit holds 1,000 pairs
        buffer.extend(iter(pairs))  # an iterator, as a stage gives: each batch resumes where one ended
        buffer.spill()
        self.assertEqual([list(read_run(path)) for _, path, _ in buffer.runs],
                         [sorted(pairs[i:i + 1_024], key=operator.itemgetter(0)) for i in (0, 1_024, 2_048)])

    def test_one_partition_keeps_every_stride_th_key_of_each_sorted_run(self):
        buffer = ShuffleBuffer(self.prefix, 1 << 20, 1, stride=3)
        buffer.extend([(5, "a"), (3, "b"), (9, "c"), (3, "d"), (1, "e"), (7, "f"), (3, "g")])
        buffer.spill()
        buffer.extend([(8, "h"), (2, "i")])
        buffer.spill()
        self.assertEqual([(p, list(read_run(path))) for p, path, _ in buffer.runs],
                         [(0, [(1, "e"), (3, "b"), (3, "d"), (3, "g"), (5, "a"), (7, "f"), (9, "c")]),
                          (0, [(2, "i"), (8, "h")])])
        self.assertEqual(buffer.sample, [1, 3, 9, 2])  # keys 0, 3 and 6 of the first run, 0 of the second

    def test_the_charge_bounds_the_memory_the_buffer_holds_and_spills(self):
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        buffer = ShuffleBuffer(self.prefix, 8 << 20, 4)
        buffer.extend((f"/api/items/{i:05d}", 1_000 + i) for i in range(100_000))  # made as they arrive
        buffer.spill()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertEqual(sum(1 for _, path, _ in buffer.runs for _ in read_run(path)), 100_000)
        self.assertLess(peak, 8 << 20)
        for _, path, _ in buffer.runs:  # 31 bytes a pair in marshal format 2, guessed from the first
            sizes = block_sizes(path)  # every block within a pair of full, but the last, and none over
            self.assertTrue(max(sizes) <= BLOCK and all(BLOCK - 31 < size for size in sizes[:-1]), sizes)


class ReadRunsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where, self.made = tmp.name, 0

    def shuffle(self, pairs, partitions, stride=None):  # three map tasks' runs, each spilling often
        tasks = [ShuffleBuffer(f"{self.where}/m{self.made}-{t}", 1 << 14, partitions, stride)
                 for t in range(3)]
        self.made += 1
        for t, buffer in enumerate(tasks):
            mine = pairs[t * len(pairs) // 3:(t + 1) * len(pairs) // 3]
            for i in range(0, len(mine), 50):
                buffer.extend(mine[i:i + 50])
            buffer.spill()
        return [[path for b in tasks for q, path, _ in b.runs if q == p] for p in range(partitions)], tasks

    def test_each_partition_groups_its_keys_values_in_the_order_they_came(self):
        pairs = [(f"/api/items/{i * 7 % 30}", -i) for i in range(600)]  # a key's values fall as they came
        paths, tasks = self.shuffle(pairs, 3)
        self.assertGreater(min(len(b.runs) for b in tasks), 3)  # several spills a task
        groups = [group for p in paths for group in group_runs(p)]
        self.assertEqual(sorted(groups), sorted(group_local(None, pairs)))
        self.assertEqual(list(group_runs([])), [])

    def test_a_partition_s_groups_join_as_run_local_joins_them(self):
        left = [(f"k{i % 13}", i) for i in range(300)]
        right = [(f"k{i % 10 * 3}", -i) for i in range(200)]  # k0, k3 to k27: k15 and on are not left keys
        (lefts, _), (rights, _) = self.shuffle(left, 2), self.shuffle(right, 2)
        joined = [pair for p in range(2)
                  for pair in join_groups(group_runs(lefts[p]), group_runs(rights[p]))]
        expected = join_local(None, left, right)  # within a key: left values in order, each with all rights
        key = operator.itemgetter(0)
        self.assertEqual(sorted(joined, key=key), sorted(expected, key=key))

    def test_key_ranges_of_sampled_runs_concatenate_into_a_stable_sort(self):
        records = [(f"/api/items/{i * 7 % 50}", i) for i in range(600)]
        expected = sorted(records, key=lambda r: r[1] % 10)
        (paths,), tasks = self.shuffle([(r[1] % 10 - 5, r) for r in records], 1, stride=16)  # keys -5 to 4
        sample = sorted(key for b in tasks for key in b.sample)
        bounds = [sample[len(sample) * p // 4] for p in range(1, 4)]
        ranges = [list(range_of(paths, low, high)) for low, high in zip([None, *bounds], [*bounds, None])]
        self.assertEqual([r for part in ranges for r in part], expected)
        self.assertTrue(all(ranges), ranges)  # four non-empty ranges
        below, above = range_of(paths, None, 0), range_of(paths, 0, None)  # 0 is a bound, not an open end
        self.assertEqual(list(below) + list(above), expected)


class SharedRunTest(unittest.TestCase):
    def test_tail_budget_is_page_rounded_and_no_partial_segment_survives(self):
        from dagrun.segments import owned
        from dagrun.shm import BLOCK, SHM
        from dagrun.shuffle import read_run, shared_run
        pairs = [(i, b"x" * 100) for i in range(2000)]
        with owned() as prefix:
            name = prefix + "tail"
            self.assertIsNone(shared_run(name, pairs, BLOCK))
            self.assertFalse(os.path.exists(os.path.join(SHM, name)))
            blocks, used = shared_run(name, pairs, 8 * BLOCK)
            self.assertGreater(used, BLOCK)
            self.assertTrue(all(length <= BLOCK for _, _, length in blocks))
            self.assertEqual(list(read_run(blocks)), pairs)

    def test_range_seek_skips_whole_blocks_but_keeps_every_tie(self):
        from dagrun.shuffle import range_of, write_run
        with tempfile.TemporaryDirectory() as where:
            path = where + "/ties.range"
            pairs = [(i // 4000, i) for i in range(12000)]
            write_run(path, pairs, lambda p: 20, indexed=True)
            with open(path, "r+b") as f:
                f.seek(4)
                f.write(b"bad first block")
            self.assertEqual(list(range_of([path], 2, None)), list(range(8000, 12000)))
            self.assertEqual(list(range_of([path], 3, None)), [])
