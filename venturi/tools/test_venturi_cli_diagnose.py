import io
import json
import shlex
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import venturi_cli


class DiagnoseDirectiveTests(unittest.TestCase):
    def test_compact_verbose_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "best.m64").touch()
            (root / "search.log").write_text("done: ok\n")
            (root / "run").mkdir()
            kinds = {k: dict(elig=200, tried=2, met=1) for k in venturi_cli._FALLBACK_KINDS}
            kinds.update({"Tech::Jump": dict(elig=100, tried=4, met=1),
                          "Rare": dict(elig=99, tried=9, met=1), "Half": dict(elig=100, tried=5, met=1)})
            targets = {"Coin::Collect": 10, "Tech::Jump": 7, "Rare": 4, "Half": 3}
            targets.update({f"Inverse::Test{i}": 1 for i in range(6)})
            (root / "run/stats.json").write_text(json.dumps({"ga": {
                "expansions": 200, "kinds": kinds, "handoff_done": {"A": 10}, "handoff_to": {"A": targets},
            }}))

            def render(*args):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(venturi_cli.main(["diagnose", tmp, "--no-replay", *args]), 1)
                return output.getvalue()

            brief = render()
            self.assertEqual(brief.count("weight_starved"), 1)
            self.assertIn("Tech::Jump tried 4", brief)
            self.assertIn("A->Tech::Jump=7/10", brief)
            self.assertNotIn("Coin::Collect=10/10", brief)
            self.assertNotIn("Half=3/10", brief)
            self.assertIn("(+3, use -v)", brief)
            self.assertIn("Coin::Collect=10/10", render("-v"))
            self.assertEqual(render("-v"), render("--verbose"))
            rows = {r["code"]: r for r in json.loads(render("--json"))["findings"]}
            data = rows["handoffs"]["data"]
            self.assertEqual(data["targets"]["A"], targets)
            self.assertIn("A->Rare=4/10", venturi_cli._brief_handoffs(data))
            self.assertEqual(json.loads(render("--json")), json.loads(render("--json", "-v")))
            (root / "cmd.txt").write_text("atlas_search --only-kinds Coin::Collect,Tech::Jump")
            self.assertIn("Coin::Collect tried 2", render())

    def test_velocity_interval_replacements_and_milestone(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = "".join(
                f"[{i*5}s] cells {c} (0/s) frames {i*1000000} (1/s) replaced {r} (99/Mframe) saves 1MB\n"
                for i, (c, r) in enumerate([(500, 100), (600, 20), (630, 8), (639, 1)], 1))
            for gain in ("", "trial (Stars from=1): best=123f (cell=2)\n",
                         "speed (milestone:best(saved)): star 5:100(+1)\n"):
                Path(tmp, "search.log").write_text(log + gain + "done: ok\n")
                rows = {r["code"]: r for r in venturi_cli.diagnose_run(tmp, replay=False)}
                rates = rows["velocity"]["data"]
                self.assertEqual(rates["early"]["cells_s"], 20)
                self.assertEqual(rates["mid"]["rep_mframe"], 8)
                self.assertEqual(rates["late"]["rep_mframe"], 1)
                self.assertEqual("stagnated" in rows, not gain)

    def test_compute_hog_lineage_and_probe_rand(self):
        bandit = {"entropy": .75, "window": 2000, "arms": {
            "gpu_ts": dict(tried=1000, changed=300, improved=25),
            "probe_rand": dict(tried=20, changed=3, improved=1)}}
        lineage = {"Tech::Jump": 2, "A": 4}
        for log_only in (True, False):
            with self.subTest(log_only=log_only), tempfile.TemporaryDirectory() as tmp:
                log = ""
                if log_only:
                    log = (f"bandit {json.dumps(bandit)}\nlineage_top {json.dumps(lineage)}\n"
                           "ga_frames 100 30 A:70/20/1/70.00% B:15/5/0/15.00% C:14/4/0/14.00%\n")
                else:
                    Path(tmp, "run").mkdir()
                    Path(tmp, "run/stats.json").write_text(json.dumps({
                        "bandit": bandit, "lineage_top": lineage, "ga": {"frames": 100, "kinds": {
                            "A": dict(frames=70, tried=20, met=1), "B": dict(frames=15, tried=5, met=0),
                            "C": dict(frames=14, tried=4, met=0)}}}))
                Path(tmp, "search.log").write_text(log + "done: ok\n")
                findings = venturi_cli.diagnose_run(tmp, replay=False)
                rows = {r["code"]: r for r in findings}
                self.assertEqual([r["level"] for r in findings if r["code"] == "compute_hog"], ["WARN"])
                self.assertIn("B used 15.00%", rows["compute_hog"]["msg"])
                self.assertEqual(rows["frame_share"]["data"]["C"]["frame_pct"], 14)
                self.assertEqual(rows["lineage_top"]["data"], lineage)
                self.assertIn("gpu_ts 25/1000 improved (2.50%)", rows["bandit"]["msg"])
                self.assertIn("probe_rand 1/20 improved (5.00%)", rows["bandit"]["msg"])
                self.assertEqual(rows["bandit"]["data"], bandit)

    def test_eligibility_and_handoffs(self):
        for log_only in (True, False):
            with self.subTest(log_only=log_only), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                log = "directives (kind:tried/met/+cells): A:25/5/+4\n"
                if log_only:
                    log += (
                        "directives_elig (kind:elig/tried/met): Inverse::Arc:102/0/0\n"
                        "directives_elig (kind:elig/tried/met): A:100/25/5 Inverse::Arc:120/6/0 "
                        "Inverse::DynGeo:0/0/0 B:100/4/0 C:99/0/0 D:24/23/0\n"
                        "handoffs (kind:done->eligible): A:5->Inverse::Arc=3,B=1 E:2->\n"
                        "inverse_rejects (kind:reason=count): Inverse::DynGeo:Dist=6,PhaseOrRng=2\n"
                    )
                else:
                    (root / "run").mkdir()
                    (root / "run/stats.json").write_text(json.dumps({"ga": {
                        "kinds": {k: dict(elig=e, tried=t, met=m) for k, e, t, m in [
                            ("A", 100, 25, 5), ("Inverse::Arc", 120, 6, 0), ("Inverse::DynGeo", 0, 0, 0),
                            ("B", 100, 4, 0), ("C", 99, 0, 0), ("D", 24, 23, 0)]},
                        "handoff_done": {"A": 5, "E": 2}, "handoff_to": {"A": {"Inverse::Arc": 3, "B": 1}},
                        "inverse_rejects": {"Inverse::DynGeo": {"Dist": 6, "PhaseOrRng": 2}},
                    }}))
                (root / "search.log").write_text(log + "done: 1 iterations\n")
                rows = venturi_cli.diagnose_run(tmp, replay=False)
                messages = {r["code"]: r["msg"] for r in rows}
                self.assertIn("Inverse::Arc=3/5", messages["handoffs"])
                self.assertIn("E:Done(2)->none", messages["handoffs"])
                self.assertIn("Dist=6", messages["inverse_rejects"])
                self.assertIn("Inverse::DynGeo never eligible, 8 rejected", messages["precondition_starved"])
                self.assertIn("D(23)", messages["broken_directives"])
                self.assertEqual([r["msg"] for r in rows if r["code"] == "weight_starved"],
                                 ["B tried 4 of 100 eligible expansions"])
                self.assertTrue(all(r["level"] == "WARN" for r in rows if r["code"].endswith("_starved")))

    def test_legacy_and_partial_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "search.log").write_text(
                "directives (kind:tried/met/+cells): A:20/3/+2\n"
                "directives_elig (kind:elig/tried/met): Inverse::Arc:12/\n"
                "inverse_rejects (kind:reason=count): Inverse::Arc:Other=4\ndone: ok\n")
            rows = venturi_cli.diagnose_run(tmp, replay=False)
            self.assertFalse(any(r["code"].endswith("_starved") for r in rows))
            self.assertTrue(any(r["code"] == "directives_top" for r in rows))

    def test_verified_loaded_trial_keeps_only_actionable_warnings(self):
        for loaded, hit, group_frame, directive_level, stage_level, exit_code in [
            (True, 90, None, "INFO", "INFO", 0),
            (True, 90, 85, "INFO", "WARN", 1),
            (True, 100, None, "WARN", "WARN", 1),
            (True, 110, None, "WARN", "WARN", 2),
            (False, 90, None, "WARN", "WARN", 1),
        ]:
            with self.subTest(loaded=loaded, hit=hit, group_frame=group_frame), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                (run_dir / "best.m64").touch()
                (run_dir / "search.log").write_text("done: 1 iterations\n")
                (run_dir / "run").mkdir()
                (run_dir / "run" / "stats.json").write_text(json.dumps({
                    "ga": {"kinds": {"Mission::ReachStar": {"tried": 80, "met": 0}}},
                    "groups": [{"name": "Course_TTC", "visits": 2100, "succ": 0, "best_frames": group_frame}],
                }))
                flags = ["atlas_search", "--trial-goal", "stars:6+CCM:4"]
                if loaded:
                    flags.extend(["--load-m64", "incumbent.m64"])
                (run_dir / "cmd.txt").write_text(shlex.join(flags))
                (run_dir / "baseline.json").write_text(json.dumps({
                    "file": "incumbent.m64",
                    "mode": "trial",
                    "trial_first_hit": 100,
                    "trial_masks": {"CCM": 0x08},
                }))
                replay = {
                    "stars": 6,
                    "inputs": hit,
                    "trial_first_hit": hit,
                    "trial_masks": {"CCM": 0x08},
                }
                args = SimpleNamespace(run_dir=tmp, no_replay=False, json=True)
                output = io.StringIO()
                with patch.object(venturi_cli, "replay_summary", return_value=replay), redirect_stdout(output):
                    self.assertEqual(venturi_cli.cmd_diagnose(args), exit_code)
                findings = {f["code"]: f for f in json.loads(output.getvalue())["findings"]}
                self.assertEqual(findings["broken_directives"]["level"], directive_level)
                self.assertEqual(findings["stalled_stage"]["level"], stage_level)
                if hit < 100:
                    self.assertEqual(findings["improved"]["level"], "PASS")


    def test_inspection_hint_clamps_to_an_export_that_ends_before_the_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            (run_dir / "best.m64").write_bytes(bytes(0x400 + 4 * 88))
            (run_dir / "search.log").write_text("trial (20): best=-\ndone: 1 iterations\n")
            (run_dir / "cmd.txt").write_text("atlas_search atlas.json --trial-from 120 --trial-goal stars:6")
            findings = {row["code"]: row for row in venturi_cli.diagnose_run(tmp, replay=False)}
            self.assertIn("before trial start f120", findings["inspect"]["msg"])
            self.assertIn("--frames 88,88", findings["inspect"]["next"])

    def test_fall_after_star_grab_strict_dance_comparison_wmotr_dj_vs_gp(self):
        # WMOTR:0x01 fixture: incumbent touches via GP at f126268 and starts STAR_DANCE_EXIT at f126270.
        base = {
            "file": "master.m64",
            "mode": "trial",
            "trial_goal": "stars:119+WMOTR:0x01",
            "trial_first_hit": 126268,
            "trial_hit_action": venturi_cli.ACT_FALL_AFTER_STAR_GRAB,
            "trial_star_dance_frame": 126270,
            "trial_masks": {"WMOTR": 0x01},
        }
        # 1. Rising DJ touches 1f earlier (f126267) but lands/dances 15f later (f126285) -> FAIL!
        dj_cand = {
            "stars": 119,
            "inputs": 126267,
            "end_action": venturi_cli.ACT_FALL_AFTER_STAR_GRAB,
            "trial_first_hit": 126267,
            "trial_hit_action": venturi_cli.ACT_FALL_AFTER_STAR_GRAB,
            "trial_star_dance_frame": 126285,
            "trial_masks": {"WMOTR": 0x01},
        }
        ok, msg, saved = venturi_cli.compare_to_baseline(base, dj_cand)
        self.assertFalse(ok)
        self.assertEqual(saved, -15)
        self.assertIn("fall_after_star_grab", msg)

        # 2. Equal dance frame (does not beat incumbent) while ending in 0x1904 -> FAIL!
        tie_cand = dict(dj_cand, trial_first_hit=126268, inputs=126268, trial_star_dance_frame=126270)
        ok_tie, _, saved_tie = venturi_cli.compare_to_baseline(base, tie_cand)
        self.assertFalse(ok_tie)
        self.assertEqual(saved_tie, 0)

        # 3. Missing settled dance/controllable frame while ending in 0x1904 -> FAIL!
        unknown_cand = dict(dj_cand, trial_star_dance_frame=None)
        ok_unk, _, _ = venturi_cli.compare_to_baseline(base, unknown_cand)
        self.assertFalse(ok_unk)

        # 4. Strictly earlier GP landing (dance f126267 < f126270) -> PASS (+3f)!
        fast_gp = dict(dj_cand, trial_first_hit=126265, inputs=126265, trial_star_dance_frame=126267)
        ok_fast, msg_fast, saved_fast = venturi_cli.compare_to_baseline(base, fast_gp)
        self.assertTrue(ok_fast)
        self.assertEqual(saved_fast, 3)
        self.assertIn("f126267", msg_fast)

        # End-to-end cmd_diagnose exit code check: DJ candidate MUST exit 2 (FAIL), fast GP MUST exit 0 (PASS).
        for cand, want_rc, want_code in [(dj_cand, 2, "false_goal"), (fast_gp, 0, "improved")]:
            with self.subTest(want_code=want_code), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                (run_dir / "best.m64").touch()
                (run_dir / "search.log").write_text("done: 1 iterations\n")
                (run_dir / "run").mkdir()
                (run_dir / "run" / "stats.json").write_text(json.dumps({"ga": {"kinds": {}}, "groups": []}))
                (run_dir / "cmd.txt").write_text(
                    "atlas_search atlas.json --load-m64 master.m64 --trial-goal stars:119+WMOTR:0x01"
                )
                (run_dir / "baseline.json").write_text(json.dumps(base))
                args = SimpleNamespace(run_dir=tmp, no_replay=False, json=True)
                output = io.StringIO()
                with patch.object(venturi_cli, "replay_summary", return_value=cand), redirect_stdout(output):
                    self.assertEqual(venturi_cli.cmd_diagnose(args), want_rc)
                findings = {f["code"]: f for f in json.loads(output.getvalue())["findings"]}
                self.assertIn(want_code, findings)

    def test_lost_save_flags_fails_compare_and_diagnose_cotmc_metal_cap_skip(self):
        # CotMC switch-skip fixture: incumbent has METAL_CAP (0x0900012f), faster export drops it (0x0900012b).
        base = {
            "file": "master.m64",
            "mode": "trial",
            "trial_goal": "stars:44@6.3",
            "trial_first_hit": 55340,
            "trial_save_flags": 0x0900012F,
            "save_flags": 0x0900012F,
            "trial_masks": {"COTMC": 0x01},
        }
        cand_skip = {
            "stars": 44,
            "inputs": 55286,
            "trial_first_hit": 55286,
            "trial_save_flags": 0x0900012B,
            "save_flags": 0x0900012B,
            "trial_masks": {"COTMC": 0x01},
        }
        ok, msg, saved = venturi_cli.compare_to_baseline(base, cand_skip)
        self.assertFalse(ok)
        self.assertIsNone(saved)
        self.assertIn("lost_save_flags", msg)
        self.assertIn("METAL_CAP", msg)

        # Also check non-trial mode (full run / star-count comparison).
        base_full = {"file": "master.m64", "stars": 44, "star_frame": 55340, "save_flags": 0x0900012F}
        cand_full = {"stars": 44, "inputs": 55286, "first_at": {44: 55286}, "save_flags": 0x0900012B}
        ok_full, msg_full, _ = venturi_cli.compare_to_baseline(base_full, cand_full)
        self.assertFalse(ok_full)
        self.assertIn("lost_save_flags", msg_full)
        self.assertIn("METAL_CAP", msg_full)

        # Keeping METAL_CAP (0x0900012f) passes with +54f!
        cand_ok = dict(cand_skip, trial_save_flags=0x0900012F, save_flags=0x0900012F)
        ok_good, _, saved_good = venturi_cli.compare_to_baseline(base, cand_ok)
        self.assertTrue(ok_good)
        self.assertEqual(saved_good, 54)

        # End-to-end cmd_diagnose MUST return exit code 2 with finding code="lost_save_flags".
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            (run_dir / "best.m64").touch()
            (run_dir / "search.log").write_text("done: 1 iterations\n")
            (run_dir / "run").mkdir()
            (run_dir / "run" / "stats.json").write_text(json.dumps({"ga": {"kinds": {}}, "groups": []}))
            (run_dir / "cmd.txt").write_text(
                "atlas_search atlas.json --load-m64 master.m64 --trial-goal stars:44@6.3"
            )
            (run_dir / "baseline.json").write_text(json.dumps(base))
            args = SimpleNamespace(run_dir=tmp, no_replay=False, json=True)
            output = io.StringIO()
            with patch.object(venturi_cli, "replay_summary", return_value=cand_skip), redirect_stdout(output):
                self.assertEqual(venturi_cli.cmd_diagnose(args), 2)
            findings = {f["code"]: f for f in json.loads(output.getvalue())["findings"]}
            self.assertIn("lost_save_flags", findings)
            self.assertEqual(findings["lost_save_flags"]["level"], "FAIL")
            self.assertIn("METAL_CAP", findings["lost_save_flags"]["msg"])

    def test_diagnose_flags_lens_bloat_pinned_rng_zero_hits_and_cf_flip(self):
        base = {
            "file": "master.m64",
            "mode": "trial",
            "trial_goal": "stars:110@6.2",
            "trial_first_hit": 120000,
            "trial_cf": 0x4,
            "end_cf": 0x4,
            "trial_masks": {"RR": 0x01},
        }
        cand = {
            "stars": 110,
            "inputs": 119996,
            "trial_first_hit": 119996,
            "trial_cf": 0x0,
            "end_cf": 0x0,
            "trial_masks": {"RR": 0x01},
        }
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            atlas_path = run_dir / "atlas.json"
            atlas_path.write_text(json.dumps({
                "atlas": {
                    "kind": "Root",
                    "children": [
                        {"kind": "RngLens", "name": "PinnedPreBOB", "target_seeds": [1234]},
                        {"kind": "RngLens", "name": "DiversityTTCLower"},
                    ],
                }
            }))
            (run_dir / "best.m64").touch()
            (run_dir / "search.log").write_text(
                "lenses (name:cells/hits/vals): BitSFerrisPlats:5000c/900v PinnedPreBOB:1200c/0h/8v DiversityTTCLower:2000c/0h/8v\n"
                "done: 10000 iterations\n"
            )
            (run_dir / "run").mkdir()
            (run_dir / "run" / "stats.json").write_text(json.dumps({
                "cells": 10000,
                "ga": {"kinds": {}},
                "groups": [],
                "lens_telemetry": [
                    {"name": "BitSFerrisPlats", "kind": "PhaseLens", "cells": 5000, "target_hits": 0, "distinct_vals": 900},
                    {"name": "PinnedPreBOB", "kind": "RngLens", "cells": 1200, "target_hits": 0, "distinct_vals": 8},
                    {"name": "DiversityTTCLower", "kind": "RngLens", "cells": 2000, "target_hits": 0, "distinct_vals": 8},
                    # 16v only (below the RngLens 24v cap) but 45% of all cells: still bloat!
                    {"name": "TTCLowerRng", "kind": "RngLens", "cells": 4500, "target_hits": 0, "distinct_vals": 16},
                ],
            }))
            (run_dir / "cmd.txt").write_text(
                f"atlas_search {atlas_path} --rom baserom.us.z64 --load-m64 master.m64 --trial-goal stars:110@6.2"
            )
            (run_dir / "baseline.json").write_text(json.dumps(base))
            args = SimpleNamespace(run_dir=tmp, no_replay=False, json=True)
            output = io.StringIO()
            with patch.object(venturi_cli, "replay_summary", return_value=cand), redirect_stdout(output):
                self.assertEqual(venturi_cli.cmd_diagnose(args), 1)
            findings = {f["code"]: f for f in json.loads(output.getvalue())["findings"]}
            self.assertIn("improved", findings)
            self.assertIn("dag_ingest", findings)
            self.assertIn("cf_flip", findings)
            self.assertEqual(findings["cf_flip"]["level"], "WARN")
            self.assertIn("lens_bloat", findings)
            self.assertIn("BitSFerrisPlats", findings["lens_bloat"]["msg"])
            # AGENTS.md: >40% of cells is bloat for ANY non-Stage lens, even at 16v.
            self.assertIn("TTCLowerRng", findings["lens_bloat"]["msg"])
            self.assertIn("rng_lens_zero_hits", findings)
            self.assertIn("PinnedPreBOB", findings["rng_lens_zero_hits"]["msg"])
            # Route-independent diversity RngLens with no target_seeds must NOT false-alarm!
            self.assertNotIn("DiversityTTCLower", findings["rng_lens_zero_hits"]["msg"])


if __name__ == "__main__":
    unittest.main()
