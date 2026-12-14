import marshal
import operator
import os
import tempfile
import unittest
import zlib

from dagrun.combine import CombineBuffer, bound
from dagrun.shm import BLOCK, PREFIX, VERSION
from dagrun.shuffle import END, LENGTH, read_run


class CombineBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "m0")

    def test_partials_fold_by_key_into_one_sorted_run_per_hash_partition(self):
        pairs = [(b"/api/orders", 5), (b"/api/users/3", 2), (b"/api/orders", 9), (b"/api/items/2", 4),
                 (b"/api/users/1", 7), (b"/api/orders", 3), (b"/api/users/3", 6)]
        for fold, orders, users in ((operator.add, 17, 8), (min, 3, 2), (max, 9, 6)):
            buffer = CombineBuffer(self.prefix + fold.__name__, 4, fold)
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
        buffer = CombineBuffer(self.prefix, 1, operator.add)
        buffer.extend((b"%07d" % i, 2**40 + i) for i in range(20_000))  # 28 bytes each in marshal format 2
        buffer.spill()
        with open(buffer.runs[0][1], "rb") as f:  # with len as the size, the first block would be 262 KB
            while (header := f.read(LENGTH.size)) != END:
                self.assertLessEqual(len(zlib.decompress(f.read(LENGTH.unpack(header)[0]))), BLOCK)
