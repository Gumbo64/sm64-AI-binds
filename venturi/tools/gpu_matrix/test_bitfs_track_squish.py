"""JP integration tests. Run with the binds interpreter from venturi/."""

import json
import sys
import unittest
from pathlib import Path

from . import bitfs_track_squish as sim

ATLAS_PATH = Path(__file__).resolve().parents[2] / "engine" / "atlases" / "bitfs_0xa_jp.json"


def _load_json_no_dupes(path: Path):
    def hook(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise AssertionError(f"Duplicate JSON key: {k}")
            out[k] = v
        return out

    return json.loads(path.read_text(), object_pairs_hook=hook)


def _walk_nodes(node):
    yield node
    for child in node.get("children", []):
        yield from _walk_nodes(child)


class AtlasTests(unittest.TestCase):
    def test_bitfs_0xa_jp_atlas_no_dupes_no_grid_bloat_and_wiring(self):
        doc = _load_json_no_dupes(ATLAS_PATH)
        self.assertEqual(doc["version"], "jp")
        root = doc["atlas"]
        self.assertIn("Tech::BljAny", root["params"]["exclude_directives"])

        nodes = list(_walk_nodes(root))
        by_name = {n["name"]: n for n in nodes}
        self.assertIn("Course_BitFS", by_name)
        self.assertIn("BitFSPyramidTrackPauseGt", by_name)

        bitfs = by_name["Course_BitFS"]
        dw = bitfs["params"]["directive_weights"]
        for required in (
            "Pause::DiveRecover",
            "Pause::GtPhase",
            "Inverse::GoTo",
            "Inverse::Arc",
            "Inverse::DynGeo",
            "Inverse::SpeedBuild",
            "Inverse::PusherClip",
            "Inverse::EnemyLure",
            "Tech::SquishCancel",
            "BitFS::PyramidOscillate",
            "BitFS::SeesawCrest",
        ):
            self.assertGreater(dw.get(required, 0.0), 0.0, f"Missing/zero weight: {required}")
        self.assertEqual(dw.get("Tech::BljAny"), 0.0)

        # Collect all bound_directives across Course_BitFS subtree
        bound = []
        for n in _walk_nodes(bitfs):
            bound.extend(n.get("params", {}).get("bound_directives", []))
        bound_kinds = {b["kind"] for b in bound}
        for k in ("Inverse::GoTo", "Inverse::Arc", "Inverse::DynGeo",
                  "Inverse::SpeedBuild", "Inverse::PusherClip", "Inverse::EnemyLure"):
            self.assertIn(k, bound_kinds)
        dyngeo_targets = {b["target"]["kind"] for b in bound if b["kind"] == "Inverse::DynGeo"}
        self.assertTrue({"PyramidTilt", "SeesawPitch", "ElevatorRide"}.issubset(dyngeo_targets))

        # PauseGtLens bounds & zero spatial grids on all non-Stage/Root lenses
        pgt = by_name["BitFSPyramidTrackPauseGt"]
        self.assertEqual(pgt["kind"], "PauseGtLens")
        self.assertLessEqual(pgt["params"]["gt_mod"], 16)
        self.assertGreaterEqual(pgt["params"]["gt_mod"], 2)

        for n in nodes:
            if n["kind"] in ("Root", "Stage"):
                continue
            p = n.get("params", {})
            for grid_field in ("grid_log2", "boss_grid_log2", "yaw_sectors", "sectors"):
                self.assertEqual(p.get(grid_field, 0), 0, f"{n['name']} has non-zero {grid_field}")
            if n["kind"] == "PhaseLens":
                self.assertLessEqual(p.get("phase_bins", 0), 16)
            if n["kind"] == "PauseGtLens":
                self.assertLessEqual(p.get("gt_mod", 0), 16)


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

    def test_west_lip_overlap_and_gap78_window(self):
        overlap = self.trace("west_lip_overlap")
        self.assertTrue(all(r["hp"] == 0x880 for r in overlap))
        f3515 = next(r for r in overlap if r["f"] == 3515)
        self.assertEqual(f3515["floor"][:2], [85, 0])
        self.assertLessEqual(f3515["pos"][0], -2210.0)
        self.assertGreaterEqual(f3515["pos"][2], -306.0)
        self.assertLessEqual(f3515["pos"][2], -304.0)
        self.assertGreaterEqual(f3515["normal"][2], 0.40)
        self.assertEqual(sim.gap78_squish_pixels(f3515), [])

        gap78 = self.trace("west_corner_gap78")
        self.assertTrue(all(r["hp"] == 0x880 for r in gap78))
        g3515 = next(r for r in gap78 if r["f"] == 3515)
        self.assertGreaterEqual(g3515["normal"][0], 0.24)
        self.assertGreaterEqual(g3515["normal"][2], 0.375)
        pixels = sim.gap78_squish_pixels(g3515)
        self.assertEqual([(x, z) for x, z, _ in pixels],
                         [(-2191, -306), (-2190, -306), (-2189, -306), (-2188, -306)])
        self.assertTrue(all(78.0 < gap <= 150.0 for _, _, gap in pixels))
        g3516 = next(r for r in gap78 if r["f"] == 3516)
        self.assertEqual(g3516["floor"][:2], [85, 0])
        self.assertLessEqual(g3516["pos"][0], -2170.0)
        self.assertGreaterEqual(g3516["pos"][2], -306.0)
        self.assertLessEqual(g3516["pos"][2], -298.0)


if __name__ == "__main__":
    unittest.main()
