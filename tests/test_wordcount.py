import collections
import os
import tempfile
import unittest

from dagrun.wordcount import word_count

# Short lines around one 16,000-byte word, so that the even cut for two workers falls inside it,
# and no final newline. Each half is longer than one 128 KiB block.
HALF = b"gamma delta\n" * 30_000
DATA = HALF + b"longword" * 2_000 + b"\n" + HALF[:-1]


class WordCountTest(unittest.TestCase):
    def write(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "words.txt")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_counts_equal_one_counter_over_the_whole_file_for_1_to_4_workers(self):
        path, middle = self.write(DATA), len(DATA) // 2
        self.assertTrue(DATA[middle - 1:middle + 1].isalpha())  # the cut for two workers is mid-word
        for n in range(1, 5):
            with self.subTest(workers=n):
                self.assertEqual(word_count(path, n), collections.Counter(DATA.split()))
        self.assertEqual(word_count(self.write(b""), 3), collections.Counter())
