import os
import tempfile
import unittest

from dagrun.splits import CHUNK, read_blocks, read_lines, split_ranges

# Short lines that split points cut through, a line longer than any split and than one
# CHUNK-sized scan, more short lines, then a last line without b"\n".
DATA = b"gamma delta\n" * 5000 + b"x" * (CHUNK + 50_000) + b"\n" + b"epsilon\n" * 5000 + b"no newline"


class SplitRangesTest(unittest.TestCase):
    def write(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "input.txt")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_every_line_is_read_once_for_1_to_8_splits(self):
        path = self.write(DATA)
        for n in range(1, 9):
            with self.subTest(n=n):
                ranges = split_ranges(path, n)
                self.assertLessEqual(len(ranges), n)
                lines = [line for start, end in ranges for line in read_lines(path, start, end)]
                self.assertEqual(lines, DATA.splitlines(keepends=True))

    def test_a_cut_line_belongs_to_the_range_where_it_starts(self):
        self.assertEqual(split_ranges(self.write(b"abcd\nef\n"), 2), [(0, 5), (5, 8)])
        self.assertEqual(split_ranges(self.write(b"ab\ncd\n"), 2), [(0, 3), (3, 6)])
        self.assertEqual(split_ranges(self.write(b"x" * 100 + b"\ny\n"), 4), [(0, 101), (101, 103)])

    def test_reading_stops_at_end_even_inside_a_line(self):
        path = self.write(DATA)
        x = 12 * 5000  # where the long line of b"x" begins
        # End inside a short line, then inside the long line with and without lines before it
        for start, end in ((0, 7), (0, x + CHUNK + 7), (x, x + CHUNK + 7)):
            with self.subTest(start=start, end=end):
                blocks = list(read_blocks(path, start, end))
                self.assertTrue(all(block.endswith(b"\n") for block in blocks[:-1]))
                lines = list(read_lines(path, start, end))
                self.assertEqual(lines, DATA[start:end].splitlines(keepends=True))
        self.assertEqual(b"".join(read_blocks(path, 0, len(DATA) + 100)), DATA)  # the file shrank

    def test_empty_file_has_no_ranges_and_n_must_be_positive(self):
        path = self.write(b"")
        self.assertEqual(split_ranges(path, 4), [])
        self.assertRaises(ValueError, split_ranges, path, 0)
