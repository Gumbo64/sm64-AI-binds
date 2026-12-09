#!/usr/bin/env python3
"""Spawn-safe WASM verifier worker invoked by `tools/gpu_matrix/gpu_0f_mitm.py`."""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
import time

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)
if os.path.join(TOOLS_DIR, "jp_port") not in sys.path:
    sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))

import jp_core as jc
from sm64_binds import SM64GameGenerator
from rng_edits import CAMERA_COOLDOWN, Endpoint, InputEdit, apply_edits


def _eval_batch(args):
    rom, snap, baseline, target_set, tol, offset, base_tups, trailing, batch = args
    gen = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM)
    g = gen.create_game()
    st = jc.FastState(g, jc.JP if rom == "jp" else jc.US)
    out = []
    for idx, p in batch:
        edits = []
        for s in p["selected_sites"]:
            bp = tuple(tuple(x) for x in s["base_pads"]) if s.get("base_pads") is not None else None
            edits.append(
                InputEdit(
                    s["start_frame"],
                    s["replace_len"],
                    tuple(tuple(x) for x in s["new_pads"]),
                    bp,
                    s["kind"] == "cam_toggle",
                    0,
                )
            )
        try:
            mod_tups = apply_edits(base_tups, offset, edits, trailing)
        except ValueError as e:
            out.append({"idx": idx, "ok": False, "err": str(e)})
            continue
        try:
            jc.restore_mutable(gen, g, snap)
            st.refresh_base()
            for pad in jc.tuples_to_pads(mod_tups):
                g.step_game(pad)
        except Exception as e:
            out.append({"idx": idx, "ok": False, "err": repr(e)})
            continue
        ep = Endpoint.read(st)
        ed = math.dist(baseline.pos, ep.pos)
        preserved = baseline.matches(ep, len(mod_tups) - len(base_tups), tol)
        end_rng = st.rng
        out.append(
            {
                "idx": idx,
                "ok": True,
                "preserved": preserved,
                "hit_target": preserved and (end_rng in target_set),
                "exact_predicted": end_rng == p["target_rng"],
                "predicted_rng": f"0x{p['target_rng']:04x}",
                "actual_rng": f"0x{end_rng:04x}",
                "actual_rng_int": end_rng,
                "end_dist": round(ed, 4),
                "end_gt": st.gt,
                "n_flips": p["n_flips"],
                "viewer_penalty": p["viewer_penalty"],
            }
        )
    return out


def main() -> None:
    cfg = json.load(sys.stdin)
    rom = cfg["rom"]
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    hdr, full_pads = jc.load_m64(cfg["seed_m64"])
    eval_end = cfg["target_frame"]
    target_set = set(cfg["target_rngs"])
    tol = cfg["max_end_dist"]
    props = cfg["proposals"]

    earliest = min((s["start_frame"] for p in props for s in p["selected_sites"]), default=eval_end)
    offset = max(0, earliest - CAMERA_COOLDOWN)
    base_tups = jc.pads_to_tuples(full_pads[offset:eval_end])
    trailing = jc.pads_to_tuples(full_pads[eval_end : eval_end + CAMERA_COOLDOWN])

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for pad in full_pads[:offset]:
        g.step_game(pad)
    snap = jc.dump_mutable(gen, g)
    for pad in full_pads[offset:eval_end]:
        g.step_game(pad)
    baseline = Endpoint.read(st)

    indexed = list(enumerate(props))
    w = min(cfg["workers"], max(1, len(indexed)))
    batches = [(rom, snap, baseline, target_set, tol, offset, base_tups, trailing, indexed[i::w]) for i in range(w)]
    t0 = time.perf_counter()
    if w == 1:
        res = _eval_batch(batches[0])
    else:
        with mp.get_context("spawn").Pool(w) as pool:
            res = [r for b in pool.map(_eval_batch, batches) for r in b]
    res.sort(key=lambda r: r["idx"])
    hits = [r for r in res if r.get("hit_target")]
    hits.sort(key=lambda r: (r["viewer_penalty"], r["n_flips"], r["end_dist"], r["idx"]))
    out_m64_written = None
    if hits and cfg["out_m64"]:
        best_p = props[hits[0]["idx"]]
        edits = []
        for s in best_p["selected_sites"]:
            bp = tuple(tuple(x) for x in s["base_pads"]) if s.get("base_pads") is not None else None
            edits.append(
                InputEdit(
                    s["start_frame"],
                    s["replace_len"],
                    tuple(tuple(x) for x in s["new_pads"]),
                    bp,
                    s["kind"] == "cam_toggle",
                    0,
                )
            )
        mod_tups = apply_edits(base_tups, offset, edits, trailing)
        new_pads = list(full_pads[:offset]) + jc.tuples_to_pads(mod_tups) + list(full_pads[eval_end:])
        jc.save_m64(cfg["out_m64"], hdr, new_pads, rom=rom)
        out_m64_written = cfg["out_m64"]
    print(
        json.dumps(
            {
                "tested": len(res),
                "preserved": sum(1 for r in res if r.get("preserved")),
                "exact_predicted": sum(1 for r in res if r.get("exact_predicted")),
                "target_hits": len(hits),
                "distinct_rngs": len({r["actual_rng_int"] for r in res if r.get("preserved")}),
                "best_hit": hits[0] if hits else None,
                "out_m64": out_m64_written,
                "wall_s": round(time.perf_counter() - t0, 2),
                "results": res[:32],
            }
        )
    )


if __name__ == "__main__":
    main()
