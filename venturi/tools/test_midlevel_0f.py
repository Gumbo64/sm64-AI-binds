#!/usr/bin/env python3
"""Unit & CLI smoke tests for `tools/midlevel_0f.py` (`venturi_cli.py midlevel-0f`)."""

import json
import os
import subprocess
import sys
import tempfile

import pytest

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import midlevel_0f as m0


def test_parse_modes_and_targets(tmp_path):
    assert m0.parse_modes("all") == m0.ALL_MODES
    assert m0.parse_modes("stick1, wiggle2, stick1") == ("stick1", "wiggle2")
    with pytest.raises(ValueError):
        m0.parse_modes("bogus_mode")

    tj = tmp_path / "basin.json"
    tj.write_text(json.dumps({"target_seeds": ["0x3f3e", 100], "passing_edges": [{"rng_in": 0x1234}]}))
    seeds = m0.parse_target_rngs("0x3f3e, 0x0001", str(tj))
    assert seeds == [0x3F3E, 1, 100, 0x1234]


def test_generate_candidates_zero_net_impulse_and_clamping():
    pads = [
        (0x0000, 50, -30),
        (0x0000, 40, -20),
        (0x0000, 127, -128),
    ]
    cands = m0.generate_candidates_for_frame(pads, 0, ("stick1", "wiggle2", "cam", "btn"))
    kinds = {k for k, _, _ in cands}
    assert kinds == {"stick1", "wiggle2", "cam", "btn"}

    # Every wiggle2 candidate must be strictly zero-net-impulse on stick X and Y
    w2 = [seq for k, _, seq in cands if k == "wiggle2"]
    assert len(w2) > 0
    for seq in w2:
        assert len(seq) == 2
        dx0 = seq[0][1] - pads[0][1]
        dy0 = seq[0][2] - pads[0][2]
        dx1 = seq[1][1] - pads[1][1]
        dy1 = seq[1][2] - pads[1][2]
        assert dx0 == -dx1 and dy0 == -dy1
        assert (dx0, dy0) != (0, 0)

    # Boundary frame (rel_idx == last): no wiggle2 (needs 2 frames), stick clamped in [-128, 127]
    cands_last = m0.generate_candidates_for_frame(pads, 2, ("stick1", "wiggle2"))
    assert all(k == "stick1" for k, _, _ in cands_last)
    for _, _, seq in cands_last:
        assert -128 <= seq[0][1] <= 127
        assert -128 <= seq[0][2] <= 127


def test_mitm_1site_and_2site_solver():
    rng_index = m0.build_rng_index()
    assert len(rng_index) == m0.RNG_CYCLE_LEN
    inv = {v: k for k, v in rng_index.items()}

    base_rng = inv[1000]
    target_1 = inv[(1000 + 25) % m0.RNG_CYCLE_LEN]
    target_2 = inv[(1000 + 25 + 400) % m0.RNG_CYCLE_LEN]

    sites = [
        {
            "frame": 100,
            "options": [
                {"label": "stk1_+1_+0", "delta_rng": 25, "start_frame": 100, "replace_len": 1, "new_pads": [[0, 1, 0]]},
            ],
        },
        {
            "frame": 100,  # overlapping site — must not pair with site 0
            "options": [
                {"label": "cam_cd", "delta_rng": 400, "start_frame": 100, "replace_len": 1, "new_pads": [[4, 0, 0]]},
            ],
        },
        {
            "frame": 120,  # non-overlapping site — must pair with site 0
            "options": [
                {"label": "wig2_+4_+0", "delta_rng": 400, "start_frame": 120, "replace_len": 2, "new_pads": [[0, 4, 0], [0, -4, 0]]},
            ],
        },
    ]

    h1 = m0.find_mitm_candidates(sites, base_rng, [target_1], rng_index, max_sites=2)
    assert len(h1) == 1
    assert h1[0][0] == target_1 and len(h1[0][1]) == 1

    h2 = m0.find_mitm_candidates(sites, base_rng, [target_2], rng_index, max_sites=2)
    assert len(h2) == 1
    assert h2[0][0] == target_2 and len(h2[0][1]) == 2
    assert {o["start_frame"] for o in h2[0][1]} == {100, 120}


def test_cli_help_and_live_mine_smoke(tmp_path):
    cli = os.path.join(TOOLS_DIR, "venturi_cli.py")
    for argv in (
        [sys.executable, cli, "midlevel-0f", "--help"],
        [sys.executable, cli, "midlevel-0f", "mine", "--help"],
        [sys.executable, cli, "midlevel-0f", "solve", "--help"],
        [sys.executable, cli, "midlevel-0f", "absorb", "--help"],
    ):
        r = subprocess.run(argv, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    # Live WASM smoke test on a tiny 10-frame window if JP master & ROM exist
    master_jp = os.path.abspath(os.path.join(TOOLS_DIR, "..", "runs", "ds_swarm", "master_live_120star_jp.m64"))
    if os.path.exists(master_jp) and os.path.exists("/workspaces/sm64-combined/baserom.jp.z64"):
        bank_path = str(tmp_path / "smoke_bank.json")
        r = subprocess.run(
            [
                sys.executable, cli, "midlevel-0f", "mine", master_jp,
                "--rom", "jp", "--from", "18580", "--to", "18592", "--eval-at", "18620",
                "--step", "4", "--modes", "stick1,wiggle2", "--workers", "2",
                "--out", bank_path, "--json",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r.returncode == 0, f"stderr={r.stderr}\nstdout={r.stdout}"
        summary = json.loads(r.stdout)
        assert summary["rom"] == "jp"
        assert summary["stats"]["frames_scanned"] == 3
        assert summary["stats"]["candidates_tested"] > 0
        assert os.path.exists(bank_path)
