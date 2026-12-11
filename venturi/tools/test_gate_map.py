#!/usr/bin/env python3
"""Unit + smoke tests for `tools/gate_map.py` (`venturi_cli.py gate-map`, v115 propagation toolkit)."""

import json
import os
import subprocess
import sys

import pytest

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import gate_map as gm  # noqa: E402

SHARED = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes"
US_PREFIX = os.path.join(SHARED, "us_v102_bob_m10f_45star_57396_cf4.m64")
US_REF = os.path.join(SHARED, "us_v89_vi_267181.m64")
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"

SSL = {"visit": "V052", "course": "SSL", "kind": "gt_window", "mod": 32, "allowed": list(range(-4, 16))}
LLL = {"visit": "V043", "course": "LLL", "kind": "envfx_phase", "mod": 8, "allowed": [0]}
SL = {"visit": "V074", "course": "SL", "kind": "envfx_phase", "mod": 64, "allowed": [0]}
TTC = {"visit": "V092", "course": "TTC", "kind": "envfx_phase", "mod": 4, "allowed": [0]}
# US SL leg lengths (v113 loop lengths, re-measured live by gate-map on us_v89_vi_267181: V075..V079)
US_SL_LEGS = {"S1": 637, "S2": 756, "S3": 567, "S4": 769, "S6": 718}


def test_signed_mod_and_call_gap():
    assert gm.signed_mod(-10, 8) == -2
    assert gm.signed_mod(6, 8) == -2
    assert gm.signed_mod(4, 8) == 4
    assert gm.signed_mod(-4, 64) == -4
    idx = gm.rng_index()
    inv = {v: k for k, v in idx.items()}
    a, b = inv[100], inv[100 + 2120]
    assert gm.call_gap(b, a) == 2120
    assert gm.call_gap(a, b) == -2120
    assert gm.call_gap(inv[5], inv[gm.RNG_CYCLE_LEN - 5]) == 10  # wraps around the cycle
    assert gm.call_gap(a, a) == 0


def test_classify_phase_mod8_window32_clear_dead():
    lll = gm.classify_phase({d: d % 8 == 0 for d in range(-32, 32)})
    assert lll["kind"] == "envfx_phase" and lll["mod"] == 8 and lll["allowed"] == [0]
    assert lll["periodic_verified"] is True

    ssl = gm.classify_phase({d: gm.signed_mod(d, 32) in range(-4, 16) for d in range(-32, 32)})
    assert ssl["kind"] == "gt_window" and ssl["mod"] == 32 and ssl["allowed"] == list(range(-4, 16))

    sl = gm.classify_phase({d: d == 0 for d in range(-32, 32)})
    assert sl["kind"] == "envfx_phase" and sl["mod"] == 64 and sl["periodic_verified"] is False

    thi = gm.classify_phase({d: d % 4 in (0, 1) for d in range(-32, 32)})
    assert thi["kind"] == "gt_window" and thi["mod"] == 4 and thi["allowed"] == [0, 1]

    assert gm.classify_phase({d: True for d in range(-4, 4)})["kind"] == "clear"
    assert gm.classify_phase({d: False for d in range(-4, 4)})["kind"] == "gt_dead"


def test_classify_gate_vocabulary():
    ph = {"kind": "envfx_phase", "mod": 8, "allowed": [0]}
    assert gm.classify_gate(False, ph, 0, 32) == "envfx_phase"
    assert gm.classify_gate(True, None, 0, 32) == "rng_rare"      # 0/32 cannot separate a 0.44% set
    assert gm.classify_gate(True, None, 0, 65536) == "rng_needle"
    assert gm.classify_gate(True, None, 3, 32) == "rng_set"
    assert gm.classify_gate(True, None, 30, 32) == "clear"
    assert gm.classify_gate(True, None, None, None) == "clear"


def test_min_pad_and_residues():
    assert gm.min_pad(-10, LLL) == 2
    assert gm.min_pad(-8, LLL) == 0
    assert gm.min_pad(-8, SSL) == 4      # -8 is 4 outside [-4,+15] mod 32 (REPORT v114 §2.1)
    assert gm.min_pad(-4, SSL) == 0
    assert gm.min_pad(-4, SL) == 4
    assert gm.min_pad(-17, SSL) == 0     # the other SSL window [-36,-17] (mod 32)
    assert gm.residue_ok(-36, SSL)


def test_modular_plan_reproduces_us_bob_chain():
    """REPORT v114 §2.1: -10 -> LLL pad to -8 -> SSL pad to -4 -> SL pad to 0 (net 0)."""
    plan = gm.modular_plan(-10, [LLL, SSL, SL])
    pads = [st["pad"] for st in plan["steps"]]
    assert pads == [2, 4, 4]
    assert [st["D_out"] for st in plan["steps"]] == [-8, -4, 0]
    assert plan["D_end"] == 0 and plan["net_save"] == 0
    # JP -64 line: every phase gate is satisfied verbatim
    jp = gm.modular_plan(-64, [LLL, SL, TTC])
    assert jp["total_pad"] == 0 and jp["net_save"] == 64
    # US -4 after SSL: dies only at SL
    us4 = gm.modular_plan(-4, [SSL, SL, TTC])
    assert [s["ok"] for s in us4["steps"]] == [True, False, True]


def test_reorder_sets_match_report_residues():
    """REPORT v114 §3.3: pulling SL legs before 100c realizes D=-1 {S4}, -2 {S1,S3,S6}, ...; none for -4/-8/-10."""
    opts = gm._all_sets(US_SL_LEGS, {}, 64)
    by_d = {}
    for o in opts:
        by_d.setdefault(o["realizes_D"], []).append(tuple(o["set"]))
    assert ("S4",) in by_d[-1]
    assert ("S1", "S3", "S6") in by_d[-2]
    assert ("S2", "S4", "S6") in by_d[-3]
    assert ("S6",) in by_d[-14]
    for d in (-4, -8, -10):
        assert d not in by_d
    # reorder_sets(): filter + RNG gap model (burns mod 65,114)
    burns = {"S1": 12900, "S2": 22900, "S3": 9400, "S4": 23300, "S6": 5200}
    r = gm.reorder_sets(US_SL_LEGS, burns, -14, 64)
    assert r and r[0]["set"] == ["S6"] and r[0]["door_rng_gap"] == 5200
    # Plan: SL gate offers the reorder at D=-2 but no reorder at D=-4
    sl = dict(SL, reorder_options=opts)
    p2 = gm.modular_plan(-2, [sl])
    assert any(o["set"] == ["S1", "S3", "S6"] for o in p2["steps"][0]["reorder"])
    p4 = gm.modular_plan(-4, [sl])
    assert p4["steps"][0]["reorder"] == []


def test_find_seam_prefers_latest_common_boundary():
    ref = [{"frame": 0, "stars": 0, "cs": "a"}, {"frame": 100, "stars": 1, "cs": "b"},
           {"frame": 200, "stars": 2, "cs": "c"}, {"frame": 300, "stars": 3, "cs": "d"}]
    pre = [{"frame": 0, "stars": 0, "cs": "a"}, {"frame": 95, "stars": 1, "cs": "b"},
           {"frame": 190, "stars": 2, "cs": "c"}, {"frame": 280, "stars": 3, "cs": "X"}]
    assert gm.find_seam(pre, ref) == (2, 2)


def test_parse_sweep_and_format_report_synthetic():
    assert gm.parse_sweep("all64") == list(range(-32, 32))
    assert gm.parse_sweep("-2:2") == [-2, -1, 0, 1, 2]
    assert gm.parse_sweep("none") == []
    res = {
        "rom": "us", "prefix": "/x/p.m64", "ref": "/x/r.m64", "elapsed_s": 1.0, "upstream": [],
        "seam": {"prefix_visit": "V037", "ref_visit": "V037", "cur_f": 90, "ref_f": 100, "D": -10, "stars": 44,
                 "cur_rng": 1, "ref_rng": 1, "dc": 0, "gt_mod64": 1, "ref_gt_mod64": 11, "cf": 4, "ref_cf": 4,
                 "rng_neutral": True, "prefix_tail_unmatched": []},
        "actual": {"rows": [], "first_fail": None},
        "probes": [{"visit": "V043", "course": "LLL", "len": 1299, "burn": 4527, "phase_pass_at_D": False,
                    "class": "envfx_phase", "phase": {"mod": 8, "allowed": [0], "periodic_verified": True},
                    "census": {"n": 32, "pass": 0, "density": 0.0}}],
        "plan": gm.modular_plan(-10, [LLL, SSL, SL]),
    }
    txt = gm.format_report(res)
    assert "D=-10" in txt and "pad +2" in txt and "envfx_phase" in txt and "MODULAR PHASE PLAN" in txt


def test_cli_help():
    cli = os.path.join(TOOLS_DIR, "venturi_cli.py")
    r = subprocess.run([sys.executable, cli, "gate-map", "--help"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "--ref" in r.stdout and "--gt-sweep" in r.stdout


@pytest.mark.skipif(not (os.path.exists(US_PREFIX) and os.path.exists(US_REF) and os.path.exists(US_ROM)),
                    reason="US v102 prefix / v89 ref / US ROM not available")
def test_live_smoke_us_bob_m10f(tmp_path):
    """Live: seam D=-10 (exit-RNG neutral) and the LLL mod-8 + SSL [-4,+15] mod-32 gates, workers=2."""
    out = tmp_path / "gm.json"
    r = subprocess.run(
        [sys.executable, os.path.join(TOOLS_DIR, "gate_map.py"), US_PREFIX, "--ref", US_REF, "--rom", "us",
         "--courses", "LLL,SSL", "--max-visits", "17", "--seeds", "0", "--workers", "2", "--quiet",
         "--out", str(out)],
        capture_output=True, text=True, timeout=600,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    res = json.loads(out.read_text())
    assert res["seam"]["D"] == -10 and res["seam"]["rng_neutral"] is True
    assert res["actual"]["first_fail"]["course"] == "HMC"
    probes = {p["visit"]: p for p in res["probes"] if "class" in p}
    assert probes["V043"]["phase"]["mod"] == 8 and probes["V043"]["phase"]["allowed"] == [0]
    assert probes["V052"]["phase"]["mod"] == 32 and probes["V052"]["phase"]["allowed"] == list(range(-4, 16))
    alt = res["plan"]["if_first_gate_solved"] if res["plan"]["steps"][0]["course"] == "HMC" else res["plan"]
    assert [s["D_out"] for s in alt["steps"] if s["course"] in ("LLL", "SSL")] == [-8, -4]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
