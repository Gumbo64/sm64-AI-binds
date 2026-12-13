"""US SL frame alignment and fixed stick regressions. No emulator needed."""
import unittest
from collections import namedtuple

from sl_phase_census import DELAYS, END, LAND, LEAD, WAIT, guides, wiggle46

Pad = namedtuple("Pad", "button stick_x stick_y")


class PhaseTests(unittest.TestCase):
    def test_alignment(self):
        seed = [-1] * LAND
        wr = list(range(END + LEAD))
        lines = guides(seed, wr)
        self.assertEqual(lines["reference"][0], 100994)
        self.assertEqual(lines["aligned"][LAND - WAIT - 1], -1)
        for line in lines.values():
            self.assertEqual(line[LAND - WAIT], 101650)
            for delay in DELAYS:
                self.assertEqual(WAIT + delay + len(line), 101950 - (22 - delay))

    def test_wrong_length(self):
        for seed, wr in ((LAND - 1, 101950), (LAND, 101949)):
            with self.assertRaises(ValueError):
                guides([None] * seed, [None] * wr)

    def test_wiggle(self):
        pads = [Pad(0, 0, 0)] * (END - WAIT)
        pads[579:581] = [Pad(0, 47, 73), Pad(0, 47, 82)]
        changed = wiggle46(pads, Pad)
        self.assertEqual(changed[579:581], [(0, 49, 73), (0, 45, 82)])
        self.assertEqual(pads[579].stick_x, 47)
        self.assertEqual(changed[:579] + changed[581:], pads[:579] + pads[581:])
        with self.assertRaises(ValueError):
            wiggle46(changed, Pad)


if __name__ == "__main__":
    unittest.main()
