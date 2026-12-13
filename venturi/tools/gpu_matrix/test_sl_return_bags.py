"""Synthetic US trace fixtures. No ROM or GPU needed."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sl_return_bags import positions, summarize
from sl_shell_inverse_planner import RED


def row(frame, coins, bags=(), drops=(), red=True):
    pos = [-529, 973, -5329]
    return dict(f=frame, count=coins, cf=7, pos=pos, yaw=0, fv=42,
                bags={s: dict(pos=pos) for s in bags},
                coins={s: dict(pos=pos, parent=p) for s, p in drops},
                approach={"27": dict(pos=pos, behavior=RED)} if red else {})


class ReturnTests(unittest.TestCase):
    def setUp(self):
        self.guide = [row(1, 60, "12"), row(2, 60, "1")]
        self.run = [self.guide[0], row(2, 60, drops=[("3", 1), ("4", 2)]),
                    row(3, 61, drops=[("4", 2)]), row(4, 62), row(5, 64, red=False)]

    def test_only_survivor_pickups_count(self):
        result = summarize(self.guide, self.run, 2)
        self.assertEqual(result, dict(red6=5, before=62, after=64,
                                      bags={"1": dict(burst=2, drops=1, pickups=[3])}))

    def test_missing_red(self):
        with self.assertRaisesRegex(ValueError, "missing Red"):
            summarize(self.guide, self.run[:-1], 2)

    def test_camera_change(self):
        self.run[3]["cf"] = 1
        with self.assertRaisesRegex(ValueError, "camera"):
            summarize(self.guide, self.run, 2)

    def test_map_inclusive(self):
        rows = list(positions(self.guide, 1, 2))
        self.assertEqual([list(r["bags"]) for r in rows], [["1", "2"], ["1"]])


if __name__ == "__main__":
    unittest.main()
