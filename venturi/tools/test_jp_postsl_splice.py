import struct
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from jp_postsl_splice import CUTS, Cut, checked, splice, wdw_bridge


def movie(inputs, tag):
    return bytes([tag]) * 1024 + b"".join(bytes([i]) * 4 for i in inputs)


class SpliceTest(unittest.TestCase):
    def test_half_open_and_header(self):
        cut = Cut("", "", 1, 4, 1, 3, 5)
        data = splice(movie(range(5), 1), movie(range(5, 8), 2), cut)
        self.assertEqual(data[1024:], movie([0, 6, 7, 4], 1)[1024:])
        self.assertEqual(data[228:234], bytes([1])*6)
        self.assertEqual(struct.unpack_from("<I", data, 12)[0], 8)
        self.assertEqual(struct.unpack_from("<I", data, 24)[0], 4)
        self.assertEqual(cut.gate - cut.shift, 4)

    def test_reject_truncated_input(self):
        cut = Cut("", "", 0, 2, 0, 2, 2)
        for short in (movie([1], 0), movie([1, 2], 0)[:-1]):
            with self.assertRaises(ValueError):
                splice(movie([1, 2], 0), short, cut)

    def test_bridge_preserves_buttons_and_length(self):
        pre = bytes(1024 + 4 * 105190)
        trial = wdw_bridge(pre + b"\x40\x00O\x0bmore")
        self.assertEqual(trial, pre + b"\x40\x00N\x0bmore")
        with self.assertRaises(ValueError):
            wdw_bridge(trial)

    def test_wrong_source(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "donor"
            path.write_bytes(movie([1, 2], 1))
            with self.assertRaises(ValueError):
                checked(path, "0" * 64)

    def test_gates(self):
        self.assertEqual({k: c.gate - c.shift for k, c in CUTS.items()},
                         {"sl_s1": 103975, "sl_s5": 106548, "ttc_100c_s6": 122412})


if __name__ == "__main__":
    unittest.main()
