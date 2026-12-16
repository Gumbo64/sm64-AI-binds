"""Tests for tools/seed_census.py + replay_dag.py ingest-census (`venturi_cli.py seed-census`)."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

THIS = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(THIS)
for _d in (THIS, os.path.join(THIS, "gpu_matrix"), os.path.join(THIS, "jp_port")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import replay_dag as rd  # noqa: E402
import seed_census as sc  # noqa: E402

CLI = os.path.join(THIS, "venturi_cli.py")
DAG = os.path.join(THIS, "gpu_matrix", "replay_dag.py")
LIVE_JP = os.environ.get("SEED_CENSUS_TEST_M64",
                         "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/master_live_120star_jp.m64")
# master_live JP at v90 (2026-12-10): V081 = WDW. The old warp window and actionable window differ by 158f.
PINNED_SHA = "b7c8a7a1189e6557475e9cd441ce3248606f17063c8e5a8e4bb135a19c4323d8"


def _live_ok():
    try:
        import sm64_binds  # noqa: F401
        import jp_core as jc
    except Exception:
        return False
    return os.path.isfile(LIVE_JP) and os.path.isfile(jc.JP_ROM)


class TestParsing(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual(len(sc.parse_seeds("all")), 65536)
        self.assertEqual(sc.parse_seeds("4"), [0, 0x4000, 0x8000, 0xC000])
        self.assertEqual(sc.parse_seeds("list:0x10,5"), [0x10, 5])
        with self.assertRaises(ValueError):
            sc.parse_seeds("0")

    def test_gt_mods(self):
        self.assertEqual(sc.parse_gt_mods("0"), [0])
        self.assertEqual(sc.parse_gt_mods("0,-1,-4,-10,-32"), [0, -1, -4, -10, -32])
        self.assertEqual(sc.parse_gt_mods("all64"), list(range(64)))
        self.assertEqual(sc.parse_gt_mods("range:-2:1"), [-2, -1, 0])

    def test_pareto_and_hint(self):
        rows = [{"pass": True, "fdiv": None, "div_kind": None, "mode": "pass", "seed": 1, "dgt": 0}]
        rows += [{"pass": False, "fdiv": 110, "div_kind": "pos", "mode": "missed_stars", "seed": s, "dgt": 0}
                 for s in range(2, 8)]
        rows += [{"pass": False, "fdiv": 120, "div_kind": "action", "mode": "died_or_oob", "seed": 9, "dgt": 0}]
        par = sc.pareto(rows, 100)
        self.assertEqual(par[0]["fdiv"], 110)
        self.assertEqual(par[0]["rel"], 10)
        self.assertAlmostEqual(par[-1]["cum_pct"], 100.0)
        self.assertIn("micro-stage around f110", sc.next_hint(0.02, par, 100, "x.m64", "jp"))
        self.assertIn("dial hub RNG", sc.next_hint(0.5, par, 100, "x.m64", "jp"))

    def test_cli_help(self):
        out = subprocess.run([sys.executable, CLI, "seed-census", "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for flag in ("--visit", "--seeds", "--gt-mods", "--top-divs", "--ingest-dag", "--exit-tol"):
            self.assertIn(flag, out.stdout)
        top = subprocess.run([sys.executable, CLI, "--help"], capture_output=True, text=True)
        self.assertIn("census", top.stdout)
        self.assertNotIn("seed-census", top.stdout)
        dag = subprocess.run([sys.executable, DAG, "ingest-census", "--help"], capture_output=True, text=True)
        self.assertEqual(dag.returncode, 0, dag.stderr)
        self.assertIn("--json", dag.stdout)


def _synthetic_dag(gates):
    """Minimal DAG with one visit V005 (chunk + canonical boundary nodes + base edge)."""
    dbp = rd.dag_db_path("jp", gates)
    conn = rd.open_dag(dbp, create=True)
    raw = b"\x00\x00\x00\x00" * 40
    ch = rd.chunk_sha256(raw)
    conn.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)", (ch, "jp", "V005", "V005.pack", 0, len(raw), 40))
    a = rd.boundary_node_id(5, 0x1234, 10, 4)
    b = rd.boundary_node_id(6, 0x4321, 50, 4)
    for nid, vid, rng, gt in ((a, "V005", "0x1234", 10), (b, "V006", "0x4321", 50)):
        rd.upsert_node(conn, node_id=nid, rom="jp", visit_id=vid, checkpoint_id="boundary", zone_level=6,
                       zone_area=1, stars=5, rng_hex=rng, gt_mod64=gt, cf=4, pose_hash="p" * 16, is_canonical=1)
    rd.insert_edge(conn, edge_id="V005_base", rom="jp", visit_id="V005", from_node=a, to_node=b, chunk_hash=ch,
                   frame_time=40, delta_vs_base=0, is_parametric_inv=1, delta_rng=0, delta_gt_mod64=40,
                   sol_id="V005_base", source_m64="m.m64", dur_vis=95, lag_vis=15, vi_measured=1)
    conn.commit()
    conn.close()
    return dbp, ch


def _census_json(ch, passing):
    return {
        "schema": "venturi_seed_census_v1", "m64": "/x/m.m64", "rom": "jp", "visit_id": "V005", "visit_idx": 5,
        "is_full_visit": True, "from": 1000, "to": 1040, "frames": 40, "exit_tol": 0, "ref_chunk_hash": ch,
        "entry": {"rng": 0x1234, "gt": 10, "gt_mod64": 10, "cf": 4, "level": 6, "area": 1, "stars": 4},
        "ref": {"stars": 5, "exit_level": 6, "exit_area": 1, "exit_frame": 1040, "exit_rng": 0x4321, "exit_gt": 50},
        "seeds_tested": 4, "gt_mods": [0, -1], "jobs": 8, "pass_count": len(passing), "pass_rate": len(passing) / 8,
        "by_gt": [{"dgt": 0, "gt_mod64": 10, "tested": 4, "pass": 2, "pass_rate": 0.5},
                  {"dgt": -1, "gt_mod64": 9, "tested": 4, "pass": 1, "pass_rate": 0.25}],
        "pareto": [{"fdiv": 1020, "rel": 20, "count": 5, "pct_fails": 100.0, "cum_pct": 100.0,
                    "div_kind": "pos", "top_object": "bhvGoomba[slot 3] changed d=10u"}],
        "passing": passing, "created_at": "2026-12-10T00:00:00Z",
    }


class TestIngestCensus(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as gates:
            dbp, ch = _synthetic_dag(gates)
            conn = sqlite3.connect(dbp)
            base_before = conn.execute("SELECT * FROM edges WHERE edge_id='V005_base'").fetchone()
            conn.close()
            passing = [
                {"seed": 0x1234, "dgt": 0, "gt_mod64": 10, "rng_out": 0x4321, "gt_out": 50, "cf_out": 4},  # == base
                {"seed": 0x0042, "dgt": 0, "gt_mod64": 10, "rng_out": 0x0bad, "gt_out": 50, "cf_out": 4},
                {"seed": 0x0077, "dgt": -1, "gt_mod64": 9, "rng_out": 0x0c0c, "gt_out": 49, "cf_out": 4},
            ]
            cj = os.path.join(gates, "census.json")
            with open(cj, "w") as fp:
                json.dump(_census_json(ch, passing), fp)
            for _ in range(2):  # idempotent
                out = subprocess.run([sys.executable, DAG, "ingest-census", "--rom", "jp", "--json", cj,
                                      "--gates-dir", gates, "--print-json"], capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                res = json.loads(out.stdout)
                self.assertEqual(res["edges_added"], 2)
                self.assertEqual(res["skipped_existing"], 1)
                self.assertEqual(res["new_pack_bytes"], 0)
            conn = sqlite3.connect(dbp)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute("SELECT * FROM edges WHERE edge_id='V005_base'").fetchone(), base_before)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0], 3)
            e = conn.execute("SELECT from_node, to_node, chunk_hash, frame_time FROM edges "
                             "WHERE edge_id='V005_census:0042:gt10'").fetchone()
            self.assertEqual(e, ("B005:0x0042:gt10:cf4", "B006:0x0bad:gt50:cf4", ch, 40))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 1)
            rows = conn.execute("SELECT gt_mod64, pass_count, top_div_frame, passing_seeds_json, edges_added FROM seed_censuses "
                                "ORDER BY gt_mod64").fetchall()
            self.assertEqual([(r[0], r[1], r[2]) for r in rows], [(9, 1, 1020), (10, 2, 1020)])
            self.assertEqual(len(json.loads(rows[1][3])), 2)
            self.assertEqual([r[4] for r in rows], [1, 1])
            conn.close()
            st = subprocess.run([sys.executable, DAG, "stats", "--rom", "jp", "--gates-dir", gates, "--json"],
                                capture_output=True, text=True)
            self.assertEqual(st.returncode, 0, st.stderr)
            s = json.loads(st.stdout)
            self.assertEqual((s["seed_censuses"], s["seed_census_visits"], s["census_edges"]), (2, 1, 2))
            txt = subprocess.run([sys.executable, DAG, "stats", "--rom", "jp", "--gates-dir", gates],
                                 capture_output=True, text=True).stdout
            self.assertIn("Seed censuses:   2", txt)

    def test_tolerated_late_arrival_is_diagnostic_only(self):
        with tempfile.TemporaryDirectory() as gates:
            dbp, ch = _synthetic_dag(gates)
            conn = rd.open_dag(dbp)
            conn.execute("INSERT INTO meta VALUES ('boundary_mode', 'castle_actionable')")
            cen = _census_json(ch, [
                dict(seed=42, dgt=0, gt_mod64=10, rng_out=2, gt_out=50, cf_out=4, exit_frame=1041)])
            cen["exit_tol"] = 1
            result = rd.ingest_census(conn, "jp", cen)
            self.assertEqual(result["edges_added"], 0)
            self.assertEqual(result["census_rows"], 2)
            conn.close()

    def test_unknown_chunk_stores_census_only(self):
        with tempfile.TemporaryDirectory() as gates:
            dbp, _ = _synthetic_dag(gates)
            conn = rd.open_dag(dbp)
            res = rd.ingest_census(conn, "jp", _census_json("f" * 64, [
                {"seed": 1, "dgt": 0, "gt_mod64": 10, "rng_out": 2, "gt_out": 50, "cf_out": 4}]))
            self.assertIsNone(res["chunk_hash"])
            self.assertEqual(res["edges_added"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM seed_censuses").fetchone()[0], 2)
            conn.close()

    def test_legacy_db_migrates(self):
        """open_dag on a pre-v91 DB (no seed_censuses table) adds it without touching rows."""
        with tempfile.TemporaryDirectory() as gates:
            dbp, _ = _synthetic_dag(gates)
            c = sqlite3.connect(dbp)
            c.execute("DROP TABLE seed_censuses")
            c.commit()
            c.close()
            conn = rd.open_dag(dbp)
            s = rd.collect_stats(conn, "jp", dbp, gates)
            self.assertEqual((s["seed_censuses"], s["census_edges"], s["edges"]), (0, 0, 1))
            conn.close()


@unittest.skipUnless(_live_ok(), "needs sm64_binds + JP ROM + master_live JP movie")
class TestLiveSmoke(unittest.TestCase):
    def test_v081_census(self):
        import jp_core as jc
        _, pads = jc.load_m64(LIVE_JP)
        v = sc.resolve_visit("jp", pads, "V081")
        self.assertLess(v["from"], v["to"])
        seeds = sc.parse_seeds("64")
        res = sc.census(LIVE_JP, "jp", v["from"], v["to"], seeds, [0], workers=1, top_divs=2, visit=v,
                        progress=False)
        self.assertEqual(res["jobs"], 64)
        self.assertEqual(res["pass_count"] + sum(c for m, c in res["modes"].items() if m != "pass"), 64)
        # self-consistency: the reference entry seed must pass at dgt=0
        ref = sc.census(LIVE_JP, "jp", v["from"], v["to"], [res["entry"]["rng"]], [0], workers=1, top_divs=0,
                        visit=v, progress=False)
        self.assertEqual(ref["pass_count"], 1)
        self.assertEqual(ref["passing"][0]["rng_out"], ref["ref"]["exit_rng"])
        if res["pass_count"] < 64:
            p0 = res["pareto"][0]
            self.assertIsNotNone(p0["fdiv"])
            self.assertIn("object_diff", p0)
            self.assertNotEqual((p0["object_diff"]["top"] or {}).get("name"), "bhvMario")
        txt = sc.format_report(res)
        self.assertIn("PASS:", txt)
        self.assertIn("Divergence-Point Pareto", txt)
        self.assertIn("NEXT:", txt)
        with open(LIVE_JP, "rb") as fp:
            if hashlib.sha256(fp.read()).hexdigest() == PINNED_SHA:
                self.assertEqual((v["from"], v["to"]), (107697, 108451))
                self.assertEqual(res["pass_count"], 64)
                self.assertEqual({p["exit_frame"] for p in res["passing"]}, {108451})
                self.assertEqual(ref["passing"][0]["rng_out"], 43237)
                # Explicit frame windows still use zone arrival. Keep the
                # old Amp divergence as an independent object-diff fixture.
                warp = sc.census(LIVE_JP, "jp", 107539, 108293, seeds, [0], workers=1,
                                 top_divs=1, progress=False)
                self.assertEqual(warp["pass_count"], 60)
                self.assertEqual(warp["pareto"][0]["fdiv"], 108056)
                self.assertEqual(warp["pareto"][0]["object_diff"]["top"]["name"], "bhvCirclingAmp")


if __name__ == "__main__":
    unittest.main()
