"""JP integration tests. Run with the binds interpreter from venturi/."""

import sys
import unittest
from pathlib import Path

from . import bitfs_track_squish as sim


class ContactTests(unittest.TestCase):
    def test_conditional_bound(self):
        lower, upper = sim.support_bounds(.839)
        self.assertGreater(lower, upper)
        lower, upper = sim.support_bounds(.82)
        self.assertLess(lower, upper)

    def test_clean_release_requires_pyramid_and_safe_track(self):
        a = dict(f=3518, pos=(-1838, -3052, -306), normal=(-.49, .71, .41),
                 track=(-1944, -3257, 0), platform=85, hp=0x880, floor_y=-3052,
                 action="0x20339", flags=64, floor=[85, 0], ceil=[84, 0])
        b = dict(f=3519, action="0xc400201", floor=[85, 0], hp=0x880)
        self.assertTrue(sim.clean_release(a, b))
        for change in (dict(platform=None), dict(ceil=None), dict(flags=0),
                       dict(normal=(.46, .83, .18)), dict(floor=[None, 1])):
            self.assertFalse(sim.clean_release(a | change, b))
        self.assertFalse(sim.clean_release(a, b | dict(floor=[None, 1])))


class PowerOnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
        import jp_core as j

        cls.j = j
        cls.gen = j.SM64GameGenerator(
            (sim.sq.ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes()
        )

    def trace(self, name):
        _, pads, rows = sim.replay(self.j, self.gen, name)
        self.assertFalse(any(p.button & 0x8000 for p in pads[2960:]))
        self.assertTrue(all(r["cf"] & 4 == 0 for r in rows))
        return rows

    def test_lip_without_squish(self):
        for case, frame in (("track_lip", 3523), ("early", 3521),
                            ("angled", 3520), ("cross", 3523)):
            with self.subTest(case=case):
                rows = self.trace(case)
                self.assertTrue(any(r["platform"] == 84 and r["normal"][2] >= .4
                                    for r in rows))
                hit, = [r for r in rows if sim.on_lip(r)]
                self.assertEqual(hit["f"], frame)
                self.assertEqual(hit["action"], "0x80045a")
                self.assertEqual(hit["ceil"][0], None)
                self.assertFalse(any(r["action"] == "0x20339" for r in rows))

    def test_fourth_hit_on_slope(self):
        rows = self.trace("slope")
        self.assertEqual(sim.hits(rows), [3794, 3873, 3918, 3960])
        hit = rows[3960 - rows[0]["f"]]
        self.assertAlmostEqual(hit["floor"][3], .767021, places=5)
        self.assertAlmostEqual(hit["fv"], 30.90924, places=4)
        self.assertLess(max(abs(r["fv"]) for r in rows), 33)

    def test_height_crossing_is_pole_climb(self):
        rows = self.trace("bully_pole")
        self.assertEqual(sim.hits(rows), [3794, 3873, 3918])
        self.assertTrue(any(r["floor"] and r["floor"][0] == 73
                            and r["pos"][1] == r["floor_y"] for r in rows))
        first = next(r for r in rows if r["pos"][1] > -1887)
        self.assertEqual((first["f"], first["used"], first["action"]),
                         (4146, 67, "0x100343"))
        self.assertEqual(rows[-1]["pos"], (3890., -1149., 266.))


if __name__ == "__main__":
    unittest.main()
