#!/usr/bin/env python3
"""Autosplice readiness benchmark (`venturi_cli.py splice-bench`).

BENCHMARK ONLY (never a result, never a searcher, never exports a movie): measures how "solved" a visit is
for autosplicing by feeding it a deterministic, frozen suite of FOREIGN entry states
`(rng_in, dgt, entry_mode)` (RAM poke of gRandomSeed16 / gGlobalTimer / course entry mode at the visit entry
as a test fixture) and replaying the reference inputs through escalating repair tiers:

  T0  verbatim      reference inputs unchanged (seed-census semantics: same stars + save bits + exit zone
                    within --exit-tol of the reference arrival)
  T1  0f absorb     on T0 failures: sweep midlevel-0f perturbations (stick1/wiggle2/cam) in
                    [f_div - window, f_div) and chain up to --t1-hops local 0f nudges (bounded per case).
                    If the first divergence is COIN-ONLY (numCoins differs, Mario otherwise identical) and a later
                    HAZARD (knockback / death action or an HP drop the reference does not take) occurs before the
                    visit exit, T1 also sweeps [f_haz - window, f_haz) with coin differences ignored while
                    tracking (e.g. JP HMC:100c: coin div f55,459, boulder KB f56,009). --no-t1-hazard disables.
  T2  hub dial      (--with-t2) on remaining failures: 0f perturbations in the pre-course hub span that land
                    the course-entry RNG on the reference / any T0-passing course-entry RNG (S_pass)
  T3  re-solve      (--with-t3) bounded `venturi_cli.py run` command per failed case (plan only unless
                    --t3-exec; a poked entry state has no real prefix movie, so T3 is opt-in/manual)

Readiness grade per visit:
  SOLVED-0F      >= 90% pass at T0+T1(+T2) (0f overhead)
  SOLVED-SEARCH  >= 80% pass at T3 with median <= +5f
  PARTIAL        >= 25% pass at T0..T3 (or T3 completes with > +5f)
  UNSOLVED       <  25% pass

entry_mode: L14 TTC -> gTTCSpeedSetting (0=SLOW 1=FAST 2=RANDOM 3=STOPPED), L11 WDW -> water tier from
gPaintingMarioYEntry (0=LOW 1=MID 2=HIGH), 0 elsewhere. `--entry-modes ref` (default) keeps the reference
mode; `--entry-modes all` spreads vectors over every mode of the course (TTC 4, WDW 3).

examples:
  venturi_cli.py splice-bench --m64 master.m64 --rom jp --visit V081
  venturi_cli.py splice-bench --m64 master.m64 --rom jp --preset hardpoints --n 8 --out scorecard.json
  venturi_cli.py splice-bench --m64 master.m64 --rom jp --visit HMC:100c --entry-modes all --json
  venturi_cli.py splice-bench --m64 master.m64 --rom us --from 104008 --to 104668 --n 16 --t1-hops 1
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import shlex
import statistics
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _d in (THIS_DIR, os.path.join(THIS_DIR, "jp_port"), os.path.join(THIS_DIR, "gpu_matrix")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import seed_census as sc  # noqa: E402

SCHEMA = "venturi_splice_bench_v1"
RNG_CYCLE_LEN = 65114
DGT_SPAN = (0, -1, -4, -31)
TRACK_TOL = 25.0
GRADE_ORDER = ("SOLVED-0F", "SOLVED-SEARCH", "PARTIAL", "UNSOLVED")

# course name -> (level, 1-based course num)
COURSES = {
    "BOB": (9, 1), "WF": (24, 2), "JRB": (12, 3), "CCM": (5, 4), "BBH": (4, 5), "HMC": (7, 6), "LLL": (22, 7),
    "SSL": (8, 8), "DDD": (23, 9), "SL": (10, 10), "WDW": (11, 11), "TTM": (36, 12), "THI": (13, 13),
    "TTC": (14, 14), "RR": (15, 15), "BITDW": (17, 16), "BITFS": (19, 17), "BITS": (21, 18), "PSS": (27, 19),
    "COTMC": (28, 20), "TOTWC": (29, 21), "VCUTM": (18, 22), "WMOTR": (31, 23), "SA": (20, 24),
}
PRESETS = {
    "hardpoints": ("HMC:100c", "WF:100c", "SSL:100c", "SL:100c", "WDW:100c", "TTC:100c"),
    "hardpoints+wmotr": ("HMC:100c", "WF:100c", "SSL:100c", "SL:100c", "WDW:100c", "TTC:100c", "WMotR"),
}
# Knockback / damage actions (same set as superset_audit.py "DAMAGE_KB"; SM64 decomp action ids).
KB_ACTS = frozenset({
    0x00020460,  # ACT_HARD_BACKWARD_GROUND_KB
    0x00020461,  # ACT_HARD_FORWARD_GROUND_KB
    0x00020462,  # ACT_BACKWARD_GROUND_KB
    0x00020463,  # ACT_FORWARD_GROUND_KB
    0x00020464,  # ACT_SOFT_BACKWARD_GROUND_KB
    0x00020465,  # ACT_SOFT_FORWARD_GROUND_KB
    0x010208B0,  # ACT_BACKWARD_AIR_KB
    0x010208B1,  # ACT_FORWARD_AIR_KB
    0x010208B2,  # ACT_HARD_FORWARD_AIR_KB
    0x010208B3,  # ACT_HARD_BACKWARD_AIR_KB
    0x010208B4,  # ACT_BURNING_JUMP
    0x010208B5,  # ACT_BURNING_FALL
    0x010208B7,  # ACT_LAVA_BOOST
    0x00020449,  # ACT_BURNING_GROUND
    0x010208BD,  # ACT_THROWN_FORWARD
    0x010208BE,  # ACT_THROWN_BACKWARD
})


# ---------------------------------------------------------------------------
# Deterministic test vectors
# ---------------------------------------------------------------------------

_CYCLE: Optional[List[int]] = None


def rng_cycle() -> List[int]:
    """The 65,114 reachable gRandomSeed16 values in LFSR order (index -> value)."""
    global _CYCLE
    if _CYCLE is None:
        import midlevel_0f as m0
        idx = m0.build_rng_index()
        out = [0] * RNG_CYCLE_LEN
        for v, i in idx.items():
            out[i] = v
        _CYCLE = out
    return _CYCLE


def entry_modes_for(level: Optional[int]) -> List[int]:
    if level == sc.LEVEL_TTC:
        return [0, 1, 2, 3]
    if level == sc.LEVEL_WDW:
        return [0, 1, 2]
    return [0]


def gen_vectors(n: int, seed: int = 42, ref_rng: Optional[int] = None, ref_mode: int = 0,
                course_level: Optional[int] = None, entry_modes: str = "ref",
                dgts: Sequence[int] = DGT_SPAN) -> List[Dict[str, Any]]:
    """N frozen foreign entry states: dgt cycles over `dgts`, rng_in strided across the 65,114 cycle from a
    seeded random phase (never the reference seed), entry_mode = ref or spread over the course's modes."""
    cyc = rng_cycle()
    rnd = random.Random(seed)
    phase = rnd.randrange(RNG_CYCLE_LEN)
    modes = entry_modes_for(course_level) if entry_modes == "all" else [ref_mode]
    out, used = [], set()
    for i in range(n):
        k = (phase + (i * RNG_CYCLE_LEN) // max(1, n)) % RNG_CYCLE_LEN
        while cyc[k] == ref_rng or cyc[k] in used:
            k = (k + 1) % RNG_CYCLE_LEN
        used.add(cyc[k])
        out.append({"case": i, "rng_in": cyc[k], "cycle_idx": k, "dgt": int(dgts[i % len(dgts)]),
                    "entry_mode": int(modes[(i // len(dgts)) % len(modes)] if len(modes) > 1 else modes[0])})
    return out


# ---------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------

def grade(n: int, pass_0f: int, t3_pass: Optional[int] = None, t3_median_df: Optional[float] = None) -> str:
    """pass_0f = cases passing at T0+T1(+T2); t3_pass = cumulative passes incl. T3 (None = T3 not run)."""
    if n <= 0:
        return "UNSOLVED"
    if pass_0f / n >= 0.90:
        return "SOLVED-0F"
    if t3_pass is not None:
        if t3_pass / n >= 0.80 and t3_median_df is not None and t3_median_df <= 5:
            return "SOLVED-SEARCH"
        if t3_pass / n >= 0.25:
            return "PARTIAL"
    if pass_0f / n >= 0.25:
        return "PARTIAL"
    return "UNSOLVED"


# ---------------------------------------------------------------------------
# T1 targeting (pure: unit-testable without an emulator)
# ---------------------------------------------------------------------------

def classify_hazard(act: int, hp: int, prev_hp: Optional[int], ref_act: Optional[int] = None,
                    ref_hp: Optional[int] = None, ref_prev_hp: Optional[int] = None) -> Optional[str]:
    """'death' / 'kb' if Mario enters a death / knockback action the reference is not in on the same frame;
    'hp' if Mario's health drops by more than the reference's drop on the same frame (any drop vs the previous
    frame when no reference HP is known). None = no hazard. Healing offsets from a coin lag never count."""
    if act in sc.DEATH_ACTS and ref_act not in sc.DEATH_ACTS:
        return "death"
    if act in KB_ACTS and ref_act not in KB_ACTS:
        return "kb"
    if prev_hp is not None and hp < prev_hp:
        ref_drop = (ref_prev_hp - ref_hp) if (ref_hp is not None and ref_prev_hp is not None) else 0
        if prev_hp - hp > max(0, ref_drop):
            return "hp"
    return None


def t1_targets(f_div: Optional[int], div_kind: Optional[str], hazard_f: Optional[int], window: int, floor: int,
               visit_exit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Windows T1 sweeps, in order. Always the first divergence [f_div - window, f_div); plus, when the first
    divergence is coin-only and a hazard follows it before the visit exit, the pre-hazard window
    [f_haz - window, f_haz) tracked with coins ignored. Both windows are clamped to `floor` (course entry)."""
    out: List[Dict[str, Any]] = []
    if f_div is None:
        return out
    out.append({"target": "first_div", "anchor": f_div, "lo": max(floor, f_div - window), "hi": f_div,
                "ignore_coins": False})
    if (div_kind == "coins" and hazard_f is not None and hazard_f > f_div
            and (visit_exit is None or hazard_f < visit_exit)):
        lo = max(floor, hazard_f - window)
        if lo < hazard_f:
            out.append({"target": "hazard", "anchor": hazard_f, "lo": lo, "hi": hazard_f, "ignore_coins": True})
    return out


# ---------------------------------------------------------------------------
# Visit resolution (V0XX | COURSE:100c | COURSE:N | WMotR)
# ---------------------------------------------------------------------------

def list_visits(rom: str, pads) -> List[Dict[str, Any]]:
    """All castle-landing -> castle-landing visits (same ids as seed_census.resolve_visit / segment_db)."""
    g, s = sc._new_game(rom)
    bounds = [sc._boundary(0, s)]
    prev_lv = s.level
    cur_course = cur_entry = None
    last = (s.stars, bounds[0]["sf"], bounds[0]["cs"])
    for f, p in enumerate(pads):
        g.step_game(p)
        lv = s.level
        if lv not in sc.HUB_LEVELS and lv != 1:
            if prev_lv in sc.HUB_LEVELS or cur_course is None:
                cur_course, cur_entry = lv, f + 1
        elif lv in sc.HUB_LEVELS and prev_lv not in sc.HUB_LEVELS and prev_lv != 1:
            sf, cs = sc._save_bits(s)
            if (s.stars, sf, cs) != last:
                bounds.append(sc._boundary(f + 1, s, cur_course, cur_entry))
                last = (s.stars, sf, cs)
                cur_course = cur_entry = None
        prev_lv = lv
    if bounds[-1]["frame"] < len(pads):
        bounds.append(sc._boundary(len(pads), s, cur_course or 21, cur_entry))
    out = []
    for i in range(len(bounds) - 1):
        b0, b1 = bounds[i], bounds[i + 1]
        c0, c1 = bytes.fromhex(b0["cs"]), bytes.fromhex(b1["cs"])
        gained = {ci + 1: (c1[ci] & ~c0[ci]) & 0xFF for ci in range(min(len(c0), len(c1))) if c1[ci] & ~c0[ci]}
        out.append({"visit_id": f"V{i:03d}", "idx": i, "from": b0["frame"], "to": b1["frame"],
                    "course_level": b1["course_visited"] or b1["level"], "course_entry_f": b1["course_entry_f"],
                    "gained": gained, "entry_state": b0, "exit_state": b1})
    return out


def find_visit(visits: List[Dict[str, Any]], spec: str) -> Dict[str, Any]:
    sp = spec.strip()
    if sp.upper().startswith("V") and sp[1:].isdigit():
        i = int(sp[1:])
        if i >= len(visits):
            raise ValueError(f"{sp}: movie has only {len(visits)} visits")
        return visits[i]
    name, _, what = sp.partition(":")
    key = name.upper()
    if key not in COURSES:
        raise ValueError(f"unknown course {name!r} (known: {', '.join(sorted(COURSES))})")
    lv, cnum = COURSES[key]
    w = what.lower()
    bit = 0x40 if w in ("100c", "7") else (1 << (int(w) - 1) if w.isdigit() else None)
    cands = [v for v in visits if v["course_level"] == lv]
    if bit is not None:
        hit = [v for v in cands if v["gained"].get(cnum, 0) & bit]
        if hit:
            return hit[0]
        raise ValueError(f"{sp}: no visit to L{lv} gains course {cnum} bit {bit:#x}")
    if cands:
        return cands[0]
    raise ValueError(f"{sp}: no visit to L{lv}")


# ---------------------------------------------------------------------------
# Worker: T0 / T1 / T2 per case (runs inside a seed_census forkserver worker; uses sc._G)
# ---------------------------------------------------------------------------

def _pin(s, ref_course, mode):
    if mode is None or ref_course not in (sc.LEVEL_TTC, sc.LEVEL_WDW):
        return
    lv = int(s.level)
    if not sc.is_course_level(lv) or lv == ref_course:
        sc.force_entry_mode(s, ref_course, mode)


def _poke_entry(case):
    import ctypes
    G = sc._G
    _, load_snap = sc._snap_api()
    g, s = G["g"], G["s"]
    load_snap(g, G["snap"])
    sc._poke(s, "gRandomSeed16", case["rng_in"] & 0xFFFF, ctypes.c_uint16)
    sc._poke(s, "gGlobalTimer", (G["gt0"] + case["dgt"]) & 0xFFFFFFFF, ctypes.c_uint32)
    _pin(s, G["ref"].get("course_level"), case.get("force_mode"))


def _continue(start_f: int, overrides: Dict[int, Any], case, stop_on_div: bool, track_tol: float,
              strict_from: int, ignore_coins: bool = False) -> Dict[str, Any]:
    """Step from the CURRENT state at frame start_f to X(+tol) using ref pads (+overrides), tracking ref traj.
    Divergence = action/coins/stars differ or |pos| > track_tol (checked from strict_from on; coins skipped
    with ignore_coins, used past a known coin-only divergence)."""
    G = sc._G
    g, s, pads, tr, E, X, tol, ref = G["g"], G["s"], G["pads"], G["tr"], G["E"], G["X"], G["tol"], G["ref"]
    ref_course = ref.get("course_level")
    mode = case.get("force_mode")
    ez = (ref["exit_level"], ref["exit_area"])
    div = None
    died = False
    arr = None
    prev_zone = None
    x_state = None
    end = E + len(tr)
    for f in range(start_f, end):
        p = overrides.get(f)
        g.step_game(p if p is not None else pads[f])
        _pin(s, ref_course, mode)
        if div is None and f + 1 > strict_from:
            rp, ra, rc, rs = tr[f - E]
            pos = s.pos
            if (s.action != ra or (not ignore_coins and s.coins != rc) or s.stars != rs
                    or max(abs(a - b) for a, b in zip(pos, rp)) > track_tol):
                div = f + 1
                if stop_on_div:
                    return {"div": div, "pass": False}
        if s.action in sc.DEATH_ACTS:
            died = True
        zone = (s.level, s.area)
        if zone != prev_zone:
            arr = f + 1 if zone == ez else None
            prev_zone = zone
        if f + 1 == X:
            sf, cs = sc._save_bits(s)
            x_state = (int(s.stars), sf, cs, zone)
            if arr is not None and arr <= ref["exit_frame"] and zone == ez:
                break
    if x_state is None:
        sf, cs = sc._save_bits(s)
        x_state = (int(s.stars), sf, cs, (s.level, s.area))
    stars, sf, cs, zone = x_state
    ok_arr = arr is not None and abs(arr - ref["exit_frame"]) <= tol and (zone == ez or tol > 0)
    ok = (not died) and stars == ref["stars"] and sf == ref["save_flags"] and cs == ref["course_stars"] and ok_arr
    return {"div": div, "pass": bool(ok), "exit_frame": arr,
            "delta_f": (arr - ref["exit_frame"]) if (ok and arr is not None) else None}


def _raw(p) -> Tuple[int, int, int]:
    return (int(p.button), int(p.stick_x), int(p.stick_y))


def _ref_hp_trace() -> List[int]:
    """Reference Mario health per frame of the window: [hp at E, hp after frame E, ..., hp after E+len(tr)-1].
    Runs in the parent (one replay of the window) and ships to workers in the payload as `tr_hp`."""
    G = sc._G
    _, load_snap = sc._snap_api()
    g, s, pads, E, tr = G["g"], G["s"], G["pads"], G["E"], G["tr"]
    load_snap(g, G["snap"])
    out = [int(s.health)]
    for f in range(E, E + len(tr)):
        g.step_game(pads[f])
        out.append(int(s.health))
    return out


def _hazard_scan(case, f_from: int) -> Tuple[Optional[int], Optional[str]]:
    """Replay the case's T0 (ref inputs) and return the first hazard frame > f_from before the visit exit X
    (knockback / death action, or an HP drop larger than the reference's), as (frame, kind) or (None, None)."""
    G = sc._G
    g, s, pads, tr, E, X = G["g"], G["s"], G["pads"], G["tr"], G["E"], G["X"]
    hp_ref = G.get("tr_hp")
    ref_course = G["ref"].get("course_level")
    _poke_entry(case)
    prev_hp = int(s.health)
    for f in range(E, min(X, E + len(tr))):
        g.step_game(pads[f])
        _pin(s, ref_course, case.get("force_mode"))
        i = f - E
        hp = int(s.health)
        if f + 1 > f_from:
            kind = classify_hazard(int(s.action), hp, prev_hp, tr[i][1],
                                   hp_ref[i + 1] if hp_ref else None, hp_ref[i] if hp_ref else None)
            if kind:
                return f + 1, kind
        prev_hp = hp
    return None, None


def _sweep(case, overrides: Dict[int, Any], lo: int, hi: int, step: int, modes, budget_end: float,
           max_cands: int, track_tol: float, goal: str, targets=None,
           ignore_coins: bool = False) -> Tuple[Optional[Dict[str, Any]], int]:
    """Try 0f candidates at frames [lo, hi) (closest to hi first). goal='track' maximizes the next divergence
    frame (coin differences ignored with ignore_coins); goal='hub' wants the course-entry RNG in `targets`.
    Returns (best, tested)."""
    import midlevel_0f as m0
    from sm64_binds import GamePad
    import port_cf0_lockstep as pcl
    G = sc._G
    g, s, pads, E = G["g"], G["s"], G["pads"], G["E"]
    ref = G["ref"]
    ref_course = ref.get("course_level")
    sites = list(range(lo, hi, max(1, step)))
    if not sites:
        return None, 0
    # one pass over [E, hi) saving a snapshot at every site
    _poke_entry(case)
    snaps = {}
    for f in range(E, hi):
        if f in sites:
            snaps[f] = pcl._save_snap(g)
        p = overrides.get(f)
        g.step_game(p if p is not None else pads[f])
        _pin(s, ref_course, case.get("force_mode"))
    raw = {}

    def rawpad(f):
        p = overrides.get(f)
        return _raw(p if p is not None else pads[f])

    best, tested = None, 0
    for f in reversed(sites):
        win = [rawpad(f), rawpad(f + 1) if f + 1 < len(pads) else rawpad(f)]
        for kind, label, seq in m0.generate_candidates_for_frame(win, 0, modes):
            if tested >= max_cands or time.time() > budget_end:
                return best, tested
            tested += 1
            ov = dict(overrides)
            for j, (b, sx, sy) in enumerate(seq):
                ov[f + j] = GamePad(b, sx, sy)
            pcl._load_snap(g, snaps[f])
            if goal == "hub":
                ce = ref.get("course_entry_f")
                e_rng = None
                for ff in range(f, ce):
                    pp = ov.get(ff)
                    g.step_game(pp if pp is not None else pads[ff])
                    _pin(s, ref_course, case.get("force_mode"))
                if sc.is_course_level(int(s.level)):
                    e_rng = int(s.rng)
                if e_rng is not None and e_rng in targets:
                    r = _continue(ce, ov, case, False, TRACK_TOL, ce + 1)
                    if r["pass"]:
                        return {"site": f, "kind": kind, "label": label, "overrides": ov, **r}, tested
                continue
            # strict_from=f: the nudge frames are tracked too (within track_tol), so a candidate that merely
            # overwrites the divergence frame cannot score a fake +1f push.
            r = _continue(f, ov, case, True, track_tol, f, ignore_coins)
            nd = r["div"] if r["div"] is not None else 10 ** 9
            if r["div"] is None:
                if r["pass"]:
                    return {"site": f, "kind": kind, "label": label, "overrides": ov, "next_div": None, **r}, tested
            if best is None or nd > best["next_div"]:
                best = {"site": f, "kind": kind, "label": label, "overrides": ov, "next_div": nd, "pass": False}
    return best, tested


def bench_case(job: Tuple[Dict[str, Any], Dict[str, Any]]) -> Dict[str, Any]:
    case, opt = job
    t0 = time.time()
    G = sc._G
    fm = case["entry_mode"] if case.get("force_mode") is not None else None
    r0 = sc.run_one((case["rng_in"], case["dgt"]) + ((fm,) if fm is not None else ()))
    out = {**case, "t0": {k: r0.get(k) for k in ("mode", "pass", "fdiv", "div_kind", "exit_frame", "entry_mode",
                                                    "course_entry_rng")},
           "tier": "T0" if r0["pass"] else None, "delta_f": 0 if r0["pass"] else None}
    out["entry_mode_seen"] = r0.get("entry_mode", 0)
    if r0["pass"]:
        out["t0"]["delta_f"] = (r0["exit_frame"] or G["ref"]["exit_frame"]) - G["ref"]["exit_frame"]
        out["wall_s"] = round(time.time() - t0, 2)
        return out
    modes = tuple(opt.get("t1_modes") or ("stick1", "wiggle2", "cam"))
    # ---- T1: chained 0f absorb ------------------------------------------------------------------------
    if opt.get("t1_hops", 0) > 0 and r0["fdiv"] is not None:
        t1s = time.time()
        t1_end = t1s + opt["t1_budget_s"]
        hops, tested_total, chain = 0, 0, []
        res1 = {"pass": False}
        hit_target = None
        lo_floor = G["E"]
        ce = G["ref"].get("course_entry_f")
        if ce is not None and G["E"] < ce:
            lo_floor = ce  # T1 = MID-LEVEL absorb (hub sites are T2's job)
        haz_f = haz_kind = None
        if opt.get("t1_hazard", True) and r0.get("div_kind") == "coins":
            haz_f, haz_kind = _hazard_scan(case, r0["fdiv"])
            if haz_f is not None:
                out["t1_hazard_f"], out["t1_hazard_kind"] = haz_f, haz_kind
        targets = t1_targets(r0["fdiv"], r0.get("div_kind"), haz_f, opt["t1_window"], lo_floor, G["X"])
        for ti, tg in enumerate(targets):
            # remaining wall budget split evenly over the remaining targets (1 target = unchanged behaviour)
            now = time.time()
            budget_end = now + max(0.0, t1_end - now) / (len(targets) - ti)
            ov: Dict[int, Any] = {}
            anchor = tg["anchor"]
            th = 0
            while th < opt["t1_hops"] and time.time() < budget_end and anchor is not None:
                lo = max(lo_floor, anchor - opt["t1_window"])
                best, tested = _sweep(case, ov, lo, anchor, opt["t1_step"], modes, budget_end,
                                      opt["t1_max_cands"], opt["track_tol"], "track",
                                      ignore_coins=tg["ignore_coins"])
                tested_total += tested
                hops += 1
                th += 1
                if best is None:
                    break
                chain.append({**{k: best.get(k) for k in ("site", "kind", "label", "next_div")},
                              "target": tg["target"]})
                ov = best["overrides"]
                if best.get("pass"):
                    res1 = best
                    break
                if best["next_div"] is None or best["next_div"] <= anchor:
                    break  # no candidate pushed the divergence later
                anchor = best["next_div"] if best["next_div"] < 10 ** 9 else None
            if res1.get("pass"):
                hit_target = tg["target"]
                break
        out["t1"] = {"pass": bool(res1.get("pass")), "hops": hops, "tested": tested_total, "chain": chain,
                     "wall_s": round(time.time() - t1s, 2), "t1_target": hit_target,
                     "targets": [{k: t[k] for k in ("target", "lo", "hi")} for t in targets]}
        if res1.get("pass"):
            out["tier"], out["delta_f"] = "T1", res1.get("delta_f", 0)
            out["wall_s"] = round(time.time() - t0, 2)
            return out
    # ---- T2: pre-course hub dial onto S_pass -------------------------------------------------------------
    ce = G["ref"].get("course_entry_f")
    if opt.get("with_t2") and ce is not None and G["E"] < ce:
        t2s = time.time()
        targets = set(opt.get("s_pass_rngs") or [])
        if G["ref"].get("course_entry_rng") is not None and not case.get("force_mode_differs"):
            targets.add(G["ref"]["course_entry_rng"])
        lo = max(G["E"], ce - opt["t2_window"])
        best, tested = _sweep(case, {}, lo, ce - opt["t2_fade_margin"], opt["t2_step"], modes,
                              t2s + opt["t2_budget_s"], opt["t2_max_cands"], opt["track_tol"], "hub", targets)
        out["t2"] = {"pass": bool(best and best.get("pass")), "tested": tested, "wall_s": round(time.time() - t2s, 2),
                     "targets": len(targets),
                     "hit": None if not best else {k: best.get(k) for k in ("site", "kind", "label")}}
        if best and best.get("pass"):
            out["tier"], out["delta_f"] = "T2", best.get("delta_f", 0)
    out["wall_s"] = round(time.time() - t0, 2)
    return out


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def t1_push(row: Dict[str, Any]) -> Optional[int]:
    """How many frames the best T1 chain pushed the first divergence later (None if no T1 / no divergence).
    Pre-hazard hops (target='hazard', coins ignored) track a different divergence and are not counted."""
    f0 = (row.get("t0") or {}).get("fdiv")
    ch = (row.get("t1") or {}).get("chain") or []
    nd = [c["next_div"] for c in ch if c.get("next_div") is not None and c["next_div"] < 10 ** 9
          and c.get("target", "first_div") == "first_div"]
    if f0 is None or not nd:
        return None
    return max(0, max(nd) - f0)


def t3_command(m64: str, rom: str, visit: Dict[str, Any], case: Dict[str, Any], minutes: float, out_dir: str) -> str:
    atlas = f"engine/atlases/star120_{rom}.json"
    return " ".join(shlex.quote(x) for x in [
        "python3", "tools/venturi_cli.py", "run", atlas, str(minutes), "--rom", rom, "--threads", "16",
        "--load-m64", m64, "--speed-from", str(visit["from"]), "--trial-from", str(visit["from"]),
        "--rng-targets", f"{case['rng_in']:#06x}", "--out",
        os.path.join(out_dir, f"t3_{visit.get('visit_id', 'win')}_{case['case']}"), "--",
        "--speed-to", str(visit["to"]), "--corridor", "off"])


def bench_visit(m64: str, rom: str, E: int, X: int, label: str, opt: Dict[str, Any],
                visit: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    t0 = time.time()
    sc._init_worker(rom, m64, E, X, opt["exit_tol"], 0, 0)
    ref = sc._G["ref"]
    course = ref.get("course_level")
    vecs = gen_vectors(opt["n"], opt["seed"], sc._G["rng0"], int(ref.get("entry_mode", 0)), course,
                       opt["entry_modes"])
    for v in vecs:
        if opt["entry_modes"] == "all" and course in (sc.LEVEL_TTC, sc.LEVEL_WDW):
            v["force_mode"] = v["entry_mode"]
            v["force_mode_differs"] = v["entry_mode"] != int(ref.get("entry_mode", 0))
    payload = {k: sc._G[k] for k in ("snap", "rng0", "gt0", "cf0", "entry_zone", "tr", "ref", "E", "X", "tol",
                                     "abort_coins", "abort_frames")}
    if opt.get("t1_hops", 0) > 0 and opt.get("t1_hazard", True):
        payload["tr_hp"] = _ref_hp_trace()  # reference HP per frame for T1 hazard detection
    ctx = mp.get_context("forkserver")
    workers = max(1, min(opt["workers"], len(vecs)))
    with ctx.Pool(workers, initializer=sc._init_from_payload, initargs=(rom, m64, payload)) as pool:
        rows = list(pool.imap(bench_case, [(v, {**opt, "with_t2": False}) for v in vecs], chunksize=1))
        s_pass = sorted({r["t0"]["course_entry_rng"] for r in rows if r["tier"] == "T0"
                         and r["t0"].get("course_entry_rng") is not None})
        if opt.get("with_t2"):
            redo = [i for i, r in enumerate(rows) if r["tier"] is None]
            t2opt = {**opt, "t1_hops": 0, "s_pass_rngs": s_pass}
            for i, r2 in zip(redo, pool.imap(bench_case, [(vecs[i], t2opt) for i in redo], chunksize=1)):
                if "t2" in r2:
                    rows[i]["t2"] = r2["t2"]
                    if r2["tier"] == "T2":
                        rows[i]["tier"], rows[i]["delta_f"] = "T2", r2["delta_f"]
    rows.sort(key=lambda r: r["case"])
    n = len(rows)
    c0 = sum(1 for r in rows if r["tier"] == "T0")
    c1 = c0 + sum(1 for r in rows if r["tier"] == "T1")
    c2 = c1 + sum(1 for r in rows if r["tier"] == "T2")
    t3 = None
    if opt.get("with_t3"):
        failed = [r for r in rows if r["tier"] is None]
        cmds = [t3_command(m64, rom, visit or {"from": E, "to": X, "visit_id": label}, r, opt["t3_minutes"],
                           opt["t3_out"]) for r in failed]
        t3 = {"planned": len(cmds), "executed": 0, "pass": None, "median_delta_f": None, "commands": cmds,
              "note": "poked entry states have no real prefix movie: T3 commands are plans; run with --t3-exec "
                      "and score exports manually (`venturi_cli.py verify`)."}
        if opt.get("t3_exec"):
            import subprocess
            base = os.path.dirname(THIS_DIR)
            for c in cmds:
                subprocess.call(c, shell=True, cwd=base)
                t3["executed"] += 1
    fdivs = [r["t0"]["fdiv"] for r in rows if not r["t0"]["pass"] and r["t0"]["fdiv"] is not None]
    par: Dict[int, int] = {}
    for f in fdivs:
        par[f] = par.get(f, 0) + 1
    t1_walls = [r["t1"]["wall_s"] for r in rows if "t1" in r]
    pushes = [t1_push(r) for r in rows if "t1" in r]
    pushes = [p for p in pushes if p is not None]
    g = grade(n, c2, t3["pass"] if t3 else None, t3["median_delta_f"] if t3 else None)
    return {
        "label": label, "visit_id": visit["visit_id"] if visit else None, "from": E, "to": X, "frames": X - E,
        "course_level": course, "course_entry_f": ref.get("course_entry_f"),
        "ref_entry": {"rng": sc._G["rng0"], "gt": sc._G["gt0"], "gt_mod64": sc._G["gt0"] % 64,
                      "entry_mode": int(ref.get("entry_mode", 0)),
                      "entry_mode_name": sc.entry_mode_name(course, ref.get("entry_mode", 0)),
                      **({"ttc_speed": ref.get("ttc_speed")} if course == sc.LEVEL_TTC else {})},
        "ref_exit_frame": ref["exit_frame"],
        "n": n,
        "tiers": {"T0": {"pass": c0, "rate": round(c0 / max(1, n), 4)},
                  "T0+T1": {"pass": c1, "rate": round(c1 / max(1, n), 4)},
                  "T0+T1+T2": {"pass": c2, "rate": round(c2 / max(1, n), 4)} if opt.get("with_t2") else None,
                  "T3": t3},
        "overhead_0f": all((r["delta_f"] or 0) == 0 for r in rows if r["tier"]),
        "t1_median_wall_s": round(statistics.median(t1_walls), 2) if t1_walls else None,
        "t1_div_push_median_f": statistics.median(pushes) if pushes else None,
        "t1_hazard_cases": sum(1 for r in rows if r.get("t1_hazard_f") is not None),
        "t1_hazard_pass": sum(1 for r in rows if (r.get("t1") or {}).get("t1_target") == "hazard"),
        "first_div_pareto": [{"fdiv": f, "rel": f - E, "count": c} for f, c in
                             sorted(par.items(), key=lambda kv: (-kv[1], kv[0]))[:8]],
        "grade": g,
        "cases": [{k: v for k, v in r.items() if k not in ("force_mode_differs",)} for r in rows],
        "elapsed_s": round(time.time() - t0, 2),
    }


def format_table(card: Dict[str, Any]) -> str:
    L = [f"=== SPLICE-BENCH {card['rom'].upper()} {os.path.basename(card['m64'])} "
         f"(N={card['n']}, seed={card['seed']}, dgt={card['dgts']}, entry_modes={card['entry_modes']}, "
         f"T1 hops={card['t1_hops']}) ==="]
    L.append("| visit | label | frames | entry_mode | T0 | T0+T1 | T0..T2 | 1st div (rel) | T1 push f | T1 med s | grade |")
    L.append("|---|---|---:|---|---:|---:|---:|---|---:|---:|---|")
    for v in card["visits"]:
        if "error" in v:
            L.append(f"| - | {v['label']} | - | - | - | - | - | {v['error'][:40]} | - | - | ERROR |")
            continue
        n = v["n"]
        t = v["tiers"]
        t2 = f"{t['T0+T1+T2']['pass']}/{n}" if t.get("T0+T1+T2") else "-"
        par = v["first_div_pareto"]
        pd = f"+{par[0]['rel']} (x{par[0]['count']})" if par else "-"
        em = v["ref_entry"]
        ems = f"{em['entry_mode']} {em['entry_mode_name']}"
        L.append(f"| {v['visit_id'] or '-'} | {v['label']} | {v['frames']} | {ems} | {t['T0']['pass']}/{n} | "
                 f"{t['T0+T1']['pass']}/{n} | {t2} | {pd} | {v.get('t1_div_push_median_f', '-')} | {v['t1_median_wall_s'] if v['t1_median_wall_s'] is not None else '-'} | "
                 f"**{v['grade']}** |")
    L.append("")
    L.append(f"grades: " + ", ".join(f"{g}={sum(1 for v in card['visits'] if v.get('grade') == g)}"
                                       for g in GRADE_ORDER) + f"   elapsed {card['elapsed_s']}s")
    return "\n".join(L)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="venturi_cli.py splice-bench", description=__doc__.split("\n\n")[0],
                                 epilog="\n\n".join(__doc__.split("\n\n")[1:]),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--m64", required=True, help="reference movie (.m64)")
    ap.add_argument("--rom", choices=["us", "jp"], required=True)
    w = ap.add_mutually_exclusive_group(required=True)
    w.add_argument("--visit", action="append",
                   help="V0XX, COURSE:100c, COURSE:<star 1..6> or WMotR (repeatable / comma-separated)")
    w.add_argument("--from", dest="frm", type=int, help="window entry frame (with --to)")
    w.add_argument("--preset", choices=sorted(PRESETS), help="named visit set (hardpoints = HMC/WF/SSL/SL/WDW/TTC 100c)")
    ap.add_argument("--to", type=int)
    ap.add_argument("--n", type=int, default=8, help="foreign entry states per visit (default 8)")
    ap.add_argument("--seed", type=int, default=42, help="test-vector seed (default 42; frozen suite)")
    ap.add_argument("--dgts", default="0,-1,-4,-31", help="gGlobalTimer deltas cycled over the vectors")
    ap.add_argument("--entry-modes", choices=["ref", "all"], default="ref",
                    help="ref = keep the reference TTC speed / WDW tier; all = spread vectors over every mode")
    ap.add_argument("--exit-tol", type=int, default=0)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--t1-hops", type=int, default=2, help="chained 0f absorb hops per failed case (0 = T0 only)")
    ap.add_argument("--t1-window", type=int, default=60, help="lookback frames before f_div (default 60)")
    ap.add_argument("--t1-step", type=int, default=2)
    ap.add_argument("--t1-max-cands", type=int, default=1200, help="candidate budget per hop (default 1200)")
    ap.add_argument("--t1-budget-s", type=float, default=25.0, help="wall budget per failed case for T1")
    ap.add_argument("--t1-modes", default="stick1,wiggle2,cam")
    ap.add_argument("--track-tol", type=float, default=TRACK_TOL, help="T1 tracking tolerance vs ref (units)")
    ap.add_argument("--no-t1-hazard", dest="t1_hazard", action="store_false",
                    help="T1: do NOT also sweep before a later knockback/death/HP-drop hazard when the first "
                         "divergence is coin-only")
    ap.add_argument("--with-t2", action="store_true", help="pre-course hub 0f dial onto S_pass course-entry RNGs")
    ap.add_argument("--t2-window", type=int, default=120)
    ap.add_argument("--t2-step", type=int, default=3)
    ap.add_argument("--t2-fade-margin", type=int, default=2)
    ap.add_argument("--t2-max-cands", type=int, default=600)
    ap.add_argument("--t2-budget-s", type=float, default=25.0)
    ap.add_argument("--with-t3", action="store_true", help="plan a bounded venturi re-solve per failed case")
    ap.add_argument("--t3-minutes", type=float, default=2.0)
    ap.add_argument("--t3-exec", action="store_true", help="actually launch the T3 venturi_cli.py run commands")
    ap.add_argument("--t3-out", default="runs/splice_bench_t3")
    ap.add_argument("--out", help="write the JSON scorecard here")
    ap.add_argument("--md", help="write the Markdown table here")
    ap.add_argument("--json", action="store_true", help="print JSON instead of the table")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.frm is not None and a.to is None:
        ap.error("--from requires --to")
    import midlevel_0f as m0
    t0 = time.time()
    opt = {"n": a.n, "seed": a.seed, "entry_modes": a.entry_modes, "exit_tol": a.exit_tol, "workers": a.workers,
           "t1_hops": a.t1_hops, "t1_window": a.t1_window, "t1_step": a.t1_step, "t1_max_cands": a.t1_max_cands,
           "t1_budget_s": a.t1_budget_s, "t1_modes": m0.parse_modes(a.t1_modes), "track_tol": a.track_tol,
           "t1_hazard": a.t1_hazard,
           "with_t2": a.with_t2, "t2_window": a.t2_window, "t2_step": a.t2_step, "t2_fade_margin": a.t2_fade_margin,
           "t2_max_cands": a.t2_max_cands, "t2_budget_s": a.t2_budget_s, "with_t3": a.with_t3,
           "t3_minutes": a.t3_minutes, "t3_exec": a.t3_exec, "t3_out": a.t3_out}
    dgts = [int(x) for x in a.dgts.split(",") if x.strip()]
    global DGT_SPAN
    DGT_SPAN = tuple(dgts)
    jc = sc._jc()
    _, pads = jc.load_m64(a.m64)
    windows: List[Tuple[int, int, str, Optional[Dict[str, Any]]]] = []
    if a.frm is not None:
        windows.append((a.frm, a.to, f"f{a.frm}..f{a.to}", None))
    else:
        specs = list(PRESETS[a.preset]) if a.preset else [x for v in a.visit for x in v.split(",") if x.strip()]
        visits = list_visits(a.rom, pads)
        for sp in specs:
            try:
                v = find_visit(visits, sp)
                windows.append((v["from"], v["to"], sp, v))
            except ValueError as e:
                windows.append((-1, -1, sp, {"error": str(e)}))
    results = []
    for E, X, label, v in windows:
        if v is not None and "error" in v:
            results.append({"label": label, "error": v["error"]})
            continue
        sys.stderr.write(f"[splice-bench] {label}: f{E}..f{X} ({X - E}f) N={a.n}\n")
        r = bench_visit(a.m64, a.rom, E, X, label, opt, v)
        sys.stderr.write(f"[splice-bench] {label}: T0={r['tiers']['T0']['pass']}/{r['n']} "
                         f"T0+T1={r['tiers']['T0+T1']['pass']}/{r['n']} grade={r['grade']} ({r['elapsed_s']}s)\n")
        results.append(r)
    card = {"schema": SCHEMA, "m64": os.path.abspath(a.m64), "rom": a.rom, "n": a.n, "seed": a.seed,
            "dgts": dgts, "entry_modes": a.entry_modes, "t1_hops": a.t1_hops,
            "thresholds": {"SOLVED-0F": ">=90% T0+T1(+T2)", "SOLVED-SEARCH": ">=80% T3, median<=+5f",
                           "PARTIAL": ">=25%", "UNSOLVED": "<25%"},
            "visits": results, "elapsed_s": round(time.time() - t0, 2),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fp:
            json.dump(card, fp, indent=1)
    txt = format_table(card)
    if a.md:
        os.makedirs(os.path.dirname(os.path.abspath(a.md)), exist_ok=True)
        with open(a.md, "w") as fp:
            fp.write(txt + "\n")
    print(json.dumps(card, indent=1) if a.json else txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
