#!/usr/bin/env python3
"""General Segment-Solutions Mapping Database (`tools/gpu_matrix/segment_db.py`).

Never loses information: for every chronological visit boundary `V000..V_N`
(castle-landing warp reset to castle-landing warp reset, where Mario's full 3D
pose resets to bit-exact 0.000u and only `(rng, gt, save_mask)` carries across!),
stores a persistent portfolio `solutions[]` mapping input `(in_rng, in_gt_mod)`
states to compact binary pad slices + exact `(out_rng, out_gt_mod, dur)`.

Adding a faster solution NEVER overwrites an older solution that covers a
different `(in_rng, in_gt_mod)` key — it speeds up every `(in_rng, in_gt_mod)`
key it passes while keeping existing solutions for keys where the new one fails!

Subcommands (run in WASM venv, `nice -n 10`, <=4 `spawn` workers):
  - `init --rom jp|us --workers 4`:
      Bootstraps all ~106 chronological visits from `master_live_120star_jp.m64`
      or `tasvideos-7310M-120star.m64`, measures exact `gt_mod`, `pass_gt_mods`,
      `is_rng_invariant`, and `transfer_map` for every visit, and imports existing
      passing basins & `0f` toggle banks from `runs/gpu_gates/`.
  - `ingest --rom jp|us --m64 <path> [--tag NAME] [--workers 4]`:
      Automatically aligns `<path>` from Frame 0 against the DB's chronological
      visit boundaries, extracts the exact changed visit (or multi-visit super-edge
      `[V_a..V_b]`), re-applies/tests it against diverse `(in_rng, in_gt_mod)`
      states on `<=4` `spawn` workers, and appends it into `segment_db_{jp,us}.json`.
  - `ingest-class-c --rom us --workers 4`:
      Ingests verified Class-C mid-level `0f` `gt-1` absorber variants (`HMC:100c`
      `f=57236` and `THI:100c` `f=96145`) directly into `segment_db_us.json`.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import multiprocessing as mp
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
GATES_DIR = os.path.join(BASE_DIR, "runs/gpu_gates")
SLICES_DIR = os.path.join(GATES_DIR, "slices")

sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
sys.path.insert(0, TOOLS_DIR)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

HUB_LEVELS = (6, 16, 26)
LEVEL_NAMES = {
    4: "BBH", 5: "CCM", 6: "Castle", 7: "HMC", 8: "SSL", 9: "BoB",
    10: "SL", 11: "WDW", 12: "JRB", 13: "THI", 14: "TTC", 15: "RR",
    16: "Grounds", 17: "BitDW", 18: "VCutM", 19: "BitFS", 20: "SA",
    21: "BitS", 22: "LLL", 23: "DDD", 24: "WF", 26: "Courtyard",
    27: "PSS", 28: "CotMC", 29: "TotWC", 30: "Bowser1", 31: "WMotR",
    33: "Bowser2", 34: "Bowser3", 36: "TTM",
}


# ---------------------------------------------------------------------------
# Pure-Python SM64 65,114-Cycle RNG LUT & Binary Slice I/O
# ---------------------------------------------------------------------------

def _rng_step(s: int) -> int:
    s &= 0xFFFF
    if s == 22026:
        s = 0
    t1 = ((s & 0x00FF) << 8) ^ s
    s = ((t1 & 0x00FF) << 8) + ((t1 & 0xFF00) >> 8)
    t1 = (((t1 & 0x00FF) << 1) ^ s) & 0xFFFF
    t2 = ((t1 >> 1) ^ 0xFF80) & 0xFFFF
    if (t1 & 1) == 0:
        s = 0 if t2 == 43605 else (t2 ^ 0x1FF4)
    else:
        s = t2 ^ 0x8180
    return s & 0xFFFF


RNG_INDEX: Dict[int, int] = {}
RNG_FROM_INDEX: List[int] = []
_c = 0
while _c not in RNG_INDEX:
    RNG_INDEX[_c] = len(RNG_FROM_INDEX)
    RNG_FROM_INDEX.append(_c)
    _c = _rng_step(_c)
RNG_CYCLE_LEN = len(RNG_FROM_INDEX)


def _atomic_write_bytes(path: str, data: bytes) -> None:
    """Crash-safe atomic file write: temp sibling -> flush + fsync -> os.replace."""
    abs_p = os.path.abspath(path)
    os.makedirs(os.path.dirname(abs_p), exist_ok=True)
    tmp_p = f"{abs_p}.{os.getpid()}.tmp"
    try:
        with open(tmp_p, "wb") as fp:
            fp.write(data)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_p, abs_p)
    except BaseException:
        try:
            if os.path.exists(tmp_p):
                os.remove(tmp_p)
        except OSError:
            pass
        raise


def _atomic_write_json(path: str, payload: Any, **dump_kwargs: Any) -> None:
    """Crash-safe atomic JSON write via UTF-8 bytes + fsync + os.replace."""
    raw = json.dumps(payload, **dump_kwargs).encode("utf-8")
    _atomic_write_bytes(path, raw)


def save_slice_bin(path: str, pads: Sequence[GamePad]) -> str:
    raw = b"".join(struct.pack(">Hbb", p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads)
    _atomic_write_bytes(path, raw)
    return os.path.relpath(path, BASE_DIR)


def load_slice_bin(rel_or_abs: str) -> List[GamePad]:
    p = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(BASE_DIR, rel_or_abs)
    raw = open(p, "rb").read()
    return [GamePad(b, sx, sy) for (b, sx, sy) in struct.iter_unpack(">Hbb", raw)]


def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def _save_snap(game: Any) -> Tuple[bytes, bytes, int]:
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    sl = ro.start if ro.stop > ro.start else 0
    hs = ro.stop if ro.stop > ro.start else 0
    hl = total - hs
    return (ctypes.string_at(base, sl) if sl > 0 else b"", ctypes.string_at(base + hs, hl), hs)


def _load_snap(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    st_b, hp_b, hs = snap
    base = _mem_base(game)
    if st_b:
        ctypes.memmove(base, st_b, len(st_b))
    if hp_b:
        ctypes.memmove(base + hs, hp_b, len(hp_b))


def _write_mem(game: Any, addr: int, data: bytes) -> None:
    ctypes.memmove(_mem_base(game) + addr, data, len(data))


def _master_path(rom: str) -> str:
    return os.path.join(BASE_DIR, "runs/ds_swarm/master_live_120star_jp.m64") if rom == "jp" else jc.US_M64


def _db_path(rom: str) -> str:
    return os.path.join(GATES_DIR, f"segment_db_{rom}.json")


# ---------------------------------------------------------------------------
# Canonical Castle-Landing Segment Extraction
# ---------------------------------------------------------------------------

def extract_visit_boundaries(rom: str, m64_path: str) -> Tuple[List[Dict[str, Any]], List[GamePad]]:
    """Partition an entire 120* `.m64` into chronological castle-landing-to-castle-landing segments."""
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)

    # Detect every frame where Mario returns to a Hub (L6/L16/L26) from a non-Hub course
    # AND stars or save_flags changed (or after Bowser1/Bowser2 key!).
    boundaries: List[Dict[str, Any]] = []
    # Initial boundary at f=0
    boundaries.append({
        "frame": 0, "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars.hex(),
        "rng": int(st.rng), "gt": int(st.gt), "cf": int(st.camera_selection_flags),
        "pos": [round(x, 2) for x in st.pos],
        "course_visited": None, "course_entry_f": None, "max_coins": 0,
    })

    prev_lv = st.level
    cur_course = None
    cur_course_entry_f = None
    cur_max_coins = 0
    last_sf = st.save_flags
    last_cs = st.course_stars
    last_stars = st.stars

    for f, p in enumerate(pads):
        g.step_game(p)
        lv = st.level
        if lv not in HUB_LEVELS and lv != 1:
            if prev_lv in HUB_LEVELS or cur_course is None:
                cur_course = lv
                cur_course_entry_f = f + 1
            if st.coins > cur_max_coins:
                cur_max_coins = st.coins
        elif lv in HUB_LEVELS and prev_lv not in HUB_LEVELS and prev_lv != 1:
            # Returned to Hub from a course! Record boundary if progress occurred (star/key/cap/flag)
            if st.stars != last_stars or st.save_flags != last_sf or st.course_stars != last_cs:
                boundaries.append({
                    "frame": f + 1, "level": lv, "area": st.area, "stars": st.stars,
                    "sf": st.save_flags, "cs": st.course_stars.hex(),
                    "rng": int(st.rng), "gt": int(st.gt), "cf": int(st.camera_selection_flags),
                    "pos": [round(x, 2) for x in st.pos],
                    "course_visited": cur_course, "course_entry_f": cur_course_entry_f,
                    "max_coins": cur_max_coins,
                })
                last_stars = st.stars
                last_sf = st.save_flags
                last_cs = st.course_stars
                cur_course = None
                cur_course_entry_f = None
                cur_max_coins = 0
        prev_lv = lv

    # Final boundary at movie end (Bowser3 / Grand Star / Credits)
    if boundaries[-1]["frame"] < len(pads):
        boundaries.append({
            "frame": len(pads), "level": st.level, "area": st.area, "stars": st.stars,
            "sf": st.save_flags, "cs": st.course_stars.hex(),
            "rng": int(st.rng), "gt": int(st.gt), "cf": int(st.camera_selection_flags),
            "pos": [round(x, 2) for x in st.pos],
            "course_visited": cur_course or 21, "course_entry_f": cur_course_entry_f,
            "max_coins": cur_max_coins,
        })

    visits: List[Dict[str, Any]] = []
    for i in range(len(boundaries) - 1):
        b0 = boundaries[i]
        b1 = boundaries[i + 1]
        cv = b1["course_visited"] or b1["level"]
        cname = LEVEL_NAMES.get(cv, f"L{cv}")
        is_100c = bool(b1["max_coins"] >= 100)
        visits.append({
            "visit_id": f"V{i:03d}",
            "idx": i,
            "course": cname,
            "course_level": cv,
            "is_100c": is_100c,
            "stars_in": b0["stars"],
            "stars_out": b1["stars"],
            "start_f": b0["frame"],
            "course_entry_f": b1["course_entry_f"],
            "end_f": b1["frame"],
            "dur": b1["frame"] - b0["frame"],
            "entry_state": {
                "level": b0["level"], "area": b0["area"], "stars": b0["stars"],
                "sf": b0["sf"], "cs": b0["cs"], "rng": b0["rng"], "gt": b0["gt"], "cf": b0["cf"], "pos": b0["pos"],
            },
            "exit_state": {
                "level": b1["level"], "area": b1["area"], "stars": b1["stars"],
                "sf": b1["sf"], "cs": b1["cs"], "rng": b1["rng"], "gt": b1["gt"], "cf": b1["cf"], "pos": b1["pos"],
            },
        })
    return visits, pads


# ---------------------------------------------------------------------------
# Spawn-Safe Parallel Invariance & Transfer-Map Prober
# ---------------------------------------------------------------------------

_PW: Dict[str, Any] = {}


def _init_probe_worker(rom_path: str, rom_tag: str):
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    _PW.update(g=g, st=st, addr=addr)


def _probe_solution_batch(jobs):
    """Evaluate a list of `(visit_idx, snap, slice_tups, ref_exit, extra_dgts, extra_rngs)`."""
    g = _PW["g"]
    st = _PW["st"]
    addr = _PW["addr"]
    rng_addr = addr["gRandomSeed16"]
    gt_addr = addr["gGlobalTimer"]

    results = []
    for key, snap, slice_tups, ref_exit, dgt_tests, rng_tests, is_final in jobs:
        pads = [GamePad(b, sx, sy) for (b, sx, sy) in slice_tups]
        _load_snap(g, snap)
        base_rng = int(st.rng)
        base_gt = int(st.gt)
        base_in_cf = int(st.camera_selection_flags)
        dur = len(pads)

        def run_one(in_rng: int, in_gt: int) -> Tuple[bool, int, int, int, float]:
            _load_snap(g, snap)
            _write_mem(g, rng_addr, struct.pack("<H", in_rng & 0xFFFF))
            _write_mem(g, gt_addr, struct.pack("<I", in_gt & 0xFFFFFFFF))
            try:
                for p in pads:
                    g.step_game(p)
            except Exception:
                return False, 0, 0, 0, 9999.0
            if is_final:
                ok = (st.stars == ref_exit["stars"] and st.level == ref_exit["level"])
                return ok, int(st.rng), int(st.gt), int(st.camera_selection_flags), 0.0 if ok else 999.0
            ok_meta = (
                st.level == ref_exit["level"]
                and st.area == ref_exit["area"]
                and st.stars == ref_exit["stars"]
                and st.save_flags == ref_exit["sf"]
                and st.course_stars.hex() == ref_exit["cs"]
            )
            ed = math.dist(st.pos, ref_exit["pos"]) if ok_meta else 9999.0
            return (ok_meta and ed <= 1.5), int(st.rng), int(st.gt), int(st.camera_selection_flags), ed

        # 1. Baseline verification
        ok0, out_rng0, out_gt0, out_cf0, ed0 = run_one(base_rng, base_gt)
        transfer_map: List[Dict[str, Any]] = []
        if ok0:
            transfer_map.append({
                "in_rng": base_rng, "in_gt_mod64": base_gt % 64, "dgt": 0,
                "out_rng": out_rng0, "out_gt_mod64": out_gt0 % 64, "out_cf": out_cf0, "dur": dur,
            })

        # 2. Probe gGlobalTimer shifts (keeping base_rng)
        pass_dgts = [0] if ok0 else []
        for dgt in dgt_tests:
            ok, orng, ogt, ocf, _ = run_one(base_rng, base_gt + dgt)
            if ok:
                pass_dgts.append(dgt)
                transfer_map.append({
                    "in_rng": base_rng, "in_gt_mod64": (base_gt + dgt) % 64, "dgt": dgt,
                    "out_rng": orng, "out_gt_mod64": ogt % 64, "out_cf": ocf, "dur": dur,
                })

        # Infer minimal gt_mod period from pass_dgts (strictly require full power-of-2 chain!)
        gt_mod = 2048
        if all(d in pass_dgts for d in (-1, 1, -2, 2, -4, 4, -8, 8)):
            gt_mod = 1
        elif all(d in pass_dgts for d in (-2, 2, -4, 4, -8, 8)):
            gt_mod = 2
        elif all(d in pass_dgts for d in (-4, 4, -8, 8)):
            gt_mod = 4
        elif all(d in pass_dgts for d in (-8, 8, -16, 16)):
            gt_mod = 8
        elif all(d in pass_dgts for d in (-16, 16, -32, 32)):
            gt_mod = 16
        elif all(d in pass_dgts for d in (-32, 32, -64, 64)):
            gt_mod = 32
        elif all(d in pass_dgts for d in (-64, 64)):
            gt_mod = 64

        # 3. Probe diverse in_rng seeds (keeping base_gt) -> check is_rng_invariant & linear delta!
        rng_pass_count = 0
        dr_samples = set()
        for r_in in rng_tests:
            ok, orng, ogt, ocf, _ = run_one(r_in, base_gt)
            if ok:
                rng_pass_count += 1
                dr = (RNG_INDEX[orng] - RNG_INDEX[r_in]) % RNG_CYCLE_LEN
                dr_samples.add(dr)
                transfer_map.append({
                    "in_rng": r_in, "in_gt_mod64": base_gt % 64, "dgt": 0,
                    "out_rng": orng, "out_gt_mod64": ogt % 64, "out_cf": ocf, "dur": dur,
                })

        is_rng_inv = (len(rng_tests) > 0 and rng_pass_count == len(rng_tests))
        base_dr = (RNG_INDEX[out_rng0] - RNG_INDEX[base_rng]) % RNG_CYCLE_LEN if ok0 else 0
        is_rng_linear = is_rng_inv and (len(dr_samples) <= 2)

        # Build pass_gt_mods list (which residues mod 64 are guaranteed to pass!)
        if gt_mod <= 64:
            pass_gt_mods = sorted({(base_gt + k * gt_mod) % 64 for k in range(64 // gt_mod)})
            # Also include any asymmetric extra passing offsets like THI dgt=+1!
            for d in pass_dgts:
                m64 = (base_gt + d) % 64
                if m64 not in pass_gt_mods:
                    pass_gt_mods.append(m64)
            pass_gt_mods.sort()
        else:
            pass_gt_mods = sorted({(base_gt + d) % 64 for d in pass_dgts})

        results.append({
            "key": key,
            "baseline_ok": ok0,
            "end_dist": round(ed0, 4),
            "base_in_rng": base_rng,
            "base_out_rng": out_rng0,
            "base_in_gt": base_gt,
            "base_out_gt": out_gt0,
            "entry_cf": base_in_cf,
            "exit_cf": out_cf0,
            "base_delta_rng": base_dr,
            "dur": dur,
            "gt_mod": gt_mod,
            "pass_dgts": sorted(set(pass_dgts)),
            "pass_gt_mods": pass_gt_mods,
            "rng_tested": len(rng_tests),
            "rng_passed": rng_pass_count,
            "is_rng_invariant": is_rng_inv,
            "is_rng_linear": is_rng_linear,
            "transfer_map": transfer_map,
        })
    return results


# ---------------------------------------------------------------------------
# Subcommand 1: `init` — Bootstrap Entire 120* DB from Incumbent Master
# ---------------------------------------------------------------------------

def cmd_init(rom: str, workers: int = 4) -> None:
    t0 = time.perf_counter()
    m64_path = _master_path(rom)
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US

    print(f"=== Initializing Segment-Solutions DB [{rom.upper()}] from {os.path.basename(m64_path)} ===", flush=True)
    visits, pads = extract_visit_boundaries(rom, m64_path)
    print(f"  Extracted {len(visits)} chronological castle-landing visits (total {len(pads)} frames) in {time.perf_counter()-t0:.1f}s", flush=True)

    # Save baseline binary slices & capture exact entry snapshots in one single forward stream!
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    cur_f = 0
    slice_dir = os.path.join(SLICES_DIR, rom)
    os.makedirs(slice_dir, exist_ok=True)

    dgt_tests = [-1, 1, -2, 2, -4, 4, -8, 8, -16, 16, -32, 32, -64, 64]
    rng_tests = [RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 8) + 77) % RNG_CYCLE_LEN] for i in range(8)]

    jobs = []
    for v in visits:
        sf, ef = v["start_f"], v["end_f"]
        while cur_f < sf:
            g.step_game(pads[cur_f])
            cur_f += 1
        snap = _save_snap(g)
        seg_pads = pads[sf:ef]
        rel_slice = save_slice_bin(os.path.join(slice_dir, f"{v['visit_id']}_base.bin"), seg_pads)
        v["_base_slice"] = rel_slice
        tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in seg_pads]
        is_final = (v["idx"] == len(visits) - 1)
        # Skip probing V000 (boot from frame 0 has fixed rng=0, gt=0)
        if v["idx"] == 0:
            jobs.append((v["idx"], snap, tups, v["exit_state"], [], [], False))
        else:
            jobs.append((v["idx"], snap, tups, v["exit_state"], dgt_tests, rng_tests, is_final))

    w = max(1, min(4, workers))
    batches = [jobs[i::w] for i in range(w)]
    t1 = time.perf_counter()
    with mp.get_context("spawn").Pool(w, initializer=_init_probe_worker, initargs=(rom_path, rom)) as pool:
        res_nested = pool.map(_probe_solution_batch, batches)
    probe_by_idx = {r["key"]: r for sub in res_nested for r in sub}
    print(f"  Probed exact gt_mod & RNG invariance across all {len(visits)} visits in {time.perf_counter()-t1:.1f}s", flush=True)

    # Load any precomputed mid-level / 0f toggle metadata from runs/gpu_gates/
    inv_eff_path = os.path.join(GATES_DIR, f"inverse_eff_rng_{rom}.json")
    inv_eff = json.load(open(inv_eff_path)) if os.path.exists(inv_eff_path) else {}
    eff_by_course = {g["course"]: g for g in inv_eff.get("stitching_layer", [])}

    n_gt_inv = 0
    n_rng_inv = 0
    db_visits = []
    for v in visits:
        pr = probe_by_idx[v["idx"]]
        if pr["gt_mod"] == 1:
            n_gt_inv += 1
        if pr["is_rng_invariant"]:
            n_rng_inv += 1

        z_toggles = []
        if v["is_100c"] and v["course"] in eff_by_course:
            for s in eff_by_course[v["course"]].get("sample_0f_sites", []):
                z_toggles.append({"frame": s["frame"], "dt_before_use": s["dt_before_use"], "kind": s["kind"]})

        base_sol = {
            "sol_id": f"{v['visit_id']}_base",
            "span_start": v["idx"],
            "span_end": v["idx"],
            "slice_path": v.pop("_base_slice"),
            "dur": pr["dur"],
            "delta_vs_base": 0,
            "entry_cf": pr["entry_cf"],
            "exit_cf": pr["exit_cf"],
            "gt_mod": pr["gt_mod"],
            "pass_dgts": pr["pass_dgts"],
            "pass_gt_mods": pr["pass_gt_mods"],
            "is_rng_invariant": pr["is_rng_invariant"],
            "is_rng_linear": pr["is_rng_linear"],
            "base_in_rng": pr["base_in_rng"],
            "base_out_rng": pr["base_out_rng"],
            "base_in_gt": pr["base_in_gt"],
            "base_out_gt": pr["base_out_gt"],
            "base_delta_rng": pr["base_delta_rng"],
            "transfer_map": pr["transfer_map"],
            "zero_f_toggles": z_toggles,
            "source_m64": os.path.relpath(m64_path, BASE_DIR),
        }
        v["solutions"] = [base_sol]
        db_visits.append(v)

    db = {
        "schema": "venturi_segment_db_v1",
        "rom": rom,
        "master_m64": os.path.relpath(m64_path, BASE_DIR),
        "master_frames": len(pads),
        "n_visits": len(db_visits),
        "stats": {
            "gt_invariant_visits": n_gt_inv,
            "gt_sensitive_visits": len(db_visits) - n_gt_inv,
            "rng_invariant_visits": n_rng_inv,
            "rng_sensitive_visits": len(db_visits) - n_rng_inv,
            "total_solutions": len(db_visits),
            "init_elapsed_s": round(time.perf_counter() - t0, 2),
        },
        "visits": db_visits,
    }
    out_p = _db_path(rom)
    _atomic_write_json(out_p, db, indent=2)
    print(
        f"  Saved {out_p} | {len(db_visits)} visits | "
        f"gt-inv={n_gt_inv}/{len(db_visits)}, rng-inv={n_rng_inv}/{len(db_visits)}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 2: `ingest` — Ingest Any Candidate .m64 Without Losing Information
# ---------------------------------------------------------------------------

def _recompute_db_stats(db: Dict[str, Any]) -> None:
    db["stats"]["total_solutions"] = sum(len(v["solutions"]) for v in db["visits"])
    db["stats"]["multi_solution_visits"] = sum(1 for v in db["visits"] if len(v["solutions"]) > 1)


def cmd_ingest(rom: str, m64_path: str, tag: Optional[str] = None, workers: int = 4) -> None:
    t0 = time.perf_counter()
    db_p = _db_path(rom)
    db = json.load(open(db_p))
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US

    cand_visits, cand_pads = extract_visit_boundaries(rom, m64_path)
    master_visits = db["visits"]
    m_by_sig = {(v["exit_state"]["stars"], v["exit_state"]["sf"], v["exit_state"]["cs"]): v["idx"] for v in master_visits}

    # Find EVERY visit boundary in cand_m64 that matches a master visit boundary!
    matched: List[Tuple[int, int]] = []  # (cand_idx, master_idx)
    for cv in cand_visits:
        sig = (cv["exit_state"]["stars"], cv["exit_state"]["sf"], cv["exit_state"]["cs"])
        if sig in m_by_sig:
            matched.append((cv["idx"], m_by_sig[sig]))

    if not matched:
        print(f"  [SKIP] {os.path.basename(m64_path)}: no matching castle-landing save boundary found!", flush=True)
        return

    # Load master pads to locate the exact changed span [span_start .. span_end]!
    _, m_pads = jc.load_m64(os.path.join(BASE_DIR, db["master_m64"]))
    m_tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in m_pads]
    c_tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in cand_pads]

    # Find first frame where candidate differs from master
    first_diff = 0
    for i in range(min(len(m_tups), len(c_tups))):
        if m_tups[i] != c_tups[i]:
            first_diff = i
            break
    else:
        first_diff = min(len(m_tups), len(c_tups))

    # Map first_diff -> span_start (master visit containing first_diff)
    span_start = 0
    for mv in master_visits:
        if mv["start_f"] <= first_diff < mv["end_f"]:
            span_start = mv["idx"]
            break

    # Pick the LAST matched boundary in cand_m64 that is >= span_start AND strictly faster (or equal) vs master!
    best_pair = None
    for ci, mi in reversed(matched):
        if mi < span_start:
            continue
        c_end_f = cand_visits[ci]["end_f"]
        m_end_f = master_visits[mi]["end_f"]
        pos_dist = math.dist(cand_visits[ci]["exit_state"]["pos"], master_visits[mi]["exit_state"]["pos"])
        if pos_dist <= 2.0 and c_end_f <= m_end_f:
            best_pair = (ci, mi)
            break

    if best_pair is None:
        # Also allow matching at the very end of cand_m64 if cand_m64 stops right before a painting (e.g. ccm_zone1_minus30f)!
        # Check last matched boundary regardless of pos_dist <= 2.0
        for ci, mi in reversed(matched):
            if mi >= span_start and cand_visits[ci]["end_f"] < master_visits[mi]["end_f"]:
                best_pair = (ci, mi)
                break
    if best_pair is None:
        # Fallback for mid-hub / pre-painting prefix wins (e.g. us_h29_vcutm_sblj_v75_m1f_39856.m64):
        # Match cand's final frame against master's exact (level, area, stars, sf, cs, pos<=2.0u),
        # then splice master[m_align : master_visits[span_end]["end_f"]] to form a complete visit slice!
        gen_al = SM64GameGenerator.from_file(rom_path)
        g_c = gen_al.create_game(); s_c = jc.FastState(g_c, addr)
        for p in cand_pads:
            g_c.step_game(p)
        c_end_sig = (s_c.level, s_c.area, s_c.stars, s_c.save_flags, s_c.course_stars.hex())
        c_end_pos = s_c.pos
        g_m = gen_al.create_game(); s_m = jc.FastState(g_m, addr)
        m_align = None
        lo_m = max(0, len(cand_pads))
        hi_m = min(len(m_pads), len(cand_pads) + 250)
        for f in range(hi_m):
            g_m.step_game(m_pads[f])
            if f + 1 > len(cand_pads):
                if (s_m.level, s_m.area, s_m.stars, s_m.save_flags, s_m.course_stars.hex()) == c_end_sig:
                    if math.dist(s_m.pos, c_end_pos) <= 2.0:
                        m_align = f + 1
                        break
        if m_align is not None:
            # Find which master visit contains m_align!
            span_end = next((mv["idx"] for mv in master_visits if mv["start_f"] <= m_align <= mv["end_f"]), None)
            if span_end is not None and span_end >= span_start:
                c_start_f = master_visits[span_start]["start_f"]
                seg_pads = list(cand_pads[c_start_f:]) + list(m_pads[m_align : master_visits[span_end]["end_f"]])
                delta_f = len(cand_pads) - m_align
                if delta_f < 0:
                    clean_tag = tag or Path(m64_path).stem[:40]
                    sol_id = f"V{span_start:03d}_V{span_end:03d}_{clean_tag}"
                    rel_slice = save_slice_bin(os.path.join(SLICES_DIR, rom, f"{sol_id}.bin"), seg_pads)
                    g_sp = gen_al.create_game()
                    for p in m_pads[:c_start_f]:
                        g_sp.step_game(p)
                    snap = _save_snap(g_sp)
                    tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in seg_pads]
                    dgt_tests = [-1, 1, -2, 2, -4, 4, -8, 8, -16, 16, -32, 32, -64, 64] if span_start > 0 else []
                    rng_tests = [RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 8) + 77) % RNG_CYCLE_LEN] for i in range(8)] if span_start > 0 else []
                    with mp.get_context("spawn").Pool(1, initializer=_init_probe_worker, initargs=(rom_path, rom)) as pool:
                        pr = pool.map(
                            _probe_solution_batch,
                            [[(sol_id, snap, tups, master_visits[span_end]["exit_state"], dgt_tests, rng_tests, False)]],
                        )[0][0]
                    if pr["baseline_ok"]:
                        sols = master_visits[span_start]["solutions"]
                        sols[:] = [s for s in sols if s["sol_id"] != sol_id]
                        sols.append({
                            "sol_id": sol_id, "span_start": span_start, "span_end": span_end,
                            "slice_path": rel_slice, "dur": pr["dur"], "delta_vs_base": delta_f,
                            "entry_cf": pr["entry_cf"], "exit_cf": pr["exit_cf"],
                            "gt_mod": pr["gt_mod"], "pass_dgts": pr["pass_dgts"], "pass_gt_mods": pr["pass_gt_mods"],
                            "is_rng_invariant": pr["is_rng_invariant"], "is_rng_linear": pr["is_rng_linear"],
                            "base_in_rng": pr["base_in_rng"], "base_out_rng": pr["base_out_rng"],
                            "base_in_gt": pr["base_in_gt"], "base_out_gt": pr["base_out_gt"],
                            "base_delta_rng": pr["base_delta_rng"], "transfer_map": pr["transfer_map"],
                            "zero_f_toggles": [], "source_m64": os.path.relpath(m64_path, BASE_DIR),
                        })
                        _recompute_db_stats(db)
                        _atomic_write_json(db_p, db, indent=2)
                        print(
                            f"  [INGESTED HUB-ALIGN] {sol_id}: V{span_start:03d}..V{span_end:03d} "
                            f"dur={pr['dur']} ({delta_f:+d}f!) | gt_mod={pr['gt_mod']} rng_inv={pr['is_rng_invariant']} "
                            f"cf={hex(pr['entry_cf'])}->{hex(pr['exit_cf'])} | {time.perf_counter()-t0:.1f}s",
                            flush=True,
                        )
                        return
                    else:
                        print(f"  [SKIP] {os.path.basename(m64_path)}: hub-aligned at {m_align} ({delta_f:+d}f) but splice through V{span_end:03d} failed (ed={pr['end_dist']}u)!", flush=True)
                        return
        print(f"  [SKIP] {os.path.basename(m64_path)}: no faster matched boundary >= V{span_start:03d}!", flush=True)
        return

    ci_end, span_end = best_pair
    c_start_f = master_visits[span_start]["start_f"]
    c_end_f = cand_visits[ci_end]["end_f"]
    m_dur = master_visits[span_end]["end_f"] - master_visits[span_start]["start_f"]
    c_dur = c_end_f - c_start_f
    delta_f = c_dur - m_dur

    if delta_f >= 0:
        print(f"  [SKIP] {os.path.basename(m64_path)}: V{span_start:03d}..V{span_end:03d} delta={delta_f:+d}f (not faster)", flush=True)
        return

    # Save binary slice & probe its exact (gt_mod, pass_gt_mods, is_rng_invariant, transfer_map)!
    clean_tag = tag or Path(m64_path).stem[:40]
    sol_id = f"V{span_start:03d}_V{span_end:03d}_{clean_tag}"
    slice_dir = os.path.join(SLICES_DIR, rom)
    seg_pads = cand_pads[c_start_f:c_end_f]
    rel_slice = save_slice_bin(os.path.join(slice_dir, f"{sol_id}.bin"), seg_pads)

    # Snapshot exact state at c_start_f (from master prefix 0..c_start_f, which is bit-identical to cand[:c_start_f]!)
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    for p in m_pads[:c_start_f]:
        g.step_game(p)
    snap = _save_snap(g)

    tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in seg_pads]
    dgt_tests = [-1, 1, -2, 2, -4, 4, -8, 8, -16, 16, -32, 32, -64, 64]
    rng_tests = [RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 8) + 77) % RNG_CYCLE_LEN] for i in range(8)]
    if span_start == 0:
        dgt_tests = []
        rng_tests = []

    w = 1
    with mp.get_context("spawn").Pool(w, initializer=_init_probe_worker, initargs=(rom_path, rom)) as pool:
        pr = pool.map(
            _probe_solution_batch,
            [[(sol_id, snap, tups, master_visits[span_end]["exit_state"], dgt_tests, rng_tests, False)]],
        )[0][0]

    if not pr["baseline_ok"]:
        print(f"  [WARN] {sol_id}: replay baseline_ok=False (ed={pr['end_dist']}u) — skipped!", flush=True)
        return

    # Deduplicate by sol_id (replace only same sol_id; NEVER overwrite other solutions!)
    sols = master_visits[span_start]["solutions"]
    sols[:] = [s for s in sols if s["sol_id"] != sol_id]
    sols.append({
        "sol_id": sol_id,
        "span_start": span_start,
        "span_end": span_end,
        "slice_path": rel_slice,
        "dur": pr["dur"],
        "delta_vs_base": delta_f,
        "entry_cf": pr["entry_cf"],
        "exit_cf": pr["exit_cf"],
        "gt_mod": pr["gt_mod"],
        "pass_dgts": pr["pass_dgts"],
        "pass_gt_mods": pr["pass_gt_mods"],
        "is_rng_invariant": pr["is_rng_invariant"],
        "is_rng_linear": pr["is_rng_linear"],
        "base_in_rng": pr["base_in_rng"],
        "base_out_rng": pr["base_out_rng"],
        "base_in_gt": pr["base_in_gt"],
        "base_out_gt": pr["base_out_gt"],
        "base_delta_rng": pr["base_delta_rng"],
        "transfer_map": pr["transfer_map"],
        "zero_f_toggles": [],
        "source_m64": os.path.relpath(m64_path, BASE_DIR),
    })

    _recompute_db_stats(db)
    _atomic_write_json(db_p, db, indent=2)
    export_hashmap(rom, db)
    print(
        f"  [INGESTED] {sol_id}: V{span_start:03d}..V{span_end:03d} ({master_visits[span_start]['course']}..{master_visits[span_end]['course']}) "
        f"dur={pr['dur']} ({delta_f:+d}f!) | gt_mod={pr['gt_mod']} rng_inv={pr['is_rng_invariant']} "
        f"out_rng=0x{pr['base_out_rng']:04x} (vs base 0x{master_visits[span_end]['exit_state']['rng']:04x}) | {time.perf_counter()-t0:.1f}s",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 3: `ingest-class-c` — Ingest Verified Class-C 0f gt-1 Absorbers
# ---------------------------------------------------------------------------

def cmd_ingest_class_c(rom: str) -> None:
    if rom != "us":
        print("Class-C absorbers currently verified on US (HMC:100c f=57236, THI:100c f=96145).")
        return
    db_p = _db_path(rom)
    db = json.load(open(db_p))
    _, m_pads = jc.load_m64(jc.US_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = gen.create_game()
    slice_dir = os.path.join(SLICES_DIR, rom)

    # Verified Class-C 0f gt-1 absorbers:
    # 1) US HMC:100c (contains f=57236): GamePad(32768, -73, 44)
    # 2) US THI:100c (contains f=96145): stick_x += 28
    p_thi = m_pads[96145]
    thi_pad = GamePad(p_thi.button, max(-128, min(127, p_thi.stick_x + 28)), p_thi.stick_y)
    patches = [
        ("classc_gtm1_hmc100c", 57236, GamePad(32768, -73, 44)),
        ("classc_gtm1_thi100c", 96145, thi_pad),
    ]
    cur_f = 0
    for tag, abs_f, new_pad in patches:
        v = next((x for x in db["visits"] if x["start_f"] <= abs_f < x["end_f"]), None)
        if v is None:
            continue
        while cur_f < v["start_f"]:
            g.step_game(m_pads[cur_f])
            cur_f += 1
        snap = _save_snap(g)
        seg = list(m_pads[v["start_f"] : v["end_f"]])
        seg[abs_f - v["start_f"]] = new_pad
        sol_id = f"{v['visit_id']}_{tag}"
        rel_slice = save_slice_bin(os.path.join(slice_dir, f"{sol_id}.bin"), seg)
        tups = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in seg]
        dgt_tests = [-1, -2, -4, -8, -16, -32, -64, 1, 2, 4, 8]
        with mp.get_context("spawn").Pool(1, initializer=_init_probe_worker, initargs=(jc.US_ROM, "us")) as pool:
            pr = pool.map(_probe_solution_batch, [[(sol_id, snap, tups, v["exit_state"], dgt_tests, [], False)]])[0][0]
        if -1 not in pr["pass_dgts"]:
            print(f"  [WARN] {sol_id}: dgt=-1 did not pass! pass_dgts={pr['pass_dgts']}", flush=True)
            continue
        sols = v["solutions"]
        sols[:] = [s for s in sols if s["sol_id"] != sol_id]
        sols.append({
            "sol_id": sol_id,
            "span_start": v["idx"],
            "span_end": v["idx"],
            "slice_path": rel_slice,
            "dur": pr["dur"],
            "delta_vs_base": 0,
            "entry_cf": pr["entry_cf"],
            "exit_cf": pr["exit_cf"],
            "gt_mod": pr["gt_mod"],
            "pass_dgts": pr["pass_dgts"],
            "pass_gt_mods": pr["pass_gt_mods"],
            "is_rng_invariant": False,
            "is_rng_linear": False,
            "base_in_rng": pr["base_in_rng"],
            "base_out_rng": pr["transfer_map"][0]["out_rng"] if pr["transfer_map"] else v["exit_state"]["rng"],
            "base_in_gt": pr["base_in_gt"],
            "base_out_gt": pr["base_out_gt"],
            "base_delta_rng": 0,
            "transfer_map": pr["transfer_map"],
            "zero_f_toggles": [],
            "source_m64": f"class_c_0f_absorber@{abs_f}",
        })
        print(f"  [INGESTED CLASS-C] {sol_id} ({v['course']}): covers dgt={pr['pass_dgts']} (gt_mods={pr['pass_gt_mods']}) at 0f cost!", flush=True)

    _recompute_db_stats(db)
    _atomic_write_json(db_p, db, indent=2)
    export_hashmap(rom, db)


def export_hashmap(rom: str, db: Optional[Dict[str, Any]] = None) -> str:
    """Export standalone lightweight consolidation hashmap (ZERO replay bytes!).

    Every entry maps `(visit_id, in_rng, in_gt_mod64, in_cf)` -> list of Pareto-fastest
    output records, each carrying `frame_time` (`dur`), `abs_exit_frame`, `delta_vs_base`,
    `(out_rng, out_gt_mod64, out_cf)`, `sol_id`, and `replay_ref` (inside `replays/slices/`).
    Consolidators fetch ONLY this tiny JSON to prune slower candidates without downloading replays!
    """
    if db is None:
        db = json.load(open(_db_path(rom)))
    entries: Dict[str, List[Dict[str, Any]]] = {}
    invariant_visits: Dict[str, Dict[str, Any]] = {}
    for v in db.get("visits", []):
        vid = v["visit_id"]
        start_f = int(v.get("start_f", 0))
        for s in v.get("solutions", []):
            dur = int(s["dur"])
            rel_slice = s.get("slice_path", "")
            replay_ref = f"replays/slices/{rom}/{os.path.basename(rel_slice)}" if rel_slice else ""
            span_end_vid = f"V{int(s.get('span_end', v['idx'])):03d}"
            # Track fastest RNG+GT invariant shortcut per visit
            if s.get("is_rng_invariant") and int(s.get("gt_mod", 1)) == 1 and int(s.get("span_end", v["idx"])) == int(v["idx"]):
                cur_inv = invariant_visits.get(vid)
                if cur_inv is None or dur < cur_inv["frame_time"]:
                    invariant_visits[vid] = {
                        "frame_time": dur,
                        "abs_exit_frame": start_f + dur,
                        "delta_vs_base": int(s.get("delta_vs_base", 0)),
                        "entry_cf": int(s.get("entry_cf", 0)),
                        "exit_cf": int(s.get("exit_cf", 0)),
                        "base_delta_rng": int(s.get("base_delta_rng", 0)),
                        "sol_id": s["sol_id"],
                        "replay_ref": replay_ref,
                    }
            tm = s.get("transfer_map") or []
            if not tm:
                tm = [{
                    "in_rng": int(s.get("base_in_rng", 0)),
                    "in_gt_mod64": int(s.get("base_in_gt", 0)) % 64,
                    "out_rng": int(s.get("base_out_rng", 0)),
                    "out_gt_mod64": int(s.get("base_out_gt", 0)) % 64,
                    "out_cf": int(s.get("exit_cf", 0)),
                    "dur": dur,
                }]
            for row in tm:
                row_dur = int(row.get("dur", dur))
                key = f"{vid}|0x{int(row['in_rng']):04x}|{int(row['in_gt_mod64'])}|{int(s.get('entry_cf', 0))}"
                rec = {
                    "frame_time": row_dur,
                    "abs_exit_frame": start_f + row_dur,
                    "delta_vs_base": int(s.get("delta_vs_base", 0)),
                    "span_end": span_end_vid,
                    "out_rng": f"0x{int(row['out_rng']):04x}",
                    "out_gt_mod64": int(row["out_gt_mod64"]),
                    "out_cf": int(row.get("out_cf", s.get("exit_cf", 0))),
                    "sol_id": s["sol_id"],
                    "replay_ref": replay_ref,
                }
                bucket = entries.setdefault(key, [])
                # Keep fastest per unique (span_end, out_rng, out_gt_mod64, out_cf)
                sig = (rec["span_end"], rec["out_rng"], rec["out_gt_mod64"], rec["out_cf"])
                replaced = False
                for i, old in enumerate(bucket):
                    if (old["span_end"], old["out_rng"], old["out_gt_mod64"], old["out_cf"]) == sig:
                        if rec["frame_time"] < old["frame_time"]:
                            bucket[i] = rec
                        replaced = True
                        break
                if not replaced:
                    bucket.append(rec)
                bucket.sort(key=lambda x: x["frame_time"])
    out_path = os.path.join(os.path.dirname(_db_path(rom)), f"hashmap_{rom}.json")
    payload = {
        "schema": "venturi_segment_hashmap_v1",
        "rom": rom,
        "master_frames": db.get("master_frames"),
        "num_visits": len(db.get("visits", [])),
        "num_keys": len(entries),
        "num_invariant_visits": len(invariant_visits),
        "replays_root": f"gdrive:sm64_rclone/replays/slices/{rom}",
        "invariant_visits": invariant_visits,
        "hashmap": entries,
    }
    _atomic_write_json(out_path, payload, separators=(",", ":"))
    print(f"  [HASHMAP] {out_path} ({len(entries)} keys, {len(invariant_visits)} inv visits, {os.path.getsize(out_path)/1024:.1f} KB)", flush=True)
    return out_path


def main() -> None:
    ap = argparse.ArgumentParser(description="General Segment-Solutions Mapping DB (JP & US)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--rom", required=True, choices=("jp", "us"))
    p_init.add_argument("--workers", type=int, default=4)

    p_ing = sub.add_parser("ingest")
    p_ing.add_argument("--rom", required=True, choices=("jp", "us"))
    p_ing.add_argument("--m64", required=True)
    p_ing.add_argument("--tag", default=None)
    p_ing.add_argument("--workers", type=int, default=4)

    p_cc = sub.add_parser("ingest-class-c")
    p_cc.add_argument("--rom", required=True, choices=("jp", "us"))

    p_hm = sub.add_parser("export-hashmap")
    p_hm.add_argument("--rom", required=True, choices=("jp", "us"))

    args = ap.parse_args()
    if args.cmd == "init":
        cmd_init(args.rom, workers=args.workers)
        export_hashmap(args.rom)
    elif args.cmd == "ingest":
        cmd_ingest(args.rom, args.m64, tag=args.tag, workers=args.workers)
    elif args.cmd == "ingest-class-c":
        cmd_ingest_class_c(args.rom)
    elif args.cmd == "export-hashmap":
        export_hashmap(args.rom)


if __name__ == "__main__":
    main()
