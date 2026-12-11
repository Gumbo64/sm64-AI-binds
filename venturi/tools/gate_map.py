#!/usr/bin/env python3
"""`venturi_cli.py gate-map` — end-to-end downstream gate map for a stranded prefix (v115 propagation toolkit).

Given a Frame-0 verified prefix `.m64` and a reference (master) `.m64`:

  1. Finds the seam: the prefix's last castle-landing visit boundary, matched to the ref boundary with the
     same star count / save bits. `D = cur_f - ref_f`, entry RNG gap `dc` in LFSR calls (mod 65,114).
  2. Replays the splice (prefix[:cur_f] + ref[ref_f:]) and tracks every downstream visit until the first
     actual failure (`actual` column: entry RNG/`dc`, gt%64, pass/fail).
  3. Replays the ref ONCE and, at every downstream visit's hub-frame entry (castle landing BEFORE the
     painting, never area-1 post-load), pokes `gGlobalTimer += D` at the ref seed (phase probe), sweeps
     `gt` offsets for phase-failing visits (`--gt-sweep`, default -32..31) and runs a `--seeds N` poke
     census at `dgt = D` for pass density. Gate classes (REPORT_fable_propagation_review_v114 §2.4):
        clear | gt_window | envfx_phase | rng_set | rng_rare (0/N, N < 8192) | rng_needle (0/N, N >= 8192)
  4. Prints a modular phase plan: pure-gt pads (+k at act-select/pause) and same-course reorder sets
     (e.g. SL non-100c stars pulled before SL:100c) that satisfy every phase gate, with the door-RNG gap
     estimated from measured ref leg burns.

Diagnostic only — never writes a movie, never edits RAM in a result. All pokes are on throwaway replays.
"""

from __future__ import annotations

import argparse
import ctypes
import itertools
import json
import multiprocessing as mp
import os
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _d in (THIS_DIR, os.path.join(THIS_DIR, "jp_port"), os.path.join(THIS_DIR, "gpu_matrix")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

RNG_CYCLE_LEN = 65114
NEEDLE_MIN_SEEDS = 8192
HUB_LEVELS = {6, 16, 26}

COURSE_NAMES = {
    9: "BoB", 24: "WF", 12: "JRB", 5: "CCM", 4: "BBH", 7: "HMC", 22: "LLL", 8: "SSL", 23: "DDD", 10: "SL",
    11: "WDW", 36: "TTM", 13: "THI", 14: "TTC", 15: "RR", 17: "BitDW", 19: "BitFS", 21: "BitS", 27: "PSS",
    28: "CotMC", 29: "TotWC", 18: "VCutM", 31: "WMotR", 20: "SA", 30: "B1", 33: "B2", 34: "B3",
}

# Measured phase gates (REPORT_fable_propagation_review_v114 §1.1/§2.1). Used by the plan when a visit was
# not swept live; live sweeps override. `allowed` = residues r of D (mod M) that pass.
KNOWN_PHASE_GATES: Dict[str, List[Dict[str, Any]]] = {
    "us": [
        {"course": "LLL", "kind": "envfx_phase", "mod": 8, "allowed": [0], "src": "R v104"},
        {"course": "SSL", "kind": "gt_window", "mod": 32, "allowed": list(range(-4, 16)), "src": "R v105/v106"},
        {"course": "SL", "kind": "envfx_phase", "mod": 64, "allowed": [0], "src": "R v108/v113", "reorder": True},
        {"course": "TTC", "kind": "envfx_phase", "mod": 4, "allowed": [0], "src": "R v89"},
    ],
    "jp": [
        {"course": "LLL", "kind": "envfx_phase", "mod": 8, "allowed": [0], "src": "R v104"},
        {"course": "SL", "kind": "envfx_phase", "mod": 64, "allowed": [0], "src": "R v110", "reorder": True},
        {"course": "TTC", "kind": "envfx_phase", "mod": 4, "allowed": [0], "src": "R v89"},
        {"course": "THI", "kind": "envfx_phase", "mod": 4, "allowed": [0], "src": "R v114 (absorbable)"},
    ],
}


# ---------------------------------------------------------------------------
# Pure logic (unit-tested)
# ---------------------------------------------------------------------------

_RNG_INDEX: Optional[Dict[int, int]] = None


def rng_index() -> Dict[int, int]:
    global _RNG_INDEX
    if _RNG_INDEX is None:
        import midlevel_0f as m0
        _RNG_INDEX = m0.build_rng_index()
    return _RNG_INDEX


def call_gap(cur_rng: int, ref_rng: int) -> Optional[int]:
    """Signed LFSR call gap `cur - ref` in (-32557, +32557]; None if a seed is off-cycle."""
    idx = rng_index()
    if cur_rng not in idx or ref_rng not in idx:
        return None
    d = (idx[cur_rng] - idx[ref_rng]) % RNG_CYCLE_LEN
    return d - RNG_CYCLE_LEN if d > RNG_CYCLE_LEN // 2 else d


def signed_mod(x: int, m: int) -> int:
    r = x % m
    return r - m if r > m // 2 else r


def classify_phase(pass_by_off: Dict[int, bool]) -> Dict[str, Any]:
    """Classify a gt-offset sweep `{dgt: passed}` (ref seed) into clear / envfx_phase / gt_window.

    Returns {kind, mod, allowed (sorted residues of dgt mod `mod`, in signed form), passing}.
    Finds the smallest modulus M in {2,4,...,64} consistent with the sweep (periodic pass pattern).
    """
    offs = sorted(pass_by_off)
    passing = [d for d in offs if pass_by_off[d]]
    if not offs:
        return {"kind": "unknown", "mod": None, "allowed": [], "passing": []}
    if len(passing) == len(offs):
        return {"kind": "clear", "mod": 1, "allowed": [0], "passing": passing}
    if not passing:
        return {"kind": "gt_dead", "mod": None, "allowed": [], "passing": []}
    span = offs[-1] - offs[0] + 1
    for m in (2, 4, 8, 16, 32, 64):
        if m > span:
            break
        ok = True
        res: Dict[int, bool] = {}
        for d in offs:
            r = d % m
            if r in res and res[r] != pass_by_off[d]:
                ok = False
                break
            res[r] = pass_by_off[d]
        if ok:
            allowed = sorted(signed_mod(r, m) for r, v in res.items() if v)
            kind = "envfx_phase" if len(allowed) == 1 else "gt_window"
            # A modulus is only *proven* periodic if the sweep covers >= 2 full periods.
            return {"kind": kind, "mod": m, "allowed": allowed, "passing": passing,
                    "periodic_verified": span >= 2 * m}
    return {"kind": "gt_window", "mod": None, "allowed": passing, "passing": passing}


def classify_gate(phase_pass_at_d: Optional[bool], phase: Optional[Dict[str, Any]],
                  census_pass: Optional[int], census_n: Optional[int], actual_dc: Optional[int] = None,
                  set_threshold: float = 0.5) -> str:
    """Final gate class (§2.4 vocabulary): phase failures win; otherwise RNG density decides."""
    if phase_pass_at_d is False and phase is not None and phase.get("kind") in ("envfx_phase", "gt_window"):
        return phase["kind"]
    if phase_pass_at_d is False:
        return "gt_window"
    if census_n:
        p = (census_pass or 0) / census_n
        if census_pass == 0:
            # 0/N only proves p < 1/N: a 0.44% set (TTM:100c) reads 0/64. Call it a needle only when the
            # census is wide enough to separate the two (REPORT v114 §2.4: needle p = 1/65,114).
            return "rng_needle" if census_n >= NEEDLE_MIN_SEEDS else "rng_rare"
        if p < set_threshold:
            return "rng_set"
    return "clear"


def residue_ok(D: int, gate: Dict[str, Any]) -> bool:
    m = int(gate["mod"])
    return signed_mod(D, m) in {signed_mod(a, m) for a in gate["allowed"]}


def min_pad(D: int, gate: Dict[str, Any], max_pad: int = 64) -> Optional[int]:
    """Smallest k >= 0 such that D + k satisfies the gate (pads only ADD frames)."""
    for k in range(0, max_pad + 1):
        if residue_ok(D + k, gate):
            return k
    return None


def reorder_sets(loop_lens: Dict[str, int], burns: Dict[str, int], D: int, mod: int,
                 max_set: int = 6) -> List[Dict[str, Any]]:
    """Same-course legs pulled BEFORE a phase-gated visit shift its entry by sum(loop_len).

    A set S satisfies the gate iff D + sum(loop_len[S]) == 0 (mod M). Door-RNG gap = sum(burns[S])
    reduced to the nearest multiple of 65,114 (signed)."""
    out = []
    names = sorted(loop_lens)
    for r in range(1, min(max_set, len(names)) + 1):
        for S in itertools.combinations(names, r):
            tot = sum(loop_lens[s] for s in S)
            if (D + tot) % mod != 0:
                continue
            burn = sum(burns.get(s, 0) for s in S)
            gap = signed_mod(burn, RNG_CYCLE_LEN)
            out.append({"set": list(S), "frames_shift": tot, "burn": burn, "door_rng_gap": gap})
    out.sort(key=lambda o: (abs(o["door_rng_gap"]), len(o["set"])))
    return out


def modular_plan(D: int, gates: Sequence[Dict[str, Any]], max_pad: int = 64) -> Dict[str, Any]:
    """Walk phase gates in visit order; pad (pure-gt, +k) before each one that fails at the running D.

    Each gate: {visit, course, kind, mod, allowed, [reorder_options]}. A gate with reorder options that
    pass at the running D is satisfied by reorder (0 pad, RNG gap reported) when it is cheaper.
    """
    steps = []
    cur = D
    total_pad = 0
    for g in gates:
        if g.get("mod") in (None, 1):
            continue
        ok = residue_ok(cur, g)
        step = {"visit": str(g.get("visit") or "?") + (f"+{len(g['also'])}" if g.get("also") else ""),
                "course": g.get("course"), "kind": g["kind"], "mod": g["mod"],
                "allowed": g["allowed"], "D_in": cur, "ok": ok, "pad": 0}
        if not ok:
            k = min_pad(cur, g, max_pad)
            ro = [o for o in g.get("reorder_options", []) if (cur + o["frames_shift"]) % g["mod"] == 0]
            step["reorder"] = ro[:4]
            if k is None:
                step["pad"] = None
                step["note"] = "no pad <= max_pad satisfies gate"
            else:
                step["pad"] = k
                cur += k
                total_pad += k
        step["D_out"] = cur
        steps.append(step)
    return {"D_start": D, "D_end": cur, "total_pad": total_pad, "steps": steps,
            "net_save": -cur if cur < 0 else 0}


# ---------------------------------------------------------------------------
# Replay helpers
# ---------------------------------------------------------------------------

def _visit_bounds(rom: str, pads: Sequence[Any], stop_at: Optional[int] = None) -> List[Dict[str, Any]]:
    """All castle-landing visit boundaries (same rule as seed_census.resolve_visit / segment_db)."""
    import seed_census as sc
    g, s = sc._new_game(rom)
    b0 = sc._boundary(0, s)
    b0["pos"] = tuple(s.pos)
    bounds = [b0]
    prev_lv = s.level
    cur_course = cur_entry = None
    last = (s.stars, b0["sf"], b0["cs"])
    n = len(pads) if stop_at is None else min(stop_at, len(pads))
    for f in range(n):
        g.step_game(pads[f])
        lv = s.level
        if lv not in HUB_LEVELS and lv != 1:
            if prev_lv in HUB_LEVELS or cur_course is None:
                cur_course, cur_entry = lv, f + 1
        elif lv in HUB_LEVELS and prev_lv not in HUB_LEVELS and prev_lv != 1:
            sf, cs = sc._save_bits(s)
            if (s.stars, sf, cs) != last:
                b = sc._boundary(f + 1, s, cur_course, cur_entry)
                b["pos"] = tuple(s.pos)
                bounds.append(b)
                last = (s.stars, sf, cs)
                cur_course = cur_entry = None
        prev_lv = lv
    return bounds


def find_seam(pre_bounds: Sequence[Dict[str, Any]], ref_bounds: Sequence[Dict[str, Any]]) -> Tuple[int, int]:
    """Latest prefix boundary whose (stars, course_stars) matches a ref boundary -> (pre_idx, ref_idx)."""
    ref_key = {}
    for j, b in enumerate(ref_bounds):
        ref_key.setdefault((b["stars"], b["cs"]), j)
    for i in range(len(pre_bounds) - 1, 0, -1):
        b = pre_bounds[i]
        j = ref_key.get((b["stars"], b["cs"]))
        if j is not None:
            return i, j
    # fall back: star count only
    ref_stars = {}
    for j, b in enumerate(ref_bounds):
        ref_stars.setdefault(b["stars"], j)
    for i in range(len(pre_bounds) - 1, 0, -1):
        j = ref_stars.get(pre_bounds[i]["stars"])
        if j is not None:
            return i, j
    raise ValueError("no prefix visit boundary matches any reference boundary")


def _course_of(b: Dict[str, Any]) -> str:
    lv = b.get("course_visited")
    return COURSE_NAMES.get(lv, f"L{lv}") if lv else "-"


def track_splice(rom: str, splice_pads: Sequence[Any], ref_bounds: Sequence[Dict[str, Any]], ref_j: int,
                 D: int, slack: int = 400) -> Dict[str, Any]:
    """Replay the splice; for each downstream ref visit, compare the splice boundary with the ref's."""
    import seed_census as sc
    g, s = sc._new_game(rom)
    cur_f = ref_bounds[ref_j]["frame"] + D
    rows: List[Dict[str, Any]] = []
    for f in range(cur_f):
        g.step_game(splice_pads[f])
    k = ref_j  # next ref boundary to match = k + 1
    entry = {"frame": cur_f, "rng": int(s.rng), "gt": int(s.gt), "cf": int(s.camera_selection_flags)}
    prev_lv = s.level
    cur_course = None
    sf0, cs0 = sc._save_bits(s)
    last = (s.stars, sf0, cs0)
    first_fail = None
    f = cur_f
    while k + 1 < len(ref_bounds) and f < len(splice_pads):
        rb_in, rb_out = ref_bounds[k], ref_bounds[k + 1]
        deadline = rb_out["frame"] + D + slack
        got = None
        while f < min(deadline, len(splice_pads)):
            g.step_game(splice_pads[f])
            f += 1
            lv = s.level
            if lv not in HUB_LEVELS and lv != 1 and (prev_lv in HUB_LEVELS or cur_course is None):
                cur_course = lv
            elif lv in HUB_LEVELS and prev_lv not in HUB_LEVELS and prev_lv != 1:
                sf, cs = sc._save_bits(s)
                if (s.stars, sf, cs) != last:
                    last = (s.stars, sf, cs)
                    got = {"frame": f, "stars": int(s.stars), "sf": sf, "cs": cs, "rng": int(s.rng),
                           "gt": int(s.gt), "cf": int(s.camera_selection_flags), "course": cur_course}
                    cur_course = None
                    prev_lv = lv
                    break
            prev_lv = lv
        dc = call_gap(entry["rng"], rb_in["rng"])
        row = {"visit": f"V{k:03d}", "course": _course_of(rb_out), "ref_entry_f": rb_in["frame"],
               "entry_f": entry["frame"], "D": entry["frame"] - rb_in["frame"],
               "cur_rng": entry["rng"], "ref_rng": rb_in["rng"], "dc": dc,
               "gt_mod64": entry["gt"] % 64, "ref_gt_mod64": rb_in["gt"] % 64,
               "cf": entry["cf"], "ref_cf": rb_in["cf"]}
        ok = got is not None and got["stars"] == rb_out["stars"] and got["cs"] == rb_out["cs"]
        row["pass"] = bool(ok)
        if got is not None:
            row["exit_f"] = got["frame"]
            row["exit_D"] = got["frame"] - rb_out["frame"]
            row["exit_dc"] = call_gap(got["rng"], rb_out["rng"])
        rows.append(row)
        if not ok:
            first_fail = row
            break
        entry = got
        k += 1
    return {"rows": rows, "first_fail": first_fail}


def _visit_payload(g, s, pads, E: int, X: int) -> Dict[str, Any]:
    """seed_census._ref_traj equivalent from the CURRENT live state at frame E (no prefix re-replay)."""
    import seed_census as sc
    save_snap, load_snap = sc._snap_api()
    snap = save_snap(g)
    rng0, gt0, cf0 = int(s.rng), int(s.gt), int(s.camera_selection_flags)
    entry_zone = (int(s.level), int(s.area), int(s.stars))
    tr, zones = [], []
    course_level = course_entry_f = entry_mode = course_entry_rng = None
    for f in range(E, X):
        g.step_game(pads[f])
        tr.append((s.pos, s.action, s.coins, s.stars))
        zones.append((s.level, s.area))
        if course_level is None and sc.is_course_level(int(s.level)):
            course_level, course_entry_f, entry_mode = int(s.level), f + 1, sc.entry_mode_of(s)
            course_entry_rng = int(s.rng)
    ez = zones[-1]
    arr = E + 1
    for i in range(len(zones) - 1, -1, -1):
        if zones[i] != ez:
            arr = E + i + 2
            break
    sf, cs = sc._save_bits(s)
    ref = {"stars": int(s.stars), "save_flags": sf, "course_stars": cs, "coins": int(s.coins),
           "exit_level": ez[0], "exit_area": ez[1], "exit_frame": arr, "exit_rng": int(s.rng),
           "exit_gt": int(s.gt), "exit_cf": int(s.camera_selection_flags),
           "course_level": course_level, "course_entry_f": course_entry_f, "course_entry_rng": course_entry_rng,
           "entry_mode": entry_mode if entry_mode is not None else 0}
    return {"snap": snap, "rng0": rng0, "gt0": gt0, "cf0": cf0, "entry_zone": entry_zone, "tr": tr,
            "ref": ref, "E": E, "X": X, "tol": 0, "abort_coins": 0, "abort_frames": 0}


def _run_jobs(rom: str, ref_m64: str, payload: Dict[str, Any], jobs: List[Tuple[int, int]], workers: int,
              g=None, s=None, pads=None) -> List[Dict[str, Any]]:
    import seed_census as sc
    if workers <= 1 or len(jobs) < 8:
        sc._G.clear()
        sc._G.update(payload)
        sc._G.update(g=g, s=s, pads=pads)
        return [sc.run_one(j) for j in jobs]
    ctx = mp.get_context("forkserver")
    with ctx.Pool(workers, initializer=sc._init_from_payload, initargs=(rom, ref_m64, payload)) as pool:
        return list(pool.imap_unordered(sc.run_one, jobs, chunksize=max(1, len(jobs) // (workers * 4))))


def parse_sweep(spec: str) -> List[int]:
    s = spec.strip().lower()
    if s in ("", "none", "off"):
        return []
    if s == "all64":
        return list(range(-32, 32))
    if ":" in s:
        a, b = s.split(":")[:2]
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",") if x.strip()]


def probe_downstream(rom: str, ref_m64: str, ref_pads, ref_bounds, ref_j: int, D: int, seeds: Sequence[int],
                     sweep: Sequence[int], census_mode: str, workers: int, max_visits: Optional[int],
                     courses: Optional[set], log=print) -> List[Dict[str, Any]]:
    """ONE ref replay; at each downstream visit hub entry: phase probe @D, gt sweep if gated, seed census."""
    import seed_census as sc
    save_snap, load_snap = sc._snap_api()
    g, s = sc._new_game(rom)
    E0 = ref_bounds[ref_j]["frame"]
    for f in range(E0):
        g.step_game(ref_pads[f])
    out = []
    last = len(ref_bounds) - 1
    if max_visits:
        last = min(last, ref_j + max_visits)
    for k in range(ref_j, last):
        E, X = ref_bounds[k]["frame"], ref_bounds[k + 1]["frame"]
        course = _course_of(ref_bounds[k + 1])
        t0 = time.time()
        payload = _visit_payload(g, s, ref_pads, E, X)
        snap_x = save_snap(g)
        burn = call_gap(int(s.rng), payload["rng0"])
        idx = rng_index()
        burn_abs = ((idx.get(int(s.rng), 0) - idx.get(payload["rng0"], 0)) % RNG_CYCLE_LEN)
        row = {"visit": f"V{k:03d}", "course": course, "E": E, "X": X, "len": X - E,
               "ref_rng": payload["rng0"], "ref_gt_mod64": payload["gt0"] % 64, "burn": burn_abs}
        do = courses is None or course in courses
        if do:
            rref = payload["rng0"]
            base = _run_jobs(rom, ref_m64, payload, [(rref, 0), (rref, D)], 1, g, s, ref_pads)
            row["sanity_pass_d0"] = base[0]["pass"]
            row["phase_pass_at_D"] = base[1]["pass"]
            row["phase_fdiv"] = base[1]["fdiv"]
            phase = None
            if not base[1]["pass"] and sweep:
                offs = sorted(set(sweep) | {0, D})
                rows = _run_jobs(rom, ref_m64, payload, [(rref, d) for d in offs], workers, g, s, ref_pads)
                pmap = {r["dgt"]: bool(r["pass"]) for r in rows}
                phase = classify_phase(pmap)
                row["phase"] = phase
            census_pass = census_n = None
            want_census = census_mode == "all" or (census_mode == "gated" and not base[1]["pass"])
            if want_census and seeds:
                rows = _run_jobs(rom, ref_m64, payload, [(sd, D) for sd in seeds], workers, g, s, ref_pads)
                census_n = len(rows)
                census_pass = sum(1 for r in rows if r["pass"])
                fails = [r for r in rows if not r["pass"] and r["fdiv"] is not None]
                if fails:
                    from collections import Counter
                    fd, cnt = Counter(r["fdiv"] for r in fails).most_common(1)[0]
                    row["first_div"] = {"frame": fd, "rel": fd - E, "count": cnt,
                                        "kind": next(r["div_kind"] for r in fails if r["fdiv"] == fd)}
                row["census"] = {"n": census_n, "pass": census_pass,
                                 "density": round(census_pass / max(1, census_n), 4)}
            row["class"] = classify_gate(row["phase_pass_at_D"], phase, census_pass, census_n)
        load_snap(g, snap_x)
        row["probe_s"] = round(time.time() - t0, 1)
        out.append(row)
        log(f"  [probe] {row['visit']} {course:6s} len={X - E:5d} "
            f"phase@D={row.get('phase_pass_at_D', '-')} class={row.get('class', '-')} {row['probe_s']}s")
    return out


def build_plan(rom: str, D: int, probes: Sequence[Dict[str, Any]], ref_bounds, ref_j: int,
               max_pad: int = 64, first_fail_visit: Optional[str] = None) -> Dict[str, Any]:
    """Phase gates (measured first, else KNOWN_PHASE_GATES for the first visit of that course) + reorders."""
    gates: List[Dict[str, Any]] = []
    measured_courses = set()
    for p in probes:
        ph = p.get("phase")
        if ph and ph.get("kind") in ("envfx_phase", "gt_window") and ph.get("mod"):
            gates.append({"visit": p["visit"], "course": p["course"], "kind": ph["kind"], "mod": ph["mod"],
                          "allowed": ph["allowed"], "src": "measured", "k": int(p["visit"][1:])})
            measured_courses.add(p["course"])
    probed = {p["course"] for p in probes if "phase_pass_at_D" in p}
    seen = set()
    for k in range(ref_j, len(ref_bounds) - 1):
        c = _course_of(ref_bounds[k + 1])
        for kg in KNOWN_PHASE_GATES.get(rom, []):
            if kg["course"] != c or c in measured_courses or c in seen:
                continue
            if c in probed and not any(p["course"] == c and p.get("phase_pass_at_D") is False for p in probes):
                continue  # probed live and phase-clear at D
            seen.add(c)
            gates.append({**kg, "visit": f"V{k:03d}", "src": kg["src"], "k": k})
    gates.sort(key=lambda g: g["k"])
    # consecutive visits of the same course with the same gate collapse into one plan step
    merged: List[Dict[str, Any]] = []
    for g_ in gates:
        if merged and merged[-1]["course"] == g_["course"] and merged[-1]["mod"] == g_["mod"] \
                and merged[-1]["allowed"] == g_["allowed"]:
            merged[-1].setdefault("also", []).append(g_["visit"])
            continue
        merged.append(g_)
    gates = merged
    # reorder options: same-course contiguous legs after the gated visit
    burns = {p["visit"]: p["burn"] for p in probes}
    for gt_ in gates:
        k = gt_["k"]
        c = gt_["course"]
        legs, lburn = {}, {}
        j = k + 1
        while j + 1 < len(ref_bounds) and _course_of(ref_bounds[j + 1]) == c:
            name = f"V{j:03d}"
            legs[name] = ref_bounds[j + 1]["frame"] - ref_bounds[j]["frame"]
            if name in burns:
                lburn[name] = burns[name]
            j += 1
        if legs and gt_.get("kind") == "envfx_phase":
            gt_["legs"] = legs
            gt_["reorder_options"] = _all_sets(legs, lburn, gt_["mod"])
    plan = modular_plan(D, gates, max_pad=max_pad)
    plan["gates"] = [{k2: v for k2, v in g.items() if k2 != "reorder_options"} for g in gates]
    if gates and (first_fail_visit is None or gates[0]["visit"] == first_fail_visit):
        # The first gate is often a movement/route gate the prefix author still has to solve natively
        # (e.g. US HMC 46*): show the chain that remains if it is cleared at the running D.
        alt = modular_plan(D, gates[1:], max_pad=max_pad)
        alt["assumes_solved"] = f"{gates[0]['visit']} {gates[0]['course']}"
        plan["if_first_gate_solved"] = alt
    return plan


def _all_sets(legs: Dict[str, int], burns: Dict[str, int], mod: int, max_set: int = 6) -> List[Dict[str, Any]]:
    out = []
    names = sorted(legs)
    for r in range(1, min(max_set, len(names)) + 1):
        for S in itertools.combinations(names, r):
            tot = sum(legs[s] for s in S)
            burn = sum(burns.get(s, 0) for s in S)
            out.append({"set": list(S), "frames_shift": tot, "realizes_D": signed_mod(-tot, mod),
                        "burn": burn if len(burns) >= len(S) and all(s in burns for s in S) else None,
                        "door_rng_gap": signed_mod(burn, RNG_CYCLE_LEN) if all(s in burns for s in S) else None})
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def run_gate_map(args: argparse.Namespace, log=print) -> Dict[str, Any]:
    import seed_census as sc
    jc = sc._jc()
    t0 = time.time()
    _, pre_pads = jc.load_m64(os.path.abspath(args.prefix))
    _, ref_pads = jc.load_m64(os.path.abspath(args.ref))
    log(f"[gate-map] boundaries: prefix ({len(pre_pads)}f) ...")
    pre_b = _visit_bounds(args.rom, pre_pads)
    log(f"[gate-map] boundaries: ref ({len(ref_pads)}f) ...")
    ref_b = _visit_bounds(args.rom, ref_pads)
    i, j = find_seam(pre_b, ref_b)
    pb, rb = pre_b[i], ref_b[j]
    D = pb["frame"] - rb["frame"]
    tail = [{"visit": f"V{q:03d}", "frame": b["frame"], "stars": b["stars"], "course": _course_of(b)}
            for q, b in enumerate(pre_b) if q > i]
    seam = {"prefix_tail_unmatched": tail, "prefix_len": len(pre_pads), "prefix_visit": f"V{i:03d}", "ref_visit": f"V{j:03d}", "cur_f": pb["frame"], "ref_f": rb["frame"],
            "D": D, "stars": pb["stars"], "cur_rng": pb["rng"], "ref_rng": rb["rng"],
            "dc": call_gap(pb["rng"], rb["rng"]), "gt_mod64": pb["gt"] % 64, "ref_gt_mod64": rb["gt"] % 64,
            "cf": pb["cf"], "ref_cf": rb["cf"], "rng_neutral": pb["rng"] == rb["rng"],
            "pos_dist": round(sum((a - b) ** 2 for a, b in zip(pb["pos"], rb["pos"])) ** 0.5, 3)}
    # upstream history: where did the prefix's D / dc come from?
    hist = []
    rkey = {(b["stars"], b["cs"]): b for b in ref_b}
    for b in pre_b[1:i + 1]:
        r = rkey.get((b["stars"], b["cs"]))
        if r is None:
            continue
        hist.append({"stars": b["stars"], "course": _course_of(b), "D": b["frame"] - r["frame"],
                     "dc": call_gap(b["rng"], r["rng"])})
    # collapse to changes only
    upstream = []
    for h in hist:
        if not upstream or (h["D"], h["dc"]) != (upstream[-1]["D"], upstream[-1]["dc"]):
            upstream.append(h)
    log(f"[gate-map] seam {seam['prefix_visit']}@{seam['cur_f']} ~ ref {seam['ref_visit']}@{seam['ref_f']} "
        f"D={D} dc={seam['dc']} ({seam['stars']}*)")
    splice = list(pre_pads[:pb["frame"]]) + list(ref_pads[rb["frame"]:])
    log("[gate-map] tracking splice ...")
    actual = track_splice(args.rom, splice, ref_b, j, D)
    courses = set(c.strip() for c in args.courses.split(",")) if args.courses else None
    seeds = sc.parse_seeds(str(args.seeds)) if int(args.seeds or 0) > 0 or str(args.seeds) == "all" else []
    log("[gate-map] probing downstream visits (hub-frame pokes on ref) ...")
    probes = probe_downstream(args.rom, os.path.abspath(args.ref), ref_pads, ref_b, j, D, seeds,
                              parse_sweep(args.gt_sweep), args.census, int(args.workers), args.max_visits,
                              courses, log=log)
    ff = actual.get("first_fail")
    plan = build_plan(args.rom, D, probes, ref_b, j, max_pad=int(args.max_pad),
                      first_fail_visit=ff["visit"] if ff else None)
    res = {"schema": "venturi_gate_map_v1", "rom": args.rom, "prefix": os.path.abspath(args.prefix),
           "ref": os.path.abspath(args.ref), "seam": seam, "upstream": upstream, "actual": actual,
           "probes": probes, "plan": plan, "elapsed_s": round(time.time() - t0, 1),
           "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    return res


def format_report(res: Dict[str, Any]) -> str:
    L = []
    s = res["seam"]
    L.append(f"GATE-MAP ({res['rom'].upper()}) {os.path.basename(res['prefix'])} vs {os.path.basename(res['ref'])}")
    L.append(f"  seam: prefix {s['prefix_visit']}@f{s['cur_f']} == ref {s['ref_visit']}@f{s['ref_f']}  "
             f"{s['stars']}*  D={s['D']:+d}  rng 0x{s['cur_rng']:04x} vs 0x{s['ref_rng']:04x} dc={s['dc']}  "
             f"gt%64 {s['gt_mod64']}/{s['ref_gt_mod64']}  cf 0x{s['cf']:x}/0x{s['ref_cf']:x}  "
             f"exit-RNG-neutral={'YES' if s['rng_neutral'] else 'NO'}")
    if s.get("prefix_tail_unmatched"):
        L.append("  NOTE: prefix boundaries past the seam do not match ref save bits (spliced at last common one): "
                 + ", ".join(f"{t['visit']} {t['course']} {t['stars']}*@f{t['frame']}" for t in s["prefix_tail_unmatched"]))
    if res.get("upstream"):
        L.append("  upstream (D, dc) changes: " + "  ".join(
            f"{u['stars']}*{u['course']}:D{u['D']:+d}/dc{u['dc']}" for u in res["upstream"]))
    L.append("  ACTUAL splice (prefix + verbatim ref tail):")
    for r in res["actual"]["rows"]:
        L.append(f"    {r['visit']} {r['course']:6s} D={r['D']:+d} rng 0x{r['cur_rng']:04x}/0x{r['ref_rng']:04x} "
                 f"dc={r['dc']} gt%64 {r['gt_mod64']}/{r['ref_gt_mod64']} -> {'PASS' if r['pass'] else 'FAIL'}")
    ff = res["actual"]["first_fail"]
    L.append(f"    first actual gate: {ff['visit']} {ff['course']}" if ff else "    no actual failure (reaches ref end)")
    L.append("  DOWNSTREAM hub-frame probes (ref seed, gt+D; census @D):")
    L.append(f"    {'visit':6s} {'course':6s} {'len':>5s} {'burn':>6s} {'@D':>4s} {'class':12s} {'mod/allowed':18s} "
             f"{'density':>9s} first_div")
    for p in res["probes"]:
        if "class" not in p:
            continue
        ph = p.get("phase") or {}
        ma = (f"{ph.get('mod')}/{ph.get('allowed')}" + ("" if ph.get("periodic_verified", True) else "?")) if ph else "-"
        cen = p.get("census")
        dens = f"{cen['pass']}/{cen['n']}" if cen else "-"
        fd = p.get("first_div")
        fds = f"+{fd['rel']}f {fd['kind']}" if fd else "-"
        flag = "ok" if p["phase_pass_at_D"] else "FAIL"
        L.append(f"    {p['visit']:6s} {p['course']:6s} {p['len']:5d} {p['burn']:6d} {flag:>4s} {p['class']:12s} "
                 f"{ma[:18]:18s} {dens:>9s} {fds}")
    pl = res["plan"]
    L.extend(_format_plan(pl, "MODULAR PHASE PLAN"))
    alt = pl.get("if_first_gate_solved")
    if alt:
        L.extend(_format_plan(alt, f"PLAN IF {alt['assumes_solved']} IS SOLVED NATIVELY at D={alt['D_start']:+d}"))
    for g in pl.get("gates", []):
        if g.get("legs"):
            L.append(f"    {g['course']} reorder legs after {g['visit']}: " +
                     ", ".join(f"{k}={v}f" for k, v in g["legs"].items()))
    L.append("  ('?' after mod/allowed = period not proven by the sweep span; widen --gt-sweep to confirm)")
    L.append(f"  elapsed {res['elapsed_s']}s")
    return "\n".join(L)


def _format_plan(pl: Dict[str, Any], title: str) -> List[str]:
    L = [f"  {title} (start D={pl['D_start']:+d}):"]
    for st in pl["steps"]:
        al = st["allowed"]
        al_s = f"[{min(al)},{max(al)}]" if len(al) > 3 else str(al)
        line = (f"    {st['visit']} {st['course']:5s} {st['kind']:11s} mod {st['mod']:<3d} allowed {al_s:12s} "
                f"D_in={st['D_in']:+d} -> {'OK' if st['ok'] else ('pad +%s' % st['pad'])} (D_out={st['D_out']:+d})")
        L.append(line)
        for o in (st.get("reorder") or [])[:3]:
            L.append(f"        or reorder {'+'.join(o['set'])} before it (shift {o['frames_shift']}f, "
                     f"door RNG gap {o['door_rng_gap']})")
    L.append(f"    => pads total {pl['total_pad']}f, final D={pl['D_end']:+d} "
             f"({'net save %df' % -pl['D_end'] if pl['D_end'] < 0 else 'NO net save'})")
    return L


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="venturi_cli.py gate-map", description=__doc__.split("\n\n")[0])
    p.add_argument("prefix", help="Frame-0 verified prefix .m64 (stranded save)")
    p.add_argument("--ref", required=True, help="Reference (master) .m64")
    p.add_argument("--rom", choices=("jp", "us"), required=True)
    p.add_argument("--seeds", default="32", help="Poke-census seeds per gated visit (N, 'all', or 0 to skip)")
    p.add_argument("--census", choices=("gated", "all", "none"), default="gated",
                   help="Which downstream visits get the seed census (default: gated = phase-failing only)")
    p.add_argument("--gt-sweep", default="-32:31", help="gt offsets swept on phase-failing visits ('all64', 'a:b', list, 'none')")
    p.add_argument("--courses", default=None, help="Only probe these courses (comma list, e.g. LLL,SSL,SL,TTC)")
    p.add_argument("--max-visits", type=int, default=None, help="Probe at most N downstream visits")
    p.add_argument("--max-pad", type=int, default=64)
    p.add_argument("--workers", type=int, default=2, help="Pool workers for sweeps/census (default 2)")
    p.add_argument("--json", action="store_true", help="Print JSON instead of the text report")
    p.add_argument("--out", help="Write the full JSON result to FILE")
    p.add_argument("--quiet", action="store_true")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if str(args.seeds) != "all" and int(args.seeds) <= 0:
        args.census = "none"
    log = (lambda *a, **k: None) if args.quiet else (lambda *a, **k: print(*a, file=sys.stderr, flush=True))
    res = run_gate_map(args, log=log)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as f:
            json.dump(res, f, indent=1, default=str)
    print(json.dumps(res, indent=1, default=str) if args.json else format_report(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
