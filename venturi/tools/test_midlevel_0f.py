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


# ---------------------------------------------------------------------------
# v115 propagation toolkit: walkdust / mine --transfer / solve --compose replay
# ---------------------------------------------------------------------------

def gm_abs4(dr):
    d = dr % m0.RNG_CYCLE_LEN
    return d in (4, m0.RNG_CYCLE_LEN - 4)


JP_WR = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/jp_v114_cf4_120star_129241_VERIFIED_WR.m64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
_LIVE_JP = os.path.exists(JP_WR) and os.path.exists(JP_ROM)


def test_walkdust_modes_are_opt_in():
    assert m0.parse_modes("all") == m0.ALL_MODES  # 'all' unchanged -> legacy banks identical
    assert "walkdust" not in m0.ALL_MODES
    assert m0.parse_modes("walkdust,stick1") == ("walkdust", "stick1")


def test_intended_mag_model_and_scaling():
    assert m0.stick_to_intended_mag(0, 0) == 0.0
    assert m0.stick_to_intended_mag(7, -7) == 0.0  # deadzone
    assert m0.stick_to_intended_mag(127, 0) == pytest.approx(32.0)  # clamped to 64 -> 32
    assert m0.stick_to_intended_mag(70, 0) == pytest.approx(32.0)  # 64 after deadzone
    assert m0.stick_to_intended_mag(38, 0) == pytest.approx(32 * 32 / 128.0)
    for target in (5.0, 12.5, 20.0, 27.3):
        st = m0._scale_stick_to_mag(60, 40, target)
        assert st is not None
        # same heading (quadrant), magnitude within one stick unit of the target
        assert st[0] > 0 and st[1] > 0
        assert abs(m0.stick_to_intended_mag(*st) - target) < 1.0
    assert m0._scale_stick_to_mag(0, 0, 10.0) is None


def test_walkdust_targets_bracket_threshold_and_eligibility():
    for fv in (0.0, 4.0, 8.9, 12.0):
        tg = m0.walkdust_targets(fv)
        fv_est = fv + 1.1 - fv / 43.0
        assert tg, fv
        for tag, im in tg:
            assert fv_est < im <= 32.0
            assert (im - fv_est > m0.WALKDUST_THRESHOLD) == tag.startswith("on")
    assert m0.walkdust_eligible(m0.ACT_WALKING, 8.0)
    assert not m0.walkdust_eligible(m0.ACT_WALKING, 16.5)
    assert not m0.walkdust_eligible(m0.ACT_WALKING, -6095.5)  # garbage fvel
    assert not m0.walkdust_eligible(0x0C400201, 8.0)  # ACT_IDLE
    pads = [(0, 52, 38), (0, 52, 38)]
    none = m0.generate_candidates_for_frame(pads, 0, ("walkdust",))
    assert none == []  # no Mario state -> no walkdust candidates
    c = m0.generate_candidates_for_frame(pads, 0, ("walkdust",), walk_state=(m0.ACT_WALKING, 8.9))
    assert c and all(k == "walkdust" and len(seq) == 1 for k, _, seq in c)
    assert all(seq[0][0] == 0 for _, _, seq in c)  # buttons untouched (0f, stick-only)
    assert m0.generate_candidates_for_frame(pads, 0, ("walkdust",), walk_state=(0x0C400201, 8.9)) == []


def test_dedupe_transfer_and_beam_select():
    rows = [
        {"exit_rng": 5, "frame": 10, "label": "b", "end_dist": 1.0, "delta_rng": 4},
        {"exit_rng": 5, "frame": 12, "label": "a", "end_dist": 0.5, "delta_rng": 4},
        {"exit_rng": 9, "frame": 11, "label": "c", "end_dist": 0.0, "delta_rng": -4},
    ]
    d = m0.dedupe_transfer_rows(rows)
    assert len(d) == 2 and {r["exit_rng"] for r in d} == {5, 9}
    assert next(r for r in d if r["exit_rng"] == 5)["label"] == "a"

    cands = [
        {"seed": 1, "edits": [1, 2], "dist": 0.0},
        {"seed": 1, "edits": [1], "dist": 3.0},
        {"seed": 2, "edits": [], "dist": 0.0},
        {"seed": 3, "edits": [1, 2, 3], "dist": 0.0},
    ]
    b = m0.beam_select(cands, 2)
    assert [c["seed"] for c in b] == [2, 1] and b[1]["edits"] == [1]
    assert len(m0.beam_select(cands, 64)) == 3


def test_bank_levers_legacy_and_overlap_guard(tmp_path):
    legacy = {"sites": [{"frame": 5, "options": [{"label": "x", "kind": "stick1", "start_frame": 5,
                                                  "delta_rng": 3, "new_pads": [[0, 1, 0]]}]}]}
    lv = m0.bank_levers(legacy)
    assert lv[0]["frame"] == 5 and lv[0]["mode"] == "stick1"
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps({"f_start": 100, "target_frame": 150, "rom": "jp"}))
    b.write_text(json.dumps({"f_start": 120, "target_frame": 160, "rom": "jp"}))
    with pytest.raises(ValueError):
        m0.load_banks([f"{a},{b}"])
    b.write_text(json.dumps({"f_start": 150, "target_frame": 160, "rom": "jp"}))
    banks = m0.load_banks([str(b), str(a)])
    assert [x["f_start"] for x in banks] == [100, 150]


def test_parse_target_set_files(tmp_path):
    t = tmp_path / "seeds.txt"
    t.write_text("0x3f3e 0x0001\n7, 8\n")
    assert m0.parse_target_set(str(t)) == [0x3F3E, 1, 7, 8]
    j = tmp_path / "census.json"
    j.write_text(json.dumps({"passing": [{"seed": 0x1AF}, {"seed": 0x20}]}))
    assert m0.parse_target_set(str(j)) == [0x1AF, 0x20]
    assert m0.parse_target_set("0x10,0x11") == [0x10, 0x11]


def test_cli_solve_compose_flags_present():
    cli = os.path.join(TOOLS_DIR, "venturi_cli.py")
    r = subprocess.run([sys.executable, cli, "midlevel-0f", "solve", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--compose" in r.stdout and "--target-seeds" in r.stdout and "--beam" in r.stdout
    r = subprocess.run([sys.executable, cli, "midlevel-0f", "mine", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "--transfer" in r.stdout and "walkdust" in r.stdout


@pytest.mark.skipif(not _LIVE_JP, reason="JP WR movie / JP ROM not available")
def test_live_walkdust_transfer_and_compose_replay(tmp_path):
    """Live JP: walkdust at f1580/1581 and f3127 (ACT_WALKING, fv<16) toggles exactly 4 RNG calls; two transfer banks
    are composed by REAL replay, and a 2-window target seed is re-hit and written as a zero-RAM-edit .m64."""
    cli = os.path.join(TOOLS_DIR, "venturi_cli.py")
    b1, b2 = str(tmp_path / "w1.json"), str(tmp_path / "w2.json")
    for out, f0, f1, ev in ((b1, 1578, 1584, 1600), (b2, 3122, 3134, 3150)):
        r = subprocess.run(
            [sys.executable, cli, "midlevel-0f", "mine", JP_WR, "--rom", "jp", "--from", str(f0), "--to", str(f1),
             "--eval-at", str(ev), "--step", "1", "--modes", "walkdust,stick1", "--workers", "2",
             "--max-dist", "40", "--transfer", "--out", out, "--json"],
            capture_output=True, text=True, timeout=180,
        )
        assert r.returncode == 0, r.stderr[-2000:]
        summ = json.loads(r.stdout)
        assert "transfer" not in summ and summ["stats"]["distinct_exit_seeds"] >= 1
    bank1 = json.load(open(b1))
    rows = bank1["transfer"]
    assert len({r["exit_rng"] for r in rows}) == len(rows)  # one row per distinct exit seed
    for r in rows:
        assert set(("entry_rng", "exit_rng", "delta_rng", "pad_edits", "frame", "mode")) <= set(r)
        assert r["entry_rng"] == bank1["entry_rng"]
    dust = [r for r in rows if r["mode"] == "walkdust"]
    assert dust, "expected walkdust levers in the f1578..1584 walking window"
    assert all(gm_abs4(r["delta_rng"]) for r in dust)  # one dust frame == exactly 4 RNG calls

    # compose (no targets) -> distinct final seeds; then target one reached only with >= 1 edit
    r = subprocess.run(
        [sys.executable, cli, "midlevel-0f", "solve", "--compose", "replay", "--bank", b1, "--bank", b2,
         "--beam", "16", "--json"], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    comp = json.loads(r.stdout)
    assert len(comp["layers"]) == 2 and comp["final_distinct_seeds"] >= 2

    import jp_core as jc
    from sm64_binds import SM64GameGenerator
    _, pads = jc.load_m64(JP_WR)
    g = SM64GameGenerator.from_file(jc.JP_ROM).create_game()
    st = jc.FastState(g, jc.JP)
    for p in pads[:3150]:
        g.step_game(p)
    base_seed = int(st.rng)
    target = next(int(h, 16) for h in comp["final_seeds_hex"] if int(h, 16) != base_seed)
    out_m64 = str(tmp_path / "composed.m64")
    r = subprocess.run(
        [sys.executable, cli, "midlevel-0f", "solve", "--compose", "replay", "--bank", f"{b1},{b2}",
         "--beam", "16", "--target-seeds", f"0x{target:04x},0x0001", "--out", out_m64, "--json"],
        capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    sol = json.loads(r.stdout)
    assert sol["verified_hits"] >= 1 and sol["saved_m64"]
    # independent Frame-0 replay of the written movie hits the target at the last eval frame
    _, pads2 = jc.load_m64(out_m64)
    g2 = SM64GameGenerator.from_file(jc.JP_ROM).create_game()
    st2 = jc.FastState(g2, jc.JP)
    for p in pads2[:3150]:
        g2.step_game(p)
    assert int(st2.rng) == target
    assert len(pads2) == len(pads)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
