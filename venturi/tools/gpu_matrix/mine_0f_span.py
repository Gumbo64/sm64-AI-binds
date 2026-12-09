#!/usr/bin/env python3
"""Fast 0f-toggle bank miner across an arbitrary frame span for `gpu_0f_mitm.py`.

Uses `<= 4` `spawn` WASM workers (`nice -n 10`) to scan single-frame button and
stick perturbations that preserve `(level, area, stars)` and `end_dist <= max_dist`
at `target_frame` while changing `gRandomSeed16` at 0f cost.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import sys
import time

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
JP_PORT_DIR = os.path.join(TOOLS_DIR, "jp_port")
for d in (TOOLS_DIR, JP_PORT_DIR):
    if d not in sys.path:
        sys.path.insert(0, d)

import jp_core as jc
import port_cf0_lockstep as pcl

RNG_CYCLE_LEN = 65114


def build_rng_index():
    idx = {}
    r = 0
    for i in range(RNG_CYCLE_LEN):
        idx[r] = i
        if r == 0x560A:
            r = 0
        s0 = (r & 0xFF) << 8
        s0 = s0 ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            r = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            r = s1 ^ 0x8180
        r &= 0xFFFF
    return idx


def _worker(args):
    (
        rom,
        f_start,
        f_end,
        chunk_frames,
        base_snap,
        pads_raw,
        base_end_rng,
        base_end_pos,
        exp_level,
        exp_area,
        exp_stars,
        max_dist,
    ) = args
    from sm64_binds import GamePad, SM64GameGenerator

    rng_index = build_rng_index()
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    pads_slice = [GamePad(b, sx, sy) for (b, sx, sy) in pads_raw]

    pcl._load_snap(g, base_snap)
    f0 = chunk_frames[0]
    f_last = chunk_frames[-1]
    for k in range(f0 - f_start):
        g.step_game(pads_slice[k])
    snaps = {}
    chunk_set = set(chunk_frames)
    for f in range(f0, f_last + 1):
        if f in chunk_set:
            snaps[f] = pcl._save_snap(g)
        g.step_game(pads_slice[f - f_start])

    base_idx = rng_index[base_end_rng]
    sites = []
    for f in chunk_frames:
        bp = pads_slice[f - f_start]
        cands = []
        for bname, bbit in (
            ("cu", 0x0008),
            ("cd", 0x0004),
            ("cl", 0x0002),
            ("cr", 0x0001),
            ("r", 0x0010),
            ("b", 0x4000),
            ("z", 0x2000),
            ("a", 0x8000),
        ):
            cands.append((f"btn_{bname}", [GamePad(bp.button ^ bbit, bp.stick_x, bp.stick_y)]))
        for dx, dy in (
            (1, 0), (-1, 0), (0, 1), (0, -1),
            (3, 0), (-3, 0), (0, 3), (0, -3),
            (8, 0), (-8, 0), (0, 8), (0, -8),
            (24, 0), (-24, 0), (0, 24), (0, -24),
            (-bp.stick_x, -bp.stick_y),
        ):
            nx = max(-128, min(127, bp.stick_x + dx))
            ny = max(-128, min(127, bp.stick_y + dy))
            if (nx, ny) != (bp.stick_x, bp.stick_y):
                cands.append((f"stk_{nx}_{ny}", [GamePad(bp.button, nx, ny)]))
        # Multi-frame (2f & 4f) perturbations for bigger dust/water/sparkle delta_rng!
        if f + 4 < f_end:
            bp2 = [pads_slice[f - f_start + j] for j in range(4)]
            cands.append(("neu2", [GamePad(bp2[j].button, 0, 0) for j in range(2)]))
            cands.append(("neu4", [GamePad(bp2[j].button, 0, 0) for j in range(4)]))
            cands.append(("b2", [GamePad(bp2[j].button ^ 0x4000, bp2[j].stick_x, bp2[j].stick_y) for j in range(2)]))
            cands.append(("z2", [GamePad(bp2[j].button ^ 0x2000, bp2[j].stick_x, bp2[j].stick_y) for j in range(2)]))
            cands.append(("a2", [GamePad(bp2[j].button ^ 0x8000, bp2[j].stick_x, bp2[j].stick_y) for j in range(2)]))
            cands.append(("zero2", [GamePad(0, 0, 0) for _ in range(2)]))
            cands.append(("zero4", [GamePad(0, 0, 0) for _ in range(4)]))

        opts = []
        seen_dr = {0}
        for label, npads in cands:
            pcl._load_snap(g, snaps[f])
            for npad in npads:
                g.step_game(npad)
            for k in range(f - f_start + len(npads), f_end - f_start):
                g.step_game(pads_slice[k])
            if st.level == exp_level and st.area == exp_area and st.stars == exp_stars:
                ed = math.dist(st.pos, base_end_pos)
                if ed <= max_dist:
                    dr = (rng_index[st.rng] - base_idx) % RNG_CYCLE_LEN
                    if dr != 0 and dr not in seen_dr:
                        seen_dr.add(dr)
                        opts.append(
                            {
                                "label": label,
                                "cost_frames": 0,
                                "delta_rng": int(dr),
                                "end_dist": round(ed, 4),
                                "start_frame": f,
                                "replace_len": len(npads),
                                "new_pads": [[int(p.button), int(p.stick_x), int(p.stick_y)] for p in npads],
                                "base_pads": [
                                    [
                                        int(pads_slice[f - f_start + j].button),
                                        int(pads_slice[f - f_start + j].stick_x),
                                        int(pads_slice[f - f_start + j].stick_y),
                                    ]
                                    for j in range(len(npads))
                                ],
                                "kind": "mid_0f",
                            }
                        )
        if opts:
            opts.sort(key=lambda o: (o["end_dist"], o["label"]))
            sites.append(
                {
                    "site_id": f"span_f{f}",
                    "visit_idx": -1,
                    "frame": f,
                    "kind": "mid_0f",
                    "options": opts[:4],
                }
            )
    return sites


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True)
    ap.add_argument("--rom", choices=("jp", "us"), default="jp")
    ap.add_argument("--f-start", type=int, required=True)
    ap.add_argument("--f-end", type=int, required=True)
    ap.add_argument("--step", type=int, default=4)
    ap.add_argument("--max-dist", type=float, default=20.0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.perf_counter()
    from sm64_binds import SM64GameGenerator

    _, pads = jc.load_m64(args.seed)
    rom_path = jc.JP_ROM if args.rom == "jp" else jc.US_ROM
    addr = jc.JP if args.rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for p in pads[: args.f_start]:
        g.step_game(p)
    base_snap = pcl._save_snap(g)
    pads_slice = list(pads[args.f_start : args.f_end])
    for p in pads_slice:
        g.step_game(p)
    base_end_rng = st.rng
    base_end_pos = st.pos
    exp_level, exp_area, exp_stars = st.level, st.area, st.stars
    print(
        f"Base at f={args.f_end}: L{exp_level}A{exp_area} s={exp_stars} "
        f"rng=0x{base_end_rng:04x} pos={[round(x, 2) for x in base_end_pos]}",
        flush=True,
    )

    pads_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads_slice]
    all_frames = list(range(args.f_start, args.f_end - 1, args.step))
    n_workers = max(1, min(4, args.workers))
    chunks = [sorted(all_frames[i::n_workers]) for i in range(n_workers)]
    chunks = [c for c in chunks if c]
    ctx = mp.get_context("spawn")
    with ctx.Pool(len(chunks)) as pool:
        results = pool.map(
            _worker,
            [
                (
                    args.rom,
                    args.f_start,
                    args.f_end,
                    c,
                    base_snap,
                    pads_raw,
                    base_end_rng,
                    base_end_pos,
                    exp_level,
                    exp_area,
                    exp_stars,
                    args.max_dist,
                )
                for c in chunks
            ],
        )
    sites = []
    for r in results:
        sites.extend(r)
    sites.sort(key=lambda s: s["frame"])
    bank = {
        "rom": args.rom,
        "seed_m64": os.path.abspath(args.seed),
        "target_frame": args.f_end,
        "base_rng": base_end_rng,
        "base_rng_hex": f"0x{base_end_rng:04x}",
        "sites": sites,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(bank, f, indent=2)
    print(
        f"Mined {len(sites)} 0f toggle sites ({sum(len(s['options']) for s in sites)} total options) "
        f"in {time.perf_counter()-t0:.1f}s -> {args.out}",
        flush=True,
    )


if __name__ == "__main__":
    main()
