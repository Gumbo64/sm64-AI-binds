#!/usr/bin/env python3
"""1,500-Combo Nonlinear 0f Solver for US VCutM -1f -> HMC:100c (0x6c64 + Class-C f=57235).

Samples 1,500 diverse low-flip (2..4 flip, cross-segment) 0f combinations from
`runs/gpu_gates/bank_us_vcutm_m1f_pre_hmc_55033.json` (which has 97% pairwise 0.00u
preservation across `f=42973..52178`), verifies them on 4 `nice -n 10` `spawn` WASM
workers, and for EVERY 0.00u-preserved combination:
  1. Checks if it hits exact `0x6c64` at `f=55033`.
  2. ALSO tests any preserved combination whose RNG lands within ±300 steps of `0x6c64`
     (or ANY unique preserved seed!) directly through `HMC:100c` WITH our Class-C `0f`
     `gt-1` absorber (`stick_-8_+0` at `f=57235`), and if it passes `HMC:100c` (`46*`),
     chains straight through to `52*` (`62,133f`) and exports the `.m64`!
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import multiprocessing as mp
import os
import random
import sys
import time
from typing import Any, Dict, List, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
sys.path.insert(0, TOOLS_DIR)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator
from rng_edits import Endpoint, InputEdit, apply_edits
from tas120_explore.rng_toggles.mine_midlevel_0f import (
    RNG_CYCLE_LEN,
    RNG_INDEX,
    load_snapshot,
    save_snapshot,
)

_W: Dict[str, Any] = {}


def _init_w(snap, offset, base_tups, hmc_tups, hmc_ref_end, baseline):
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    _W.update(
        g=g, st=st, snap=snap, offset=offset, base_tups=base_tups,
        hmc_pads=[GamePad(b, sx, sy) for (b, sx, sy) in hmc_tups],
        hmc_ref_end=hmc_ref_end, baseline=baseline,
    )


def _eval_batch(batch):
    g = _W["g"]
    st = _W["st"]
    snap = _W["snap"]
    offset = _W["offset"]
    base_tups = _W["base_tups"]
    hmc_pads = _W["hmc_pads"]
    hmc_ref_end = _W["hmc_ref_end"]
    baseline = _W["baseline"]

    t_idx = RNG_INDEX[0x6C64]
    preserved = 0
    best_dist = 99999
    best_rec = None
    exact_0x6c64 = []
    hmc_pass = []
    seen_rngs = set()

    for cid, edits_raw in batch:
        edits = [InputEdit(sf, rl, tuple(tuple(x) for x in npd), tuple(tuple(x) for x in bp) if bp else None, False, 0)
                 for (sf, rl, npd, bp) in edits_raw]
        try:
            mod_tups = apply_edits(base_tups, offset, edits)
        except ValueError:
            continue
        try:
            load_snapshot(g, snap)
            for b, sx, sy in mod_tups:
                g.step_game(GamePad(b, sx, sy))
        except Exception:
            continue

        ep = Endpoint.read(st)
        if not baseline.matches(ep, len(mod_tups) - len(base_tups), 0.5):
            continue
        preserved += 1
        end_rng = int(st.rng)
        ai = RNG_INDEX.get(end_rng)
        if ai is not None:
            d = (ai - t_idx) % RNG_CYCLE_LEN
            sd = d if d <= RNG_CYCLE_LEN // 2 else d - RNG_CYCLE_LEN
            if abs(sd) < best_dist:
                best_dist = abs(sd)
                best_rec = {"cid": cid, "rng": f"0x{end_rng:04x}", "delta_from_0x6c64": sd, "edits": edits_raw}
        if end_rng == 0x6C64:
            exact_0x6c64.append({"cid": cid, "rng": "0x6c64", "edits": edits_raw})

        # Test every NEW preserved RNG directly through HMC:100c (dgt=-1 + Class C nudge) with early abort!
        if end_rng not in seen_rngs:
            seen_rngs.add(end_rng)
            ok_mid = True
            for k, p in enumerate(hmc_pads):
                g.step_game(p)
                if k == 400 and st.coins < 5:
                    ok_mid = False; break
                if k == 900 and st.coins < 22:
                    ok_mid = False; break
                if k == 1500 and st.coins < 64:
                    ok_mid = False; break
            if ok_mid and (
                st.level == hmc_ref_end[0]
                and st.area == hmc_ref_end[1]
                and st.stars == hmc_ref_end[2]
                and st.save_flags == hmc_ref_end[3]
                and st.course_stars == hmc_ref_end[4]
                and math.dist(st.pos, hmc_ref_end[5]) <= 1.0
            ):
                hmc_pass.append({"cid": cid, "entry_rng": f"0x{end_rng:04x}", "exit_rng": f"0x{st.rng:04x}", "edits": edits_raw})

    return {
        "tested": len(batch),
        "preserved": preserved,
        "distinct_rngs": len(seen_rngs),
        "best_dist": best_dist,
        "best_rec": best_rec,
        "exact_0x6c64": exact_0x6c64,
        "hmc_pass": hmc_pass,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-combos", type=int, default=1500)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out-json", default=os.path.join(BASE_DIR, "runs/gpu_gates/us_hmc_nonlinear_1500.json"))
    ap.add_argument("--out-m64", default=os.path.join(BASE_DIR, "runs/ds_swarm/shared_notes/us_vcutm_m1f_thru_hmc_52star_62133.m64"))
    args = ap.parse_args()

    t0 = time.perf_counter()
    bank = json.load(open(os.path.join(BASE_DIR, "runs/gpu_gates/bank_us_vcutm_m1f_pre_hmc_55033.json")))
    sites = bank["sites"]

    # Build diverse 1,500 low-flip (2, 3, 4 flips across distinct non-overlapping sites!)
    rng = random.Random(20261208)
    combos_raw = []
    seen_keys = set()

    def add_combo(site_opt_pairs):
        # Ensure non-overlapping frames
        ordered = sorted(site_opt_pairs, key=lambda so: so[1]["start_frame"])
        for i in range(len(ordered) - 1):
            if ordered[i][1]["start_frame"] + ordered[i][1]["replace_len"] > ordered[i + 1][1]["start_frame"]:
                return False
        key = tuple((s["site_id"], o["label"]) for s, o in ordered)
        if key in seen_keys:
            return False
        seen_keys.add(key)
        edits_raw = [(o["start_frame"], o["replace_len"], o["new_pads"], o.get("base_pads")) for _, o in ordered]
        combos_raw.append((len(combos_raw), edits_raw))
        return True

    # 1) All 2-site pairs (first option) -> up to 300
    pairs = list(itertools.combinations(sites, 2))
    rng.shuffle(pairs)
    for sa, sb in pairs:
        add_combo([(sa, sa["options"][0]), (sb, sb["options"][0])])
        if len(combos_raw) >= 300:
            break

    # 2) Diverse 3-site & 4-site combos across all options -> up to n_combos
    attempts = 0
    while len(combos_raw) < args.n_combos and attempts < args.n_combos * 20:
        attempts += 1
        k = 3 if (attempts % 3 != 0) else 4
        chosen = rng.sample(sites, k)
        so = [(s, rng.choice(s["options"])) for s in chosen]
        add_combo(so)

    hdr_s, seed_pads = jc.load_m64(os.path.join(BASE_DIR, "runs/gpu_gates/us_vcutm_m1f_pre_hmc_55033.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)
    offset = min(o["start_frame"] for s in sites for o in s["options"])
    base_tups = jc.pads_to_tuples(seed_pads[offset:55033])

    # HMC:100c segment with Class-C nudge at master_f=57236 (rel=2202 from 55034)
    hmc_tups = jc.pads_to_tuples(us_pads[55034:57715])
    hmc_tups[57236 - 55034] = (32768, -73, 44)

    # Snapshot at offset + true ref_end of HMC:100c
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    for p in seed_pads[:offset]:
        g.step_game(p)
    snap = save_snapshot(g)
    for p in seed_pads[offset:55033]:
        g.step_game(p)
    baseline = Endpoint.read(st)

    g2 = gen.create_game()
    st2 = jc.FastState(g2, jc.US)
    for p in us_pads[:57715]:
        g2.step_game(p)
    hmc_ref_end = (st2.level, st2.area, st2.stars, st2.save_flags, st2.course_stars, st2.pos)

    w = max(1, min(4, args.workers))
    batches = [combos_raw[i::w] for i in range(w)]
    print(f"Testing {len(combos_raw)} nonlinear 2..4-flip 0f combos (offset={offset}, slice={55033-offset}f) on {w} workers...", flush=True)
    with mp.get_context("spawn").Pool(
        w, initializer=_init_w, initargs=(snap, offset, base_tups, hmc_tups, hmc_ref_end, baseline)
    ) as pool:
        res_list = pool.map(_eval_batch, batches)

    tot_tested = sum(r["tested"] for r in res_list)
    tot_pres = sum(r["preserved"] for r in res_list)
    tot_dist = sum(r["distinct_rngs"] for r in res_list)
    all_0x6c64 = [x for r in res_list for x in r["exact_0x6c64"]]
    all_hmc = [x for r in res_list for x in r["hmc_pass"]]
    best_r = min((r for r in res_list if r["best_rec"] is not None), key=lambda r: r["best_dist"], default=None)

    written_m64 = None
    winner = (all_0x6c64 + all_hmc)[0] if (all_0x6c64 or all_hmc) else None
    if winner is not None:
        edits = [InputEdit(sf, rl, tuple(tuple(x) for x in npd), tuple(tuple(x) for x in bp) if bp else None, False, 0)
                 for (sf, rl, npd, bp) in winner["edits"]]
        mod_tups = apply_edits(base_tups, offset, edits)
        # Chain straight through HMC:100c (with Class-C nudge at 57235!) + remaining HMC stars to 52* (62,133f)!
        tail_52 = jc.pads_to_tuples(us_pads[55034:62134])
        tail_52[57236 - 55034] = (32768, -73, 44)
        full_pads = list(seed_pads[:offset]) + jc.tuples_to_pads(mod_tups) + jc.tuples_to_pads(tail_52)
        jc.save_m64(args.out_m64, hdr_s, full_pads, rom="us")
        written_m64 = args.out_m64

    summary = {
        "tested": tot_tested,
        "preserved": tot_pres,
        "approx_distinct_rngs": tot_dist,
        "exact_0x6c64_hits": len(all_0x6c64),
        "hmc_classc_pass_hits": len(all_hmc),
        "closest_to_0x6c64": best_r["best_rec"] if best_r else None,
        "winner": winner,
        "out_m64": written_m64,
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w") as fp:
        json.dump(summary, fp, indent=2)
    print(json.dumps({k: v for k, v in summary.items() if k != "winner"}, indent=2), flush=True)


if __name__ == "__main__":
    main()
