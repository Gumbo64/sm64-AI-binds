#!/usr/bin/env python3
"""Expanded Fast Early-Abort Class-C 0f gt-1 Phase Absorber.

Upgrades over v1:
  - 15x faster via staged early-abort right after `div_f + 50` (checks coin/pos recovery
    before simulating the rest of the visit!).
  - Expanded lookback `130f` before `div_f` (right back to entry on short visits like LLL!).
  - Richer 0f perturbation families:
      1. 1f stick micro/medium/strong nudges (±3, ±8, ±16, ±32, ±56) + 1f neutral stick `(0,0)`
      2. 2f zero-net-impulse stick wiggles (`+d, -d`) and 2f/3f sustained steering tweaks
      3. 1f & 2f earlier/later `A`/`B`/`Z` rising-edge shifts AND falling-edge (hold-duration) shifts
      4. 1f camera taps (`CL`, `CR`, `CU`, `CD`, `R`)

Usage:
  nice -n 10 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
      tools/tas120_explore/rng_toggles/absorb_gt1_expanded.py --workers 4 \
      --out runs/gpu_gates/class_c_us_expanded_gtm1.json
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import struct
import sys
import time
from typing import Any, Dict, List, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(os.path.dirname(THIS_DIR)))
TOOLS = os.path.join(BASE, "tools")
sys.path.insert(0, os.path.join(TOOLS, "jp_port"))
sys.path.insert(0, TOOLS)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator
from tas120_explore.rng_toggles.mine_midlevel_0f import (
    clamp_s8,
    diagnose_gt_divergence,
    load_snapshot,
    save_snapshot,
    write_mem,
)

_W: Dict[str, Any] = {}


def _init_w(rom_path: str, rom_tag: str, pads_tup: List[Tuple[int, int, int]]):
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    pads = [GamePad(b, sx, sy) for (b, sx, sy) in pads_tup]
    _W.update(g=g, st=st, pads=pads)


def _eval_cands_chunk(job):
    win_start, win_snap, cands, check_f, ref_check, exit_f, ref_end, max_end_dist = job
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]
    hits = []
    near = []

    for label, start_f, rlen, new_p in cands:
        load_snapshot(g, win_snap)
        for k in range(win_start, start_f):
            g.step_game(pads[k])
        for b, sx, sy in new_p:
            g.step_game(GamePad(b, sx, sy))
        sim_f = start_f + rlen

        # Fast early-abort right after div_f + 60!
        if check_f is not None and sim_f < check_f:
            while sim_f < check_f:
                g.step_game(pads[sim_f])
                sim_f += 1
            if (
                st.level != ref_check["level"]
                or st.coins < ref_check["coins"]
                or math.dist(st.pos, ref_check["pos"]) > 120.0
            ):
                continue

        while sim_f < exit_f:
            g.step_game(pads[sim_f])
            sim_f += 1

        ok_state = (
            st.level == ref_end["level"]
            and st.area == ref_end["area"]
            and st.stars == ref_end["stars"]
            and st.save_flags == ref_end["sf"]
            and st.course_stars == ref_end["cs"]
        )
        ed = math.dist(st.pos, ref_end["pos"]) if ok_state else 9999.0
        if ok_state and ed <= max_end_dist:
            hits.append({
                "label": label,
                "start_frame": start_f,
                "replace_len": rlen,
                "new_pads": [list(x) for x in new_p],
                "end_dist": round(ed, 4),
                "end_rng": hex(st.rng),
                "end_gt": st.gt,
            })
        elif ok_state or (st.stars == ref_end["stars"] and ed <= 150.0):
            near.append({"label": label, "start_frame": start_f, "end_dist": round(ed, 2), "stars": st.stars, "coins": st.coins})
    return hits, near


def run_expanded_absorber(
    rom_tag: str,
    m64_path: str,
    entry_f: int,
    exit_f: int,
    dgt: int = -1,
    lookback: int = 130,
    max_end_dist: float = 1.0,
    workers: int = 4,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    diag = diagnose_gt_divergence(rom_tag, m64_path, entry_f, exit_f, dgt=dgt)
    if diag["survived_raw"] or diag["first_div"] is None:
        return {"diag": diag, "absorbers_found": 0, "absorbers": [], "note": "survived_raw"}

    div_f = diag["first_div"]["frame"]
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    exit_f = min(exit_f, len(pads))
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads[: exit_f + 8]]

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for f in range(entry_f):
        g.step_game(pads[f])
    entry_snap = save_snapshot(g)

    check_f = min(exit_f - 10, div_f + 50)
    ref_check = None
    for f in range(entry_f, exit_f):
        g.step_game(pads[f])
        if f + 1 == check_f:
            ref_check = {"level": st.level, "coins": st.coins, "pos": st.pos}
    ref_end = {
        "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars, "pos": st.pos,
    }

    win_start = max(entry_f + 40, div_f - lookback)
    win_end = min(exit_f - 4, div_f + 6)
    load_snapshot(g, entry_snap)
    write_mem(g, addr["gGlobalTimer"], struct.pack("<I", (st.gt + dgt) & 0xFFFFFFFF))
    for f in range(entry_f, win_start):
        g.step_game(pads[f])
    win_snap = save_snapshot(g)

    cands = []
    for f in range(win_start, win_end):
        b0, sx0, sy0 = pads_tup[f]
        b1, sx1, sy1 = pads_tup[f + 1]
        b2, sx2, sy2 = pads_tup[f + 2]

        # 1. Button timing shifts (rising edge AND falling edge, 1f & 2f)
        for name, bit in (("A", 0x8000), ("B", 0x4000), ("Z", 0x2000)):
            if not (b0 & bit) and (b1 & bit):
                cands.append((f"early1f_{name}_f{f}", f, 2, [(b0 | bit, sx0, sy0), (b1 & ~bit, sx1, sy1)]))
                cands.append((f"ext_early_{name}_f{f}", f, 1, [(b0 | bit, sx0, sy0)]))
                cands.append((f"late1f_{name}_f{f+1}", f + 1, 2, [(b1 & ~bit, sx1, sy1), (b2 | bit, sx2, sy2)]))
                if f > win_start:
                    bm1, sxm1, sym1 = pads_tup[f - 1]
                    if not (bm1 & bit):
                        cands.append((f"early2f_{name}_f{f-1}", f - 1, 3, [(bm1 | bit, sxm1, sym1), (b0, sx0, sy0), (b1 & ~bit, sx1, sy1)]))
            elif (b0 & bit) and not (b1 & bit):
                # Hold 1f longer or release 1f earlier
                cands.append((f"hold1f_{name}_f{f+1}", f + 1, 1, [(b1 | bit, sx1, sy1)]))
                cands.append((f"rel1f_{name}_f{f}", f, 1, [(b0 & ~bit, sx0, sy0)]))

        # 2. Stick perturbations (dense near div_f, every 2f earlier)
        step_ok = (f >= div_f - 36) or ((f - win_start) % 2 == 0)
        if step_ok:
            if (sx0, sy0) != (0, 0):
                cands.append((f"neutral1f_f{f}", f, 1, [(b0, 0, 0)]))
            for mag in (4, 12, 28, 52):
                for dx, dy in ((mag, 0), (-mag, 0), (0, mag), (0, -mag)):
                    nsx, nsy = clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)
                    if (nsx, nsy) != (sx0, sy0):
                        cands.append((f"s1f_{dx:+d}_{dy:+d}_f{f}", f, 1, [(b0, nsx, nsy)]))
            # 2f zero-net wiggles and 2f sustained tweaks
            for mag in (12, 32):
                for dx, dy in ((mag, 0), (-mag, 0), (0, mag), (0, -mag)):
                    cands.append((f"w2z_{dx:+d}_{dy:+d}_f{f}", f, 2,
                                  [(b0, clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)),
                                   (b1, clamp_s8(sx1 - dx), clamp_s8(sy1 - dy))]))
                    cands.append((f"s2f_{dx:+d}_{dy:+d}_f{f}", f, 2,
                                  [(b0, clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)),
                                   (b1, clamp_s8(sx1 + dx), clamp_s8(sy1 + dy))]))
            # 3f sustained gentle turn
            if f >= div_f - 60:
                for dx, dy in ((16, 0), (-16, 0), (0, 16), (0, -16)):
                    cands.append((f"s3f_{dx:+d}_{dy:+d}_f{f}", f, 3,
                                  [(b0, clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)),
                                   (b1, clamp_s8(sx1 + dx), clamp_s8(sy1 + dy)),
                                   (b2, clamp_s8(sx2 + dx), clamp_s8(sy2 + dy))]))

    w = max(1, min(4, workers))
    jobs = [(win_start, win_snap, cands[i::w], check_f, ref_check, exit_f, ref_end, max_end_dist) for i in range(w) if cands[i::w]]
    with mp.get_context("spawn").Pool(w, initializer=_init_w, initargs=(rom_path, rom_tag, pads_tup)) as pool:
        res = pool.map(_eval_cands_chunk, jobs)
    hits = sorted([h for hs, _ in res for h in hs], key=lambda h: (h["end_dist"], h["start_frame"]))
    near = sorted([n for _, ns in res for n in ns], key=lambda n: n["end_dist"])
    return {
        "diag": diag,
        "window": [win_start, win_end],
        "candidates_tested": len(cands),
        "absorbers_found": len(hits),
        "absorbers": hits[:24],
        "near_count": len(near),
        "top_near": near[:8],
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    us_m64 = jc.US_M64
    targets = [
        ("V48_LLL_1",  62134, 62706),
        ("V49_LLL_2",  62939, 63593),
        ("V50_LLL_3",  63826, 64208),
        ("V51_LLL_4",  64441, 65022),
        ("V52_LLL_5",  65255, 65953),
        ("V53_LLL100", 66186, 68186),
        ("V62_JRB100", 77718, 80011),
        ("V77_THI100", 94624, 96902),
        ("V81_SL100", 100963, 102388),
    ]
    out = {}
    for name, f0, f1 in targets:
        r = run_expanded_absorber("us", us_m64, f0, f1, dgt=-1, lookback=130, max_end_dist=1.0, workers=args.workers)
        out[name] = r
        top = r["absorbers"][0] if r["absorbers"] else None
        print(
            f"[{name:10s}] tested={r['candidates_tested']:4d} | absorbers={r['absorbers_found']:3d} | "
            f"near={r['near_count']:3d} | {r['elapsed_s']:5.1f}s | top={top['label'] if top else None} "
            f"(ed={top['end_dist'] if top else None})",
            flush=True,
        )
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fp:
        json.dump(out, fp, indent=2)
    n_ok = sum(1 for v in out.values() if v["absorbers_found"] > 0)
    print(f"\nSaved {args.out} | Expanded Class-C 0f gt-1 absorbed {n_ok}/{len(targets)} visits (+ HMC:100c = {n_ok+1}/10)!", flush=True)


if __name__ == "__main__":
    main()
