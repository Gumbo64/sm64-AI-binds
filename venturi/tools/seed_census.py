#!/usr/bin/env python3
"""Seed-wide divergence census (`venturi_cli.py seed-census`).

DIAGNOSTIC + DAG-INDEXING ONLY (never a result, never a searcher): savestate the
movie at a window entry frame, poke `gRandomSeed16` (and optionally
`gGlobalTimer += dgt`), replay the movie's OWN inputs unchanged up to the window
exit, and report which entry seeds still reproduce the reference outcome.

Frame convention: frame F = state after F inputs (frame 0 = power-on), the same
as every other `venturi_cli.py` command.

Per (seed, dgt) job:
  * PASS  = same stars + same save bits (save_flags + course_stars) + same exit
            (level, area) as the reference at F_exit, and the exit zone was
            reached within `--exit-tol` frames of the reference arrival frame.
  * f_div = first frame where Mario pos differs > 0.1u, OR action, coins, or
            stars differ from the reference trajectory.
  * mode  = pass | missed_stars | missed_coins | wrong_exit | died_or_oob

Report: PASS X/N, gt-mod breakdown, Divergence-Point Pareto table (with the
nearest changed `gObjectPool` objects for the top-K divergence frames), passing
seeds + exit RNG/GT, and a `NEXT:` hint.  `--out` writes compact JSON;
`--ingest-dag` writes every passing `(rng_in, gt_mod64) -> (rng_out, gt_out)`
edge + the census summary into `runs/gpu_gates/dag_<rom>.sqlite`
(`replay_dag.py ingest-census`), reusing the visit's existing chunk (0 new
`.pack` bytes).

examples:
  venturi_cli.py seed-census MOVIE.m64 --rom jp --visit V082                # 512-seed triage
  venturi_cli.py seed-census MOVIE.m64 --rom jp --visit V082 --seeds all --gt-mods 0,-1 \\
      --out runs/census_v082.json --ingest-dag
  venturi_cli.py seed-census MOVIE.m64 --rom us --from 104008 --to 104668 --seeds 2048 --exit-tol 5
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import multiprocessing as mp
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(THIS_DIR)
for _d in (THIS_DIR, os.path.join(THIS_DIR, "jp_port"), os.path.join(THIS_DIR, "gpu_matrix")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

HUB_LEVELS = {6, 16, 26}
POS_EPS = 0.1
LEVEL_WDW = 11
LEVEL_TTC = 14
TTC_SPEED_NAMES = {0: "SLOW", 1: "FAST", 2: "RANDOM", 3: "STOPPED"}
# geo_wdw_set_initial_water_level (paintings.c): entry Y <= 1382.4 -> low (31), >= 1600 -> high (2703), else mid (1024).
WDW_TIER_LO, WDW_TIER_HI = 1382.4, 1600.0
WDW_TIER_NAMES = {0: "LOW", 1: "MID", 2: "HIGH"}
OBJ_RADIUS = 3000.0
FRAME_BYTES = 4
M64_HEADER = 0x400
# Mario actions that mean the run is lost (mirrors engine/src/search.rs death set).
DEATH_ACTS = {
    0x00020467,  # ACT_DEATH_EXIT_LAND
    0x300032C4,  # ACT_DROWNING
    0x300032C7,  # ACT_WATER_DEATH
    0x00021311,  # ACT_STANDING_DEATH
    0x00021312,  # ACT_QUICKSAND_DEATH
    0x00021313,  # ACT_ELECTROCUTION
    0x00021314,  # ACT_SUFFOCATION
    0x00021315,  # ACT_DEATH_ON_STOMACH
    0x00021316,  # ACT_DEATH_ON_BACK
    0x00021317,  # ACT_EATEN_BY_BUBBA
    0x00001928,  # ACT_DEATH_EXIT
    0x00001929,  # ACT_UNUSED_DEATH_EXIT
    0x0000192A,  # ACT_FALLING_DEATH_EXIT
    0x0000192C,  # ACT_SPECIAL_DEATH_EXIT
}


def _jc():
    import jp_core as jc  # noqa: WPS433 (lazy: keeps --help instant)
    return jc


def _snap_api():
    import port_cf0_lockstep as pcl
    return pcl._save_snap, pcl._load_snap


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def parse_seeds(spec: str) -> List[int]:
    s = str(spec).strip().lower()
    if s == "all":
        return list(range(65536))
    if s.startswith("list:"):
        return [int(x, 0) & 0xFFFF for x in s[5:].split(",") if x]
    if os.path.isfile(spec):
        return [int(x, 0) & 0xFFFF for x in open(spec).read().split()]
    n = int(s, 0)
    if n <= 0 or n > 65536:
        raise ValueError(f"--seeds must be 1..65536 or 'all', got {spec}")
    step = 65536 // n
    return [i * step for i in range(n)]


def parse_gt_mods(spec: str) -> List[int]:
    s = str(spec).strip().lower()
    if s == "all64":
        return list(range(64))
    if s.startswith("range:"):
        return list(range(*map(int, s[6:].split(":"))))
    return [int(x) for x in s.split(",") if x.strip() != ""]


def raw_window_bytes(m64: str, f0: int, f1: int) -> bytes:
    with open(m64, "rb") as fp:
        fp.seek(M64_HEADER + f0 * FRAME_BYTES)
        return fp.read((f1 - f0) * FRAME_BYTES)


def _new_game(rom: str):
    jc = _jc()
    from sm64_binds import SM64GameGenerator
    g = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM).create_game()
    return g, jc.FastState(g, jc.JP if rom == "jp" else jc.US)


def _poke(s, name: str, val: int, ctype) -> None:
    ctype.from_address(s.base + s.A[name]).value = val


def wdw_tier(y: float) -> int:
    """WDW water-level tier from gPaintingMarioYEntry: 0=LOW (<=1382.4), 1=MID, 2=HIGH (>=1600)."""
    if y <= WDW_TIER_LO:
        return 0
    return 2 if y >= WDW_TIER_HI else 1


def is_course_level(lv: int) -> bool:
    return lv not in HUB_LEVELS and lv != 1


def entry_mode_of(s, level: Optional[int] = None) -> int:
    """Course entry-map mode that is part of the seed key: L14 TTC -> gTTCSpeedSetting (0..3),
    L11 WDW -> water tier from gPaintingMarioYEntry (0..2), 0 elsewhere."""
    lv = int(s.level) if level is None else int(level)
    if lv == LEVEL_TTC:
        return int(s.ttc_speed) & 0xFFFF
    if lv == LEVEL_WDW:
        jc = _jc()
        return wdw_tier(jc.read_f32(s.base, s.A["gPaintingMarioYEntry"]))
    return 0


def entry_mode_name(level: Optional[int], mode: Optional[int]) -> str:
    if mode is None:
        return "-"
    if level == LEVEL_TTC:
        return TTC_SPEED_NAMES.get(int(mode), str(mode))
    if level == LEVEL_WDW:
        return WDW_TIER_NAMES.get(int(mode), str(mode))
    return str(mode)


def force_entry_mode(s, level: int, mode: int) -> None:
    """Benchmark fixture ONLY (never exported): pin the course entry mode. Called every hub/course frame of a
    window so the in-hub painting/clock write is overwritten before the course reads it."""
    if level == LEVEL_TTC:
        _poke(s, "gTTCSpeedSetting", int(mode), ctypes.c_int16)
    elif level == LEVEL_WDW:
        _poke(s, "gPaintingMarioYEntry", {0: 1000.0, 1: 1500.0, 2: 2000.0}[int(mode)], ctypes.c_float)


def _save_bits(s) -> Tuple[int, str]:
    return int(s.save_flags), s.course_stars.hex()


def behavior_name(rom: str, bhv: int) -> str:
    try:
        from live_geom_analyzer import behavior_names
        names = behavior_names(rom)
    except Exception:
        names = {}
    for key in (bhv, bhv & 0xFFFFFF, (bhv & 0x00FFFFFF) | 0x80000000, (bhv & 0x00FFFFFF) | 0x13000000):
        if key in names:
            return names[key]
    return f"bhv@{bhv:#010x}"


# ---------------------------------------------------------------------------
# Window resolution (visit ids identical to segment_db / replay_dag / vi_scorer)
# ---------------------------------------------------------------------------

def _boundary(f: int, s, course=None, entry_f=None) -> Dict[str, Any]:
    sf, cs = _save_bits(s)
    return {"frame": f, "level": s.level, "area": s.area, "stars": s.stars, "sf": sf, "cs": cs,
            "rng": int(s.rng), "gt": int(s.gt), "cf": int(s.camera_selection_flags),
            "course_visited": course, "course_entry_f": entry_f}


def resolve_visit(rom: str, pads: Sequence[Any], visit: str) -> Dict[str, Any]:
    """Castle-landing -> castle-landing visit window, identical to segment_db.extract_visit_boundaries
    (but stops replaying as soon as the requested visit's exit boundary is found)."""
    want = int(visit.upper().lstrip("V"))
    g, s = _new_game(rom)
    bounds = [_boundary(0, s)]
    prev_lv = s.level
    cur_course = cur_entry = None
    last = (s.stars, bounds[0]["sf"], bounds[0]["cs"])
    for f, p in enumerate(pads):
        g.step_game(p)
        lv = s.level
        if lv not in HUB_LEVELS and lv != 1:
            if prev_lv in HUB_LEVELS or cur_course is None:
                cur_course, cur_entry = lv, f + 1
        elif lv in HUB_LEVELS and prev_lv not in HUB_LEVELS and prev_lv != 1:
            sf, cs = _save_bits(s)
            if (s.stars, sf, cs) != last:
                bounds.append(_boundary(f + 1, s, cur_course, cur_entry))
                last = (s.stars, sf, cs)
                cur_course = cur_entry = None
                if len(bounds) > want + 1:
                    break
        prev_lv = lv
    if len(bounds) <= want + 1:
        if len(bounds) == want + 1 and bounds[-1]["frame"] < len(pads):
            bounds.append(_boundary(len(pads), s, cur_course or 21, cur_entry))
        else:
            raise ValueError(f"{visit}: movie has only {len(bounds) - 1} visits")
    b0, b1 = bounds[want], bounds[want + 1]
    return {"visit_id": f"V{want:03d}", "idx": want, "from": b0["frame"], "to": b1["frame"],
            "course_level": b1["course_visited"] or b1["level"], "course_entry_f": b1["course_entry_f"],
            "entry_state": b0, "exit_state": b1}


# ---------------------------------------------------------------------------
# Reference trajectory + worker
# ---------------------------------------------------------------------------

_G: Dict[str, Any] = {}


def _ref_traj(rom: str, m64: str, E: int, X: int, tol: int) -> Dict[str, Any]:
    jc = _jc()
    save_snap, _ = _snap_api()
    _, pads = jc.load_m64(m64)
    if X + tol > len(pads):
        tol = max(0, len(pads) - X)
    g, s = _new_game(rom)
    for x in pads[:E]:
        g.step_game(x)
    snap = save_snap(g)
    rng0, gt0, cf0 = int(s.rng), int(s.gt), int(s.camera_selection_flags)
    entry_zone = (int(s.level), int(s.area), int(s.stars))
    tr = []
    zones = []
    course_level = int(s.level) if is_course_level(int(s.level)) else None
    course_entry_f = E if course_level is not None else None
    entry_mode = entry_mode_of(s) if course_level is not None else None
    course_entry_rng = int(s.rng) if course_level is not None else None
    for f in range(E, X + tol):
        g.step_game(pads[f])
        tr.append((s.pos, s.action, s.coins, s.stars))
        zones.append((s.level, s.area))
        if course_level is None and f + 1 <= X and is_course_level(int(s.level)):
            course_level, course_entry_f, entry_mode = int(s.level), f + 1, entry_mode_of(s)
            course_entry_rng = int(s.rng)
    # state at X (after X inputs)
    i_x = X - E - 1
    ez = zones[i_x]
    arr = E + 1
    for i in range(i_x, -1, -1):
        if zones[i] != ez:
            arr = E + i + 2
            break
    # re-run to grab exact exit state at X
    _, load_snap = _snap_api()
    load_snap(g, snap)
    for f in range(E, X):
        g.step_game(pads[f])
    sf, cs = _save_bits(s)
    ref = {"stars": int(s.stars), "save_flags": sf, "course_stars": cs, "coins": int(s.coins),
           "exit_level": ez[0], "exit_area": ez[1], "exit_frame": arr, "exit_rng": int(s.rng),
           "exit_gt": int(s.gt), "exit_cf": int(s.camera_selection_flags)}
    ref.update(course_level=course_level, course_entry_f=course_entry_f, course_entry_rng=course_entry_rng,
               entry_mode=entry_mode if entry_mode is not None else 0)
    if course_level == LEVEL_TTC:
        ref["ttc_speed"] = entry_mode
    return {"snap": snap, "rng0": rng0, "gt0": gt0, "cf0": cf0, "entry_zone": entry_zone, "tr": tr, "pads": pads, "g": g, "s": s,
            "ref": ref, "E": E, "X": X, "tol": tol}


def _init_worker(rom: str, m64: str, E: int, X: int, tol: int, abort_coins: int, abort_frames: int) -> None:
    _G.clear()
    _G.update(_ref_traj(rom, m64, E, X, tol))
    _G.update(abort_coins=abort_coins, abort_frames=abort_frames)


def _init_from_payload(rom: str, m64: str, payload: Dict[str, Any]) -> None:
    """Worker init: fresh game + the parent's entry savestate (no prefix replay per worker)."""
    jc = _jc()
    _G.clear()
    _G.update(payload)
    _, pads = jc.load_m64(m64)
    g, s = _new_game(rom)
    _G.update(pads=pads, g=g, s=s)


def _worker_ref() -> Dict[str, Any]:
    return {k: _G[k] for k in ("rng0", "gt0", "cf0", "entry_zone", "ref", "tol")}


def run_one(job: Tuple[int, ...]) -> Dict[str, Any]:
    """job = (seed, dgt) or (seed, dgt, force_mode); force_mode pins the course entry mode (fixture only)."""
    seed, dgt = job[0], job[1]
    force_mode = job[2] if len(job) > 2 else None
    G = _G
    g, s, pads, tr, E, X, tol, ref = G["g"], G["s"], G["pads"], G["tr"], G["E"], G["X"], G["tol"], G["ref"]
    _, load_snap = _snap_api()
    load_snap(g, G["snap"])
    _poke(s, "gRandomSeed16", seed & 0xFFFF, ctypes.c_uint16)
    _poke(s, "gGlobalTimer", (G["gt0"] + dgt) & 0xFFFFFFFF, ctypes.c_uint32)
    ez = (ref["exit_level"], ref["exit_area"])
    fdiv = None
    why = None
    died = False
    arr = None
    prev_zone = None
    x_state = None
    aborted = None
    ab_c, ab_f = G["abort_coins"], G["abort_frames"]
    ref_course = ref.get("course_level")
    pin = force_mode is not None and ref_course in (LEVEL_TTC, LEVEL_WDW)
    lv0 = int(s.level)
    e_mode = entry_mode_of(s) if is_course_level(lv0) else None
    e_rng = int(s.rng) if is_course_level(lv0) else None
    if pin and (not is_course_level(lv0) or lv0 == ref_course):
        force_entry_mode(s, ref_course, force_mode)
        if e_mode is not None:
            e_mode = entry_mode_of(s)
    for i in range(len(tr)):
        f = E + i
        g.step_game(pads[f])
        if pin:
            lv = int(s.level)
            if not is_course_level(lv) or lv == ref_course:
                force_entry_mode(s, ref_course, force_mode)
        if e_mode is None and is_course_level(int(s.level)):
            e_mode, e_rng = entry_mode_of(s), int(s.rng)
        pos, act, c, st = s.pos, s.action, s.coins, s.stars
        rp, ra, rc, rs = tr[i]
        if fdiv is None:
            if act != ra:
                why = "action"
            elif max(abs(a - b) for a, b in zip(pos, rp)) > POS_EPS:
                why = "pos"
            elif c != rc:
                why = "coins"
            elif st != rs:
                why = "stars"
            if why:
                fdiv = f + 1
        if act in DEATH_ACTS:
            died = True
        zone = (s.level, s.area)
        if zone != prev_zone:
            arr = f + 1 if zone == ez else None
            prev_zone = zone
        if f + 1 == X:
            sf, cs = _save_bits(s)
            x_state = (int(s.stars), sf, cs, int(s.coins), zone, int(s.rng), int(s.gt), int(s.camera_selection_flags))
            if arr is not None and arr <= ref["exit_frame"] and zone == ez:
                break  # already arrived on/before ref: nothing more to learn
        if fdiv is not None and f + 1 < X and (ab_c or ab_f):
            lag = rc - c
            if (ab_c and lag >= ab_c) or (ab_f and (f + 1 - fdiv) >= ab_f and (lag > 0 or st < rs)):
                aborted = f + 1
                break
    if x_state is None:  # aborted early
        sf, cs = _save_bits(s)
        x_state = (int(s.stars), sf, cs, int(s.coins), (s.level, s.area), int(s.rng), int(s.gt),
                   int(s.camera_selection_flags))
    stars, sf, cs, coins, zone, rng_x, gt_x, cf_x = x_state
    ok_arr = arr is not None and abs(arr - ref["exit_frame"]) <= tol and (zone == ez or tol > 0)
    if aborted is None and stars == ref["stars"] and sf == ref["save_flags"] and cs == ref["course_stars"] and ok_arr:
        mode = "pass"
    elif died:
        mode = "died_or_oob"
    elif stars < ref["stars"] or cs != ref["course_stars"] or sf != ref["save_flags"]:
        mode = "missed_stars"
    elif coins < ref["coins"]:
        mode = "missed_coins"
    elif aborted is not None:
        mode = "missed_coins" if ab_c else "missed_stars"
    else:
        mode = "wrong_exit"
    return {"seed": seed, "dgt": dgt, "gt_mod64": (G["gt0"] + dgt) % 64, "mode": mode, "pass": mode == "pass",
            "fdiv": fdiv, "div_kind": why, "exit_frame": arr, "stars": stars, "coins": coins,
            "rng_out": rng_x, "gt_out": gt_x, "cf_out": cf_x, "aborted": aborted,
            "entry_mode": e_mode if e_mode is not None else 0, "course_entry_rng": e_rng}


# ---------------------------------------------------------------------------
# gObjectPool diff (reference seed vs failing seed at its divergence frame)
# ---------------------------------------------------------------------------

def _objects(s, center, radius=OBJ_RADIUS) -> Dict[int, Dict[str, Any]]:
    jc = _jc()
    b = s.base
    pool = s.A["gObjectPool"]
    out = {}
    for i in range(jc.OBJECT_COUNT):
        off = pool + i * jc.OBJECT_SIZE
        if jc.read_i16(b, off + jc.OBJ_activeFlags) == 0:
            continue
        p = tuple(jc.read_f32(b, off + jc.OBJ_oPosX + 4 * k) for k in range(3))
        d = math.dist(p, center)
        if d > radius:
            continue
        out[i] = {"bhv": jc.read_u32(b, off + jc.OBJ_behavior), "pos": p, "dist": d,
                  "action": jc.read_i32(b, off + jc.OBJ_oAction), "timer": jc.read_i32(b, off + jc.OBJ_oTimer)}
    return out


def object_diff(rom: str, seed: int, dgt: int, frame: int) -> Dict[str, Any]:
    """Run inside a worker (uses _G). Compare ref-seed vs `seed` objects at `frame` and `frame-1`."""
    G = _G
    g, s, pads, E = G["g"], G["s"], G["pads"], G["E"]
    _, load_snap = _snap_api()

    def capture(sd, d):
        load_snap(g, G["snap"])
        _poke(s, "gRandomSeed16", sd & 0xFFFF, ctypes.c_uint16)
        _poke(s, "gGlobalTimer", (G["gt0"] + d) & 0xFFFFFFFF, ctypes.c_uint32)
        snaps = {}
        for f in range(E, frame):
            g.step_game(pads[f])
            if f + 1 >= frame - 1:
                snaps[f + 1] = (s.pos, int(s.rng), _objects(s, s.pos, OBJ_RADIUS * 1.5))
        return snaps

    A = capture(G["rng0"], 0)
    B = capture(seed, dgt)
    res = {"seed": seed, "dgt": dgt, "frame": frame, "changed": []}
    for fr in sorted(A):
        mpos, _, oa = A[fr]
        _, _, ob = B[fr]
        for slot in sorted(set(oa) | set(ob)):
            a, b = oa.get(slot), ob.get(slot)
            if a is not None and b is not None and a["bhv"] == b["bhv"] and a["action"] == b["action"] \
                    and a["timer"] == b["timer"] and max(abs(x - y) for x, y in zip(a["pos"], b["pos"])) <= POS_EPS:
                continue
            o = a or b
            name = behavior_name(rom, o["bhv"])
            if name == "bhvMario":
                continue  # Mario's own object always differs past f_div; we want the culprit
            dist = math.dist(o["pos"], mpos)
            if dist > OBJ_RADIUS:
                continue
            pd = None if (a is None or b is None) else round(math.dist(a["pos"], b["pos"]), 2)
            res["changed"].append({
                "frame": fr, "slot": slot, "bhv": f"{o['bhv']:#010x}", "name": name,
                "dist_to_mario": round(dist, 1), "pos_delta": pd,
                "ref": None if a is None else {"action": a["action"], "timer": a["timer"],
                                               "pos": [round(x, 1) for x in a["pos"]]},
                "seed": None if b is None else {"action": b["action"], "timer": b["timer"],
                                                "pos": [round(x, 1) for x in b["pos"]]},
                "kind": "spawned" if a is None else ("despawned" if b is None else "changed"),
            })
    res["changed"].sort(key=lambda c: (-c["frame"], c["dist_to_mario"]))
    res["changed"] = res["changed"][:12]
    res["top"] = res["changed"][0] if res["changed"] else None
    return res


def _objdiff_job(arg):
    rom, seed, dgt, frame = arg
    return object_diff(rom, seed, dgt, frame)


# ---------------------------------------------------------------------------
# Census driver
# ---------------------------------------------------------------------------

def pareto(rows: List[Dict[str, Any]], E: int) -> List[Dict[str, Any]]:
    fails = [r for r in rows if not r["pass"]]
    n = max(1, len(fails))
    cnt = Counter(r["fdiv"] for r in fails if r["fdiv"] is not None)
    no_div = sum(1 for r in fails if r["fdiv"] is None)
    out, cum = [], 0
    for f, c in cnt.most_common():
        cum += c
        kinds = Counter(r["div_kind"] for r in fails if r["fdiv"] == f)
        modes = Counter(r["mode"] for r in fails if r["fdiv"] == f)
        ex = next(r for r in fails if r["fdiv"] == f)
        out.append({"fdiv": f, "rel": f - E, "count": c, "pct_fails": round(100 * c / n, 2),
                    "cum_pct": round(100 * cum / n, 2), "div_kind": kinds.most_common(1)[0][0],
                    "modes": dict(modes), "example_seed": ex["seed"], "example_dgt": ex["dgt"]})
    if no_div:
        out.append({"fdiv": None, "rel": None, "count": no_div, "pct_fails": round(100 * no_div / n, 2),
                    "cum_pct": round(100 * (cum + no_div) / n, 2), "div_kind": "none (Mario identical)",
                    "modes": dict(Counter(r["mode"] for r in fails if r["fdiv"] is None)),
                    "example_seed": None, "example_dgt": None})
    return out


def next_hint(pass_rate: float, par: List[Dict[str, Any]], E: int, m64: str, rom: str) -> str:
    if pass_rate >= 0.999:
        return "Seed-invariant window (~100% pass): any hub RNG works here; spend RNG budget elsewhere."
    if pass_rate > 0.05:
        return (f"High pass rate ({pass_rate * 100:.1f}%): dial hub RNG into a passing basin "
                f"(gpu mitm/stitch with the passing seeds; DAG query --in-rng).")
    if par and par[0]["fdiv"] is not None and par[0]["pct_fails"] >= 50:
        f = par[0]["fdiv"]
        return (f"Low pass rate + single-frame divergence ({par[0]['pct_fails']}% fail at f{f}): inspect & "
                f"micro-stage around f{f}: venturi_cli.py inspect {m64} --rom {rom} --frames {max(E, f - 2)},{f} "
                f"--objects --radius 3000")
    return ("Low pass rate with scattered divergence: window is RNG-pinned; keep the reference entry seed "
            "or re-search the segment with a --seed prefix at the earliest divergence frame.")


def census(m64: str, rom: str, E: int, X: int, seeds: Sequence[int], gt_mods: Sequence[int], workers: int,
           tol: int = 0, abort_coins: int = 0, abort_frames: int = 0, top_divs: int = 5,
           visit: Optional[Dict[str, Any]] = None, progress: bool = True) -> Dict[str, Any]:
    t0 = time.time()
    jobs = [(sd, d) for d in gt_mods for sd in seeds]
    workers = max(1, min(workers, len(jobs)))
    # forkserver: workers fork from a clean single-threaded server (the parent owns a multi-threaded
    # wasmtime game -> plain fork() could deadlock). The parent replays the prefix ONCE and ships the
    # entry savestate (~8 MiB) + reference trajectory to each worker.
    ctx = mp.get_context("forkserver")
    rows: List[Dict[str, Any]] = []
    _init_worker(rom, m64, E, X, tol, abort_coins, abort_frames)  # ONE prefix replay (parent)
    G = _worker_ref()
    tol = G["tol"]
    payload = {k: _G[k] for k in ("snap", "rng0", "gt0", "cf0", "entry_zone", "tr", "ref", "E", "X", "tol",
                                  "abort_coins", "abort_frames")}
    with ctx.Pool(workers, initializer=_init_from_payload, initargs=(rom, m64, payload)) as pool:
        cs = max(1, min(64, len(jobs) // (workers * 8) or 1))
        for i, r in enumerate(pool.imap_unordered(run_one, jobs, chunksize=cs)):
            rows.append(r)
            if progress and (i + 1) % 4096 == 0:
                np_ = sum(1 for q in rows if q["pass"])
                sys.stderr.write(f"[seed-census] {i + 1}/{len(jobs)} {time.time() - t0:.0f}s pass={np_}\n")
        t_census = time.time() - t0
        rows.sort(key=lambda r: (r["dgt"], r["seed"]))
        par = pareto(rows, E)
        tasks = [(rom, p["example_seed"], p["example_dgt"], p["fdiv"]) for p in par[:top_divs] if p["fdiv"] is not None]
        diffs = pool.map(_objdiff_job, tasks, chunksize=1) if tasks else []
    ref_full = G["ref"]
    dmap = {d["frame"]: d for d in diffs}
    for p in par:
        d = dmap.get(p["fdiv"])
        if d is not None:
            p["object_diff"] = d
            top = d.get("top")
            p["top_object"] = (f"{top['name']}[slot {top['slot']}] {top['kind']} "
                               f"d={top['dist_to_mario']}u") if top else "-"
    passing = [r for r in rows if r["pass"]]
    by_gt = []
    for d in gt_mods:
        rr = [r for r in rows if r["dgt"] == d]
        np_ = sum(1 for r in rr if r["pass"])
        by_gt.append({"dgt": d, "gt_mod64": (G["gt0"] + d) % 64, "tested": len(rr), "pass": np_,
                      "pass_rate": round(np_ / max(1, len(rr)), 6)})
    modes = Counter(r["mode"] for r in rows)
    by_em: Dict[int, List[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        by_em[int(r.get("entry_mode", 0))][0] += 1
        by_em[int(r.get("entry_mode", 0))][1] += int(r["pass"])
    course_lv = ref_full_course = G["ref"].get("course_level")
    by_entry_mode = [{"entry_mode": m, "name": entry_mode_name(course_lv, m), "tested": t, "pass": p,
                      "pass_rate": round(p / max(1, t), 6)} for m, (t, p) in sorted(by_em.items())]
    raw = raw_window_bytes(m64, E, X)
    pass_rate = len(passing) / max(1, len(rows))
    res = {
        "schema": "venturi_seed_census_v1",
        "m64": os.path.abspath(m64),
        "rom": rom,
        "visit_id": visit["visit_id"] if visit else None,
        "visit_idx": visit["idx"] if visit else None,
        "is_full_visit": bool(visit),
        "from": E, "to": X, "frames": X - E, "exit_tol": tol,
        "ref_chunk_hash": hashlib.sha256(raw).hexdigest(),
        "entry": {"rng": G["rng0"], "gt": G["gt0"], "gt_mod64": G["gt0"] % 64, "cf": G["cf0"],
                  "level": G["entry_zone"][0], "area": G["entry_zone"][1], "stars": G["entry_zone"][2],
                  "course_level": ref_full_course, "course_entry_f": G["ref"].get("course_entry_f"),
                  "entry_mode": int(G["ref"].get("entry_mode", 0)),
                  "entry_mode_name": entry_mode_name(course_lv, G["ref"].get("entry_mode", 0)),
                  **({"ttc_speed": G["ref"].get("ttc_speed")} if course_lv == LEVEL_TTC else {})},
        "ref": ref_full,
        "seeds_tested": len(seeds), "gt_mods": list(gt_mods), "jobs": len(rows),
        "pass_count": len(passing), "pass_rate": round(pass_rate, 6),
        "modes": dict(modes), "by_gt": by_gt, "by_entry_mode": by_entry_mode,
        "pareto": par,
        "passing": [{"seed": r["seed"], "dgt": r["dgt"], "gt_mod64": r["gt_mod64"], "rng_out": r["rng_out"],
                     "gt_out": r["gt_out"], "cf_out": r["cf_out"], "exit_frame": r["exit_frame"],
                     "entry_mode": r.get("entry_mode", 0)} for r in passing],
        "failing_sample": [{k: r.get(k) for k in ("seed", "dgt", "mode", "fdiv", "div_kind", "entry_mode")}
                           for r in rows if not r["pass"]][:256],
        "elapsed_s": round(time.time() - t0, 2), "census_s": round(t_census, 2),
        "early_abort": {"coins": abort_coins, "frames": abort_frames},
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    res["next"] = next_hint(pass_rate, par, E, m64, rom)
    return res


def format_report(res: Dict[str, Any], max_rows: int = 12) -> str:
    L = []
    v = f" {res['visit_id']}" if res.get("visit_id") else ""
    e, r = res["entry"], res["ref"]
    L.append(f"=== SEED CENSUS{v} ({res['rom'].upper()}) f{res['from']}..f{res['to']} ({res['frames']}f) ===")
    em = (f" entry_mode={e.get('entry_mode', 0)}({e.get('entry_mode_name', '-')})"
          + (f" ttc_speed={e['ttc_speed']}" if e.get("ttc_speed") is not None else ""))
    L.append(f"  entry rng={e['rng']:#06x} gt={e['gt']} (mod64={e['gt_mod64']}) cf={e['cf']:#x}{em} | ref exit "
             f"L{r['exit_level']}.{r['exit_area']}@f{r['exit_frame']} stars={r['stars']} coins={r['coins']} "
             f"rng_out={r['exit_rng']:#06x} gt_out={r['exit_gt']}")
    L.append(f"PASS: {res['pass_count']} / {res['jobs']} ({100 * res['pass_rate']:.2f}%)   "
             f"[{res['seeds_tested']} seeds x {len(res['gt_mods'])} gt-mods, exit-tol={res['exit_tol']}f, "
             f"{res['elapsed_s']}s]")
    L.append("  modes: " + ", ".join(f"{k}={v}" for k, v in sorted(res["modes"].items())))
    L.append("")
    L.append("  dgt  gt_mod64  tested    pass   rate")
    for b in res["by_gt"]:
        L.append(f"  {b['dgt']:+4d}  {b['gt_mod64']:8d}  {b['tested']:6d}  {b['pass']:6d}  {100 * b['pass_rate']:6.2f}%")
    L.append("")
    L.append("Divergence-Point Pareto (failing seeds):")
    L.append(f"  {'f_div':>8} {'rel':>6} {'%fails':>7} {'cum%':>7} {'kind':>7}  top changed object")
    for p in res["pareto"][:max_rows]:
        fd = "-" if p["fdiv"] is None else f"f{p['fdiv']}"
        rel = "-" if p["rel"] is None else f"+{p['rel']}"
        L.append(f"  {fd:>8} {rel:>6} {p['pct_fails']:6.2f}% {p['cum_pct']:6.2f}% {str(p['div_kind'])[:7]:>7}  "
                 f"{p.get('top_object', '')}")
    if len(res["pareto"]) > max_rows:
        L.append(f"  ... {len(res['pareto']) - max_rows} more divergence frames (see --out JSON)")
    if res["passing"]:
        ex = ", ".join(f"{p['seed']:#06x}" + ("" if p["dgt"] == 0 else f"/dgt{p['dgt']:+d}")
                       + f"->{p['rng_out']:#06x}" for p in res["passing"][:8])
        L.append("")
        L.append(f"  passing (first 8): {ex}")
    if res.get("dag"):
        L.append(f"  DAG: {res['dag']}")
    L.append("")
    L.append(f"NEXT: {res['next']}")
    return "\n".join(L)


def ingest_dag(json_path: str, rom: str, gates_dir: Optional[str]) -> int:
    script = os.path.join(THIS_DIR, "gpu_matrix", "replay_dag.py")
    cmd = [sys.executable, script, "ingest-census", "--rom", rom, "--json", json_path]
    if gates_dir:
        cmd += ["--gates-dir", gates_dir]
    return subprocess.call(cmd, cwd=BASE_DIR)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="venturi_cli.py seed-census", description=__doc__.split("\n\n")[0],
                                 epilog="\n\n".join(__doc__.split("\n\n")[1:]),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("m64", help="reference movie (.m64); its inputs are replayed unchanged")
    ap.add_argument("--rom", choices=["us", "jp"], required=True)
    w = ap.add_mutually_exclusive_group(required=True)
    w.add_argument("--visit", help="visit id (V000..), castle-landing -> castle-landing (same ids as segment_db/DAG)")
    w.add_argument("--from", dest="frm", type=int, help="window entry frame F_entry (state after F inputs)")
    ap.add_argument("--to", type=int, help="window exit frame F_exit (with --from)")
    ap.add_argument("--seeds", default="512", help="N evenly-spaced seeds, 'all' (65536), list:0x1,0x2 or a file (default 512)")
    ap.add_argument("--gt-mods", default="0", help="gGlobalTimer deltas csv (e.g. 0,-1,-4), range:a:b, or all64 (default 0)")
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--exit-tol", type=int, default=0, help="allowed |exit arrival - ref| frames (default 0 = exact)")
    ap.add_argument("--early-abort-coins", type=int, default=0,
                    help="abort a diverged seed once it trails ref coins by >=K (heuristic: may drop a late-recovering seed; "
                         "default 0=off guarantees zero false negatives)")
    ap.add_argument("--early-abort-frames", type=int, default=0,
                    help="abort a seed F frames after divergence if it still trails ref coins/stars (heuristic; default 0=off)")
    ap.add_argument("--top-divs", type=int, default=5, help="gObjectPool diff for the top-K divergence frames (default 5)")
    ap.add_argument("--out", help="write the compact JSON report here")
    ap.add_argument("--ingest-dag", action="store_true",
                    help="write passing edges + census row into runs/gpu_gates/dag_<rom>.sqlite (replay_dag ingest-census)")
    ap.add_argument("--gates-dir", help="override the DAG dir for --ingest-dag (default runs/gpu_gates)")
    ap.add_argument("--json", action="store_true", help="print the JSON report instead of text")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.frm is not None and a.to is None:
        ap.error("--from requires --to")
    if a.ingest_dag and not a.out:
        ap.error("--ingest-dag requires --out <census.json>")
    jc = _jc()
    _, pads = jc.load_m64(a.m64)
    visit = None
    if a.visit:
        visit = resolve_visit(a.rom, pads, a.visit)
        E, X = visit["from"], visit["to"]
    else:
        E, X = a.frm, a.to
    if not (0 <= E < X <= len(pads)):
        ap.error(f"bad window f{E}..f{X} (movie has {len(pads)} inputs)")
    res = census(a.m64, a.rom, E, X, parse_seeds(a.seeds), parse_gt_mods(a.gt_mods), a.workers,
                 tol=a.exit_tol, abort_coins=a.early_abort_coins, abort_frames=a.early_abort_frames,
                 top_divs=a.top_divs, visit=visit)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fp:
            json.dump(res, fp, separators=(",", ":"))
    rc = 0
    if a.ingest_dag:
        rc = ingest_dag(a.out, a.rom, a.gates_dir)
        res["dag"] = "ingested" if rc == 0 else f"ingest FAILED rc={rc}"
    print(json.dumps(res, indent=1) if a.json else format_report(res))
    return rc


if __name__ == "__main__":
    sys.exit(main())
