#!/usr/bin/env python3
"""Mid-Level RNG Critical-Event Decomposition & Passing-Basin Mapper (JP & US 100c Gates).

For every RNG-critical 100c course (`HMC, SL, BoB, BBH, SSL, TTM, THI, WDW, JRB`,
plus `WF` for completeness), performs a 2-stage coarse-to-fine mid-level RNG
decomposition:
  1. Coarse sweep every `120f` across `[entry_f .. exit_f]` (`32` seeds/checkpoint)
     to map the survival curve `rel -> pass_rate%` (finding where entry needles
     like `0.009%` open up into wide `5%..60%` mid-level basins before the final
     RNG roll, and where the level becomes `100%` RNG-invariant!).
  2. Fine `15f`-resolution zoom around the final RNG transition to pinpoint the
     exact `sweet_spot_f` right before the last RNG roll(s).
  3. High-resolution `2,048`-seed passing-basin scan at `sweet_spot_f` (4 `nice -n 10`
     `spawn` workers) emitting exact `target_seeds`, 3D choke box, coin/star bounds,
     and ready-to-wire `RngLens` JSON!

Usage:
  nice -n 10 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
      tools/gpu_matrix/decompose_midlevel_rng.py --rom jp --workers 4 \
      --out runs/gpu_gates/midlevel_decomposed_jp.json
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
sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
sys.path.insert(0, TOOLS_DIR)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

LEVEL_NAMES = {
    4: "BBH", 5: "CCM", 7: "HMC", 8: "SSL", 9: "BoB",
    10: "SL", 11: "WDW", 12: "JRB", 13: "THI", 14: "TTC",
    15: "RR", 22: "LLL", 23: "DDD", 24: "WF", 36: "TTM",
}
TARGET_LEVELS = (7, 10, 9, 4, 8, 36, 13, 11, 12)  # HMC, SL, BoB, BBH, SSL, TTM, THI, WDW, JRB


def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def save_snapshot(game: Any) -> Tuple[bytes, bytes, int]:
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    stack_len = ro.start if ro.stop > ro.start else 0
    heap_start = ro.stop if ro.stop > ro.start else 0
    heap_len = total - heap_start
    stack = ctypes.string_at(base, stack_len) if stack_len > 0 else b""
    heap = ctypes.string_at(base + heap_start, heap_len)
    return (stack, heap, heap_start)


def load_snapshot(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    stack, heap, heap_start = snap
    base = _mem_base(game)
    if stack:
        ctypes.memmove(base, stack, len(stack))
    if heap:
        ctypes.memmove(base + heap_start, heap, len(heap))


def write_mem(game: Any, addr: int, data: bytes) -> None:
    ctypes.memmove(_mem_base(game) + addr, data, len(data))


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


_W: Dict[str, Any] = {}


def _init_worker(rom_path: str, rom_tag: str):
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    _W["g"] = g
    _W["st"] = st
    _W["rng_addr"] = addr["gRandomSeed16"]


def _eval_seeds_worker(job):
    snap, seg_tups, ref_end, abort_ms, seeds = job
    g = _W["g"]
    st = _W["st"]
    rng_addr = _W["rng_addr"]
    pads = [GamePad(b, sx, sy) for (b, sx, sy) in seg_tups]
    hits = []
    for s in seeds:
        load_snapshot(g, snap)
        write_mem(g, rng_addr, struct.pack("<H", s & 0xFFFF))
        ok = True
        for k, p in enumerate(pads):
            g.step_game(p)
            if abort_ms and (k + 1) in abort_ms:
                rl, ra, rc, rs, rp = abort_ms[k + 1]
                if (
                    (rl is not None and st.level != rl)
                    or st.coins < rc
                    or st.stars < rs
                    or math.dist(st.pos, rp) > 40.0
                ):
                    ok = False
                    break
        if not ok:
            continue
        if (
            st.level == ref_end["level"]
            and st.area == ref_end["area"]
            and st.stars == ref_end["stars"]
            and st.save_flags == ref_end["sf"]
            and st.course_stars == ref_end["cs"]
            and math.dist(st.pos, ref_end["pos"]) <= 1.0
        ):
            hits.append(int(s))
    return hits


def _test_checkpoint(pool, workers: int, snap, seg_tups, ref_end, abort_ms, seeds: List[int]) -> List[int]:
    if workers <= 1 or len(seeds) < 16:
        return _eval_seeds_worker((snap, seg_tups, ref_end, abort_ms, seeds))
    jobs = [(snap, seg_tups, ref_end, abort_ms, seeds[i::workers]) for i in range(workers)]
    return [h for sub in pool.map(_eval_seeds_worker, jobs) for h in sub]


def decompose_visit(
    pool,
    workers: int,
    g_main,
    st_main,
    pads: Sequence[GamePad],
    pads_tup: Sequence[Tuple[int, int, int]],
    visit: Dict[str, Any],
    rom_tag: str,
    n_basin_seeds: int = 2048,
    basins_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Decompose one 100c visit `[entry_f .. exit_f]` into exact mid-level RNG roll(s) + passing basin."""
    t0 = time.perf_counter()
    entry_f = int(visit["entry_f"])
    exit_f = min(int(visit["exit_f"]), len(pads))
    lv_id = int(visit["level"])
    cname = LEVEL_NAMES.get(lv_id, f"L{lv_id}")
    dur = exit_f - entry_f

    # Step main game to entry_f (caller keeps g_main sequential from frame 0!)
    # We'll assume caller steps g_main to entry_f before calling.
    snaps: Dict[int, Tuple[Any, Dict[str, Any]]] = {}
    coarse_rels = [0] + list(range(120, dur - 80, 120))
    for rel in range(dur):
        if rel in coarse_rels:
            snaps[rel] = (
                save_snapshot(g_main),
                {
                    "frame": entry_f + rel,
                    "rel": rel,
                    "level": st_main.level,
                    "area": st_main.area,
                    "stars": st_main.stars,
                    "coins": st_main.coins,
                    "pos": [round(x, 2) for x in st_main.pos],
                    "rng": int(st_main.rng),
                    "rng_hex": f"0x{st_main.rng:04x}",
                    "action": hex(st_main.action),
                },
            )
        g_main.step_game(pads[entry_f + rel])

    ref_end = {
        "frame": exit_f,
        "level": st_main.level,
        "area": st_main.area,
        "stars": st_main.stars,
        "sf": st_main.save_flags,
        "cs": st_main.course_stars,
        "pos": st_main.pos,
        "rng": int(st_main.rng),
    }

    # Build 32 evenly-spaced probe seeds (excluding baseline so we measure true basin density!)
    probe32 = [int(RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 32) + 37) % RNG_CYCLE_LEN]) for i in range(32)]

    # 1. Coarse profile every 120f
    profile: List[Dict[str, Any]] = []
    for rel in coarse_rels:
        snap, info = snaps[rel]
        seg_t = pads_tup[entry_f + rel : exit_f]
        hits = _test_checkpoint(pool, workers, snap, seg_t, ref_end, None, probe32)
        pct = round(100.0 * len(hits) / len(probe32), 2)
        profile.append({"rel": rel, "frame": entry_f + rel, "coins": info["coins"], "pass_32": len(hits), "pct": pct})

    # Find transition where pass rate becomes 100% (32/32) AND last checkpoint < 100%
    first_100_idx = None
    for idx, p in enumerate(profile):
        if p["pass_32"] == len(probe32) and all(q["pass_32"] == len(probe32) for q in profile[idx:]):
            first_100_idx = idx
            break

    entry_pct = profile[0]["pct"]
    if first_100_idx == 0:
        # Entire visit is already 100% RNG-invariant at entry!
        return {
            "rom": rom_tag,
            "course": cname,
            "level": lv_id,
            "entry_f": entry_f,
            "exit_f": exit_f,
            "dur": dur,
            "status": "ALREADY_100PCT_RNG_INVARIANT",
            "entry_pass_pct_32": entry_pct,
            "profile_coarse": profile,
            "elapsed_s": round(time.perf_counter() - t0, 2),
        }

    # Zoom in at 15f steps inside the last transition [lo_rel .. hi_rel] where pass rate < 100% -> 100%!
    if first_100_idx is not None and first_100_idx > 0:
        lo_rel = profile[first_100_idx - 1]["rel"]
        hi_rel = profile[first_100_idx]["rel"]
    else:
        lo_rel = profile[-2]["rel"] if len(profile) >= 2 else 0
        hi_rel = dur - 20

    # Replay from lo_rel to hi_rel to capture 15f snapshots
    lo_snap, _ = snaps[lo_rel]
    load_snapshot(g_main, lo_snap)
    fine_rels = list(range(lo_rel, hi_rel + 1, 15))
    fine_snaps: Dict[int, Tuple[Any, Dict[str, Any]]] = {}
    for rel in range(lo_rel, hi_rel + 1):
        if rel in fine_rels:
            fine_snaps[rel] = (
                save_snapshot(g_main),
                {
                    "frame": entry_f + rel,
                    "rel": rel,
                    "level": st_main.level,
                    "area": st_main.area,
                    "stars": st_main.stars,
                    "coins": st_main.coins,
                    "pos": [round(x, 2) for x in st_main.pos],
                    "rng": int(st_main.rng),
                    "rng_hex": f"0x{st_main.rng:04x}",
                    "action": hex(st_main.action),
                },
            )
        if entry_f + rel < exit_f:
            g_main.step_game(pads[entry_f + rel])

    # Restore g_main to exit_f so caller can continue cleanly to next visit!
    for f in range(entry_f + hi_rel + 1, exit_f):
        g_main.step_game(pads[f])

    fine_profile = []
    for rel in fine_rels:
        snap, info = fine_snaps[rel]
        seg_t = pads_tup[entry_f + rel : exit_f]
        hits = _test_checkpoint(pool, workers, snap, seg_t, ref_end, None, probe32)
        fine_profile.append({
            "rel": rel,
            "frame": entry_f + rel,
            "coins": info["coins"],
            "pos": info["pos"],
            "pass_32": len(hits),
            "pct": round(100.0 * len(hits) / len(probe32), 2),
        })

    # Pick sweet_spot: the LAST fine checkpoint strictly < 100% (ideally with pass_32 > 0, else last < 100%)
    non100 = [fp for fp in fine_profile if fp["pass_32"] < len(probe32)]
    sweet_fp = non100[-1] if non100 else fine_profile[0]
    first_inv_fp = next((fp for fp in fine_profile if fp["rel"] > sweet_fp["rel"] and fp["pass_32"] == len(probe32)), None)

    # Also check if an earlier coarse checkpoint had an intermediate sweet spot (if sweet_fp has pass_32 == 0)
    sweet_rel = sweet_fp["rel"]
    sweet_snap, sweet_info = fine_snaps[sweet_rel]

    # Build tight early-abort milestones for [sweet_rel .. dur] so 2,048-seed scan is super fast!
    load_snapshot(g_main, sweet_snap)
    rem_dur = dur - sweet_rel
    abort_rels = sorted({int(rem_dur * frac) for frac in (0.25, 0.50, 0.75) if int(rem_dur * frac) > 15})
    abort_ms = {}
    for k in range(rem_dur):
        g_main.step_game(pads[entry_f + sweet_rel + k])
        if (k + 1) in abort_rels:
            abort_ms[k + 1] = (
                st_main.level if st_main.level not in (6, 16, 26) else None,
                st_main.area,
                max(0, st_main.coins - 10) if st_main.coins >= 12 else 0,
                max(0, st_main.stars - 1),
                st_main.pos,
            )

    # 3. High-resolution 2,048-seed passing-basin scan at sweet_spot_f!
    stride = max(1, RNG_CYCLE_LEN // max(1, n_basin_seeds))
    seeds_2k = [sweet_info["rng"]]
    seen_s = {sweet_info["rng"]}
    for i in range(n_basin_seeds):
        s = int(RNG_FROM_INDEX[(i * stride) % RNG_CYCLE_LEN])
        if s not in seen_s:
            seen_s.add(s)
            seeds_2k.append(s)

    seg_sweet = pads_tup[entry_f + sweet_rel : exit_f]
    basin_hits = sorted(set(_test_checkpoint(pool, workers, sweet_snap, seg_sweet, ref_end, abort_ms, seeds_2k)))
    basin_pct = round(100.0 * len(basin_hits) / len(seeds_2k), 3)

    # Fast entry baseline check (64 seeds with mid-course abort so it takes <2s!)
    entry_snap, entry_info = snaps[0]
    probe64 = [entry_info["rng"]] + [int(RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 64) + 19) % RNG_CYCLE_LEN]) for i in range(64)]
    entry_abort = {
        int(dur * 0.25): (None, 1, 0, 0, snaps[min(coarse_rels, key=lambda r: abs(r - int(dur * 0.25)))][1]["pos"]),
    } if coarse_rels else None
    # Use coarse profile[0] + probe64 without fragile abort on area change
    entry_hits = _test_checkpoint(pool, workers, entry_snap, pads_tup[entry_f:exit_f], ref_end, None, probe64)
    entry_pct_256 = round(100.0 * len(set(entry_hits)) / len(set(probe64)), 3)

    lens_name = f"{rom_tag.upper()}_{cname}100c_MidRel{sweet_rel}_Rng"
    rng_lens = {
        "kind": "RngLens",
        "name": lens_name,
        "doc": (
            f"Mid-level RNG decomposition for {rom_tag.upper()} {cname}:100c at rel={sweet_rel} (f={sweet_info['frame']}, "
            f"L{sweet_info['level']}A{sweet_info['area']}, {sweet_info['coins']}c): "
            f"{len(basin_hits)}/{len(seeds_2k)} ({basin_pct:.2f}%) pass vs {entry_pct_256:.2f}% at entry; "
            f"100% RNG-invariant from rel={first_inv_fp['rel'] if first_inv_fp else 'end'}."
        ),
        "params": {
            "level": sweet_info["level"],
            "area": sweet_info["area"],
            "center": [round(sweet_info["pos"][0], 1), round(sweet_info["pos"][1], 1), round(sweet_info["pos"][2], 1)],
            "radius": 350.0,
            "min_stars": sweet_info["stars"],
            "max_stars": sweet_info["stars"],
            "min_coins": max(0, sweet_info["coins"] - 5),
            "max_coins": sweet_info["coins"] + 5,
            "controllable_only": True,
            "rng_buckets": 12,
            "gt_mod": 0,
            "target_seeds": basin_hits,
        },
    }

    basin_file = None
    if basins_dir:
        os.makedirs(basins_dir, exist_ok=True)
        basin_file = os.path.join(basins_dir, f"{rom_tag}_{cname.lower()}100c_rel{sweet_rel}.json")
        with open(basin_file, "w") as bf:
            json.dump({
                "rom": rom_tag, "course": cname, "level": lv_id,
                "sweet_spot": sweet_info, "screened": len(seeds_2k),
                "passing_count": len(basin_hits), "pass_rate_pct": basin_pct,
                "target_seeds": basin_hits, "rng_lens": rng_lens,
            }, bf, indent=2)

    return {
        "rom": rom_tag,
        "course": cname,
        "level": lv_id,
        "entry_f": entry_f,
        "exit_f": exit_f,
        "dur": dur,
        "status": "DECOMPOSED",
        "entry_pass_pct_256": entry_pct_256,
        "sweet_spot": sweet_info,
        "first_100pct_invariant_rel": first_inv_fp["rel"] if first_inv_fp else None,
        "sweet_spot_screened": len(seeds_2k),
        "sweet_spot_passing": len(basin_hits),
        "sweet_spot_pass_pct": basin_pct,
        "widening_factor_vs_entry": round(basin_pct / max(entry_pct_256, 0.009), 1),
        "class_B_invariant_tail_frames": (dur - first_inv_fp["rel"]) if first_inv_fp else 0,
        "basin_file": basin_file,
        "profile_coarse": profile,
        "profile_fine": fine_profile,
        "rng_lens": rng_lens,
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Mid-Level RNG Decomposition for ALL 100c Needle Gates")
    ap.add_argument("--rom", required=True, choices=("jp", "us"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-seeds", type=int, default=2048)
    ap.add_argument("--courses", default=None, help="Optional comma-separated course names (e.g. HMC,SL,BoB)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t_all = time.perf_counter()
    v100_path = os.path.join(BASE_DIR, "runs/gpu_gates/visits_100c_jp_us.json")
    v100 = json.load(open(v100_path))[args.rom]
    filter_set = {c.strip().upper() for c in args.courses.split(",")} if args.courses else None

    target_visits = []
    for v in v100:
        lv = int(v["level"])
        cn = LEVEL_NAMES.get(lv, f"L{lv}")
        if filter_set is not None:
            if cn.upper() in filter_set:
                target_visits.append(v)
        elif lv in TARGET_LEVELS:
            target_visits.append(v)
    target_visits.sort(key=lambda v: v["entry_f"])

    rom_path = jc.JP_ROM if args.rom == "jp" else jc.US_ROM
    m64_path = os.path.join(BASE_DIR, "runs/ds_swarm/master_live_120star_jp.m64") if args.rom == "jp" else jc.US_M64
    addr = jc.JP if args.rom == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads]

    gen = SM64GameGenerator.from_file(rom_path)
    g_main = gen.create_game()
    st_main = jc.FastState(g_main, addr)
    cur_f = 0

    w = max(1, min(4, args.workers))
    basins_dir = os.path.join(BASE_DIR, "runs/gpu_gates/basins")
    results = []
    lenses = []

    with mp.get_context("spawn").Pool(w, initializer=_init_worker, initargs=(rom_path, args.rom)) as pool:
        for v in target_visits:
            ef = int(v["entry_f"])
            while cur_f < ef:
                g_main.step_game(pads[cur_f])
                cur_f += 1
            res = decompose_visit(
                pool, w, g_main, st_main, pads, pads_tup, v, args.rom,
                n_basin_seeds=args.n_seeds, basins_dir=basins_dir,
            )
            cur_f = min(int(v["exit_f"]), len(pads))
            results.append(res)
            if "rng_lens" in res:
                lenses.append(res["rng_lens"])
            if res["status"] == "DECOMPOSED":
                ss = res["sweet_spot"]
                print(
                    f"[{args.rom.upper()} {res['course']:3s}:100c] entry={res['entry_pass_pct_256']:6.2f}% -> "
                    f"mid rel={ss['rel']:4d} (f={ss['frame']:6d}, {ss['coins']:2d}c): "
                    f"{res['sweet_spot_passing']:4d}/{res['sweet_spot_screened']} ({res['sweet_spot_pass_pct']:6.2f}%, "
                    f"{res['widening_factor_vs_entry']:5.1f}x!) | 100%_inv_from=rel+{res['first_100pct_invariant_rel']} "
                    f"(ClassB tail={res['class_B_invariant_tail_frames']}f) | {res['elapsed_s']}s",
                    flush=True,
                )
            else:
                print(f"[{args.rom.upper()} {res['course']:3s}:100c] {res['status']} ({res['elapsed_s']}s)", flush=True)

    payload = {
        "rom": args.rom,
        "m64": m64_path,
        "elapsed_s": round(time.perf_counter() - t_all, 2),
        "n_courses": len(results),
        "courses": [
            {k: v for k, v in r.items() if k != "rng_lens"} for r in results
        ],
        "lenses": lenses,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fp:
        json.dump(payload, fp, indent=2)
    print(f"\nSaved {args.out} ({len(lenses)} lenses, {payload['elapsed_s']}s total)", flush=True)


if __name__ == "__main__":
    main()
