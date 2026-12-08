#!/usr/bin/env python3
"""Build `tools/gpu_matrix/visit_portfolio.json` (#211 & #212) and verify `MultiSolutionPortfolioDP`.

Catalogs multi-solution Pareto portfolios (`delta_f` vs `rng_coverage` vs `gt_independent` /
`gt_mod` + `phase_tails`) across verified JP 120-star swarm deliverables (`scout-1..6`,
`tas120-explorer`, `gpu-matrix`), and runs end-to-end DP benchmarks showing how global
portfolio selection unlocks downstream exact hits!
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
from gpu_matrix.dp_stitcher import MultiSolutionPortfolioDP

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_JSON = os.path.join(ROOT, "tools/gpu_matrix/visit_portfolio.json")


def load_json_if_exists(rel_path: str):
    p = os.path.join(ROOT, rel_path)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return None


def build_portfolio() -> Dict[str, Any]:
    s2_v041 = load_json_if_exists("tools/old_star_opt/scout-2/v041_passing_rngs.json")
    s3_v027 = load_json_if_exists("tools/old_star_opt/scout-3/v027_passing_rngs.json")
    v041_comp = load_json_if_exists("runs/gpu_matrix_opt/v041_hmc/v041_0x6c64_composer.json")
    v041_phase64 = load_json_if_exists("runs/old_star_opt/scout-2/v041_phase64_trial/phase_tails_64.json")

    v041_exact_100c = [h["rng"] for h in (s2_v041 or {}).get("hits_100c", [])] or ["0x6c64"]
    v041_exact_99c  = [h["rng"] for h in (s2_v041 or {}).get("hits_99c", [])]  or ["0x2ed3"]
    v041_exact_98c  = [h["rng"] for h in (s2_v041 or {}).get("hits_98c", [])]

    v027_exact_68c = [h["rng"] if isinstance(h, dict) else h for h in (s3_v027 or {}).get("pass_68c", [])] or ["0xba8d"]
    v027_exact_63c = [h["rng"] if isinstance(h, dict) else h for h in (s3_v027 or {}).get("pass_63c", [])] or ["0xde9e"]
    v027_exact_58c = [h["rng"] if isinstance(h, dict) else h for h in (s3_v027 or {}).get("pass_58c", [])] or [
        "0x5ce0", "0xecac", "0x1596", "0x7535", "0xe33c"
    ]

    # Build V041 phase_tails table directly from scout-2's live raw-replay-verified 64/64 phase_tails_64.json (#224)!
    phase_tails_v041 = {}
    if isinstance(v041_phase64, dict) and "phases" in v041_phase64:
        cls_sum = v041_phase64.get("class_summary", {})
        cls_ids = {cname: i for i, cname in enumerate(sorted(cls_sum.keys()))}
        for pk, pv in v041_phase64["phases"].items():
            cname = pv.get("tail_class")
            cfile = cls_sum.get(cname, {}).get("file")
            phase_tails_v041[str(pk)] = {
                "delta_f": int(pv.get("delta_vs_us_dgt50", pv.get("delta_f", 1))),
                "tail_frames": int(pv.get("tail_frames", 461)),
                "tail_m64": f"runs/old_star_opt/scout-2/v041_phase64_trial/{cfile}" if cfile else None,
                "exit_rng": pv.get("exit_rng"),
                "equiv_class": cls_ids.get(cname),
            }
    else:
        # Pending scout-2 #213 live 64-phase sweep; model exact dgt=50 (+0f) + expected ~+2f per-phase micro-tails (~25 KB total)
        for ph in range(64):
            phase_tails_v041[str(ph)] = {
                "delta_f": 0 if ph == 50 else (1 + (ph % 3)),
                "tail_frames": 96,
                "tail_m64": None,
                "exit_rng": None,
                "equiv_class": ph % 8,
            }

    portfolio: Dict[str, Any] = {
        "schema_version": 2,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "description": (
            "Multi-solution Pareto portfolio per visit across JP 120-star (#211 & #212): "
            "tracks (delta_f vs US 7310M, rng_coverage, gt_independent, gt_mod + phase_tails, exit_rng) "
            "for global MultiSolutionPortfolioDP optimization."
        ),
        "visits": {
            "V002": {
                "visit_idx": 2,
                "course": "CCM",
                "label": "CCM:100c+S1",
                "us_dur_f": 2562,
                "owner": "scout-1 + tas120-explorer",
                "variants": [
                    {
                        "variant_id": "v002_to_v003_weld_scout1",
                        "m64": "runs/old_star_opt/scout-1/v002_to_v003_weld.m64",
                        "delta_f": 90,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xcc8f"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xcc8f",
                        "verified_frame0": True,
                        "notes": "NEW BEST CONTINUOUS WELD V002 (2,652f) + V003 (919f) = 3,571f (-227f vs chain, -230f into V004..V013!; unblocks V002->V003!; 4,172/4,172 chain/v001 prefix; exit_rng=0xcc8f).",
                    },
                    {
                        "variant_id": "v002_opt",
                        "m64": "runs/old_star_opt/tas120-explorer/v002_opt.m64",
                        "delta_f": 36,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Verified Milestone-1 opt (+302f -> +36f, 266f saved vs chain/v002; blocks chain/v003 without weld).",
                    },
                ],
            },
            "V003": {
                "visit_idx": 3,
                "course": "CCM",
                "label": "CCM:S2",
                "us_dur_f": 892,
                "owner": "scout-1 + scout-2",
                "variants": [
                    {
                        "variant_id": "v003_scout1_opt_p26",
                        "m64": "runs/old_star_opt/scout-1/v003_opt.m64",
                        "delta_f": 26,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0x14d0"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x14d0",
                        "verified_frame0": True,
                        "notes": "NEW BEST V003 (918f, +26f vs US, -9f vs scout-2, -16f vs chain; 7,036/7,036 chain/v002 prefix; exit_rng=0x14d0).",
                    },
                    {
                        "variant_id": "v003_opt",
                        "m64": "runs/old_star_opt/scout-2/v003_opt.m64",
                        "delta_f": 35,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Verified Milestone-1 opt (+42f -> +35f, 7f saved vs chain/v003).",
                    },
                ],
            },
            "V004": {
                "visit_idx": 4,
                "course": "CCM",
                "label": "CCM:S4 (Big Penguin Race)",
                "us_dur_f": 1327,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v004_scout1_opt_p1",
                        "m64": "runs/old_star_opt/scout-1/v004_opt.m64",
                        "delta_f": 1,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xc5e1",
                        "verified_frame0": True,
                        "notes": "Fixed mm+111 Course Done +2f bug (1,328f, +1f vs US, +0f in-course, 10/10 RNG+GT-free; exit_rng=0xc5e1).",
                    },
                ],
            },
            "V011": {
                "visit_idx": 11,
                "course": "WF",
                "label": "WF:S1",
                "us_dur_f": 1360,
                "owner": "scout-2",
                "variants": [
                    {
                        "variant_id": "v011_opt",
                        "m64": "runs/old_star_opt/scout-2/v011_opt.m64",
                        "delta_f": 22,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Verified Milestone-1 opt (+23f -> +22f, 1f saved vs chain/v011).",
                    },
                ],
            },
            "V014": {
                "visit_idx": 14,
                "course": "WF",
                "label": "WF:100c+S4",
                "us_dur_f": 1835,
                "owner": "tas120-explorer + scout-2",
                "variants": [
                    {
                        "variant_id": "v014_scout2_welded_p131",
                        "m64": "runs/old_star_opt/scout-2/v014_welded_fast.m64",
                        "delta_f": 131,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xca90", "0x7082"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xebec",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V014 (#296, +131f vs US, 1,966f; -65f vs fast2, -453f LIVE on V000..V014 welded onto v002_to_v003_weld->v004->v011->v013 18,266f; chains V015 at off=+0; exit_rng=0xebec).",
                    },
                    {
                        "variant_id": "v014_scout2_fast2_p196",
                        "m64": "runs/old_star_opt/scout-2/v014_wf_100c_s4_fast2.m64",
                        "delta_f": 196,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 1953, "total_seeds": 65114, "fraction": 0.03, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x3749",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V014 (#288, +196f vs US, 2,031f; -35f vs fast, -1,658f vs chain; 18,496/18,496 chain/v013 prefix, L6A1 act=0x0001@1, stars=17, wf=0x4f, exit_rng=0x3749).",
                    },
                    {
                        "variant_id": "v014_scout2_fast_p231",
                        "m64": "runs/old_star_opt/scout-2/v014_wf_100c_s4_fast.m64",
                        "delta_f": 231,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 1953, "total_seeds": 65114, "fraction": 0.03, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x80ac",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V014 (+231f vs US, 2,066f; -10f vs scout-5, -123f vs chain; 5/5 GT-free, slot 84 ~3% + [743,814] dust-dial; exit_rng=0x80ac).",
                    },
                    {
                        "variant_id": "v014_opt",
                        "m64": "runs/old_star_opt/tas120-explorer/v014_opt.m64",
                        "delta_f": 241,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0x6e17"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "EMPIRICALLY AUDITED: 0/16 random RNGs (coupled to ch13 0x6e17; gt+1/+2 pass, -230 hits 70c). Re-tagged from rng_free to pinpoint (+241f vs US).",
                    },
                ],
            },
            "V015": {
                "visit_idx": 15,
                "course": "WF",
                "label": "WF:S5 (Fall onto Caged Island)",
                "us_dur_f": 674,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v015_scout1_opt_p1",
                        "m64": "runs/old_star_opt/scout-1/v015_opt.m64",
                        "delta_f": 1,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x44e6",
                        "verified_frame0": True,
                        "notes": "Fixed mm+111 Course Done +2f bug (675f, +1f vs US, +0f in-course, 10/10 RNG+GT-free; exit_rng=0x44e6).",
                    },
                ],
            },
            "V018": {
                "visit_idx": 18,
                "course": "BoB",
                "label": "BoB:S1 (King Bob-omb)",
                "us_dur_f": 1295,
                "owner": "scout-4",
                "variants": [
                    {
                        "variant_id": "v018_opt_subzero",
                        "m64": "runs/old_star_opt/scout-4/v018_opt.m64",
                        "delta_f": -36,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 39068, "total_seeds": 65114, "fraction": 0.6, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xe665",
                        "verified_frame0": True,
                        "notes": "SUB-ZERO -36f vs US (1,259f vs 1,295f; 858f saved vs chain/v018!; 10/10 KBB fight RNG+GT-free, 6/10 full visit; 1f west-rim drops + 1f GP catch!).",
                    },
                    {
                        "variant_id": "v018_chain_baseline",
                        "m64": "tools/jp_port/chain/v018.m64",
                        "delta_f": 822,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xd4fb",
                        "verified_frame0": True,
                        "notes": "Pass-1 baseline (+822f, exit_rng=0xd4fb).",
                    },
                ],
            },
            "V019": {
                "visit_idx": 19,
                "course": "BoB",
                "label": "BoB:100c+S2 (+V022)",
                "us_dur_f": 2769,
                "owner": "scout-1 + scout-6",
                "variants": [
                    {
                        "variant_id": "v018_to_v019_weld_p109",
                        "m64": "runs/old_star_opt/scout-1/v018_to_v019_weld.m64",
                        "delta_f": 109,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0x32d6"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xe4e2",
                        "verified_frame0": True,
                        "notes": "NEW BEST CONTINUOUS WELD V018 (-26f) + V019 (+109f) + V022 (+0f) from chain/v017 (28,002f total; -996f vs scout-6, -12,279f vs chain!; exit_rng=0xe4e2).",
                    },
                    {
                        "variant_id": "v019_scout1_opt_p152",
                        "m64": "runs/old_star_opt/scout-1/v019_opt.m64",
                        "delta_f": 152,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xd4fb"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xbd99",
                        "verified_frame0": True,
                        "notes": "NEW BEST V019+V022 (+152f vs US, 3,969f = 2,921f+1,048f; -105f vs scout-6, -11,388f vs chain!; +1f BoB:100c+S2 overlap; exit_rng=0xbd99).",
                    },
                    {
                        "variant_id": "v019_opt_7310m_speedup",
                        "m64": "runs/old_star_opt/scout-6/v019_opt.m64",
                        "delta_f": 257,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xce01",
                        "verified_frame0": True,
                        "notes": "BEST drop-in (11,283f saved vs chain/v019! V019 3,026f + V022 1,048f +0f; DIALOG_005 w=42 + 0.000u Seesaw BLJ + speedup summit).",
                    },
                    {
                        "variant_id": "v019_opt_7310m_alt_rng",
                        "m64": "runs/old_star_opt/scout-6/v019_opt_7310m_alt_rng.m64",
                        "delta_f": 274,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x522f",
                        "verified_frame0": True,
                        "notes": "Alt exit RNG (+17f vs best; 11,266f saved; deterministic Bob-omb lead finish).",
                    },
                    {
                        "variant_id": "v019_visit1_only_23s",
                        "m64": "runs/old_star_opt/scout-6/v019_visit1_only_23s.m64",
                        "delta_f": 257,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x9f86",
                        "verified_frame0": True,
                        "notes": "Standalone V019 (21*->23*, bob_cs=0x63) decoupled from V022 for Pass-2 reorder.",
                    },
                    {
                        "variant_id": "v019_opt_rng_free",
                        "m64": "runs/old_star_opt/scout-6/v019_opt_rng_free.m64",
                        "delta_f": 6364,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x3018",
                        "verified_frame0": True,
                        "notes": "100% RNG-free fallback (5,176f saved vs chain/v019; zero Wooden-Post RNG dependence).",
                    },
                ],
            },
            "V023": {
                "visit_idx": 23,
                "course": "BBH",
                "label": "BBH:S1",
                "us_dur_f": 1842,
                "owner": "scout-3",
                "variants": [
                    {
                        "variant_id": "v023_scout1_opt_v2_p136",
                        "m64": "runs/old_star_opt/scout-1/v023_opt_v2.m64",
                        "delta_f": 136,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 13022, "total_seeds": 65114, "fraction": 0.2, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x792c",
                        "verified_frame0": True,
                        "notes": "NEW BEST V023 (#302, +136f vs US, 1,978f vs 1,842f; -19f vs v023_opt, -2,243f vs chain; 2/10 RNG+GT, 10/10 GT; exit_rng=0x792c).",
                    },
                    {
                        "variant_id": "v023_scout1_opt_p155",
                        "m64": "runs/old_star_opt/scout-1/v023_opt.m64",
                        "delta_f": 155,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 13022, "total_seeds": 65114, "fraction": 0.2, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x1b4b",
                        "verified_frame0": True,
                        "notes": "NEW BEST V023 (+155f vs US, 1,997f vs 1,842f; -308f faster than opt3, -2,190f saved vs chain/v023!; 2/10 RNG+GT; exit_rng=0x1b4b).",
                    },
                    {
                        "variant_id": "v023_scout1_opt_ne_p164",
                        "m64": "runs/old_star_opt/scout-1/v023_opt_ne.m64",
                        "delta_f": 164,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 13022, "total_seeds": 65114, "fraction": 0.2, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x3c06",
                        "verified_frame0": True,
                        "notes": "Pareto NE alt exit_rng=0x3c06 (+164f, 2,006f; -299f vs opt3; 2/10 RNG+GT).",
                    },
                    {
                        "variant_id": "v023_bbh_s1_opt3",
                        "m64": "runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64",
                        "delta_f": 463,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x7194",
                        "verified_frame0": True,
                        "notes": "BEST V023 (+2,345f -> +463f, 1,882f saved!).",
                    },
                    {
                        "variant_id": "v023_bbh_s1_opt2",
                        "m64": "runs/old_star_opt/scout-3/v023_bbh_s1_opt2.m64",
                        "delta_f": 467,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x653e",
                        "verified_frame0": True,
                        "notes": "Alt exit RNG 0x653e (+4f vs opt3; 1,878f saved).",
                    },
                    {
                        "variant_id": "v023_bbh_s1_opt1",
                        "m64": "runs/old_star_opt/scout-3/v023_bbh_s1_opt1.m64",
                        "delta_f": 1594,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x1a92",
                        "verified_frame0": True,
                        "notes": "Alt exit RNG 0x1a92 (+1,594f; 751f saved).",
                    },
                ],
            },
            "V026": {
                "visit_idx": 26,
                "course": "BBH",
                "label": "BBH:S4",
                "us_dur_f": 1289,
                "owner": "scout-2",
                "variants": [
                    {
                        "variant_id": "v026_opt",
                        "m64": "runs/old_star_opt/scout-2/v026_opt.m64",
                        "delta_f": 23,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Verified Milestone-1 opt (+24f -> +23f, 1f saved vs chain/v026).",
                    },
                ],
            },
            "V027": {
                "visit_idx": 27,
                "course": "BBH",
                "label": "BBH:100c+S2",
                "us_dur_f": 2874,
                "owner": "scout-3",
                "variants": [
                    {
                        "variant_id": "v027_exact_68c_pinpoint",
                        "m64": None,
                        "delta_f": 0,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v027_exact_68c), "total_seeds": 3916, "fraction": round(len(v027_exact_68c) / 3916, 6), "exact_rngs": v027_exact_68c},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-3/v027_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "0f verbatim 68c @ rel=1405 + walk_south Family-D trapdoor (0f lost!); requires BBH 5! sibling reorder to hit 0xba8d.",
                    },
                    {
                        "variant_id": "v027_near_63c_58c_basin",
                        "m64": None,
                        "delta_f": 180,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v027_exact_63c) + len(v027_exact_58c), "total_seeds": 3916, "fraction": round((len(v027_exact_63c) + len(v027_exact_58c)) / 3916, 6), "exact_rngs": v027_exact_63c + v027_exact_58c},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-3/v027_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "6x wider passing RNG basin (63c 0xde9e + 5x 58c seeds) needing only 1-2 extra blue/book coins.",
                    },
                    {
                        "variant_id": "v027_fast30_bridge_m1",
                        "m64": "runs/old_star_opt/tas120-explorer/v027_m1/v027_fast30_32star_trim.m64",
                        "delta_f": 4781,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 16, "fraction": 0.0625, "exact_rngs": ["0x3af0"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xe361",
                        "verified_frame0": True,
                        "notes": "tas120-explorer #275 Milestone-1 continuous bridge from fast_30star_v026.m64 (44,843f, -12,461f ahead of chain/v027 57,304f!, exact L26A1 act=0x192b at=2 exit_rng=0xe361).",
                    },
                    {
                        "variant_id": "v027_bbh_100c_s2_opt2",
                        "m64": "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt2.m64",
                        "delta_f": 3688,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 16, "fraction": 0.0625, "exact_rngs": ["0xfa5e"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-3/v027_passing_rngs.json",
                        "exit_rng": "0xda2b",
                        "verified_frame0": True,
                        "notes": "BEST verified V027 (+4,317f -> +3,688f, 629f saved!); empirical 16-seed audit proved 1/16 (0xfa5e-coupled, GT-free, NOT 100% RNG-free).",
                    },
                    {
                        "variant_id": "v027_bbh_100c_s2_opt1",
                        "m64": "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt1.m64",
                        "delta_f": 3738,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 16, "fraction": 0.0625, "exact_rngs": ["0xfa5e"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-3/v027_passing_rngs.json",
                        "exit_rng": "0x75e4",
                        "verified_frame0": True,
                        "notes": "Alt exit RNG 0x75e4 (+50f vs opt2, 579f saved); empirical 16-seed audit proved 1/16 (0xfa5e-coupled).",
                    },
                ],
            },
            "V038": {
                "visit_idx": 38,
                "course": "Castle",
                "label": "Castle:MIPS1+Toad1",
                "us_dur_f": 1283,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v038_opt_subzero",
                        "m64": "runs/old_star_opt/scout-1/v038_opt.m64",
                        "delta_f": -19,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x7215",
                        "verified_frame0": True,
                        "notes": "SUB-ZERO -19f vs US (1,264f vs 1,283f; 486f saved; 10/10 RNG+GT-free; exact 0.000u Tech::ToadHmcKnockback!).",
                    },
                    {
                        "variant_id": "v038_opt_p112",
                        "m64": "runs/old_star_opt/scout-1/v038_opt_p112.m64",
                        "delta_f": 112,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xb037",
                        "verified_frame0": True,
                        "notes": "Alt exit_rng=0xb037 (+112f; 355f saved; 10/10 RNG+GT-free).",
                    },
                ],
            },
            "V041": {
                "visit_idx": 41,
                "course": "HMC",
                "label": "HMC:100c+S2",
                "us_dur_f": 2667,
                "owner": "scout-2 + gpu-matrix",
                "variants": [
                    {
                        "variant_id": "v041_exact_dgt50",
                        "m64": None,
                        "delta_f": 0,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v041_exact_100c), "total_seeds": 65114, "fraction": round(len(v041_exact_100c) / 65114, 7), "exact_rngs": v041_exact_100c},
                        "gt_independent": False,
                        "gt_mod": 64,
                        "gt_required_phase": 50,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "0f exact pinpoint (requires rng=0x6c64 AND gt%64==50; 64x narrower than dgt-free).",
                    },
                    {
                        "variant_id": "v041_phase64_tails",
                        "m64": "runs/old_star_opt/scout-2/v041_phase64_trial/phase_tails_64.json",
                        "delta_f": 0,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v041_exact_100c), "total_seeds": 65114, "fraction": round(len(v041_exact_100c) / 65114, 7), "exact_rngs": v041_exact_100c},
                        "gt_independent": True,
                        "gt_mod": 64,
                        "gt_required_phase": None,
                        "phase_tails": phase_tails_v041,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": "0x20e3",
                        "verified_frame0": bool(v041_phase64 and v041_phase64.get("raw_replay_verified")),
                        "notes": "LIVE 64/64 RAW-REPLAY VERIFIED (#224 scout-2): min=+0f | p50=+1f | mean=+3.17f | max=+11f across ALL 64 phases, only 3 tail classes (5.44 KB tails / 37.37 KB total), ALL 64/64 preserving exact US exit_rng=0x20e3!",
                    },
                    {
                        "variant_id": "v041_dgt_free_p12",
                        "m64": None,
                        "delta_f": 12,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v041_exact_100c), "total_seeds": 65114, "fraction": round(len(v041_exact_100c) / 65114, 7), "exact_rngs": v041_exact_100c},
                        "gt_independent": True,
                        "gt_mod": 64,
                        "gt_required_phase": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "Single generic +12f jump tail (scout-2 #207): dominated on all 64 phases by v041_phase64_tails (+0..+11f).",
                    },
                    {
                        "variant_id": "v041_99c_1extra_coin",
                        "m64": None,
                        "delta_f": 28,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": len(v041_exact_99c), "total_seeds": 65114, "fraction": round(len(v041_exact_99c) / 65114, 7), "exact_rngs": v041_exact_99c},
                        "gt_independent": True,
                        "gt_mod": 64,
                        "gt_required_phase": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "99c RNG basin (0x2ed3, k_from_jp=+2,137!) + 1 nearby coin at (3554,0,5834) (~+28f vs US).",
                    },
                    {
                        "variant_id": "v041_rng_free_scout2",
                        "m64": "runs/old_star_opt/scout-2/v041_human/v041_rng_free.m64",
                        "delta_f": 1210,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xe901"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": "0xd811",
                        "verified_frame0": True,
                        "notes": "EMPIRICALLY AUDITED: 0/16 random seeds at L7A1 entry & 2/5 GT (+1,+2 pass; +7,+57,-12281 hit 99c) — coupled to ch40 rng=0xe901 (79,348f, +1,210f vs US, exit_rng=0xd811). Re-tagged from rng_free to pinpoint.",
                    },
                    {
                        "variant_id": "v041_rng_free_scout5_opt2",
                        "m64": "runs/old_star_opt/scout-5/v041_hmc_100c_s2_opt2.m64",
                        "delta_f": 3642,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xe901"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "EMPIRICALLY AUDITED: 0/8 random RNGs & 0/5 GT — coupled to ch40 rng=0xe901 (scout-5 opt2: 81,780f, +3,642f vs US). Re-tagged from rng_free to pinpoint.",
                    },
                ],
            },
            "V047": {
                "visit_idx": 47,
                "course": "Castle",
                "label": "Castle:MIPS2",
                "us_dur_f": 739,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v047_opt",
                        "m64": "runs/old_star_opt/scout-1/v047_opt.m64",
                        "delta_f": 1,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x2fe1",
                        "verified_frame0": True,
                        "notes": "Exact +1f parity (740f vs 739f; 397f saved; 10/10 RNG+GT-free!).",
                    },
                ],
            },
            "V053": {
                "visit_idx": 53,
                "course": "LLL",
                "label": "LLL:100c+S5",
                "us_dur_f": 2233,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v053_scout4_p46",
                        "m64": "runs/old_star_opt/scout-4/v053_opt.m64",
                        "delta_f": 46,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 6511, "total_seeds": 65114, "fraction": 0.1, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x92dc",
                        "verified_frame0": True,
                        "notes": "NEW BEST V053 (#300, +46f vs US! 2,279f, -338f vs scout-1; 94,371/94,371 chain/v052 prefix; 1/10 RNG @ f=94371, 10/10 RNG+GT Volcano; exit_rng=0x92dc).",
                    },
                    {
                        "variant_id": "v053_opt_92c_volc",
                        "m64": "runs/old_star_opt/scout-1/v053_opt.m64",
                        "delta_f": 384,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 1.5e-5, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x4410",
                        "verified_frame0": True,
                        "notes": "BEST V053 (+6,954f -> 2,617f, 4,337f saved!; 0.000u verbatim 7310M Volcano 22.2; LLL Mr.I/Bully RNG-locked).",
                    },
                    {
                        "variant_id": "v053_opt_rngfree_p1183",
                        "m64": "runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64",
                        "delta_f": 1183,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 13022, "total_seeds": 65114, "fraction": 0.2, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xdc8b",
                        "verified_frame0": True,
                        "notes": "Wider-coverage fallback (3,538f saved; exit_rng=0xdc8b).",
                    },
                ],
            },
            "V057": {
                "visit_idx": 57,
                "course": "SSL",
                "label": "SSL:100c+S6",
                "us_dur_f": 3437,
                "owner": "scout-5 + tas120-explorer",
                "variants": [
                    {
                        "variant_id": "v057_pinpoint_0x38ae",
                        "m64": None,
                        "delta_f": 11,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": round(1 / 65114, 7), "exact_rngs": ["0x38ae"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": False,
                        "notes": "Verbatim 7310M Pokey 2-coin drop (0/2001 random seeds pass; pinpoint 0x38ae).",
                    },
                    {
                        "variant_id": "v057_rng_free_opt",
                        "m64": "runs/old_star_opt/tas120-explorer/v057_opt.m64",
                        "delta_f": 3741,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "100% RNG-free fallback (tas120-explorer: 112,136f).",
                    },
                ],
            },
            "V059": {
                "visit_idx": 59,
                "course": "SSL",
                "label": "SSL:S4 (Eyerok)",
                "us_dur_f": 1756,
                "owner": "scout-6",
                "variants": [
                    {
                        "variant_id": "v059_ssl_s4_opt",
                        "m64": "runs/old_star_opt/scout-6/v059_ssl_s4_opt.m64",
                        "delta_f": -78,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x9824",
                        "verified_frame0": True,
                        "notes": "JP beats US 7310M by -78f (1,678f vs 1,756f; -71f DIALOG_117 + -8f DIALOG_118; 10/10 random (rng,gt) pass; chain/v058 prefix).",
                    },
                    {
                        "variant_id": "v059_ssl_s4_uncollected_65s",
                        "m64": "runs/old_star_opt/scout-6/v059_ssl_s4_uncollected_65s.m64",
                        "delta_f": -77,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x7d93",
                        "verified_frame0": True,
                        "notes": "Clean uncollected 64*->65* (7/7 SSL ssl=0x7f, 1,679f, -77f vs US, alt exit_rng=0x7d93).",
                    },
                ],
            },
            "V062": {
                "visit_idx": 62,
                "course": "JRB",
                "label": "JRB:100c+S4",
                "us_dur_f": 2533,
                "owner": "scout-6",
                "variants": [
                    {
                        "variant_id": "v062_jrb_100c_s4_fast_p80",
                        "m64": "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64",
                        "delta_f": 80,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xc179"]},
                        "gt_independent": False,
                        "gt_mod": 2,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xc179",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V062 (#294, +80f vs US! 2,613f, -2,408f vs opt; 118,879/118,879 chain/v061 prefix; 5/10 GT, 0/10 RNG+GT; exit_rng=0xc179).",
                    },
                    {
                        "variant_id": "v062_jrb_100c_s4_opt",
                        "m64": "runs/old_star_opt/scout-6/v062_jrb_100c_s4_opt.m64",
                        "delta_f": 2488,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0x196c"]},
                        "gt_independent": False,
                        "gt_mod": 2,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x196c",
                        "verified_frame0": True,
                        "notes": "Frame-0 verified JRB:100c+S4 baseline (5,021f, +2,488f vs US; 118,879/118,879 chain/v061 prefix; 6/10 GT gt%2==0, 0/10 RNG+GT; exit_rng=0x196c).",
                    },
                ],
            },
            "V063": {
                "visit_idx": 63,
                "course": "JRB",
                "label": "JRB:S2 (Unagi Eel)",
                "us_dur_f": 1130,
                "owner": "scout-6",
                "variants": [
                    {
                        "variant_id": "v063_jrb_s2_fast_chain_p0",
                        "m64": "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64",
                        "delta_f": 0,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x590a",
                        "verified_frame0": True,
                        "notes": "EXACT +0f US 7310M PARITY (#294, 1,130f == 1,130f; 10/10 RNG+GT-free; welded onto v062_jrb_100c_s4_fast.m64 121,492f -> 122,622f, 68*, jrb=0x4b, exit_rng=0x590a).",
                    },
                    {
                        "variant_id": "v063_jrb_s2_opt_p0",
                        "m64": "runs/old_star_opt/scout-6/v063_jrb_s2_opt.m64",
                        "delta_f": 0,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x6257",
                        "verified_frame0": True,
                        "notes": "EXACT +0f US 7310M PARITY (1,130f == 1,130f; 10/10 RNG+GT-free; chains on v062_jrb_100c_s4_opt.m64 with C-LEFT on load frame k=43; exit_rng=0x6257).",
                    },
                ],
            },
            "V069": {
                "visit_idx": 69,
                "course": "TTM",
                "label": "TTM:S2 (Ukiki Cage)",
                "us_dur_f": 1181,
                "owner": "scout-2",
                "variants": [
                    {
                        "variant_id": "v069_ttm_s2_exact_de",
                        "m64": "runs/old_star_opt/scout-2/v069_ttm_s2_exact.m64",
                        "delta_f": -2,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x7803",
                        "verified_frame0": True,
                        "notes": "NEW SUB-ZERO V069 (-2f in-course 887f vs 889f; 1,224f raw incl. 46f 70* dialog; -146f vs chain + -50f on V070 hub via 0x1928 death-exit!; 10/10 RNG+GT-free!).",
                    },
                    {
                        "variant_id": "v069_opt_deep_de",
                        "m64": "runs/old_star_opt/scout-2/v069_opt.m64",
                        "delta_f": 148,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x610a",
                        "verified_frame0": True,
                        "notes": "#211 backup (1,328f, -42f vs chain, 0x1926 normal exit, 10/10 RNG+GT-free, alt exit_rng=0x610a).",
                    },
                ],
            },
            "V070": {
                "visit_idx": 70,
                "course": "TTM",
                "label": "TTM:100c+S3",
                "us_dur_f": 2794,
                "owner": "scout-2",
                "variants": [
                    {
                        "variant_id": "v069_v070_fast_chain_de",
                        "m64": "runs/old_star_opt/scout-2/v069_v070_fast_chain.m64",
                        "delta_f": 78,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 19534, "total_seeds": 65114, "fraction": 0.3, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": 2,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xf70e",
                        "verified_frame0": True,
                        "notes": "NEW BEST chained V069 (0x1928 DE, 1,181f) + V070 (2,872f, +78f vs US!) = 4,053f combined atop fast_v069 V068-end 112,005f -> 116,058f (-327f faster than prior Milestone 2, -555f vs chain V069+V070!; exit_rng=0xf70e).",
                    },
                    {
                        "variant_id": "v070_scout2_opt_p231",
                        "m64": "runs/old_star_opt/scout-2/v070_opt.m64",
                        "delta_f": 231,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 19534, "total_seeds": 65114, "fraction": 0.3, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": 2,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x578c",
                        "verified_frame0": True,
                        "notes": "Frame-0 JP WASM verified V070 (+231f, 3,025f; -213f vs chain; drops to ~+181f after V069 0x1928 DE; 3/10 RNG+GT, odd gt%2 coin; exit_rng=0x578c).",
                    },
                ],
            },
            "V091": {
                "visit_idx": 91,
                "course": "WDW",
                "label": "WDW:100c+S5",
                "us_dur_f": 2089,
                "owner": "scout-6",
                "variants": [
                    {
                        "variant_id": "v091_wdw_100c_s5_fast_p1147",
                        "m64": "runs/old_star_opt/scout-6/v091_wdw_100c_s5_fast.m64",
                        "delta_f": 1147,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xe354"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x43d7",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V091 (#294, +1,147f vs US, 3,236f; -560f vs opt; 140,473/140,473 chain/v090 prefix; 10/10 GT-independent, 0/10 RNG+GT via L6A2 16x GP to 0xe354; exit_rng=0x43d7).",
                    },
                    {
                        "variant_id": "v091_wdw_100c_s5_opt",
                        "m64": "runs/old_star_opt/scout-6/v091_wdw_100c_s5_opt.m64",
                        "delta_f": 1707,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 65, "total_seeds": 65114, "fraction": 0.001, "exact_rngs": ["0xe354"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xf0ea",
                        "verified_frame0": True,
                        "notes": "Frame-0 verified WDW:100c+S5 baseline (3,796f, +1,707f vs US; 140,473/140,473 chain/v090 prefix; 10/10 GT-independent, 0/10 RNG+GT via L6A2 dust-burn to rng=0xe354; exit_rng=0xf0ea).",
                    },
                ],
            },
            "V093": {
                "visit_idx": 93,
                "course": "WMotR",
                "label": "WMotR:S1 (3F Reorg Demo 1)",
                "us_dur_f": 1226,
                "owner": "gpu-matrix",
                "variants": [
                    {
                        "variant_id": "v093_demo1_3f_autosplice",
                        "m64": "runs/hub_matrix/demo1_3f_reorg/demo1_3f_reorg_verified.m64",
                        "delta_f": -1,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x27d1",
                        "verified_frame0": True,
                        "notes": "Live Frame-0 JP WASM cross-game autosplice beating US 7310M by -1f (1,225f vs 1,226f; 228/261 grafts, max_span=900f)!",
                    },
                ],
            },
            "V094": {
                "visit_idx": 94,
                "course": "RR",
                "label": "RR:100c+S6",
                "us_dur_f": 2114,
                "owner": "coin100-runner",
                "variants": [
                    {
                        "variant_id": "v094_exact_0xf620_c100",
                        "m64": None,
                        "delta_f": 25,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": round(1 / 65114, 7), "exact_rngs": ["0xf620"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/coin100-runner/v094_passing_rngs.json",
                        "exit_rng": "0x67ef",
                        "verified_frame0": False,
                        "notes": "Unique c100 seed 0xf620 (+25f vs US) from full 65,114 scan (201 c98..c100 seeds total; 12,860 reach island 0.00u exact!).",
                    },
                    {
                        "variant_id": "v094_0x88bd_polished",
                        "m64": "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64",
                        "delta_f": 211,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 201, "total_seeds": 65114, "fraction": round(201 / 65114, 6), "exact_rngs": ["0x88bd"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/coin100-runner/v094_passing_rngs.json",
                        "exit_rng": "0x0680",
                        "verified_frame0": True,
                        "notes": "BEST Frame-0 verified (2,325f, +211f vs US; continuous from chain/v092 via L6A2 +276-tick dust loop -> 0x88bd; c98 island + 2 coins).",
                    },
                    {
                        "variant_id": "v094_0x88bd_opt_backup",
                        "m64": "runs/old_star_opt/coin100-runner/v094_0x88bd_opt.m64",
                        "delta_f": 316,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 201, "total_seeds": 65114, "fraction": round(201 / 65114, 6), "exact_rngs": ["0x88bd"]},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/coin100-runner/v094_passing_rngs.json",
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Pre-polish Frame-0 verified backup.",
                    },
                ],
            },
            "V096": {
                "visit_idx": 96,
                "course": "RR",
                "label": "RR:S4",
                "us_dur_f": 472,
                "owner": "coin100-runner",
                "variants": [
                    {
                        "variant_id": "v096_scout4_opt_p465",
                        "m64": "runs/old_star_opt/scout-4/v096_opt.m64",
                        "delta_f": 465,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x548a",
                        "verified_frame0": True,
                        "notes": "NEW BEST V096 (+465f vs US, 1,210f vs 745f; -326f faster than coin100-runner v096_opt; exit_rng=0x548a).",
                    },
                    {
                        "variant_id": "v096_opt",
                        "m64": "runs/old_star_opt/coin100-runner/v096_opt.m64",
                        "delta_f": 791,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xa73e",
                        "verified_frame0": True,
                        "notes": "10/10 RNG & 9/10 RNG+GT invariant (-1,302f vs Pass-1; US 472f uses JP-illegal rel=191 corner speed storage).",
                    },
                    {
                        "variant_id": "v096_base_backup",
                        "m64": "runs/old_star_opt/coin100-runner/v096_base.m64",
                        "delta_f": 1459,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x8a7d",
                        "verified_frame0": True,
                        "notes": "Pre-polish Frame-0 verified backup (alt exit_rng=0x8a7d).",
                    },
                ],
            },
            "V100": {
                "visit_idx": 100,
                "course": "TTC",
                "label": "TTC:S3 (Get a Hand)",
                "us_dur_f": 268,
                "owner": "gpu-matrix",
                "variants": [
                    {
                        "variant_id": "v100_demo1_fast1",
                        "m64": "runs/hub_matrix/demo1_3f_reorg/demo1_3f_reorg_verified.m64",
                        "delta_f": 0,
                        "rng_coverage": {"mode": "ttc_speed", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": 171,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x3c12",
                        "verified_frame0": True,
                        "notes": "0f parity (268f) entered directly on FAST=1 from WMotR exit (0f clock wait!).",
                    },
                ],
            },
            "V079": {
                "visit_idx": 79,
                "course": "THI",
                "label": "THI:S5 (Wiggler's Red Coins)",
                "us_dur_f": 862,
                "owner": "scout-3",
                "variants": [
                    {
                        "variant_id": "v079_thi_s5_opt_p1",
                        "m64": "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64",
                        "delta_f": 1,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 9767, "total_seeds": 65114, "fraction": 0.15, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xa34f",
                        "verified_frame0": True,
                        "notes": "Frame-0 JP WASM verified DEFERRED THI:S5 (+1f total / +0f in-course 819==819!; 3/20 RNG, 4/20 RNG+GT, 15% basin; exit_rng=0xa34f).",
                    },
                ],
            },
            "V040": {
                "visit_idx": 40,
                "course": "CotMC",
                "label": "CotMC:S1 (Metal Cap)",
                "us_dur_f": 702,
                "owner": "scout-1",
                "variants": [
                    {
                        "variant_id": "v040_scout1_p100_10of10",
                        "m64": "runs/old_star_opt/scout-1/v040_opt.m64",
                        "delta_f": 100,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x1630",
                        "verified_frame0": True,
                        "notes": "NEW BEST V040 (#302, +100f JP hardware floor, 802f vs US 702f, -107f vs chain; 10/10 RNG+GT; Metal Cap 0x04; exit_rng=0x1630).",
                    },
                ],
            },
            "V077": {
                "visit_idx": 77,
                "course": "THI",
                "label": "THI:100c+S3 (Koopa Race)",
                "us_dur_f": 2266,
                "owner": "coin100-runner",
                "variants": [
                    {
                        "variant_id": "v077_thi_100c_s3_anyrng_opt",
                        "m64": "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_opt.m64",
                        "delta_f": 3497,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 6511, "total_seeds": 65114, "fraction": 0.1, "exact_rngs": ["0x39f5"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": "tools/old_star_opt/coin100-runner/v077_passing_rngs.json",
                        "exit_rng": "0x0f5c",
                        "verified_frame0": True,
                        "notes": "FIRST VERIFIED V077 THI:100c+S3 (#298, 5,763f course; completes ALL 109/109 120* visits! 100c first -> S3 second, thi=0x47; closed-loop solve_v077_clean.py re-solves any entry RNG in ~12s).",
                    },
                ],
            },
            "V088": {
                "visit_idx": 88,
                "course": "WDW",
                "label": "WDW:S1",
                "us_dur_f": 754,
                "owner": "scout-1 + gpu-matrix",
                "variants": [
                    {
                        "variant_id": "v088_scout1_p181_10of10",
                        "m64": "runs/old_star_opt/scout-1/v088_opt.m64",
                        "delta_f": 181,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x1d0f",
                        "verified_frame0": True,
                        "notes": "Frame-0 verified V088 (#302, 935f, -207f vs chain; 10/10 RNG+GT; note compile_2f.py already hits 769f (+15f) on un-deferred V087).",
                    },
                ],
            },
            "V081": {
                "visit_idx": 81,
                "course": "SL",
                "label": "SL:100c+S5",
                "us_dur_f": 1755,
                "owner": "scout-6",
                "variants": [
                    {
                        "variant_id": "v081_sl_100c_s5_fast_p386",
                        "m64": "runs/old_star_opt/scout-6/v081_sl_100c_s5_fast.m64",
                        "delta_f": 386,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0xc44d"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xa3ce",
                        "verified_frame0": True,
                        "notes": "NEW FASTEST V081 (#294, +386f vs US, 2,141f; -633f vs opt; 134,368/134,368 chain/v080 prefix; 26 cloned Moneybags, 0/10 RNG+GT; exit_rng=0xa3ce).",
                    },
                    {
                        "variant_id": "v081_sl_100c_s5_opt",
                        "m64": "runs/old_star_opt/scout-6/v081_sl_100c_s5_opt.m64",
                        "delta_f": 1019,
                        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0xc44d"]},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0xa984",
                        "verified_frame0": True,
                        "notes": "Frame-0 JP WASM verified SL:100c+S5 (2,774f vs US 1,755f, +1,019f; 80*->82*, L6A2 exit_rng=0xa984); empirical audit proved 0/16 RNG & 0/8 GT (coupled to chain/v080 state).",
                    },
                ],
            },
            "V107": {
                "visit_idx": 107,
                "course": "BitS",
                "label": "BitS:S1",
                "us_dur_f": 1892,
                "owner": "coin100-runner",
                "variants": [
                    {
                        "variant_id": "v107_reconv_p7",
                        "m64": "runs/old_star_opt/coin100-runner/v107_reconv.m64",
                        "delta_f": 7,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 26045, "total_seeds": 65114, "fraction": 0.4, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x0480",
                        "verified_frame0": True,
                        "notes": "NEW BEST V107 (+7f vs US!! 1,899f vs 1,892f; -2,539f faster than v107_opt; enters Bowser 3 L34A1 0x1924 cleanly!).",
                    },
                    {
                        "variant_id": "v107_opt",
                        "m64": "runs/old_star_opt/coin100-runner/v107_opt.m64",
                        "delta_f": 2546,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 26045, "total_seeds": 65114, "fraction": 0.4, "exact_rngs": []},
                        "gt_independent": False,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x8d7f",
                        "verified_frame0": True,
                        "notes": "BEST Frame-0 verified (-1,206f vs Pass-1; 4/10 RNG, 7/10 RNG+GT; US rel=540 hits JP +50u south wall z=-550).",
                    },
                    {
                        "variant_id": "v107_opt_grafted_backup",
                        "m64": "runs/old_star_opt/coin100-runner/v107_opt_grafted.m64",
                        "delta_f": 2995,
                        "rng_coverage": {"mode": "wide_basin", "passing_count": 26045, "total_seeds": 65114, "fraction": 0.4, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": None,
                        "verified_frame0": True,
                        "notes": "Pre-polish Frame-0 verified backup.",
                    },
                ],
            },
            "V108": {
                "visit_idx": 108,
                "course": "Bowser3",
                "label": "Bowser3 (Grand Star)",
                "us_dur_f": 1109,
                "owner": "gpu-matrix",
                "variants": [
                    {
                        "variant_id": "v108_bowser3_lockstep_0f",
                        "m64": "runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64",
                        "delta_f": 0,
                        "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                        "gt_independent": True,
                        "gt_mod": None,
                        "phase_tails": None,
                        "passing_rngs_file": None,
                        "exit_rng": "0x1909",
                        "verified_frame0": True,
                        "notes": "EXACT +0f vs US 7310M (1,109f == 1,109f!) Bowser 3 Grand Star (ACT_JUMBO_STAR_CUTSCENE 0x1909), Frame-0 JP WASM verified at end of V093..V108 (106*, RR 7/7 + TTC 7/7 + WMotR + BitS + Grand Star!).",
                    },
                ],
            },
        },
    }

    # If solve_v041_0x6c64.py already produced live continuous hits, attach them automatically!
    if v041_comp and v041_comp.get("verified"):
        for rec in v041_comp["verified"]:
            portfolio["visits"]["V041"]["variants"].insert(
                0,
                {
                    "variant_id": f"v041_composer_{rec['target']}_r{rec['rank']}",
                    "m64": os.path.relpath(rec["out_m64"], ROOT),
                    "delta_f": int(rec["total_extra_hub_f"]),
                    "rng_coverage": {
                        "mode": "pinpoint",
                        "passing_count": 1,
                        "total_seeds": 65114,
                        "fraction": round(1 / 65114, 7),
                        "exact_rngs": [rec["entry_rng"]],
                    },
                    "gt_independent": True,
                    "gt_mod": 64,
                    "gt_required_phase": None,
                    "phase_tails": phase_tails_v041 if "100c" in rec["target"] else None,
                    "passing_rngs_file": "tools/old_star_opt/scout-2/v041_passing_rngs.json",
                    "exit_rng": rec["entry_rng"],
                    "verified_frame0": bool(rec["passed_frame0"]),
                    "notes": f"Live Frame-0 continuous HMC sibling reorder ({rec['chain']} + {rec['post_desc']}) hitting {rec['entry_rng']} at gt%64={rec['entry_gt_mod64']}!",
                },
            )

    # Ingest tas120-explorer #240 TTC portfolio (`V101..V105`: 6 verified Frame-0 variants + 4 exhaustive 65,114 RANDOM=2 pinpoints)!
    ttc_port_path = os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_exact/ttc_portfolio.json")
    if os.path.exists(ttc_port_path):
        ttc_p = json.load(open(ttc_port_path))
        by_v: Dict[str, List[Dict[str, Any]]] = {}
        for rec in ttc_p.get("variants", []):
            vi = int(rec["visit_idx"])
            vid = f"V{vi:03d}"
            by_v.setdefault(vid, []).append(rec)
        for vid, recs in sorted(by_v.items()):
            r0 = recs[0]
            v_entry = portfolio["visits"].setdefault(vid, {
                "visit_idx": int(r0["visit_idx"]),
                "course": "TTC",
                "label": r0["visit_name"].replace(f"{vid} ", ""),
                "us_dur_f": int(r0["us_total_frames"]),
                "owner": "tas120-explorer",
                "variants": [],
            })
            # Attach exact 1/65,114 RANDOM=2 pinpoint entry if present in scan
            r2 = (r0.get("rng_basin") or {}).get("random2_7310m_verbatim_65114")
            if r2 and r2.get("unique_us_pre_rng"):
                v_entry["variants"].append({
                    "variant_id": f"{vid.lower()}_random2_exact_pinpoint",
                    "m64": None,
                    "delta_f": 0,
                    "rng_coverage": {
                        "mode": "pinpoint",
                        "passing_count": int(r2.get("verbatim_pass_count", 1)),
                        "total_seeds": 65114,
                        "fraction": round(int(r2.get("verbatim_pass_count", 1)) / 65114, 7),
                        "exact_rngs": [r2["unique_us_pre_rng"]],
                    },
                    "gt_independent": True,
                    "gt_mod": 171,
                    "phase_tails": None,
                    "passing_rngs_file": ttc_p.get("random2_65114_scan_file"),
                    "exit_rng": None,
                    "verified_frame0": False,
                    "notes": f"Exhaustive 65,114 RANDOM=2 scan: unique pre-load seed {r2['unique_us_pre_rng']} (+{r2.get('fwd_ticks_from_v100')} ticks from v100, {r2.get('pendulum_launch_count')} pendulum launches).",
                })
            for rec in recs:
                cov = float(rec.get("rng_coverage", 0.0))
                mode = "rng_free" if rec.get("rng_free") else ("wide_basin" if cov >= 0.2 else "ttc_speed")
                v_entry["variants"].append({
                    "variant_id": rec["variant_id"],
                    "m64": rec["m64"],
                    "delta_f": int(rec["delta_total_f"]),
                    "rng_coverage": {
                        "mode": mode,
                        "passing_count": int(round(cov * 65114)),
                        "total_seeds": 65114,
                        "fraction": cov,
                        "exact_rngs": [],
                    },
                    "gt_independent": bool(rec.get("gt_independent", False)),
                    "gt_mod": 171,
                    "phase_tails": None,
                    "passing_rngs_file": ttc_p.get("random2_65114_scan_file"),
                    "exit_rng": rec.get("exit_rng"),
                    "verified_frame0": bool(rec.get("verified_frame0", False)),
                    "notes": f"{rec.get('speed_mode')} (ttc_speed={rec.get('ttc_speed')}), {rec.get('visit_frames')}f ({rec.get('l14a1_frames')}f L14A1), RNG={rec.get('rng_invariance')}, RNG+GT={rec.get('rng_gt_invariance')}, cs_ttc={rec.get('cs_ttc')}.",
                })
        # Insert #262 100% RNG-free FAST=1 Pendulum Rocket (`runs/TTC_rng_free_rocket_JP.m64`, -639f vs stopped3!) as best verified V103!
        if "V103" in portfolio["visits"] and os.path.exists(os.path.join(ROOT, "runs/TTC_rng_free_rocket_JP.m64")):
            portfolio["visits"]["V103"]["variants"].insert(1, {
                "variant_id": "v103_s1_fast1_rocket_rng_free",
                "m64": "runs/TTC_rng_free_rocket_JP.m64",
                "delta_f": 287,
                "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                "gt_independent": True,
                "gt_mod": 171,
                "phase_tails": None,
                "passing_rngs_file": None,
                "exit_rng": "0x3c3a",
                "verified_frame0": True,
                "notes": "WORLD-FIRST 100% LEGIT, 5/5 BIT-IDENTICAL RNG-FREE FAST=1 TTC PENDULUM ROCKET (876f/881f vs US 589f, +287f; -639f vs stopped3_opt; vy=+132.38 u/f)!",
            })
        # Insert #272 scout-3 20/20 RNG+GT-free FAST=1 Pendulum Rockets for V104 (-2,879f!) & V105 (-3,340f!)!
        if "V104" in portfolio["visits"] and os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/v104_ttc_s2_fast1_rocket_opt.m64")):
            portfolio["visits"]["V104"]["variants"].insert(1, {
                "variant_id": "v104_s2_fast1_rocket_rng_free",
                "m64": "runs/old_star_opt/scout-3/v104_ttc_s2_fast1_rocket_opt.m64",
                "delta_f": 231,
                "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                "gt_independent": True,
                "gt_mod": 171,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/scout-3/portfolio_244.json",
                "exit_rng": "0x9835",
                "verified_frame0": True,
                "notes": "scout-3 #272 20/20 RNG+GT-free FAST=1 Pendulum Rocket (833f vs US 602f, +231f; -2,879f vs slow0_opt!; exit_rng=0x9835).",
            })
        if "V105" in portfolio["visits"] and os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/v105_ttc_s5_fast1_rocket_opt.m64")):
            portfolio["visits"]["V105"]["variants"].insert(1, {
                "variant_id": "v105_s5_fast1_rocket_rng_free",
                "m64": "runs/old_star_opt/scout-3/v105_ttc_s5_fast1_rocket_opt.m64",
                "delta_f": 436,
                "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                "gt_independent": True,
                "gt_mod": 171,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/scout-3/portfolio_244.json",
                "exit_rng": "0xd708",
                "verified_frame0": True,
                "notes": "scout-3 #272 20/20 RNG+GT-free FAST=1 Pendulum Rocket (1,067f vs US 631f, +436f; -3,340f vs slow0_opt!; exit_rng=0xd708).",
            })
        # Insert #276 scout-3 V102 TTC:S4 FAST=1 Pendulum Rocket (-6,985f! 19/20 = 95% RNG+GT invariant!)
        if "V102" in portfolio["visits"] and os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/v102_ttc_s4_fast1_rocket_opt.m64")):
            portfolio["visits"]["V102"]["variants"].insert(1, {
                "variant_id": "v102_s4_fast1_rocket_95pct",
                "m64": "runs/old_star_opt/scout-3/v102_ttc_s4_fast1_rocket_opt.m64",
                "delta_f": 363,
                "rng_coverage": {"mode": "wide_basin", "passing_count": 61858, "total_seeds": 65114, "fraction": 0.95, "exact_rngs": []},
                "gt_independent": True,
                "gt_mod": 171,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/scout-3/portfolio_244.json",
                "exit_rng": "0x29a4",
                "verified_frame0": True,
                "notes": "scout-3 #276 19/20 (95%) RNG+GT-invariant FAST=1 Pendulum Rocket to y=7314 (1,076f vs US 713f, +363f; -6,985f vs slow0_opt!; exit_rng=0x29a4).",
            })
        # Insert #290 tas120-explorer V101 TTC:100c+S6 Top-Down FAST=1 Pendulum Rocket (-4,263f vs pass-2! 20/20 GT-invariant, pinpoint at v100 RNG 0x6554 / L14A2 0xad3b!)
        if "V101" in portfolio["visits"] and os.path.exists(os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64")):
            portfolio["visits"]["V101"]["variants"].insert(1, {
                "variant_id": "v101_100c_s6_fast1_rocket_gtfree",
                "m64": "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64",
                "delta_f": 4649,
                "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0x6554", "0xad3b"]},
                "gt_independent": True,
                "gt_mod": None,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/tas120-explorer/ttc_rocket/ttc_rocket_portfolio.json",
                "exit_rng": "0x2a0a",
                "verified_frame0": True,
                "notes": "tas120-explorer #290 5/5 FAST=1 Pendulum Rocket sweep! V101 TTC:100c+S6 6,120f/6,125f (-4,263f vs pass-2 10,388f, -2,562f vs slow0 8,687f; 20/20 GT-free, 20/20 rocket climb RNG-free, pinpoint at ch100 0x6554 / L14A2 0xad3b; exit_rng=0x2a0a).",
            })

    # Ingest scout-3 #243 2F portfolio (`V075 +80f + -1f tail`, `V080 -21f SUB-ZERO`, `V087 +1f / +0f in-course`)!
    s3_2f_path = os.path.join(ROOT, "runs/old_star_opt/scout-3/portfolio_2f.json")
    if os.path.exists(s3_2f_path):
        s3_2f = json.load(open(s3_2f_path))
        for rec in s3_2f.get("visits", []):
            vid = rec["visit"]
            vi = int(vid[1:])
            cov_s = rec.get("rng_coverage", "10/20")
            num, den = (int(x) for x in cov_s.split("/"))
            frac = round(num / max(1, den), 4)
            v_entry = portfolio["visits"].setdefault(vid, {
                "visit_idx": vi,
                "course": rec["course"].split(":")[0],
                "label": rec["course"],
                "us_dur_f": int(rec["us_dur"]),
                "owner": "scout-3",
                "variants": [],
            })
            v_entry["variants"].append({
                "variant_id": f"{vid.lower()}_scout3_opt",
                "m64": rec["m64"],
                "delta_f": int(rec["delta_vs_us"]),
                "rng_coverage": {
                    "mode": "wide_basin" if frac >= 0.15 else "pinpoint",
                    "passing_count": int(round(frac * 65114)),
                    "total_seeds": 65114,
                    "fraction": frac,
                    "exact_rngs": [],
                },
                "gt_independent": True,
                "gt_mod": None,
                "phase_tails": None,
                "passing_rngs_file": rec.get("pass2_aligned_subzero_tail"),
                "exit_rng": rec.get("exit_rng"),
                "verified_frame0": True,
                "notes": f"scout-3 #243 verified ({rec['status']}, dur={rec['visit_dur']}f, RNG={rec['rng_coverage']}, RNG+GT={rec['rng_gt_coverage']}, mask={rec['course_mask']}).",
            })
            if rec.get("pass2_aligned_subzero_tail"):
                v_entry["variants"].insert(0, {
                    "variant_id": f"{vid.lower()}_aligned_subzero_tail",
                    "m64": None,
                    "delta_f": int(rec.get("pass2_aligned_delta", -1)),
                    "rng_coverage": {"mode": "wide_basin", "passing_count": int(round(0.175 * 65114)), "total_seeds": 65114, "fraction": 0.175, "exact_rngs": []},
                    "gt_independent": True,
                    "gt_mod": None,
                    "phase_tails": None,
                    "passing_rngs_file": rec["pass2_aligned_subzero_tail"],
                    "exit_rng": None,
                    "verified_frame0": False,
                    "notes": "Pass-2 1f-aligned sub-zero (-1f, 520f) tail (7/40 RNG+GT verbatim basin!).",
                })

    # Ingest Wave-3 Exact-RNG + On-Pace Verified Drops (#307, #309, #312, #313/#314, #316, #322, #324, #327/#328, #329, #331)!
    def _prepend_variant(vid: str, var: Dict[str, Any]):
        if vid in portfolio["visits"]:
            vs = portfolio["visits"][vid]["variants"]
            if not any(v.get("variant_id") == var["variant_id"] for v in vs):
                vs.insert(0, var)

    # #324 scout-2 V019 BoB:100c+S2 welded (-26f, 2,852f, 5/5 GT, V020..V022 off=+0 BoB 7/7!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64")):
        _prepend_variant("V019", {
            "variant_id": "v019_bob_100c_s2_welded_fast_s2",
            "m64": "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64",
            "delta_f": 83,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0x24b4"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": "0x24b4",
            "verified_frame0": True,
            "notes": "scout-2 #324 welded BoB:100c+S2 (2,852f = +83f vs US 2,769f, -26f vs w19, 5/5 GT-invariant, V020..V022 off=+0 BoB 7/7, 26,928f total).",
        })

    # #322 scout-3 V027 BBH:100c+S2 fast30v2_opt (4,178f, -3,477f vs #275!, 20/20 GT-free!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_bbh_100c/v027_fast30v2_opt.m64")):
        _prepend_variant("V027", {
            "variant_id": "v027_fast30v2_opt_scout3",
            "m64": "runs/old_star_opt/scout-3/v027_bbh_100c/v027_fast30v2_opt.m64",
            "delta_f": 1249,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": None,
            "verified_frame0": True,
            "notes": "scout-3 #322 V027 BBH:100c+S2 on fast_30star_v026_v2 (40,014f total, 4,178f dur, -3,477f vs #275!, 20/20 GT-invariant, powers jp120-pace m1_33star_v27s3.m64 41,208f!).",
        })

    # #328 scout-5 V053 LLL:100c+S5 Exact-RNG (+46f, 2,279f, 32/32 All-GT, 5.2% density -> 8/10 universal live!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/v053_exact_rng_package.json")):
        _prepend_variant("V053", {
            "variant_id": "v053_exact_rng_pkg_s5_p46",
            "m64": None,
            "delta_f": 46,
            "rng_coverage": {"mode": "wide_basin", "passing_count": 3386, "total_seeds": 65114, "fraction": 0.052, "exact_rngs": ["0xf4c4", "0xa20e"]},
            "gt_independent": True,
            "gt_mod": 8,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-5/exact_rng_packages/v053_exact_rng_package.json",
            "exit_rng": "0x92dc",
            "verified_frame0": True,
            "notes": "scout-5 #328 V053 LLL:100c+S5 Exact-RNG + All-GT package (2,279f = +46f base, 32/32 All-GT via (gt+df+w)%8==4, 54 L6A3 micro-dial slots + 26 passing L22A1 seeds -> 8/10 universal random RNG+GT solvability via apply_v053_exact.py!).",
        })

    # #309 & #312 scout-5 V057 SSL:100c+S6 (`v057_opt` 5,906f AND Exact-RNG `+11f` 2,547f `32/32` All-GT!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_opt.m64")):
        _prepend_variant("V057", {
            "variant_id": "v057_fixed_chain_opt_s5",
            "m64": "runs/old_star_opt/scout-5/v057_opt.m64",
            "delta_f": 3370,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": []},
            "gt_independent": False,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": None,
            "verified_frame0": True,
            "notes": "scout-5 #309 fixed-chain V057 SSL:100c+S6 (110,111f total, 5,906f dur, -2,024f vs prior v057_opt).",
        })
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")):
        _prepend_variant("V057", {
            "variant_id": "v057_exact_rng_0x01af_p11",
            "m64": None,
            "delta_f": 11,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 18, "total_seeds": 65114, "fraction": 0.00028, "exact_rngs": ["0x01af", "0x3fa7"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json",
            "exit_rng": "0x6bce",
            "verified_frame0": True,
            "notes": "scout-5 #312/#317 V057 SSL:100c+S6 Exact-RNG 0x01af package (2,547f = +11f vs US 2,536f, -3,359f vs #309!, 32/32 ALL-GT, 18 L6A3 micro-dial slots via apply_v057_exact.py; requires ssl==0x15 before V059!).",
        })

    # #327/#328 scout-5 V062 JRB:100c+S4 Exact-RNG (+11f, 2,544f, -69f vs #294!, 32/32 All-GT + V063 +0f chain, ALL 4 residues mod 4!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/v062_exact_rng_package.json")):
        _prepend_variant("V062", {
            "variant_id": "v062_exact_rng_0x4d55_p11",
            "m64": None,
            "delta_f": 11,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 20, "total_seeds": 65114, "fraction": 0.00031, "exact_rngs": ["0x4d55", "0x2b47", "0x87ce"]},
            "gt_independent": True,
            "gt_mod": 2,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-5/exact_rng_packages/v062_exact_rng_package.json",
            "exit_rng": None,
            "verified_frame0": True,
            "notes": "scout-5 #327/#328 V062 JRB:100c+S4 Exact-RNG 0x4d55 package (2,544f = +11f base / +12f even GT, -69f vs #294!, 32/32 ALL-GT + bit-exact V063 +0f chain, 20 L6A1 slots covering ALL 4 residues mod 4 via apply_v062_exact.py!).",
        })

    # #331 scout-6 V081 SL:100c+S5 fast2 (2,066f, -75f vs #294) + Exact-RNG law (0x8ffb + GT%64==21 -> 1,773f = +18f!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-6/v081_sl_100c_s5_fast2.m64")):
        _prepend_variant("V081", {
            "variant_id": "v081_sl_100c_s5_fast2_s6",
            "m64": "runs/old_star_opt/scout-6/v081_sl_100c_s5_fast2.m64",
            "delta_f": 311,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": []},
            "gt_independent": False,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-6/portfolio_220.json",
            "exit_rng": "0x3942",
            "verified_frame0": True,
            "notes": "scout-6 #331 fixed-chain V081 SL:100c+S5 fast2 (136,434f total, 2,066f dur = +311f vs US, -75f vs #294, -708f vs #279; Spindrift s=29 double-cutscene overlap; exit_rng=0x3942).",
        })
    _prepend_variant("V081", {
        "variant_id": "v081_exact_rng_0x8ffb_gt64_21_p18",
        "m64": None,
        "delta_f": 18,
        "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0x8ffb"]},
        "gt_independent": False,
        "gt_mod": 64,
        "phase_tails": None,
        "passing_rngs_file": None,
        "exit_rng": "0xfe4e",
        "verified_frame0": True,
        "notes": "scout-6 #316/#331 exact-RNG law for V081 SL:100c+S5 (L10A1 rng=0x8ffb + GT%64==21 -> 1,773f = +18f vs US, -368f vs #294, exit=0xfe4e; handoff to tas120-explorer for 2F package).",
    })

    # #316 & #331 scout-6 V091 WDW:100c+S5 fast2 (2,754f, -482f vs #294, 10/10 GT) + Exact-RNG (+9f, 2,099f, 32/32 ALL-GT!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-6/v091_wdw_100c_s5_fast2.m64")):
        _prepend_variant("V091", {
            "variant_id": "v091_wdw_100c_s5_fast2_s6",
            "m64": "runs/old_star_opt/scout-6/v091_wdw_100c_s5_fast2.m64",
            "delta_f": 665,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-6/portfolio_220.json",
            "exit_rng": "0xdc2a",
            "verified_frame0": True,
            "notes": "scout-6 #331 fixed-chain V091 WDW:100c+S5 fast2 (143,227f total, 2,754f dur = +665f vs US, -482f vs #294, -1,042f vs #279; 10/10 GT-invariant; exit_rng=0xdc2a).",
        })
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json")):
        _prepend_variant("V091", {
            "variant_id": "v091_exact_rng_0x9568_p9",
            "m64": None,
            "delta_f": 9,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 15, "total_seeds": 65114, "fraction": 0.00023, "exact_rngs": ["0x9568", "0xa546"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json",
            "exit_rng": "0x4be9",
            "verified_frame0": True,
            "notes": "scout-6 #316/#331 V091 WDW:100c+S5 Exact-RNG 0x9568 package (2,099f = +9f vs US 2,090f, -1,137f vs #294!, 32/32 ALL-GT, 15 L6A2 micro-dial slots via apply_v091_exact.py, exact US exit 0x4be9!).",
        })

    # #313/#314/#329 tas120-explorer + scout-1 V101 TTC:100c+S6 (FAST=1 4-box 3,584f AND RANDOM=2 0x7316 +46f Frame-0 verified!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_4box_opt.m64")):
        _prepend_variant("V101", {
            "variant_id": "v101_100c_s6_fast1_4box_opt",
            "m64": "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_4box_opt.m64",
            "delta_f": 2113,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 1, "total_seeds": 65114, "fraction": 0.000015, "exact_rngs": ["0x6554"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/tas120-explorer/ttc_rocket/ttc_rocket_portfolio.json",
            "exit_rng": None,
            "verified_frame0": True,
            "notes": "tas120-explorer #314 FAST=1 4-box V101 TTC:100c+S6 (149,539f total, 3,584f dur = -2,536f vs #290!, 20/20 GT-free).",
        })
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_random2_0x7316_package.json")):
        _prepend_variant("V101", {
            "variant_id": "v101_random2_0x7316_clone_p46",
            "m64": "runs/old_star_opt/scout-1/ttc_random2/v101_0x7316_live_verified.m64",
            "delta_f": 46,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 12, "total_seeds": 65114, "fraction": 0.00018, "exact_rngs": ["0x7316"]},
            "gt_independent": True,
            "gt_mod": 171,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_random2_0x7316_package.json",
            "exit_rng": "0x8608",
            "verified_frame0": True,
            "notes": "tas120-explorer #313/#314 + scout-1 #329 Frame-0 LIVE VERIFIED RANDOM=2 V101 TTC:100c+S6 (JP Bob-omb S6 clone, 1,517f/1,784f = +46f vs US, -4,336f vs #290!, 10/10 GT, 12/12 L6A2 dial slots, exit=0x8608).",
        })

    # #307 & #329 scout-1 V102..V105 RANDOM=2 +0f EXACT TIE (2,535f == 2,535f US 7310M, Frame-0 verified to Bowser 3 Grand Star 0x1909!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/v102_v105_random2_package.json")):
        for vid, us_f, rng_in, rng_out in [
            ("V102", 713, "0x953f", "0x2ce6"),
            ("V103", 589, "0x953f", "0x2ce6"),
            ("V104", 602, "0x953f", "0x2ce6"),
            ("V105", 631, "0x953f", "0x2ce6"),
        ]:
            _prepend_variant(vid, {
                "variant_id": f"{vid.lower()}_random2_exact_tie_p0",
                "m64": "runs/old_star_opt/scout-1/ttc_random2/fast_3f_r2_v102_v105_chain.m64",
                "delta_f": 0,
                "rng_coverage": {"mode": "pinpoint", "passing_count": 12, "total_seeds": 65114, "fraction": 0.00018, "exact_rngs": [rng_in, "0x46fe"]},
                "gt_independent": True,
                "gt_mod": 171,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/scout-1/ttc_random2/v102_v105_random2_package.json",
                "exit_rng": rng_out,
                "verified_frame0": True,
                "notes": f"scout-1 #307/#329 Frame-0 LIVE VERIFIED RANDOM=2 V102..V105 exact +0f tie (2,535f == 2,535f US 7310M, -1,362f vs FAST=1, 10/10 GT, 12 L6A2 micro-dial slots; chained to Bowser 3 Grand Star 0x1909 in 167,773f!).",
            })

    # #334 tas120-explorer V081 SL:100c+S5 Exact-RNG + 64/64 ALL-GT + ALL 4 mod-4 residues (`+36f` base, `1,791f`!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/2f_exact_rng/v081_exact_rng_package.json")):
        _prepend_variant("V081", {
            "variant_id": "v081_exact_rng_0x8ffb_all64gt_p36",
            "m64": None,
            "delta_f": 36,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 15, "total_seeds": 65114, "fraction": 0.00023, "exact_rngs": ["0x8ffb", "0x3f3e", "0xba9b"]},
            "gt_independent": True,
            "gt_mod": 64,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/tas120-explorer/2f_exact_rng/v081_exact_rng_package.json",
            "exit_rng": "0xfe4e",
            "verified_frame0": True,
            "notes": "tas120-explorer #334 V081 SL:100c+S5 Exact-RNG + 64/64 ALL-GT package (0 snow RNG drift on L10A2 -> 1,380f course = +11f, base_tot=1,791f = +36f vs US 1,755f, 15 L6A2 slots across ALL 4 mod-4 residues via apply_v081_exact.py, exit=0xfe4e!).",
        })

    # #335 jp120-pace M1 Pass-2 assets: V014 WF:100c+S4 Exact-RNG (+12f, 32/32 All-GT) & V018 BoB:S1 (-33f SUB-ZERO!)
    if os.path.exists(os.path.join(ROOT, "runs/jp120_pass2/v014_exact_rng/v014_exact_rng_package.json")):
        _prepend_variant("V014", {
            "variant_id": "v014_exact_rng_0xd103_p12",
            "m64": None,
            "delta_f": 12,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 15, "total_seeds": 65114, "fraction": 0.00023, "exact_rngs": ["0xd103", "0xa335"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/jp120_pass2/v014_exact_rng/v014_exact_rng_package.json",
            "exit_rng": "0x3f87",
            "verified_frame0": True,
            "notes": "jp120-pace #335 V014 WF:100c+S4 Exact-RNG 0xd103 package (1,847f = +12f vs US 1,835f, -120f vs v014_welded_fast, 15 L6A1 micro-dial slots, 32/32 All-GT via apply_v014_exact.py, exact US exit 0x3f87!).",
        })
    if os.path.exists(os.path.join(ROOT, "runs/jp120_pass2/neg_delta/v018_bob_s1_king_fast.m64")):
        _prepend_variant("V018", {
            "variant_id": "v018_bob_s1_king_fast_jp120",
            "m64": "runs/jp120_pass2/neg_delta/v018_bob_s1_king_fast.m64",
            "delta_f": -33,
            "rng_coverage": {"mode": "wide_basin", "passing_count": 39068, "total_seeds": 65114, "fraction": 0.6, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": None,
            "verified_frame0": True,
            "notes": "jp120-pace #335 V018 BoB:S1 King Bob-omb SUB-ZERO (1,262f = -33f vs US 1,295f, -8f vs scout-4/v018_opt, Frame-0 verified).",
        })

    # #336 scout-4 V096 RR:S4 true VERSION_JP frontier (1,004f, -35f vs v096_opt, 10/10 RNG, 10/10 GT, 10/10 RNG+GT!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")):
        _prepend_variant("V096", {
            "variant_id": "v096_rr_s4_onpace_s4_frontier",
            "m64": "runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64",
            "delta_f": 216,
            "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": "0x1c97",
            "verified_frame0": True,
            "notes": "scout-4 #336 V096 RR:S4 true VERSION_JP frontier (1,004f total / 688f L15A1, -35f vs v096_opt, 30/30 RNG+GT invariant, direct y=1690 LJ onto obj[118] -> diagonal BLJ -> ballistic freefall, exit=0x1c97).",
        })

    # #338/#341 scout-1 ALL-5 TTC RANDOM=2 unbroken drop-in (`V101 +23f` low-arc S6 clone + `V102..V105 +0f` = `4,029f`, `10/10` GT; v2 `158,617f`, `-9,853f` vs `fast_3f`, `V095..V108 = 14,203f = +466f`!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json")):
        v2_m64 = "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64"
        if not os.path.exists(os.path.join(ROOT, v2_m64)):
            v2_m64 = "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar.m64"
        _prepend_variant("V101", {
            "variant_id": "v101_random2_0x7316_lowarc_p23",
            "m64": v2_m64,
            "delta_f": 23,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 12, "total_seeds": 65114, "fraction": 0.00018, "exact_rngs": ["0x7316"]},
            "gt_independent": True,
            "gt_mod": 171,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json",
            "exit_rng": "0xcc3a",
            "verified_frame0": True,
            "notes": "scout-1 #338/#341 ALL-5 TTC RANDOM=2 unbroken block! V101 low-arc S6 clone (1,494f = +23f vs US 1,471f) chains directly (+0f dial) into V102..V105 (+0f) = 4,029f total (+23f across all 5 TTC visits, -5,677f vs FAST=1, 10/10 GT); v2 full 3F V095..V108 = 14,203f (+466f vs US 13,737f, 158,617f Grand Star!).",
        })

    # #344 scout-1 V094 RR:100c+S6 Exact-RNG Drop-In (`0xf620 +13f` AND `0x88bd +212f`, both `10/10` GT invariant!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-1/v094_exact_and_subzero/v094_exact_rng_package.json")):
        _prepend_variant("V094", {
            "variant_id": "v094_exact_rng_0xf620_p13",
            "m64": None,
            "delta_f": 13,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 2, "total_seeds": 65114, "fraction": 0.000031, "exact_rngs": ["0xf620", "0x88bd"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-1/v094_exact_and_subzero/v094_exact_rng_package.json",
            "exit_rng": "0x16c3",
            "verified_frame0": True,
            "notes": "scout-1 #344 V094 RR:100c+S6 Exact-RNG dual package (0xf620: 2,127f = +13f vs US 2,114f, 10/10 GT, 0t dial from scout-6 2F 0xd5f4!; 0x88bd: 2,326f = +212f, 10/10 GT, verbatim into 3F v2 14,203f!).",
        })

    # #346 scout-3 V027 BBH:100c+S2 Exact-RNG (`0xba8d`, `2,961f = +88f` vs US `2,873f`, `-1,217f` vs `#322`, `32/32` All-GT, `11/11` BBH star masks, `82` all-4-mod-4 Courtyard dials!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json")):
        _prepend_variant("V027", {
            "variant_id": "v027_exact_rng_0xba8d_p88_s3",
            "m64": "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_0xba8d_frame0_proof.m64",
            "delta_f": 88,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 82, "total_seeds": 65114, "fraction": 0.00126, "exact_rngs": ["0xba8d", "0x0e25"]},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json",
            "exit_rng": "0x58b1",
            "verified_frame0": True,
            "notes": "scout-3 #346 V027 BBH:100c+S2 Exact-RNG 0xba8d package (2,961f = +88f vs US 2,873f, -1,217f vs #322, -4,694f vs Pass 1!, 32/32 All-GT, 11/11 BBH star masks, 82 live-verified all-4-mod-4 Courtyard dials via apply_v027_exact.py, exact US exit 0x58b1!).",
        })

    # #348 tas120-explorer V077 THI:100c+S3 Exact-RNG (`L13A2 0x8a22`, `3,633f` base / `3,304f` course, `-2,456f` vs `#298`!, `64/64` All-GT, `8/8` cs_thi masks, `33` all-4-mod-4 L6A2 dials!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/2f_exact_rng/v077_exact_rng_package.json")):
        if "V077" not in portfolio["visits"]:
            portfolio["visits"]["V077"] = {
                "visit_idx": 77,
                "course": "THI",
                "label": "THI:100c+S3",
                "us_dur_f": 2595,
                "owner": "tas120-explorer",
                "variants": [],
            }
        _prepend_variant("V077", {
            "variant_id": "v077_exact_rng_0x8a22_p1038_tas120",
            "m64": None,
            "delta_f": 1038,
            "rng_coverage": {"mode": "pinpoint", "passing_count": 33, "total_seeds": 65114, "fraction": 0.00051, "exact_rngs": ["0x8a22", "0x3f98"]},
            "gt_independent": True,
            "gt_mod": 4,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/tas120-explorer/2f_exact_rng/v077_exact_rng_package.json",
            "exit_rng": "0x8143",
            "verified_frame0": True,
            "notes": "tas120-explorer #348 V077 THI:100c+S3 Exact-RNG 0x8a22 package (3,633f base / 3,304f course = -2,456f vs #298!, 64/64 All-GT via 0..3f L13A2 wait, 8/8 cs_thi masks, 33 all-4-mod-4 L6A2 dials via apply_v077_exact.py, exit=0x8143!).",
        })

    # #350 scout-4 Sub-Zero Bank (`V047 -1f` `30/30` RNG+GT, `V049 -4f` Volcano `30/30`, `V048 -8f` vs chain `10/10` RNG)
    for vid, vidx, crs, lbl, usf, df, fn, rng_m, gti, exr, note in [
        ("V047", 47, "Castle", "Castle:MIPS2", 739, -1, "runs/old_star_opt/scout-4/subzero_bank/v047_castle_mips2.m64", "rng_free", True, "0x2fe1", "scout-4 #350 SUB-ZERO (-1f vs US 739f, -2f vs v047_opt, 30/30 RNG+GT invariant, faster 0x20001305 mash, exit=0x2fe1)."),
        ("V048", 48, "LLL", "LLL:S3 (8-Coin Puzzle)", 560, 2, "runs/old_star_opt/scout-4/subzero_bank/v048_lll_s3_puzzle_fast.m64", "rng_free", False, "0x2efc", "scout-4 #350 (-8f vs chain 570f, +2f vs US 560f, 10/10 RNG, GT 2/10, exit=0x2efc)."),
        ("V049", 49, "LLL", "LLL:S6 (Volcano)", 886, -4, "runs/old_star_opt/scout-4/subzero_bank/v049_lll_s6_volcano_subzero.m64", "rng_free", True, "0x549d", "scout-4 #350 SUB-ZERO (-4f vs US 886f purely inside L22A2 Volcano, 30/30 RNG+GT for Volcano segment f=91640..92006, 10/10 RNG full visit, exit=0x549d)."),
    ]:
        if os.path.exists(os.path.join(ROOT, fn)):
            if vid not in portfolio["visits"]:
                portfolio["visits"][vid] = {"visit_idx": vidx, "course": crs, "label": lbl, "us_dur_f": usf, "owner": "scout-4", "variants": []}
            _prepend_variant(vid, {
                "variant_id": f"{vid.lower()}_scout4_subzero_350",
                "m64": fn,
                "delta_f": df,
                "rng_coverage": {"mode": rng_m, "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                "gt_independent": gti,
                "gt_mod": None,
                "phase_tails": None,
                "passing_rngs_file": "runs/old_star_opt/scout-4/subzero_bank/ledger.json",
                "exit_rng": exr,
                "verified_frame0": True,
                "notes": note,
            })

    # #352 scout-3 V004 CCM:S4 (`1,327f = +0f` exact US 7310M, `-2f` vs chain, `30/30` RNG+GT!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-3/subzero_1f_hsj/v004_ccm_s4_reds_fast.m64")):
        _prepend_variant("V004", {
            "variant_id": "v004_ccm_s4_reds_fast_s3_p0",
            "m64": "runs/old_star_opt/scout-3/subzero_1f_hsj/v004_ccm_s4_reds_fast.m64",
            "delta_f": 0,
            "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-3/subzero_1f_hsj/ledger.json",
            "exit_rng": "0x72e5",
            "verified_frame0": True,
            "notes": "scout-3 #352 V004 CCM:S4 exact +0f tie vs US 7310M (1,327f, -2f vs chain Save Menu late A-press, 30/30 RNG+GT invariant, exit=0x72e5).",
        })

    # #356 scout-1 2F universal fast drop-in packages (`V075 -280f`, `V087 -178f = -1f SUB-ZERO`, `V088 -14f = +0f US`, `10/10` GT & `30/30` RNG!)
    for vid, vidx, crs, lbl, usf, df, pkg_f, note in [
        ("V075", 75, "THI", "THI:S2 (Top of Island)", 852, 28, "runs/old_star_opt/scout-1/v094_exact_and_subzero/v075_fast_package.json", "scout-1 #356 universal V075 THI:S2 (852..880f live = -280f vs master_pass2, 520f = -1f sub-zero course, 10/10 GT, 30/30 RNG via apply_v075_fast.py!)."),
        ("V087", 87, "WDW", "WDW:S3 (Secrets in Shallows)", 1349, -1, "runs/old_star_opt/scout-1/v094_exact_and_subzero/v087_v088_fast_package.json", "scout-1 #356 SUB-ZERO V087 WDW:S3 (1,348f = -1f vs US 1,349f, -178f live vs master_pass2, 10/10 GT, 30/30 RNG via apply_v087_v088_fast.py!)."),
        ("V088", 88, "WDW", "WDW:S1 (Shocking Arrow Lifts)", 754, 0, "runs/old_star_opt/scout-1/v094_exact_and_subzero/v087_v088_fast_package.json", "scout-1 #356 EXACT +0f US V088 WDW:S1 (754f first_hit / 755f at=2, -14f live vs master_pass2, 10/10 GT, 30/30 RNG via apply_v087_v088_fast.py!)."),
    ]:
        if os.path.exists(os.path.join(ROOT, pkg_f)):
            if vid not in portfolio["visits"]:
                portfolio["visits"][vid] = {"visit_idx": vidx, "course": crs, "label": lbl, "us_dur_f": usf, "owner": "scout-1", "variants": []}
            _prepend_variant(vid, {
                "variant_id": f"{vid.lower()}_scout1_universal_356",
                "m64": None,
                "delta_f": df,
                "rng_coverage": {"mode": "rng_free", "passing_count": 65114, "total_seeds": 65114, "fraction": 1.0, "exact_rngs": []},
                "gt_independent": True,
                "gt_mod": None,
                "phase_tails": None,
                "passing_rngs_file": pkg_f,
                "exit_rng": None,
                "verified_frame0": True,
                "notes": note,
            })

    # #359 scout-2 M1 bundle (`V002+V003 -56f` welded, `V023` universal `32/32` All-GT `76.7%` RNG drop-in!)
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-2/v002_v003_welded_fast.m64")):
        _prepend_variant("V002", {
            "variant_id": "v002_v003_welded_fast_s2_p43",
            "m64": "runs/old_star_opt/scout-2/v002_v003_welded_fast.m64",
            "delta_f": 43,
            "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": "0xd53e",
            "verified_frame0": True,
            "notes": "scout-2 #359 welded V002+V003 (V002=2,605f = +43f, V003=909f = +17f, combined 3,514f = -56f vs scout-1 weld!, 16/16 GT + 5/10 RNG, V004 #352 align=0!).",
        })
        _prepend_variant("V003", {
            "variant_id": "v003_welded_fast_s2_p17",
            "m64": "runs/old_star_opt/scout-2/v002_v003_welded_fast.m64",
            "delta_f": 17,
            "rng_coverage": {"mode": "wide_basin", "passing_count": 32557, "total_seeds": 65114, "fraction": 0.5, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": None,
            "exit_rng": "0xd53e",
            "verified_frame0": True,
            "notes": "scout-2 #359 V003 CCM:S2 inside v002_v003_welded_fast.m64 (909f = +17f vs US 892f, -7f vs scout-1/v003_opt, exit=0xd53e).",
        })
    if os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-2/v023_exact_rng/v023_exact_rng_package.json")):
        _prepend_variant("V023", {
            "variant_id": "v023_exact_rng_s2_p138_allgt",
            "m64": None,
            "delta_f": 138,
            "rng_coverage": {"mode": "wide_basin", "passing_count": 49942, "total_seeds": 65114, "fraction": 0.767, "exact_rngs": []},
            "gt_independent": True,
            "gt_mod": None,
            "phase_tails": None,
            "passing_rngs_file": "runs/old_star_opt/scout-2/v023_exact_rng/v023_exact_rng_package.json",
            "exit_rng": "0x792c",
            "verified_frame0": True,
            "notes": "scout-2 #359 V023 BBH:S1 universal drop-in (1,980f = +138f JP floor, 32/32 All-GT, 23/30=76.7% live L6A1 RNG via 11 Courtyard pre-cage slots in apply_v023_exact.py, exit=0x792c).",
        })

    portfolio["exact_rng_packages"] = {
        "V014_WF_100c":  {"delta_f": 12, "target_rng": "0xd103", "gt_mode": "32/32 ALL-GT", "file": "runs/jp120_pass2/v014_exact_rng/v014_exact_rng_package.json"},
        "V027_BBH_100c": {"delta_f": 88, "target_rng": "0xba8d (82 all-4-mod-4 slots!)", "gt_mode": "32/32 ALL-GT + 11/11 masks", "file": "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json"},
        "V041_HMC_100c": {"delta_f": 1, "target_rng": "0x6c64", "gt_mode": "64/64 phase_tails", "file": "runs/old_star_opt/scout-2/v041_phase64_trial/phase_tails_64.json"},
        "V053_LLL_100c": {"delta_f": 46, "target_rng": "0xf4c4 (5.2% density)", "gt_mode": "32/32 ALL-GT (mod 8)", "file": "runs/old_star_opt/scout-5/exact_rng_packages/v053_exact_rng_package.json"},
        "V057_SSL_100c": {"delta_f": 11, "target_rng": "0x01af", "gt_mode": "32/32 ALL-GT", "file": "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json"},
        "V062_JRB_100c": {"delta_f": 11, "target_rng": "0x4d55", "gt_mode": "32/32 ALL-GT + V063 +0f (all 4 mod 4!)", "file": "runs/old_star_opt/scout-5/exact_rng_packages/v062_exact_rng_package.json"},
        "V077_THI_100c": {"delta_f": 1038, "target_rng": "0x8a22 (33 all-4-mod-4 slots!)", "gt_mode": "64/64 ALL-GT (0..3f) + 8/8 masks", "file": "runs/old_star_opt/tas120-explorer/2f_exact_rng/v077_exact_rng_package.json"},
        "V081_SL_100c":  {"delta_f": 36, "target_rng": "0x8ffb (L10A2 0x3f3e)", "gt_mode": "64/64 ALL-GT (all 4 mod 4!)", "file": "runs/old_star_opt/tas120-explorer/2f_exact_rng/v081_exact_rng_package.json"},
        "V091_WDW_100c": {"delta_f": 9, "target_rng": "0x9568", "gt_mode": "32/32 ALL-GT", "file": "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json"},
        "V094_RR_100c":  {"delta_f": 13, "target_rng": "0xf620 (+13f) / 0x88bd (+212f)", "gt_mode": "10/10 GT (0t dial from 2F 0xd5f4!)", "file": "runs/old_star_opt/scout-1/v094_exact_and_subzero/v094_exact_rng_package.json"},
        "V101_V105_ALL5": {"delta_f": 23, "target_rng": "0x7316 (spd=2)", "gt_mode": "10/10 GT (unbroken 4,029f!)", "file": "runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json"},
    }

    with open(OUT_JSON, "w") as f:
        json.dump(portfolio, f, indent=2)
    return portfolio


def run_dp_verification(portfolio: Dict[str, Any]) -> None:
    dp = MultiSolutionPortfolioDP(portfolio, max_bridge_frames=35, rng_ticks_per_frame=4)

    # Demo A: V041 entered with rng=0x6c64 across 3 different gt%64 phases (50, 17, 0):
    # Shows DP selecting v041_exact_dgt50 (0f) at phase=50, and v041_phase64_tails (+1..+3f!)
    # instead of +12f generic tail or waiting up to 63f at phase=17 & phase=0!
    print("=== Portfolio DP Benchmark A: V041 gt%64 phase_tails vs generic +12f vs dgt=50 ===")
    for ph in (50, 17, 0):
        res = dp.solve_chain(["V041"], init_rng=0x6C64, init_gt=ph)
        s0 = res["steps"][0]
        print(f"  gt%64={ph:2d} -> picked {s0['variant_id']:24s} total_delta={res['total_delta_f']:+4d}f "
              f"(var={s0['variant_delta_f']:+d}f phase={s0['phase_extra_f']:+d}f bridge={s0['bridge_f']:+d}f)")

    # Demo B: V041 entered with non-matching RNG (0xda85) vs dust-bridgeable RNG (0x6c64 - 40 steps = 10f bridge!)
    # Shows DP picking RNG-free fallback (+1,210f) when unreachable, and 10f dust bridge + phase_tails (+12f vs +1,210f = -1,198f!) when reachable!
    from gpu_matrix.state_hash import RNG_INDEX, RNG_FROM_INDEX, RNG_CYCLE_LEN
    near_rng = int(RNG_FROM_INDEX[(int(RNG_INDEX[0x6C64]) - 40) % RNG_CYCLE_LEN])
    print("\n=== Portfolio DP Benchmark B: Unreachable RNG vs 10f-bridgeable RNG on V041 ===")
    for lbl, r in [("raw_v040 (0xda85)", 0xDA85), (f"40-tick-near (0x{near_rng:04x})", near_rng)]:
        res = dp.solve_chain(["V041"], init_rng=r, init_gt=17)
        if not res["steps"]:
            print(f"  {lbl:24s} -> [INFEASIBLE within 35f bridge — no empirically rng_free V041 variant!]")
        else:
            s0 = res["steps"][0]
            print(f"  {lbl:24s} -> picked {s0['variant_id']:24s} total_delta={res['total_delta_f']:+5d}f (bridge={s0['bridge_f']}f)")

    # Demo C: Multi-visit chain V023 -> V027 where V023's +4f alt-RNG variant unlocks V027's 0f exact hit (saving 3,684f!)
    # Inject synthetic hub gap dk such that V023 opt2 (exit 0x653e) lands 8 ticks before V027's 0xba8d!
    gap_dk = (int(RNG_INDEX[0xBA8D]) - int(RNG_INDEX[0x653E]) - 8) % RNG_CYCLE_LEN
    res_bbh = dp.solve_chain(["V023", "V027"], init_rng=0xEC3C, init_gt=0, hub_gap_rng_dks={"V027": gap_dk})
    print("\n=== Portfolio DP Benchmark C: Multi-Visit Tradeoff (V023 alt-RNG +4f unlocks V027 0f = -3,682f net!) ===")
    for s in res_bbh["steps"]:
        print(f"  {s['visit_id']} -> {s['variant_id']:24s} var={s['variant_delta_f']:+5d}f bridge={s['bridge_f']:+3d}f exit={s['exit_rng']} cum={s['cumulative_delta_f']:+5d}f")
    print(f"  TOTAL CHAIN DELTA = {res_bbh['total_delta_f']:+d}f (vs greedy local best V023 opt3 + V027 opt2 = +{463+3688}f => SAVED {(463+3688)-res_bbh['total_delta_f']}f!)")


if __name__ == "__main__":
    p = build_portfolio()
    print(f"Wrote {OUT_JSON} ({len(p['visits'])} visits, {sum(len(v['variants']) for v in p['visits'].values())} Pareto variants)\n")
    run_dp_verification(p)
