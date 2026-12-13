"""Offline tests for the US SL driver. No CUDA or game data needed."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sl_gt_inverse_absorber as sl


class InverseTests(unittest.TestCase):
    def test_known_pop(self):
        self.assertEqual(sl.inverse(0x45C0, 6), 0x93D6)
        self.assertEqual(sl.model.rng_advance(0x93D6, 6), 0x45C0)
        self.assertEqual(sl.inverse(0x45C0, 4), 0x0484)

    def test_wrap_and_noncycle_seed(self):
        self.assertEqual(sl.model.rng_next(sl.inverse(0, 65115)), 0)
        with self.assertRaises(KeyError):
            sl.inverse(22026, 1)

    def test_conditional_schedule(self):
        f = sl.BURST
        ref = {f: {"pops": [{"seed": 0x45C0}]}, f-1: {"draws": 151}}
        self.assertEqual(sl.targets(ref, f-1, 6)[6], 0x93D6)
        for count in (151, 173):
            opts = sl.targets(ref, f-2, 15, {f-1: {"draws": count}})
            for skip, seed in enumerate(opts):
                self.assertEqual(sl.model.rng_advance(seed, count + skip), 0x45C0)
        with self.assertRaises(ValueError):
            sl.targets(ref, f, 0)

    def test_freeze(self):
        rows = {1: dict(mode=1, snow_calls=0, draws=1),
                2: dict(mode=1, snow_calls=0, draws=0),
                3: dict(mode=1, snow_calls=10, pre=5),
                4: dict(mode=0)}
        self.assertEqual(sl.active_updates(rows, 0), [dict(mode=1, snow_calls=10, pre=6)])
        self.assertEqual(rows[3]["pre"], 5)

    def test_wait_cost(self):
        for length in (100604, 100622):
            for d in range(length - sl.JOIN, 0):
                wait = sl.delay_for(length, d)
                self.assertEqual(length + wait + sl.EXIT - sl.JOIN, sl.EXIT + d)
        for length, d in ((100622, -5), (100604, 0), (100605, -2)):
            with self.assertRaises(ValueError):
                sl.delay_for(length, d)

    def test_wait_boundary_and_recipe(self):
        self.assertEqual(sl.input_index(100993, 100604, -4), 100971)
        self.assertEqual(sl.input_index(100994, 100604, -4), 100990)
        self.assertEqual(sl.input_index(101455, 100604, -21), 101434)
        self.assertEqual(sl.input_index(101507, 100604, -21), 101486)

    def test_wrong_reference(self):
        rows = {sl.EXIT: dict(level=6, area=2, stars=91, cf=4),
                sl.BURST: dict(pops=[dict(skip=6, seed=0x45C0)]),
                sl.BURST - 1: dict(rng=0x93D6)}
        sl.validate_reference(rows)
        rows[sl.BURST]["pops"].clear()
        with self.assertRaises(ValueError):
            sl.validate_reference(rows)

    def test_return_gate(self):
        ref = dict(gt=102382, cf=4, level=6, area=2, stars=91, mask="7f")
        end = dict(ref, gt=102378)
        self.assertTrue(sl.matches(end, ref, -4))
        for key, val in dict(gt=102379, cf=1, level=10, area=1, stars=89, mask="3f").items():
            self.assertFalse(sl.matches(dict(end, **{key: val}), ref, -4))


if __name__ == "__main__":
    unittest.main()
