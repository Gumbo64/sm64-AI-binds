#!/usr/bin/env python3
"""Unit + live smoke tests for `tools/autosplice.py` / `tools/autosplice_tiers.py`.

Pure tests always run. Live tests (`-m live` is not needed; they self-skip)
need the US ROM plus the swarm's real reference files and stay under ~2 min:

    /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -m pytest tools/test_autosplice.py -q
"""

import json
import os
import struct
import sys

import pytest

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
for _d in (TOOLS_DIR, os.path.join(TOOLS_DIR, "jp_port"), os.path.join(TOOLS_DIR, "gpu_matrix")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import autosplice_tiers as at  # noqa: E402

SWARM = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm"
US_WR = f"{SWARM}/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64"
BOB_IL = f"{SWARM}/tas_archive_refs/bob.btccg997U.m64"
BOB_ST = f"{SWARM}/tas_archive_refs/bob.btccg997U.st"
TTC_IL = f"{SWARM}/tas_archive_refs/ttc60370.ritc533.n64_251209.m64"


# ---------------------------------------------------------------------------
# Pure: LFSR / MITM
# ---------------------------------------------------------------------------
def test_lfsr_cycle_and_pullback_roundtrip():
    idx, seq = at.rng_tables()
    assert len(seq) == at.RNG_CYCLE_LEN and seq[0] == 0 and at.random_u16(seq[-1]) == 0
    a = seq[1000]
    b = seq[1000 + 37]
    assert at.calls_between(a, b) == 37
    assert at.signed_delta(b, a) == -37
    assert at.pullback_affine([b], 37) == [a]
    # Off-cycle seeds are reported, never silently mapped.
    off = next(s for s in range(65536) if idx[s] < 0)
    assert at.calls_between(off, a) is None and at.pullback_affine([off], 3) == []


def test_mitm_solve_prefers_fewest_sites_and_respects_frame_gap():
    sites = [
        {"rel": 10, "delta": 3},
        {"rel": 11, "delta": 5},   # adjacent to rel 10: may not pair with it
        {"rel": 20, "delta": 5},
        {"rel": 30, "delta": 11},
    ]
    assert at.mitm_solve([0], sites) == [()]
    assert at.mitm_solve([11], sites)[0] == (3,)
    sols = at.mitm_solve([8], sites, max_sites=2)
    assert (0, 2) in sols and (0, 1) not in sols
    assert at.mitm_solve([8], sites, max_sites=1) == []
    assert (0, 2, 3) in at.mitm_solve([19], sites, max_sites=3)
    assert at.mitm_solve([40000], sites, max_sites=3) == []


# ---------------------------------------------------------------------------
# Pure: `.st` -> visit matching and explicit overrides
# ---------------------------------------------------------------------------
def _visits():
    mk = lambda i, lvl, stars, rng, act, f: {  # noqa: E731
        "idx": i, "level": lvl, "entry_stars": stars, "entry_rng": rng, "act": act,
        "entry_f": f, "exit_f": f + 500,
    }
    return [mk(0, 9, 0, 0x1111, 1, 1000), mk(1, 14, 115, 0xEA26, 1, 3000), mk(2, 14, 116, 0x9907, 2, 5000),
            mk(3, 9, 19, 0x5209, 1, 7000)]


def _st(level=9, stars=19, rng=0x7F2A, act=1, cur_level=None, warp=True):
    info = {"file": "x.st", "state": {
        "rom": "us", "gCurrLevelNum": 6 if cur_level is None else cur_level, "gCurrAreaIndex": 1,
        "gCurrActNum": act, "gGlobalTimer": 23718, "gRandomSeed16_int": rng, "sCurrPlayMode": 4,
        "gTTCSpeedSetting": 0,
        "sWarpDest": {"type": 1 if warp else 0, "level": level},
        "mario": {"stars": stars, "coins": 0, "action_int": 0x1300, "pos": [0.0, 0.0, 0.0]},
    }}
    return at.st_entry_from_info(info)


def test_st_entry_uses_warp_destination_when_saved_in_castle():
    e = _st()
    assert (e["level"], e["target_level"], e["stars"], e["rng"], e["gt"]) == (6, 9, 19, 0x7F2A, 23718)
    assert _st(cur_level=14, level=14)["target_level"] == 14
    assert _st(warp=False)["target_level"] == 6  # not warping: no painting target to infer


def test_match_visit_from_st_and_fallbacks():
    v, how = at.match_visit(_visits(), st=_st())
    assert v["idx"] == 3 and "exact" in how
    # Scratch-save IL (stars=0 for TTC): exact entry RNG decides, then act.
    v, how = at.match_visit(_visits(), st=_st(level=14, stars=0, rng=0x9907, act=7))
    assert v["idx"] == 2 and "rng" in how
    v, how = at.match_visit(_visits(), st=_st(level=14, stars=0, rng=0x0001, act=2))
    assert v["idx"] == 2 and "act" in how
    v, how = at.match_visit(_visits(), st=_st(level=14, stars=0, rng=0x0001, act=7))
    assert v is None and "ambiguous" in how and "V002" in how
    v, how = at.match_visit(_visits(), st=_st(level=22))
    assert v is None and "no visit" in how


def test_explicit_overrides_beat_st():
    st = _st()
    assert at.match_visit(_visits(), at_visit="V002", st=st)[0]["idx"] == 1
    assert at.match_visit(_visits(), at_visit="2", st=st)[0]["idx"] == 1
    assert at.match_visit(_visits(), at_frame=5100, st=st)[0]["idx"] == 2
    assert at.match_visit(_visits(), level=14, stars=116, st=st)[0]["idx"] == 2
    assert at.match_visit(_visits(), at_visit="V099")[0] is None
    assert at.match_visit(_visits(), at_frame=10)[0] is None
    with pytest.raises(ValueError):
        at.parse_visit_id("V0")
    with pytest.raises(ValueError):
        at.parse_visit_id("bob")


def test_find_sibling_st(tmp_path):
    (tmp_path / "ttc60370.st").write_bytes(b"")
    (tmp_path / "ttc6.st").write_bytes(b"")
    (tmp_path / "bob.x.st").write_bytes(b"")
    il = tmp_path / "ttc60370.ritc533.n64_251209.m64"
    assert at.find_sibling_st(str(il)) == str(tmp_path / "ttc60370.st")
    assert at.find_sibling_st(str(tmp_path / "bob.x.m64")) == str(tmp_path / "bob.x.st")
    assert at.find_sibling_st(str(tmp_path / "lll.100c.m64")) is None


# ---------------------------------------------------------------------------
# Pure: junction equivalence (cf / HOLP / gMarioPlatform)
# ---------------------------------------------------------------------------
def _sig(**kw):
    s = {"level": 6, "area": 1, "stars": 20, "cf": 0x4, "holp": (1.0, 2.0, 3.0), "platform": 0}
    s.update(kw)
    return s


def test_junction_mismatch_detection():
    assert at.junction_mismatches(_sig(), _sig(), "us") == []
    # Transient cf bit 0 is ignored (cf & ~1), like ram_equiv.
    assert at.junction_mismatches(_sig(cf=0x5), _sig(cf=0x4), "us") == []
    mm = at.junction_mismatches(_sig(cf=0x0), _sig(cf=0x4), "us")
    assert [m["field"] for m in mm] == ["cf"] and at.has_block(mm)
    mm = at.junction_mismatches(_sig(cf=0x6), _sig(cf=0x4), "us")
    assert mm[0]["severity"] == "warn" and not at.has_block(mm)
    mm = at.junction_mismatches(_sig(holp=(1.0, 2.0, 3.5)), _sig(), "us")
    assert [m["field"] for m in mm] == ["holp"] and not at.has_block(mm)
    # gMarioPlatform: blocking on JP (spawning displacement), warning on US.
    assert at.has_block(at.junction_mismatches(_sig(platform=0xB00000), _sig(), "jp"))
    us = at.junction_mismatches(_sig(platform=0xB00000), _sig(), "us")
    assert us[0]["field"] == "gMarioPlatform" and not at.has_block(us)
    # Two different non-null platforms are both "standing on something": not flagged.
    assert at.junction_mismatches(_sig(platform=0xB00000), _sig(platform=0xB00260), "jp") == []
    assert at.has_block(at.junction_mismatches(_sig(stars=21), _sig(), "us"))


# ---------------------------------------------------------------------------
# Pure: README block refresh
# ---------------------------------------------------------------------------
def test_readme_block_refresh(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text(f"# T\n\nbefore\n{at.README_START}\nold table\n\n{at.README_END}\nafter\n")
    assert at.update_readme(str(readme), "| a |\n|---|\n| 1 |\n") is True
    txt = readme.read_text()
    assert "old table" not in txt and "| 1 |" in txt
    assert txt.startswith("# T\n\nbefore\n") and txt.endswith(f"{at.README_END}\nafter\n")
    assert txt.count(at.README_START) == 1 and txt.count(at.README_END) == 1
    assert at.update_readme(str(readme), "| a |\n|---|\n| 1 |\n") is False  # idempotent
    bad = tmp_path / "bad.md"
    bad.write_text("no markers here\n")
    with pytest.raises(ValueError):
        at.update_readme(str(bad), "x")
    assert bad.read_text() == "no markers here\n"


def test_cli_flag_validation():
    import autosplice

    with pytest.raises(SystemExit):
        autosplice.main(["--into", "x.m64", "--segment", "y.m64", "--update-readme"])
    ns = type("A", (), {"tiers": "t2, T1,bogus"})()
    assert autosplice._tiers(ns) == ("T1", "T2")
    ns.tiers = ""
    assert autosplice._tiers(ns) == ()


# ---------------------------------------------------------------------------
# Live: real US ROM + real swarm reference files
# ---------------------------------------------------------------------------
def _live_ready():
    try:
        import jp_core as jc
    except Exception:
        return False
    return all(os.path.isfile(p) for p in (jc.US_ROM, US_WR, BOB_IL, BOB_ST))


live = pytest.mark.skipif(not _live_ready(), reason="needs US ROM + swarm reference .m64/.st files")


@live
def test_real_st_reads_exact_entry_state():
    e = at.read_st_entry(BOB_ST, "us")
    assert (e["level"], e["target_level"], e["area"], e["act"], e["stars"]) == (6, 9, 1, 1, 19)
    assert e["rng"] == 0x7F2A and e["gt"] == 23718 and e["warping"]
    assert e["holp"] is not None and len(e["holp"]) == 3
    assert at.find_sibling_st(BOB_IL) == BOB_ST
    if os.path.isfile(TTC_IL):
        t = at.read_st_entry(at.find_sibling_st(TTC_IL), "us")
        assert (t["target_level"], t["rng"]) == (14, 0x1C38)


@pytest.fixture(scope="module")
def us():
    import jp_core as jc
    from sm64_binds import SM64GameGenerator

    import autosplice

    gen = SM64GameGenerator.from_file(jc.US_ROM)
    hdr, pads = jc.load_m64(US_WR)
    pads = list(pads)
    visits = autosplice._scan_visits(gen, jc.US, pads)
    return {"gen": gen, "A": jc.US, "hdr": hdr, "pads": pads, "visits": visits, "jc": jc, "autosplice": autosplice}


@live
def test_e2e_real_bob_il_st_automatch_and_exact_rng_report(us, tmp_path):
    """`--segment IL` alone: sibling `.st` picks the visit and the exact RNG gap; nothing is faked."""
    out = tmp_path / "r.json"
    rc = us["autosplice"].main([
        "--rom", "us", "--into", US_WR, "--segment", BOB_IL, "--tier-seconds", "8", "--absorb-evals", "40",
        "--report-json", str(out),
    ])
    r = json.loads(out.read_text())
    v = at.match_visit(us["visits"], st=at.read_st_entry(BOB_ST, "us"))[0]
    assert r["visit"] == f"V{v['idx'] + 1:03d}" and v["level"] == 9 and v["entry_stars"] == 19
    assert r["st"]["rng"] == "0x7f2a" and r["st"]["aligned_frame"] is not None
    assert r["st"]["rng_delta_calls"] == at.signed_delta(int(r["st"]["live_rng"], 16), 0x7F2A)
    # This IL is pinned to an entry seed ~15.7k calls away: T2 must say so instead of passing.
    assert rc == 1 and r["tier"] == "BLOCKED" and r["t2"]["ok"] is False


@live
def test_e2e_real_segment_t0_t1_t2_and_mismatch_detection(us, tmp_path):
    """One late real US visit (WMotR, the WR's own -21f segment) through every tier.

    T0  the visit's inputs re-spliced as a `start_type=1` IL via `--at-visit` -> Frame-0 120* + Grand Star.
    T2  hub approach: mine zero-drift sites, dial entry RNG onto a 2-site target, verify live.
    T1/T2 cascade: shift the entry RNG with one mined site, then freewheel every later visit.
    """
    jc, gen, A, pads, visits = us["jc"], us["gen"], us["A"], us["pads"], us["visits"]
    v = next(x for x in reversed(visits) if x["level"] == 31)  # WMotR
    vid = f"V{v['idx'] + 1:03d}"
    prev_exit = max(x["exit_f"] for x in visits if x["exit_f"] <= v["entry_f"])

    # --- T0 via the CLI, explicit --at-visit pin, real segment bytes.
    seg = tmp_path / "wmotr_il.m64"
    hdr = bytearray(us["hdr"])
    struct.pack_into("<H", hdr, 0x1C, 1)
    jc.save_m64(str(seg), bytes(hdr), pads[v["entry_f"]:v["exit_f"]], rom="us")
    out_m64, out_json = tmp_path / "out.m64", tmp_path / "t0.json"
    rc = us["autosplice"].main([
        "--rom", "us", "--into", US_WR, "--segment", str(seg), "--at-visit", vid, "--il-skip", "0",
        "--out", str(out_m64), "--report-json", str(out_json),
    ])
    r = json.loads(out_json.read_text())
    assert rc == 0 and r["tier"] == "T0-EXACT" and r["full_pass"] and r["delta_visit"] == 0
    assert r["full_verify"]["stars"] == 120 and r["full_verify"]["grand_star_first_hit"] is not None
    oh, op = jc.load_m64(str(out_m64))
    assert len(op) == len(pads) and struct.unpack_from("<I", oh, 0xE4)[0] == 0x635A2BFF  # US CRC, not JP

    # --- T2 on a real walking castle approach (`V100 TTC:S5`, right before WMotR).
    v_t2 = next(x for x in reversed(visits) if x["level"] == 14)  # last TTC visit (V100)
    vid_t2 = f"V{v_t2['idx'] + 1:03d}"
    pe_t2 = max(x["exit_f"] for x in visits if x["exit_f"] <= v_t2["entry_f"])
    L = at.Live(gen, A, "us")
    L.run(pads[:pe_t2])
    snap = L.snap()
    approach = pads[pe_t2:v_t2["entry_f"]]
    base, sites = at.mine_zero_drift_sites(L, snap, approach, max_seconds=25, checkpoints=1)
    assert base["rng"] == v_t2["entry_rng"]
    assert sites, "expected zero-drift RNG sites on a real castle approach"
    assert all(s["drift"] <= 0.05 and s["delta"] % at.RNG_CYCLE_LEN != 0 for s in sites)
    _, seq = at.rng_tables()
    idx = at.rng_tables()[0]
    single = {s["delta"] for s in sites}
    pair = next(((a, b) for a in sites for b in sites
                 if abs(a["rel"] - b["rel"]) >= 2
                 and (a["delta"] + b["delta"]) % at.RNG_CYCLE_LEN not in single
                 and (a["delta"] + b["delta"]) % at.RNG_CYCLE_LEN != 0),
                None)
    want = sites[0]["delta"] if pair is None else (pair[0]["delta"] + pair[1]["delta"])
    target = seq[(idx[base["rng"]] + want) % at.RNG_CYCLE_LEN]
    r2 = at.backward_spread(L, snap, approach, [target], max_sites=2, max_seconds=25)
    if r2["ok"]:
        assert r2["end_rng"] == target and r2["drift"] <= 0.05 and len(r2["solution"]) in (1, 2)
        L.load(snap)
        L.run(r2["edited"])
        assert L.st.rng == target and L.st.level == v_t2["level"]  # live, zero RAM edits
    else:
        # Site deltas need not be additive; the solver must then refuse rather than claim a hit.
        assert pair is not None and r2["reason"]
    # Unreachable target: exact shortfall, no false positive.
    far = seq[(idx[base["rng"]] + 30000) % at.RNG_CYCLE_LEN]
    r_far = at.backward_spread(L, snap, approach, [far], max_sites=2, max_seconds=25)
    assert not r_far["ok"] and r_far["needed_calls"] == [30000] and r_far["mined_sites"] == len(sites)

    # --- Shifted prefix -> freewheel cascade (T0 per visit, T1/T2 repair, or an honest block).
    s0 = sites[0]
    cand = list(pads)
    cand[pe_t2 + s0["rel"]] = at._pad(s0["pad"])
    cas = at.freewheel_cascade(gen, A, "us", pads, visits, cand, junction_base_f=pe_t2,
                               junction_cand_f=pe_t2, tier_seconds=20, max_evals=120)
    assert cas["junction"]["mismatches"] == [] and cas["junction"]["shift"] == 0
    first = cas["visits"][0]
    assert first["visit"] == vid_t2 and first["entry_rng_delta_calls"] not in (0, None)
    assert first["mode"] in ("exact_freewheel", "absorb_freewheel", "backward_spread",
                             "backward_spread+absorb", "blocked")
    if cas["ok"]:
        ver = us["autosplice"]._verify_full_movie(gen, A, cas["pads"])
        assert ver["ok"] and ver["stars"] == 120
    else:
        assert cas["blocked"]["t3_seed_frame"] >= prev_exit

    # --- Mismatch detection on real state: a cf=0x0 junction against the cf=0x4 base is a block.
    L.load(snap)
    a = L.sig()
    assert a["holp"] is not None and at.junction_mismatches(a, dict(a), "us") == []
    flipped = dict(a, cf=a["cf"] ^ 4, holp=(a["holp"][0] + 1.0,) + tuple(a["holp"][1:]), platform=0xB00000)
    mm = at.junction_mismatches(flipped, a, "us")
    assert {m["field"] for m in mm} >= {"cf", "holp"} and at.has_block(mm)
    assert at.has_block(at.junction_mismatches(flipped, dict(a, platform=0), "jp"))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
