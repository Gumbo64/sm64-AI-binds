"""Tests for tools/splice_bench.py (`venturi_cli.py splice-bench`) + seed_census entry_mode helpers."""
import os
import subprocess
import sys
import unittest

THIS = os.path.dirname(os.path.abspath(__file__))
for _d in (THIS, os.path.join(THIS, "gpu_matrix"), os.path.join(THIS, "jp_port")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import seed_census as sc  # noqa: E402
import splice_bench as sb  # noqa: E402

CLI = os.path.join(THIS, "venturi_cli.py")
LIVE_JP = os.environ.get("SEED_CENSUS_TEST_M64",
                         "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/master_live_120star_jp.m64")


def _live_ok():
    try:
        import sm64_binds  # noqa: F401
        import jp_core as jc
    except Exception:
        return False
    return os.path.isfile(LIVE_JP) and os.path.isfile(jc.JP_ROM)


class _FakeState:
    def __init__(self, level, ttc=0, y=0.0):
        import struct
        self.level = level
        self.ttc_speed = ttc
        self._buf = bytearray(16)
        struct.pack_into("<f", self._buf, 0, y)
        import ctypes
        self._c = (ctypes.c_char * 16).from_buffer(self._buf)
        self.base = ctypes.addressof(self._c)
        self.A = {"gPaintingMarioYEntry": 0}


class TestVectors(unittest.TestCase):
    def test_deterministic(self):
        a = sb.gen_vectors(16, 42, ref_rng=0x1234)
        b = sb.gen_vectors(16, 42, ref_rng=0x1234)
        self.assertEqual(a, b)
        self.assertNotEqual(a, sb.gen_vectors(16, 43, ref_rng=0x1234))
        self.assertEqual(len({v["rng_in"] for v in a}), 16)
        self.assertNotIn(0x1234, {v["rng_in"] for v in a})

    def test_dgt_span_and_cycle(self):
        v = sb.gen_vectors(8, 42)
        self.assertEqual([x["dgt"] for x in v], [0, -1, -4, -31, 0, -1, -4, -31])
        cyc = set(sb.rng_cycle())
        self.assertEqual(len(sb.rng_cycle()), 65114)
        self.assertTrue(all(x["rng_in"] in cyc for x in v))
        idx = sorted(x["cycle_idx"] for x in v)  # strided across the whole cycle
        self.assertGreater(idx[-1] - idx[0], 65114 // 2)

    def test_entry_modes(self):
        self.assertEqual(sb.entry_modes_for(14), [0, 1, 2, 3])
        self.assertEqual(sb.entry_modes_for(11), [0, 1, 2])
        self.assertEqual(sb.entry_modes_for(7), [0])
        ref = sb.gen_vectors(8, 42, ref_mode=2, course_level=14, entry_modes="ref")
        self.assertEqual({v["entry_mode"] for v in ref}, {2})
        allm = sb.gen_vectors(16, 42, ref_mode=2, course_level=14, entry_modes="all")
        self.assertEqual({v["entry_mode"] for v in allm}, {0, 1, 2, 3})
        wdw = sb.gen_vectors(12, 42, ref_mode=1, course_level=11, entry_modes="all")
        self.assertEqual({v["entry_mode"] for v in wdw}, {0, 1, 2})


class TestEntryMode(unittest.TestCase):
    def test_wdw_tier(self):
        self.assertEqual(sc.wdw_tier(1000.0), 0)
        self.assertEqual(sc.wdw_tier(1382.4), 0)
        self.assertEqual(sc.wdw_tier(1500.0), 1)
        self.assertEqual(sc.wdw_tier(1600.0), 2)
        self.assertEqual(sc.wdw_tier(2500.0), 2)

    def test_entry_mode_of(self):
        self.assertEqual(sc.entry_mode_of(_FakeState(14, ttc=3)), 3)
        self.assertEqual(sc.entry_mode_of(_FakeState(11, y=1700.0)), 2)
        self.assertEqual(sc.entry_mode_of(_FakeState(11, y=1200.0)), 0)
        self.assertEqual(sc.entry_mode_of(_FakeState(7, ttc=3, y=1700.0)), 0)
        self.assertEqual(sc.entry_mode_name(14, 2), "RANDOM")
        self.assertEqual(sc.entry_mode_name(11, 1), "MID")
        self.assertEqual(sc.entry_mode_name(7, 0), "0")


class TestGrade(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(sb.grade(10, 9), "SOLVED-0F")
        self.assertEqual(sb.grade(8, 8), "SOLVED-0F")
        self.assertEqual(sb.grade(10, 8), "PARTIAL")
        self.assertEqual(sb.grade(10, 8, t3_pass=8, t3_median_df=5), "SOLVED-SEARCH")
        self.assertEqual(sb.grade(10, 2, t3_pass=9, t3_median_df=6), "PARTIAL")  # T3 completes but > +5f
        self.assertEqual(sb.grade(8, 2), "PARTIAL")
        self.assertEqual(sb.grade(8, 1), "UNSOLVED")
        self.assertEqual(sb.grade(8, 1, t3_pass=1, t3_median_df=0), "UNSOLVED")
        self.assertEqual(sb.grade(0, 0), "UNSOLVED")

    def test_t1_push(self):
        self.assertIsNone(sb.t1_push({"t0": {"fdiv": 100}}))
        row = {"t0": {"fdiv": 100}, "t1": {"chain": [{"next_div": 103}, {"next_div": 140}]}}
        self.assertEqual(sb.t1_push(row), 40)
        self.assertIsNone(sb.t1_push({"t0": {"fdiv": 100}, "t1": {"chain": [{"next_div": 10 ** 9}]}}))

    def test_find_visit(self):
        visits = [
            {"visit_id": "V000", "course_level": 9, "gained": {1: 0x01}, "from": 0, "to": 10},
            {"visit_id": "V001", "course_level": 7, "gained": {6: 0x01}, "from": 10, "to": 20},
            {"visit_id": "V002", "course_level": 7, "gained": {6: 0x40}, "from": 20, "to": 30},
            {"visit_id": "V003", "course_level": 31, "gained": {23: 0x01}, "from": 30, "to": 40},
        ]
        self.assertEqual(sb.find_visit(visits, "HMC:100c")["visit_id"], "V002")
        self.assertEqual(sb.find_visit(visits, "HMC:1")["visit_id"], "V001")
        self.assertEqual(sb.find_visit(visits, "WMotR")["visit_id"], "V003")
        self.assertEqual(sb.find_visit(visits, "V001")["visit_id"], "V001")
        with self.assertRaises(ValueError):
            sb.find_visit(visits, "SL:100c")
        with self.assertRaises(ValueError):
            sb.find_visit(visits, "NOPE:1")


class TestHazardTargets(unittest.TestCase):
    """T1 pre-hazard window selection (JP HMC:100c: coin-only div f55,459, boulder KB f56,009)."""

    def test_coin_div_then_hazard_two_windows(self):
        t = sb.t1_targets(55459, "coins", 56009, 60, 55336, 58025)
        self.assertEqual([x["target"] for x in t], ["first_div", "hazard"])
        self.assertEqual((t[0]["lo"], t[0]["hi"], t[0]["ignore_coins"]), (55399, 55459, False))
        self.assertEqual((t[1]["lo"], t[1]["hi"], t[1]["anchor"], t[1]["ignore_coins"]),
                         (55949, 56009, 56009, True))
        wide = sb.t1_targets(55459, "coins", 56009, 600, 55336, 58025)  # wide window reaches f55,440..55,899
        self.assertEqual(wide[1]["lo"], 55409)

    def test_non_coin_first_div_only_original(self):
        for kind in ("action", "pos", "stars", None):
            t = sb.t1_targets(56009, kind, 56500, 60, 55336, 58025)
            self.assertEqual([x["target"] for x in t], ["first_div"], kind)
            self.assertEqual((t[0]["lo"], t[0]["hi"]), (55949, 56009))

    def test_no_hazard_only_original(self):
        t = sb.t1_targets(55459, "coins", None, 60, 55336, 58025)
        self.assertEqual([x["target"] for x in t], ["first_div"])
        self.assertEqual(sb.t1_targets(None, "coins", 56009, 60, 55336, 58025), [])

    def test_hazard_at_or_after_exit_ignored(self):
        self.assertEqual(len(sb.t1_targets(55459, "coins", 58025, 60, 55336, 58025)), 1)
        self.assertEqual(len(sb.t1_targets(55459, "coins", 59000, 60, 55336, 58025)), 1)
        self.assertEqual(len(sb.t1_targets(55459, "coins", 58024, 60, 55336, 58025)), 2)
        self.assertEqual(len(sb.t1_targets(55459, "coins", 59000, 60, 55336, None)), 2)  # no exit known
        self.assertEqual(len(sb.t1_targets(55459, "coins", 55459, 60, 55336, 58025)), 1)  # not after f_div

    def test_windows_clamped_to_floor(self):
        t = sb.t1_targets(55350, "coins", 55380, 60, 55336, 58025)
        self.assertEqual((t[0]["lo"], t[0]["hi"]), (55336, 55350))
        self.assertEqual((t[1]["lo"], t[1]["hi"]), (55336, 55380))
        # hazard on the floor frame itself: empty window -> dropped
        self.assertEqual(len(sb.t1_targets(55300, "coins", 55336, 60, 55336, 58025)), 1)

    def test_classify_hazard(self):
        kb, death, walk = 0x00020462, 0x00021311, 0x04000440
        self.assertIn(kb, sb.KB_ACTS)
        self.assertEqual(sb.classify_hazard(kb, 0x880, 0x880, walk), "kb")
        self.assertIsNone(sb.classify_hazard(kb, 0x880, 0x880, kb))  # reference takes the same hit
        self.assertEqual(sb.classify_hazard(death, 0x100, 0x100, walk), "death")
        self.assertEqual(sb.classify_hazard(walk, 0x840, 0x880, walk, 0x880, 0x880), "hp")
        self.assertIsNone(sb.classify_hazard(walk, 0x840, 0x880, walk, 0x840, 0x880))  # same drop as ref (gas)
        self.assertEqual(sb.classify_hazard(walk, 0x840, 0x880, walk), "hp")  # no ref HP: drop vs prev frame
        self.assertIsNone(sb.classify_hazard(walk, 0x700, 0x700, walk, 0x800, 0x800))  # coin-heal lag, no drop
        self.assertIsNone(sb.classify_hazard(walk, 0x880, None, walk))

    def test_t1_push_ignores_hazard_hops(self):
        row = {"t0": {"fdiv": 100}, "t1": {"chain": [{"next_div": 104, "target": "first_div"},
                                                     {"next_div": 900, "target": "hazard"}]}}
        self.assertEqual(sb.t1_push(row), 4)


class TestCLI(unittest.TestCase):
    def test_help(self):
        out = subprocess.run([sys.executable, CLI, "splice-bench", "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for k in ("--visit", "--preset", "--t1-hops", "--with-t2", "--with-t3", "--entry-modes", "SOLVED-0F",
                  "--no-t1-hazard"):
            self.assertIn(k, out.stdout)


@unittest.skipUnless(_live_ok(), "live JP movie/ROM or sm64_binds missing")
class TestLive(unittest.TestCase):
    def test_smoke_t0_t1(self):
        import jp_core as jc
        _, pads = jc.load_m64(LIVE_JP)
        v = sc.resolve_visit("jp", pads, "V081")
        opt = {"n": 2, "seed": 42, "entry_modes": "ref", "exit_tol": 0, "workers": 2, "t1_hops": 1,
               "t1_window": 10, "t1_step": 5, "t1_max_cands": 20, "t1_budget_s": 5.0,
               "t1_modes": ("stick1",), "track_tol": 25.0, "with_t2": False}
        r = sb.bench_visit(LIVE_JP, "jp", v["from"], v["to"], "V081", opt, v)
        self.assertEqual(r["n"], 2)
        self.assertIn(r["grade"], sb.GRADE_ORDER)
        self.assertLessEqual(r["tiers"]["T0"]["pass"], r["tiers"]["T0+T1"]["pass"])
        for c in r["cases"]:
            self.assertIn("t0", c)
            self.assertIn("entry_mode", c["t0"])
            if not c["t0"]["pass"] and c["t0"]["fdiv"] is not None:
                self.assertIn("t1", c)
                self.assertEqual(c["t1"]["targets"][0]["target"], "first_div")
                if c.get("t1_hazard_f") is not None:
                    self.assertEqual(c["t0"]["div_kind"], "coins")
                    self.assertGreater(c["t1_hazard_f"], c["t0"]["fdiv"])
        self.assertIn("t1_hazard_cases", r)
        card = {"rom": "jp", "m64": LIVE_JP, "n": 2, "seed": 42, "dgts": [0, -1], "entry_modes": "ref",
                "t1_hops": 1, "visits": [r], "elapsed_s": 0}
        self.assertIn("| V081 |", sb.format_table(card))


if __name__ == "__main__":
    unittest.main()
