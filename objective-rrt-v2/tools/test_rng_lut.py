"""Unit coverage for the shared segment RNG file format."""
from array import array
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from build_rng_lut import (
    PROBES, RngLut, SEEDS, _bytes, advance, affine_steps, content_key, pad_bytes, reverse_index,
)
from rng_reorder import _predicted_entry, _rank_orders


class RngLutTests(unittest.TestCase):
    def test_affine_probes_include_reset_alias_and_invert_it(self):
        seen = []

        def probe(seed):
            seen.append(seed)
            return advance(seed, 1)

        self.assertEqual(affine_steps(probe), 1)
        self.assertEqual(seen, list(PROBES))
        self.assertEqual(len(seen), 20)
        self.assertEqual(affine_steps(lambda seed: advance(seed, 65114)), 65114)
        lut = RngLut(b"\x01\x00")
        self.assertEqual(lut(0), 0xE074)
        self.assertEqual(list(lut.preimage(0xE074)), [0, 22026])
        self.assertIsNone(affine_steps(lambda seed: seed % 7))

    def test_nonlinear_cache_round_trip_and_identity(self):
        forward = array("H", (seed % 7 for seed in range(SEEDS)))
        data = _bytes(forward)
        offsets, seeds = reverse_index(forward)
        reverse = _bytes(offsets) + _bytes(seeds)
        self.assertEqual(len(data), 128 * 1024)
        self.assertEqual(pad_bytes([(0x8000, -2, 3)]), b"\x80\x00\xfe\x03")
        key = content_key(data, "fe" * 32, "11" * 32)
        self.assertNotEqual(content_key(data, "fe" * 32, "12" * 32), key)
        self.assertNotEqual(content_key(data, "ff" * 32, "11" * 32), key)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "lut.bin").write_bytes(data)
            (folder / "lut.rev").write_bytes(reverse)
            metadata = folder / "lut.json"
            metadata.write_text(json.dumps({
                "version": 1, "sha256": key, "forward": "lut.bin", "reverse": "lut.rev",
                "forward_sha256": hashlib.sha256(data).hexdigest(),
            }))
            lut = RngLut.load(metadata, key)
            self.assertEqual(lut(SEEDS - 1), 1)
            self.assertEqual(list(lut.preimage(7)), [])
            self.assertEqual(list(lut.preimage(3)[:3]), [3, 10, 17])
            self.assertEqual(sum(len(lut.preimage(i)) for i in range(7)), SEEDS)
            with self.assertRaisesRegex(ValueError, "content key"):
                RngLut.load(metadata, "wrong")
            (folder / "lut.rev").write_bytes(reverse[:-2] + b"\0\0")
            with self.assertRaisesRegex(ValueError, "reverse index"):
                RngLut.load(metadata, key)

    def test_reorder_chains_nonlinear_visit_bodies(self):
        entry = RngLut(b"\x01\x00")
        modulo = RngLut(_bytes(array("H", (i % 7 for i in range(SEEDS)))))
        double = RngLut(_bytes(array("H", ((i * 2) & 0xFFFF for i in range(SEEDS)))))
        maps = [(entry, modulo), (entry, double), (entry, None)]
        expected = entry(double(entry(modulo(entry(0)))))
        self.assertEqual(_predicted_entry((0, 1, 2), maps, 0, 2), expected)
        self.assertIsNone(_predicted_entry((2, 1, 0), maps, 0, 0))
        self.assertEqual(_rank_orders([(1, 0, 2), (0, 1, 2)], maps, 0, 2, {expected})[0], (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
