import marshal
import operator
import os
import tempfile
import tracemalloc
import unittest
import zlib

from dagrun.combine import ENTRY, PAIR, CombineBuffer, PairBuffer, bound, fold_runs
from dagrun.shm import BLOCK, PREFIX, VERSION
from dagrun.shuffle import END, LENGTH, read_run, write_run


class CombineBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "m0")

    def block_sizes(self, path):  # each block's marshalled length, read from the run's own layout
        with open(path, "rb") as f:
            while (header := f.read(LENGTH.size)) != END:
                yield len(zlib.decompress(f.read(LENGTH.unpack(header)[0])))

    def test_partials_fold_by_key_into_one_sorted_run_per_hash_partition(self):
        pairs = [(b"/api/orders", 5), (b"/api/users/3", 2), (b"/api/orders", 9), (b"/api/items/2", 4),
                 (b"/api/users/1", 7), (b"/api/orders", 3), (b"/api/users/3", 6)]
        for fold, orders, users in ((operator.add, 17, 8), (min, 3, 2), (max, 9, 6)):
            buffer = CombineBuffer(self.prefix + fold.__name__, 1 << 20, 4, fold)
            buffer.extend(pairs)
            buffer.spill()
            buffer.spill()  # nothing is left, so this writes nothing
            buffer.extend([(b"/api/orders", 1)])  # a key spilled twice: the reduce folds both runs
            buffer.spill()
            runs = [(partition, list(read_run(path))) for partition, path, _ in buffer.runs]
            self.assertEqual(runs, [(0, [(b"/api/users/1", 7), (b"/api/users/3", users)]),  # crc32 % 4: 0
                                    (1, [(b"/api/items/2", 4)]),
                                    (2, [(b"/api/orders", orders)]),  # DESIGN.md's example; 3 has no key
                                    (2, [(b"/api/orders", 1)])])
            self.assertTrue(all(size == os.path.getsize(path) for _, path, size in buffer.runs))

    def test_runs_are_cut_by_bound_which_is_at_least_a_pairs_marshalled_length(self):
        for value in (0, -2**31, 2**31, -(2**60 - 1), 1.5, float("-inf"), True):
            self.assertLessEqual(len(marshal.dumps((b"k", value), VERSION)) - PREFIX, bound((b"k", value)))
        self.assertEqual(len(marshal.dumps((b"k", 2**60 - 1), VERSION)) - PREFIX, bound((b"k", 2**60 - 1)))
        buffer = CombineBuffer(self.prefix, 64 << 20, 1, operator.add)
        buffer.extend((b"%07d" % i, 2**40 + i) for i in range(20_000))  # 28 bytes each in marshal format 2
        buffer.spill()
        self.assertLessEqual(max(self.block_sizes(buffer.runs[0][1])), BLOCK)  # by len, 262 KB

    def test_new_keys_spill_before_they_pass_80_percent_of_the_budget_and_folds_charge_nothing(self):
        keys = [b"%06d" % (i * 7919 % 10_000) for i in range(10_000)]  # 0 to 9999, shuffled
        buffer = CombineBuffer(self.prefix, (6 + ENTRY) * 1_000 * 5 // 4, 4, operator.add)  # 1,000 keys
        for i in range(0, len(keys), 100):
            buffer.extend([(key, 1) for key in keys[i:i + 100]] * 2)  # each key twice: the second folds
            self.assertEqual(buffer.held, (6 + ENTRY) * (i % 1_000 + 100))
        buffer.spill()
        self.assertEqual([partition for partition, _, _ in buffer.runs], [0, 1, 2, 3] * 10)  # ten spills
        self.assertEqual(sorted(pair for _, path, _ in buffer.runs for pair in read_run(path)),
                         [(key, 2) for key in sorted(keys)])  # each key's two pairs met before a spill

    def test_the_charge_bounds_the_memory_the_buffer_holds_and_spills(self):
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        buffer = CombineBuffer(self.prefix, 8 << 20, 4, operator.add)
        buffer.extend((b"/api/items/%05d" % i, 1_000 + i) for i in range(100_000))  # made as they arrive
        buffer.spill()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertEqual(sum(1 for _, path, _ in buffer.runs for _ in read_run(path)), 100_000)
        self.assertLess(peak, 8 << 20)

    def test_the_reduce_folds_each_keys_partials_in_the_order_of_its_runs(self):
        paths = [f"{self.prefix}-{i}" for i in range(3)]
        runs = [[(b"a", 0.1), (b"c", 1.0)], [(b"a", 0.2), (b"b", 5.0)], [(b"a", 0.3)]]
        for path, pairs in zip(paths, runs):
            write_run(path, pairs, bound)
        self.assertEqual(list(fold_runs(paths, operator.add)),
                         [(b"a", 0.1 + 0.2 + 0.3), (b"b", 5.0), (b"c", 1.0)])
        self.assertNotEqual(0.1 + 0.2 + 0.3, 0.3 + 0.2 + 0.1)  # 0.6000000000000001 against 0.6
        self.assertEqual(list(fold_runs(paths[::-1], operator.add))[0], (b"a", 0.3 + 0.2 + 0.1))
        self.assertEqual(list(fold_runs(paths, max)), [(b"a", 0.3), (b"b", 5.0), (b"c", 1.0)])
        self.assertEqual(list(fold_runs([], operator.add)), [])

    def test_without_a_combiner_every_pair_spills_sorted_by_key_in_the_order_it_came(self):
        pairs = [(b"%06d" % (i * 7 % 300), -i) for i in range(10_000)]  # a key's values fall as they come
        buffer = PairBuffer(self.prefix, (6 + PAIR) * 1_000 * 5 // 4, 4)  # holds 1,000 pairs
        for i in range(0, len(pairs), 100):
            buffer.extend(pairs[i:i + 100])
            self.assertEqual(buffer.held, (6 + PAIR) * (i % 1_000 + 100))
        buffer.spill()
        for n, (partition, path, _) in enumerate(buffer.runs):  # ten spills of four partitions
            came = [pair for pair in pairs[n // 4 * 1_000:][:1_000] if zlib.crc32(pair[0]) % 4 == partition]
            self.assertEqual((partition, list(read_run(path))),
                             (n % 4, sorted(came, key=operator.itemgetter(0))))  # a stable sort
        buffer = PairBuffer(self.prefix + "-big", 64 << 20, 1)
        buffer.extend((b"%07d" % i, 2**40 + i) for i in range(20_000))  # 28 bytes each
        buffer.spill()
        self.assertLessEqual(max(self.block_sizes(buffer.runs[0][1])), BLOCK)
