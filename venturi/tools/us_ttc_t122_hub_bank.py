#!/usr/bin/env python3
"""US TTC T=122 ((42,0) + (13,5)) 0f-cost hub & preceding-visit K-seed miner.

Mines zero-frame-cost, zero-RAM-edit, cf&4==4-preserving input edits in the US
120-star Frames WR (`us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64`)
so that V094 (TTC:S4), V095 (TTC:S1), V096 (TTC:S2), and/or V097 (TTC:S5) enter
TTC on the exact same `a1` frame with `ttc_speed == 2` and draw `(42, 0)` at
`+63` and `(13, 5)` at `+99` (exact pass frame `T = 122`) while reaching the
pedro corner `(504, -4407, -720)` cleanly by `+95` for `PedroLaunch`.

Strictly delegates perturbation generation and `.m64` I/O to `midlevel_0f.py` and
`ttc_pendulum_probe.py`. Zero RAM pokes in any exported `.m64`; diagnostic
pokes are used solely in `screen-k` to precompute the exact set of passing `K`
RNG states across the 65,114-state SM64 LFSR cycle.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import multiprocessing as mproc
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

import midlevel_0f as mid  # noqa: E402
import port_cf0_lockstep as pcl  # noqa: E402
import venturi_cli as vc  # noqa: E402
from ttc_pendulum_probe import ILS, REFS, SLOT, launch_rel  # noqa: E402

MAIN_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
DEFAULT_WR = (
    MAIN_VENTURI
    + "/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
)
SHARED_NOTES = MAIN_VENTURI + "/runs/ds_swarm/shared_notes"

LONG_JUMP_LAND = 0x479
CORNER_TRUNC = (504, -4407, -720)

# Visit metadata for v135 US 120-star WR:
VISIT_META: Dict[str, Dict[str, Any]] = {
    "S4": {
        "visit_id": "V094",
        "star_bit": 4,
        "expect_stars_seed": 114,
        "expect_stars_goal": 115,
        "a1": 122079,
        "K": 122062,
        "prev_star_frame": 121655,
        "prev_ascent_start": 121380,
        "prev_ascent_end": 121538,
        "hub_start": 121930,
        "hub_end": 121958,
        "hub_base_rng_calls": 20,
        "target_star_frame": 122366,
        "v135_T": 125,
        "il_file": "ttc36581.sott947.n64_251210.m64",
    },
    "S1": {
        "visit_id": "V095",
        "star_bit": 1,
        "expect_stars_seed": 115,
        "expect_stars_goal": 116,
        "a1": 122792,
        "K": 122775,
        "prev_star_frame": 122366,
        "prev_ascent_start": 122200,
        "prev_ascent_end": 122365,
        "hub_start": 122643,
        "hub_end": 122671,
        "hub_base_rng_calls": 20,
        "target_star_frame": 122953,
        "v135_T": 124,
        "il_file": "ttc60370.ritc533.n64_251209.m64",
    },
    "S2": {
        "visit_id": "V096",
        "star_bit": 2,
        "expect_stars_seed": 116,
        "expect_stars_goal": 117,
        "a1": 123381,
        "K": 123364,
        "prev_star_frame": 122953,
        "prev_ascent_start": 122916,
        "prev_ascent_end": 122952,
        "hub_start": 123232,
        "hub_end": 123260,
        "hub_base_rng_calls": 48,
        "target_star_frame": 123559,
        "v135_T": 123,
        "il_file": "ttc39301.patp577.n64_251210.m64",
    },
    "S5": {
        "visit_id": "V097",
        "star_bit": 5,
        "expect_stars_seed": 117,
        "expect_stars_goal": 118,
        "a1": 123983,
        "K": 123966,
        "prev_star_frame": 123559,
        "prev_ascent_start": 123505,
        "prev_ascent_end": 123558,
        "hub_start": 123834,
        "hub_end": 123862,
        "hub_base_rng_calls": 12,
        "target_star_frame": 124187,
        "v135_T": 123,
        "il_file": "ttc35153.tjmb677.n64_251211.m64",
    },
}


def load_il_approaches(
    refs_dir: str = REFS, length: int = 17 + 106
) -> Dict[str, List[Tuple[int, int, int]]]:
    """Load the 4 IL approach input sequences starting at IL frame 3 (= WR frame K = a1 - 17)."""
    out: Dict[str, List[Tuple[int, int, int]]] = {}
    for name, movie, _, _ in ILS:
        _, pads = vc.read_m64(os.path.join(refs_dir, movie))
        out[name] = list(pads[3 : 3 + length])
    return out


def is_on_pedro_corner(action: int, pos: Sequence[float], fvel: float) -> bool:
    """Exact PedroLaunch corner-pin check (matches `engine/tests/us_ttc_fastdraw.rs`)."""
    return (
        int(action) == LONG_JUMP_LAND
        and (int(pos[0]), int(pos[1]), int(pos[2])) == CORNER_TRUNC
        and float(fvel) < 0.0
    )


def eval_approach_from_k(
    e: vc.Emu,
    k_snap: Any,
    approach_pads: Sequence[Tuple[int, int, int]],
    a1: int,
    seed: Optional[int] = None,
    until_rel: int = 105,
) -> Dict[str, Any]:
    """Replay `approach_pads` from `K = a1 - 17` and inspect redraws + corner arrival + cf."""
    jc = vc.jc
    e.restore(k_snap)
    if seed is not None:
        ctypes.c_uint16.from_address(e.b + e.A["gRandomSeed16"]).value = int(seed) & 0xFFFF
    off = e.A["gObjectPool"] + SLOT * jc.OBJECT_SIZE
    f32_fc = ctypes.c_float.from_address(e.b + off + 0xFC)
    f32_100 = ctypes.c_float.from_address(e.b + off + 0x100)
    i32_104 = ctypes.c_int32.from_address(e.b + off + 0x104)

    redraws: List[Tuple[int, int, int]] = []
    pv: Optional[float] = None
    first_corner: Optional[Tuple[int, float]] = None
    cf_ok = True
    ttc_speed_ok = False
    for p in approach_pads:
        e.step(p)
        rel = e.frame - a1
        if rel == 0:
            ttc_speed_ok = (e.st.level, e.st.area, e.st.ttc_speed) == (14, 1, 2)
        if rel < 1:
            continue
        if (mid._read_cf(e.game, e.A) & 4) != 4:
            cf_ok = False
        v = f32_fc.value
        if v == 0.0 and pv not in (0.0, None):
            redraws.append((rel, int(f32_100.value), int(i32_104.value)))
        pv = v
        if first_corner is None and is_on_pedro_corner(e.st.action, e.st.pos, e.st.fvel):
            first_corner = (rel, round(float(e.st.fvel), 4))
        if rel >= until_rel:
            break
    return {
        "ttc_speed_ok": ttc_speed_ok,
        "cf_ok": cf_ok,
        "redraws": redraws[:2],
        "launch_rel": launch_rel(redraws),
        "first_corner": first_corner,
    }


def build_universal_l6a2_ladder(
    mp_pads: Sequence[Tuple[int, int, int]],
) -> Dict[int, List[Tuple[int, int, int]]]:
    """Build a universal 28-frame L6A2 0f-cost dust ladder (rng_calls -> 28 pads).

    Every entry starts from the identical L6A2 idle spawn `(-205, 2253, 6700)` at
    `a1 - 149`, enters the TTC clock (`ACT_DISAPPEARED`) on exact frame `a1 - 121`,
    reaches `L14A1` on exact `a1` with `ttc_speed == 2` and `cf & 4 == 4`, and burns
    an exact multiple-of-4 RNG count (`4, 8, 12, ..., 48`) independent of entry RNG.
    """
    rng_idx = mid.build_rng_index()
    e = vc.Emu("us")
    h0 = VISIT_META["S5"]["hub_start"]
    h1 = VISIT_META["S5"]["hub_end"]
    a1 = VISIT_META["S5"]["a1"]
    e.run_to(mp_pads, h0)
    snap0 = e.snapshot()
    si = rng_idx[e.st.rng]
    tail = mp_pads[h1:a1]

    base_walks = [
        list(mp_pads[VISIT_META["S5"]["hub_start"] : VISIT_META["S5"]["hub_end"]]),
        list(mp_pads[VISIT_META["S4"]["hub_start"] : VISIT_META["S4"]["hub_end"]]),
        list(mp_pads[VISIT_META["S2"]["hub_start"] : VISIT_META["S2"]["hub_end"]]),
    ]

    ladder: Dict[int, List[Tuple[int, int, int]]] = {}

    def _try_cand(cand: List[Tuple[int, int, int]]) -> Optional[int]:
        e.restore(snap0)
        for p in cand:
            e.step(p)
        if e.st.action != 0x1300:
            return None
        tot = (rng_idx[e.st.rng] - si) % mid.RNG_CYCLE_LEN
        if tot in ladder:
            return tot
        for i_t, p in enumerate(tail):
            e.step(p)
            if i_t == len(tail) - 18:
                if (e.st.level, e.st.area) != (14, 2) or (mid._read_cf(e.game, e.A) & 4) != 4:
                    return None
        if (e.st.level, e.st.area, e.st.ttc_speed) == (14, 1, 2) and (mid._read_cf(e.game, e.A) & 4) == 4:
            ladder[tot] = list(cand)
            return tot
        return None

    for base_w in base_walks:
        _try_cand(base_w)
        e.restore(snap0)
        fvs = []
        for off in range(11):
            fvs.append((int(e.st.action), float(e.st.fvel)))
            e.step(base_w[off])
        off_opts: Dict[int, Tuple[int, int, int]] = {}
        on_opts: Dict[int, Tuple[int, int, int]] = {}
        for off in range(1, 10):
            act, fv = fvs[off]
            if not mid.walkdust_eligible(act, fv):
                continue
            b, sx, sy = base_w[off]
            for tag, im in mid.walkdust_targets(fv):
                st_new = mid._scale_stick_to_mag(sx, sy, im)
                if st_new is None:
                    continue
                if tag == "off-0.5":
                    off_opts[off] = (b, st_new[0], st_new[1])
                elif tag == "off-1.5" and off not in off_opts:
                    off_opts[off] = (b, st_new[0], st_new[1])
                elif tag == "on+0.5":
                    on_opts[off] = (b, st_new[0], st_new[1])
                elif tag == "on+1.5" and off not in on_opts:
                    on_opts[off] = (b, st_new[0], st_new[1])
        elig = sorted(set(off_opts.keys()) | set(on_opts.keys()))
        # Try toggling off subsets (especially on S2_walk to fill 36, 40, 44!) and on subsets
        for mask in range(1 << len(elig)):
            cand = list(base_w)
            for bit, off in enumerate(elig):
                if mask & (1 << bit):
                    if off in on_opts:
                        cand[off] = on_opts[off]
                else:
                    if off in off_opts:
                        cand[off] = off_opts[off]
            _try_cand(cand)
        # Also try pure-off subsets keeping remaining frames untouched (preserves S2_walk's ledge alignment!)
        for k_cnt in range(1, len(elig) + 1):
            for start_i in range(len(elig) - k_cnt + 1):
                cand = list(base_w)
                for off in elig[start_i : start_i + k_cnt]:
                    if off in off_opts:
                        cand[off] = off_opts[off]
                _try_cand(cand)

    return dict(sorted(ladder.items()))


def _screen_k_worker(args):
    seeds_chunk, snap_bytes, ils_dict = args
    from sm64_binds import GamePad

    jc = vc.jc
    e = vc.Emu("us")
    b = e.b
    off = e.A["gObjectPool"] + SLOT * jc.OBJECT_SIZE
    f32_fc = ctypes.c_float.from_address(b + off + 0xFC)
    f32_100 = ctypes.c_float.from_address(b + off + 0x100)
    i32_104 = ctypes.c_int32.from_address(b + off + 0x104)
    rng_ptr = ctypes.c_uint16.from_address(b + e.A["gRandomSeed16"])
    st = e.st

    names = list(ils_dict.keys())
    prefix_pads = [GamePad(*p) for p in ils_dict[names[0]][:56]]
    suffix_pads = {n: [GamePad(*p) for p in ils_dict[n][56 : 17 + 105]] for n in names}

    hits_05: Dict[str, List[Dict[str, Any]]] = {n: [] for n in names}
    hits_50: Dict[str, List[Dict[str, Any]]] = {n: [] for n in names}
    hits_00_cnt = {n: 0 for n in names}
    open_42_0_cnt = {n: 0 for n in names}

    for s in seeds_chunk:
        pcl._load_snap(e.game, snap_bytes)
        rng_ptr.value = s
        for gp in prefix_pads:
            e.game.step_game(gp)
        snap56 = pcl._save_snap(e.game)
        for n in names:
            pcl._load_snap(e.game, snap56)
            pv = f32_fc.value
            rd: List[Tuple[int, int, int]] = []
            rel = 39
            first_corner: Optional[Tuple[int, float]] = None
            for gp in suffix_pads[n]:
                e.game.step_game(gp)
                rel += 1
                v = f32_fc.value
                if v == 0.0 and pv != 0.0:
                    rd.append((rel, int(f32_100.value), int(i32_104.value)))
                    if len(rd) == 1:
                        if rd[0][1] == 42 and rd[0][2] == 0:
                            open_42_0_cnt[n] += 1
                        if rd[0][1] != 42 or rd[0][2] not in (0, 5):
                            break
                    elif len(rd) == 2:
                        break
                pv = v
                if first_corner is None and 90 <= rel <= 98:
                    if is_on_pedro_corner(st.action, st.pos, st.fvel):
                        first_corner = (rel, round(float(st.fvel), 3))
            if len(rd) >= 2:
                if rd[0][1:] == (42, 0) and rd[1][1:] == (13, 5):
                    hits_05[n].append({"seed": s, "hex": f"0x{s:04x}", "corner": first_corner})
                elif rd[0][1:] == (42, 5) and rd[1][1:] == (13, 0):
                    hits_50[n].append({"seed": s, "hex": f"0x{s:04x}", "corner": first_corner})
                elif rd[0][1:] == (42, 0) and rd[1][1:] == (13, 0):
                    hits_00_cnt[n] += 1
    return hits_05, hits_50, hits_00_cnt, open_42_0_cnt


def run_screen_k(
    wr_path: str,
    out_json: str,
    workers: int = 8,
    limit: Optional[int] = None,
    refs_dir: str = REFS,
) -> Dict[str, Any]:
    """Screen all 65,114 reachable SM64 LFSR K-seeds across all 4 IL approaches."""
    t0 = time.time()
    _, mp_pads = vc.read_m64(wr_path)
    e = vc.Emu("us")
    meta = VISIT_META["S4"]
    e.run_to(mp_pads, meta["K"])
    snap_bytes = pcl._save_snap(e.game)
    ils_dict = load_il_approaches(refs_dir, length=17 + 105)
    for n in ils_dict:
        if ils_dict[n][:56] != ils_dict["S4"][:56]:
            raise ValueError(f"IL {n} differs from S4 before +39")
    rng_idx = mid.build_rng_index()
    all_seeds = sorted(rng_idx.keys())
    if limit is not None:
        all_seeds = all_seeds[:limit]
    n_workers = max(1, min(workers, len(all_seeds)))
    chunks = [all_seeds[i::n_workers] for i in range(n_workers)]
    ctx = mproc.get_context("spawn")
    with ctx.Pool(n_workers) as pool:
        results = pool.map(_screen_k_worker, [(ch, snap_bytes, ils_dict) for ch in chunks])

    names = list(ils_dict.keys())
    hits_05: Dict[str, List[Dict[str, Any]]] = {n: [] for n in names}
    hits_50: Dict[str, List[Dict[str, Any]]] = {n: [] for n in names}
    hits_00 = {n: 0 for n in names}
    open_42_0 = {n: 0 for n in names}
    for h05, h50, h00, o42 in results:
        for n in names:
            hits_05[n].extend(h05[n])
            hits_50[n].extend(h50[n])
            hits_00[n] += h00[n]
            open_42_0[n] += o42[n]
    for n in names:
        hits_05[n].sort(key=lambda r: r["seed"])
        hits_50[n].sort(key=lambda r: r["seed"])

    union_05_map: Dict[int, List[str]] = {}
    for n in names:
        for row in hits_05[n]:
            if row["corner"] is not None and row["corner"][0] <= 96:
                union_05_map.setdefault(row["seed"], []).append(n)

    out = {
        "wr": wr_path,
        "total_seeds": len(all_seeds),
        "elapsed_s": round(time.time() - t0, 2),
        "open_42_0_counts": open_42_0,
        "hits_00_counts": hits_00,
        "hits_05": hits_05,
        "hits_50": hits_50,
        "pinned_05_union": {f"0x{k:04x}": v for k, v in sorted(union_05_map.items())},
        "pinned_05_seeds": sorted(union_05_map.keys()),
    }
    if out_json:
        os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
    return out


def _ascent_mine_worker(args):
    (
        worker_id,
        visit,
        wr_path,
        snap_bytes,
        snap_frame,
        trials,
        seed_rng,
        pinned_05_map,
        hub_deltas,
    ) = args
    from sm64_binds import GamePad

    meta = VISIT_META[visit]
    f0 = meta["prev_ascent_start"]
    f1 = meta["prev_ascent_end"]
    pstar = meta["prev_star_frame"]
    exp_s = meta["expect_stars_seed"]
    kf = meta["K"]
    a1 = meta["a1"]
    span = f1 - f0

    _, mp_pads = vc.read_m64(wr_path)
    pads_gp = [GamePad(*p) for p in mp_pads]
    rng_idx = mid.build_rng_index()
    rev_idx = {v: k for k, v in rng_idx.items()}
    e = vc.Emu("us")
    st = e.st

    # Compute baseline K
    pcl._load_snap(e.game, snap_bytes)
    for f in range(snap_frame, kf):
        e.game.step_game(pads_gp[f])
    base_k = int(st.rng)
    base_k_idx = rng_idx[base_k]

    rnd = random.Random(seed_rng + 9973 * worker_id)
    k_found: Dict[int, Dict[str, Any]] = {}
    jackpots: List[Dict[str, Any]] = []
    tested = 0
    pres = 0

    for _ in range(trials):
        tested += 1
        # Generate 1..3 smooth small/medium stick or button perturbations across [f0..f1]
        edits: List[Tuple[int, List[Tuple[int, int, int]]]] = []
        mod_seg = list(mp_pads[snap_frame:pstar])
        n_ops = rnd.choices([1, 2, 3], weights=[40, 45, 15])[0]
        for _ in range(n_ops):
            rel0 = rnd.randint(0, max(0, span - 1))
            dur = rnd.choices([1, 2, 3, 4, 6, 8], weights=[20, 30, 20, 15, 10, 5])[0]
            dur = min(dur, pstar - (f0 + rel0))
            if dur <= 0:
                continue
            mode = rnd.choices(["delta", "set", "wiggle", "btn"], weights=[55, 25, 12, 8])[0]
            sf = f0 + rel0
            off0 = sf - snap_frame
            seq: List[Tuple[int, int, int]] = []
            if mode == "delta":
                dx = rnd.choice([-64, -40, -24, -16, -8, -4, 0, 4, 8, 16, 24, 40, 64])
                dy = rnd.choice([-64, -40, -24, -16, -8, -4, 0, 4, 8, 16, 24, 40, 64])
                if dx == 0 and dy == 0:
                    dx = 16
                for j in range(dur):
                    b, sx, sy = mod_seg[off0 + j]
                    p_new = (b, mid.clamp_stick(sx + dx), mid.clamp_stick(sy + dy))
                    mod_seg[off0 + j] = p_new
                    seq.append(p_new)
            elif mode == "set":
                sx = rnd.choice([-128, -96, -64, -32, 0, 32, 64, 96, 127])
                sy = rnd.choice([-128, -96, -64, -32, 0, 32, 64, 96, 127])
                for j in range(dur):
                    b, _, _ = mod_seg[off0 + j]
                    p_new = (b, sx, sy)
                    mod_seg[off0 + j] = p_new
                    seq.append(p_new)
            elif mode == "wiggle" and off0 + 1 < len(mod_seg):
                dx = rnd.choice([-32, -16, -8, -4, -2, 0, 2, 4, 8, 16, 32])
                dy = rnd.choice([-32, -16, -8, -4, -2, 0, 2, 4, 8, 16, 32])
                if dx == 0 and dy == 0:
                    dy = -4
                b0, sx0, sy0 = mod_seg[off0]
                b1, sx1, sy1 = mod_seg[off0 + 1]
                p0 = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                p1 = (b1, mid.clamp_stick(sx1 - dx), mid.clamp_stick(sy1 - dy))
                mod_seg[off0] = p0
                mod_seg[off0 + 1] = p1
                seq = [p0, p1]
            else:
                btn = rnd.choice([0x8000, 0x4000, 0x2000])
                b0, sx0, sy0 = mod_seg[off0]
                p0 = (b0 ^ btn, sx0, sy0)
                mod_seg[off0] = p0
                seq = [p0]
            edits.append((sf, seq))

        pcl._load_snap(e.game, snap_bytes)
        early = False
        for idx_p, (b, sx, sy) in enumerate(mod_seg):
            e.game.step_game(GamePad(b, sx, sy))
            if idx_p < len(mod_seg) - 1 and st.stars >= exp_s:
                early = True
                break
        if early or st.stars != exp_s or st.level != 14:
            continue
        for f in range(pstar, kf):
            e.game.step_game(pads_gp[f])
        if (st.level, st.area) != (14, 2) or (mid._read_cf(e.game, e.A) & 4) != 4:
            continue
        kr = int(st.rng)
        for f in range(kf, a1):
            e.game.step_game(pads_gp[f])
        if (st.level, st.area, st.ttc_speed) != (14, 1, 2) or (mid._read_cf(e.game, e.A) & 4) != 4:
            continue
        pres += 1
        if kr == base_k or kr in k_found:
            continue
        # Compact exact diff edits relative to mp_pads[snap_frame:pstar]
        diff_edits = [
            [snap_frame + idx_p, list(p)]
            for idx_p, p in enumerate(mod_seg)
            if p != mp_pads[snap_frame + idx_p]
        ]
        d = (rng_idx[kr] - base_k_idx) % mid.RNG_CYCLE_LEN
        if d > mid.RNG_CYCLE_LEN // 2:
            d -= mid.RNG_CYCLE_LEN
        rec = {"k_rng": kr, "k_hex": f"0x{kr:04x}", "delta_rng": d, "diffs": diff_edits}
        k_found[kr] = rec
        ki = rng_idx[kr]
        for hdr in hub_deltas:
            s2 = rev_idx[(ki + hdr) % mid.RNG_CYCLE_LEN]
            if s2 in pinned_05_map:
                jackpots.append(
                    {
                        "visit": visit,
                        "prev_k_hex": f"0x{kr:04x}",
                        "hub_delta_rng": hdr,
                        "final_k": s2,
                        "final_k_hex": f"0x{s2:04x}",
                        "ils": pinned_05_map[s2],
                        "diffs": diff_edits,
                    }
                )
    return tested, pres, k_found, jackpots


def run_mine_ascent(
    visit: str,
    wr_path: str,
    screen_json: str,
    trials_per_worker: int = 1000,
    workers: int = 8,
    seed_rng: int = 20261213,
) -> Dict[str, Any]:
    """Run parallel 0f-cost preceding-visit ascent/object-threshold K-seed mining."""
    t0 = time.time()
    with open(screen_json, "r", encoding="utf-8") as f:
        screen = json.load(f)
    pinned_05_map = {int(k, 16): v for k, v in screen["pinned_05_union"].items()}

    _, mp_pads = vc.read_m64(wr_path)
    ladder = build_universal_l6a2_ladder(mp_pads)
    meta = VISIT_META[visit]
    hub_base = meta["hub_base_rng_calls"]
    hub_deltas = sorted({lvl - hub_base for lvl in ladder.keys()})

    e = vc.Emu("us")
    snap_frame = meta["prev_ascent_start"]
    e.run_to(mp_pads, snap_frame)
    snap_bytes = pcl._save_snap(e.game)

    ctx = mproc.get_context("spawn")
    tasks = [
        (wid, visit, wr_path, snap_bytes, snap_frame, trials_per_worker, seed_rng, pinned_05_map, hub_deltas)
        for wid in range(workers)
    ]
    with ctx.Pool(workers) as pool:
        results = pool.map(_ascent_mine_worker, tasks)

    tot_tested = sum(r[0] for r in results)
    tot_pres = sum(r[1] for r in results)
    k_merged: Dict[int, Dict[str, Any]] = {}
    jackpots: List[Dict[str, Any]] = []
    for _, _, kf_map, jps in results:
        for kr, rec in kf_map.items():
            if kr not in k_merged or len(rec["diffs"]) < len(k_merged[kr]["diffs"]):
                k_merged[kr] = rec
        jackpots.extend(jps)

    return {
        "visit": visit,
        "elapsed_s": round(time.time() - t0, 2),
        "tested": tot_tested,
        "preserved": tot_pres,
        "l6a2_levels": sorted(ladder.keys()),
        "unique_prev_k": len(k_merged),
        "total_reachable_k": (len(k_merged) + 1) * len(ladder),
        "jackpots": jackpots,
        "sample_prev_k": sorted(k_merged.values(), key=lambda r: r["delta_rng"])[:20],
        "ladder": ladder,
    }


def _t122_approach_worker(args):
    (
        visit,
        wr_path,
        k_snap_bytes,
        seeds_chunk,
        ils_dict,
        trials_per_seed,
        seed_rng,
    ) = args
    import math
    from sm64_binds import GamePad

    jc = vc.jc
    e = vc.Emu("us")
    b = e.b
    off_obj = e.A["gObjectPool"] + SLOT * jc.OBJECT_SIZE
    f32_fc = ctypes.c_float.from_address(b + off_obj + 0xFC)
    f32_100 = ctypes.c_float.from_address(b + off_obj + 0x100)
    i32_104 = ctypes.c_int32.from_address(b + off_obj + 0x104)
    rng_ptr = ctypes.c_uint16.from_address(b + e.A["gRandomSeed16"])
    st = e.st

    SPOT = (504.5, -4407.0, -720.5)
    rnd = random.Random(seed_rng)
    tested = 0
    lj_valid = 0
    ret_draws = set()
    hits = []

    for pname, lvl, kr, il_name in seeds_chunk:
        il_pads = ils_dict[il_name]
        # Snapshot at +63 (after opening draw (42, 0) has already fired!)
        pcl._load_snap(e.game, k_snap_bytes)
        rng_ptr.value = kr
        for p in il_pads[: 17 + 63]:
            e.game.step_game(GamePad(*p))
        snap63 = pcl._save_snap(e.game)

        base_seg = list(il_pads[17 + 63 : 17 + 100])  # rel +64..+100 (37 pads)
        for _ in range(trials_per_seed):
            tested += 1
            seg = list(base_seg)
            # Apply 1..2 midlevel-0f style perturbations in +63..+83 (index 0..20)
            n_ops = rnd.choices([1, 2], weights=[55, 45])[0]
            ops_desc = []
            for _ in range(n_ops):
                rel_off = rnd.randint(0, 20)  # +63..+83
                mode = rnd.choices(["stick1", "wiggle2", "btn", "crouch_lj"], weights=[30, 25, 20, 25])[0]
                b0, sx0, sy0 = seg[rel_off]
                if mode == "stick1":
                    dx = rnd.choice([-64, -40, -24, -16, -8, -4, 0, 4, 8, 16, 24, 40, 64])
                    dy = rnd.choice([-64, -40, -24, -16, -8, -4, 0, 4, 8, 16, 24, 40, 64])
                    seg[rel_off] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                    ops_desc.append((63 + rel_off, f"s1_{dx:+d}_{dy:+d}"))
                elif mode == "wiggle2" and rel_off + 1 < 22:
                    dx = rnd.choice([-32, -16, -8, -4, 0, 4, 8, 16, 32])
                    dy = rnd.choice([-32, -16, -8, -4, 0, 4, 8, 16, 32])
                    b1, sx1, sy1 = seg[rel_off + 1]
                    seg[rel_off] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                    seg[rel_off + 1] = (b1, mid.clamp_stick(sx1 - dx), mid.clamp_stick(sy1 - dy))
                    ops_desc.append((63 + rel_off, f"w2_{dx:+d}_{dy:+d}"))
                elif mode == "btn":
                    btn = rnd.choice([0x8000, 0x4000, 0x2000])
                    seg[rel_off] = (b0 ^ btn, sx0, sy0)
                    ops_desc.append((63 + rel_off, f"b_{btn:#x}"))
                else:
                    # Vary crouch-slide start (+77..+83) and long-jump release (c_start+1..+85)
                    c_start = rnd.randint(77, 83)
                    lj_rel = rnd.randint(c_start + 1, min(85, c_start + 4))
                    for r_f in range(77, c_start):
                        bb, xx, yy = seg[r_f - 63]
                        seg[r_f - 63] = (bb & ~0x2000, xx, yy)
                    for r_f in range(c_start, lj_rel):
                        bb, xx, yy = seg[r_f - 63]
                        seg[r_f - 63] = ((bb & ~0x8000) | 0x2000, xx, yy)
                    bb, xx, yy = seg[lj_rel - 63]
                    seg[lj_rel - 63] = (0xA000, xx, yy)
                    ops_desc.append((c_start, f"clj_{c_start}_{lj_rel}"))

            pcl._load_snap(e.game, snap63)
            pv = f32_fc.value
            ret_rd = None
            did_lj = False
            cf_ok = True
            best_d = 9999.0
            best_rel = None
            pin = None
            for j, p in enumerate(seg):
                e.game.step_game(GamePad(*p))
                rel = 64 + j
                if (mid._read_cf(e.game, e.A) & 4) != 4:
                    cf_ok = False
                    break
                if 80 <= rel <= 86 and st.action == 0x03000888:
                    did_lj = True
                v = f32_fc.value
                if v == 0.0 and pv != 0.0:
                    ret_rd = (rel, int(f32_100.value), int(i32_104.value))
                pv = v
                if 91 <= rel <= 96:
                    d = math.dist(st.pos, SPOT)
                    if d < best_d:
                        best_d = d
                        best_rel = rel
                    if pin is None and is_on_pedro_corner(st.action, st.pos, st.fvel):
                        pin = (rel, round(float(st.fvel), 3))
            if not cf_ok or not did_lj or ret_rd is None:
                continue
            lj_valid += 1
            ret_draws.add(ret_rd)
            if ret_rd == (99, 13, 5) and (pin is not None or best_d <= 80.0):
                diff_pads = [
                    [63 + j, list(p)] for j, p in enumerate(seg) if p != base_seg[j]
                ]
                hits.append(
                    {
                        "visit": visit,
                        "pname": pname,
                        "l6a2_lvl": lvl,
                        "k_rng": kr,
                        "k_hex": f"0x{kr:04x}",
                        "il": il_name,
                        "best_dist": round(best_d, 2),
                        "best_rel": best_rel,
                        "pin": pin,
                        "ops": ops_desc,
                        "approach_diffs": diff_pads,
                    }
                )
    return tested, lj_valid, len(ret_draws), hits


def run_mine_t122_approach(
    visit: str,
    wr_path: str,
    ascent_json: str,
    trials_per_seed: int = 800,
    workers: int = 8,
    seed_rng: int = 20261213,
) -> Dict[str, Any]:
    """Parallel +63..+85 return-draw & ACT_LONG_JUMP miner over all real 0f-cost (42,0) seeds."""
    t0 = time.time()
    with open(ascent_json, "r", encoding="utf-8") as f:
        asc = json.load(f)
    _, mp_pads = vc.read_m64(wr_path)
    ils = load_il_approaches(length=17 + 105)
    ladder = build_universal_l6a2_ladder(mp_pads)
    meta = VISIT_META[visit]
    a1, kf, h0, h1 = meta["a1"], meta["K"], meta["hub_start"], meta["hub_end"]
    prefixes = [("base", [])]
    for rec in asc[visit]["sample_prev_k"]:
        prefixes.append((f"prev({rec['delta_rng']:+d})", rec["diffs"]))

    e = vc.Emu("us")
    e.run_to(mp_pads, kf)
    ksnap = e.snapshot()
    k_snap_bytes = pcl._save_snap(e.game)

    seeds_42 = []
    for pname, diffs in prefixes:
        mod = list(mp_pads)
        for fi, p in diffs:
            mod[int(fi)] = (int(p[0]), int(p[1]), int(p[2]))
        e2 = vc.Emu("us")
        e2.run_to(mod, h0)
        sh = e2.snapshot()
        for lvl, l6_pads in ladder.items():
            e2.restore(sh)
            for p in l6_pads:
                e2.step(p)
            if e2.st.action != 0x1300:
                continue
            for f in range(h1, kf):
                e2.step(mod[f])
            if (e2.st.level, e2.st.area) != (14, 2) or (mid._read_cf(e2.game, e2.A) & 4) != 4:
                continue
            kr = int(e2.st.rng)
            for il_name, il_pads in ils.items():
                obs = eval_approach_from_k(e, ksnap, il_pads, a1, seed=kr, until_rel=64)
                if obs["redraws"] and obs["redraws"][0] == (63, 42, 0):
                    seeds_42.append((pname, lvl, kr, il_name))

    n_workers = max(1, min(workers, len(seeds_42)))
    chunks = [seeds_42[i::n_workers] for i in range(n_workers)]
    ctx = mproc.get_context("spawn")
    tasks = [
        (visit, wr_path, k_snap_bytes, ch, ils, trials_per_seed, seed_rng + 131 * i)
        for i, ch in enumerate(chunks)
    ]
    with ctx.Pool(n_workers) as pool:
        results = pool.map(_t122_approach_worker, tasks)

    tested = sum(r[0] for r in results)
    lj_valid = sum(r[1] for r in results)
    hits = []
    for r in results:
        hits.extend(r[3])
    hits.sort(key=lambda h: (0 if h["pin"] is not None else 1, h["best_dist"]))
    return {
        "visit": visit,
        "elapsed_s": round(time.time() - t0, 2),
        "seeds_42": len(seeds_42),
        "tested": tested,
        "lj_valid": lj_valid,
        "hits": hits,
    }


def build_s4_5774_m1fnet_l6a2_30(
    mp_pads: Sequence[Tuple[int, int, int]],
) -> List[Tuple[int, int, int]]:
    """Construct the exact 30-frame L6A2 walk (+2f hub -> -1f net on V094 S4) burning 60 RNG calls.

    Combined with the 0f-cost V093 wiggle at f=121411..121412 (`delta_rng = +5` -> entry L6A2 RNG
    0xbe2a), this lands on exact `K = 0x5774` (`a1 = 122,081`, `ttc_speed == 2`, `cf & 4 == 4`),
    which on the unmodified `S4` IL inputs draws `(42, 0)` at `+63`, pins `(504, -4407, -720)` at
    `+95`, draws `(13, 5)` at `+99` (`T = 122`), and reflects into `+126 ACT_IDLE (fv = 597.97)`
    at `f = 122,207` (`-1f` net faster than v135's `f = 122,208`).
    """
    base28 = list(mp_pads[VISIT_META["S2"]["hub_start"] : VISIT_META["S2"]["hub_end"]])

    def _scale_up(p: Tuple[int, int, int], k: float = 2.0) -> Tuple[int, int, int]:
        b, sx, sy = p
        return (b, mid.clamp_stick(round(sx * k)), mid.clamp_stick(round(sy * k)))

    l6a2_30 = list(base28)
    l6a2_30[0] = (0, 52, 70)
    for k in range(12, 21):
        l6a2_30[k] = _scale_up(base28[k], 2.0)
    l6a2_30[16] = (0, -33, -123)
    for k in range(21, 26):
        l6a2_30[k] = (0, -40, 127)
    l6a2_30[26] = (0x8000, -40, 127)
    l6a2_30[27] = (0, -40, 127)
    l6a2_30.append((0, -40, 127))
    l6a2_30.append((0, -40, 127))
    return l6a2_30


def export_s4_5774_m1fnet(
    wr_path: str,
    out_dir: str = SHARED_NOTES,
    refs_dir: str = REFS,
) -> Dict[str, Any]:
    """Export and live-verify the zero-RAM-edit S4 K=0x5774 T=122 (-1f net) seeds (+39, +100, +126)."""
    _, mp_pads = vc.read_m64(wr_path)
    ils = load_il_approaches(refs_dir, length=17 + 130)
    il_s4 = ils["S4"]

    mod = list(mp_pads)
    b0, sx0, sy0 = mod[121411]
    b1, sx1, sy1 = mod[121412]
    mod[121411] = (b0, sx0, sy0 - 2)
    mod[121412] = (b1, sx1, sy1 + 2)
    l6a2_30 = build_s4_5774_m1fnet_l6a2_30(mp_pads)

    # Splice 30 frames into S4 L6A2 [121930:121958] (+2f -> K = 122064, a1 = 122081)
    s4_k_prefix = mod[:121930] + l6a2_30 + mod[121958:122062]
    assert len(s4_k_prefix) == 122064
    a1 = 122081

    seed_39 = s4_k_prefix + il_s4[: 17 + 39]      # 122120 (a1 + 39)
    seed_100 = s4_k_prefix + il_s4[: 17 + 100]    # 122181 (a1 + 100)
    seed_126 = s4_k_prefix + il_s4[: 17 + 126]    # 122207 (a1 + 126 ACT_IDLE, -1f net vs v135!)

    # Full Frame-0 ZERO-RAM-EDIT live US WASM verification!
    e = vc.Emu("us")
    e.run_to(seed_126, 122064)
    if (e.st.level, e.st.area) != (14, 2) or int(e.st.rng) != 0x5774 or (mid._read_cf(e.game, e.A) & 4) != 4:
        raise RuntimeError(f"S4 0x5774 failed K check: L{e.st.level}A{e.st.area} rng={e.st.rng:#06x}")
    ksnap = e.snapshot()
    obs = eval_approach_from_k(e, ksnap, il_s4[: 17 + 101], a1, seed=None, until_rel=100)
    if not obs["ttc_speed_ok"] or not obs["cf_ok"] or obs["redraws"][:2] != [(63, 42, 0), (99, 13, 5)]:
        raise RuntimeError(f"S4 0x5774 failed T=122 check: {obs}")
    if obs["first_corner"] is None or obs["first_corner"][0] != 95:
        raise RuntimeError(f"S4 0x5774 failed +95 corner check: {obs}")

    # Verify +126 ACT_IDLE (0x0C400201, fv~598.0, cf&4==4) at exact f=122207!
    e.restore(ksnap)
    for p in il_s4[: 17 + 126]:
        e.step(p)
        if (mid._read_cf(e.game, e.A) & 4) != 4:
            raise RuntimeError(f"cf&4!=4 at f={e.frame}")
    if e.frame != 122207 or e.st.action != 0x0C400201 or abs(e.st.fvel - 598.0) > 0.1:
        raise RuntimeError(
            f"S4 0x5774 failed +126 ACT_IDLE check: f={e.frame} act={e.st.action:#x} fv={e.st.fvel}"
        )

    p39 = os.path.join(out_dir, "us_v135_cf4_ttc_s4_5774_m1fnet_t122_seed_122120.m64")
    p100 = os.path.join(out_dir, "us_v135_cf4_ttc_s4_5774_m1fnet_t122_corner_122181.m64")
    p126 = os.path.join(out_dir, "us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64")
    mid._write_m64_preserving_header(wr_path, p39, seed_39)
    mid._write_m64_preserving_header(wr_path, p100, seed_100)
    mid._write_m64_preserving_header(wr_path, p126, seed_126)
    return {
        "k_hex": "0x5774",
        "a1": a1,
        "obs": obs,
        "idle_frame": e.frame,
        "idle_action": hex(e.st.action),
        "idle_fvel": round(float(e.st.fvel), 4),
        "idle_pos": [round(float(x), 2) for x in e.st.pos],
        "idle_cf": mid._read_cf(e.game, e.A),
        "files": {"seed_39": p39, "corner_100": p100, "idle_126": p126},
    }


def export_verified_seed_and_guide(
    wr_path: str,
    visit: str,
    diffs: Sequence[Tuple[int, Tuple[int, int, int]]],
    l6a2_pads: Optional[Sequence[Tuple[int, int, int]]],
    il_name: str,
    seed_out: str,
    guide_out: str,
    refs_dir: str = REFS,
    require_t122: bool = False,
) -> Dict[str, Any]:
    """Write zero-RAM-edit seed (ending at a1+39) and IL-approach guide (ending at a1+100)."""
    meta = VISIT_META[visit]
    a1, kf, h0, h1 = meta["a1"], meta["K"], meta["hub_start"], meta["hub_end"]
    _, mp_pads = vc.read_m64(wr_path)
    ils = load_il_approaches(refs_dir, length=17 + 105)
    il_pads = ils[il_name]

    mod = list(mp_pads)
    for f_idx, pad in diffs:
        mod[int(f_idx)] = (int(pad[0]), int(pad[1]), int(pad[2]))
    if l6a2_pads is not None:
        if len(l6a2_pads) != h1 - h0:
            raise ValueError(f"Expected {h1 - h0} L6A2 pads, got {len(l6a2_pads)}")
        mod[h0:h1] = [(int(p[0]), int(p[1]), int(p[2])) for p in l6a2_pads]

    seed_pads = mod[: a1 + 39]
    guide_pads = list(mod[:kf]) + list(il_pads[: 17 + 100])
    if len(guide_pads) != a1 + 100:
        raise ValueError(f"Expected guide length {a1 + 100}, got {len(guide_pads)}")

    # Live US WASM verification from Frame 0 (ZERO RAM edits!)
    e = vc.Emu("us")
    e.run_to(guide_pads, kf)
    if (e.st.level, e.st.area) != (14, 2) or (mid._read_cf(e.game, e.A) & 4) != 4:
        raise RuntimeError(f"Guide failed L14A2 check at K={kf}: L{e.st.level}A{e.st.area}")
    k_rng = int(e.st.rng)
    k_snap = e.snapshot()
    obs = eval_approach_from_k(e, k_snap, il_pads[: 17 + 100], a1, seed=None, until_rel=100)
    if not obs["ttc_speed_ok"] or not obs["cf_ok"]:
        raise RuntimeError(f"Guide failed ttc_speed/cf check: {obs}")
    if not obs["redraws"] or obs["redraws"][0] != (63, 42, 0):
        raise RuntimeError(f"Guide did not open (42, 0): {obs['redraws']}")
    if require_t122 and obs["redraws"][:2] != [(63, 42, 0), (99, 13, 5)]:
        raise RuntimeError(f"Guide did not draw (42,0)+(13,5): {obs['redraws']}")
    if obs["first_corner"] is None or obs["first_corner"][0] > 96:
        raise RuntimeError(f"Guide missed corner <= +96: {obs['first_corner']}")

    mid._write_m64_preserving_header(wr_path, seed_out, seed_pads)
    mid._write_m64_preserving_header(wr_path, guide_out, guide_pads)
    return {
        "visit": visit,
        "k_rng": k_rng,
        "k_hex": f"0x{k_rng:04x}",
        "il": il_name,
        "seed_out": os.path.abspath(seed_out),
        "guide_out": os.path.abspath(guide_out),
        "obs": obs,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sk = sub.add_parser("screen-k", help="Screen all 65,114 reachable K seeds across all 4 IL approaches")
    p_sk.add_argument("--wr", default=DEFAULT_WR)
    p_sk.add_argument("--out", default="/tmp/us_ttc_t122_k_screen.json")
    p_sk.add_argument("--workers", type=int, default=8)
    p_sk.add_argument("--limit", type=int, default=None)

    p_lad = sub.add_parser("l6a2-ladder", help="Build and display universal L6A2 0f-cost dust ladder")
    p_lad.add_argument("--wr", default=DEFAULT_WR)

    p_ma = sub.add_parser("mine-ascent", help="Mine 0f-cost preceding-visit ascent K seeds x L6A2 ladder")
    p_ma.add_argument("visits", help="Comma-separated visits, e.g. S5,S4,S1,S2")
    p_ma.add_argument("--wr", default=DEFAULT_WR)
    p_ma.add_argument("--screen", default="/tmp/us_ttc_t122_k_screen.json")
    p_ma.add_argument("--trials", type=int, default=1500, help="Trials per worker")
    p_ma.add_argument("--workers", type=int, default=8)
    p_ma.add_argument("--seed", type=int, default=20261213)
    p_ma.add_argument("--out", default="/tmp/us_ttc_t122_ascent_hits.json")

    p_ta = sub.add_parser("mine-t122-approach", help="Mine +63..+85 return-draw & ACT_LONG_JUMP T=122 hits on real 0f-cost (42,0) seeds")
    p_ta.add_argument("visits", help="Comma-separated visits, e.g. S5,S4,S1,S2")
    p_ta.add_argument("--wr", default=DEFAULT_WR)
    p_ta.add_argument("--ascent", default="/tmp/us_ttc_t122_ascent_hits.json")
    p_ta.add_argument("--trials-per-seed", type=int, default=1200)
    p_ta.add_argument("--workers", type=int, default=8)
    p_ta.add_argument("--seed", type=int, default=20261213)
    p_ta.add_argument("--out", default="/tmp/us_ttc_t122_approach_hits.json")

    p_es4 = sub.add_parser("export-s4-5774", help="Export Frame-0 verified S4 K=0x5774 T=122 (-1f net) seeds (+39, +100, +126)")
    p_es4.add_argument("--wr", default=DEFAULT_WR)
    p_es4.add_argument("--out-dir", default=SHARED_NOTES)

    p_e0 = sub.add_parser("export-0fhub", help="Export Frame-0 verified 0f-hub (42,0)+corner<=96 seeds for S5 and S1")
    p_e0.add_argument("--wr", default=DEFAULT_WR)
    p_e0.add_argument("--ascent", default="/tmp/us_ttc_t122_ascent_hits.json")
    p_e0.add_argument("--out-dir", default=SHARED_NOTES)

    args = ap.parse_args()
    if args.cmd == "screen-k":
        res = run_screen_k(args.wr, args.out, workers=args.workers, limit=args.limit)
        print(f"Screened {res['total_seeds']} K seeds in {res['elapsed_s']}s -> {args.out}")
        for n in ("S4", "S1", "S2", "S5"):
            pinned = sum(1 for r in res["hits_05"][n] if r["corner"] is not None and r["corner"][0] <= 96)
            print(
                f"  {n}: open(42,0)={res['open_42_0_counts'][n]}, "
                f"0+0={res['hits_00_counts'][n]}, "
                f"0+5={len(res['hits_05'][n])} (corner<=+96: {pinned}), "
                f"5+0={len(res['hits_50'][n])}"
            )
        print(f"  UNION pinned 0+5 across 4 IL approaches: {len(res['pinned_05_seeds'])} distinct K seeds")
    elif args.cmd == "l6a2-ladder":
        _, mp_pads = vc.read_m64(args.wr)
        lad = build_universal_l6a2_ladder(mp_pads)
        print(f"Universal L6A2 ladder ({len(lad)} levels): {sorted(lad.keys())}")
    elif args.cmd == "mine-ascent":
        all_out = {}
        for v in [x.strip().upper() for x in args.visits.split(",") if x.strip()]:
            res = run_mine_ascent(
                v,
                args.wr,
                args.screen,
                trials_per_worker=args.trials,
                workers=args.workers,
                seed_rng=args.seed,
            )
            print(
                f"=== {v} ({res['elapsed_s']}s): tested={res['tested']} pres={res['preserved']} "
                f"unique_prev_K={res['unique_prev_k']} (+base x {len(res['l6a2_levels'])} L6A2 = {res['total_reachable_k']}) "
                f"JACKPOTS={len(res['jackpots'])} ===",
                flush=True,
            )
            for jp in res["jackpots"][:10]:
                print(
                    f"  *** JACKPOT {v}!! prevK={jp['prev_k_hex']} + L6A2_dr={jp['hub_delta_rng']:+d} "
                    f"-> K={jp['final_k_hex']} ILs={jp['ils']} ({len(jp['diffs'])} frame diffs)",
                    flush=True,
                )
            res_save = {k: val for k, val in res.items() if k != "ladder"}
            all_out[v] = res_save
        if args.out:
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(all_out, f, indent=2)
            print(f"Saved results -> {args.out}")
    elif args.cmd == "mine-t122-approach":
        all_out = {}
        for v in [x.strip().upper() for x in args.visits.split(",") if x.strip()]:
            res = run_mine_t122_approach(
                v,
                args.wr,
                args.ascent,
                trials_per_seed=args.trials_per_seed,
                workers=args.workers,
                seed_rng=args.seed,
            )
            pinned = [h for h in res["hits"] if h["pin"] is not None]
            print(
                f"=== {v} ({res['elapsed_s']}s): seeds42={res['seeds_42']} tested={res['tested']} "
                f"lj_valid={res['lj_valid']} T=122_HITS={len(res['hits'])} EXACT_PINNED={len(pinned)} ===",
                flush=True,
            )
            for h in res["hits"][:10]:
                print(
                    f"  *** {v} T=122: K={h['k_hex']} ({h['pname']}, L6A2={h['l6a2_lvl']}) IL={h['il']} "
                    f"dist={h['best_dist']}u@{h['best_rel']} pin={h['pin']} ops={h['ops']}",
                    flush=True,
                )
            all_out[v] = res
        if args.out:
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(all_out, f, indent=2)
            print(f"Saved results -> {args.out}")
    elif args.cmd == "export-s4-5774":
        res = export_s4_5774_m1fnet(args.wr, out_dir=args.out_dir)
        print(json.dumps(res, indent=2))
    elif args.cmd == "export-0fhub":
        with open(args.ascent, "r", encoding="utf-8") as f:
            asc = json.load(f)
        _, mp_pads = vc.read_m64(args.wr)
        ladder = build_universal_l6a2_ladder(mp_pads)
        exports = [
            (
                "S5",
                asc["S5"]["sample_prev_k"][0]["diffs"],
                ladder[4],
                "S5",
                "us_v135_cf4_ttc_s5_c792_0fhub_seed_124022.m64",
                "us_v135_cf4_ttc_s5_c792_il_approach_GUIDE_ONLY_not_a_result_124083.m64",
            ),
            (
                "S5",
                [],
                ladder[48],
                "S1",
                "us_v135_cf4_ttc_s5_beb3_0fhub_seed_124022.m64",
                "us_v135_cf4_ttc_s5_beb3_il_approach_GUIDE_ONLY_not_a_result_124083.m64",
            ),
            (
                "S1",
                [],
                ladder[40],
                "S5",
                "us_v135_cf4_ttc_s1_3ffc_0fhub_seed_122831.m64",
                "us_v135_cf4_ttc_s1_3ffc_il_approach_GUIDE_ONLY_not_a_result_122892.m64",
            ),
        ]
        for visit, diffs, l6_pads, il_name, s_fn, g_fn in exports:
            res = export_verified_seed_and_guide(
                args.wr,
                visit,
                diffs,
                l6_pads,
                il_name,
                os.path.join(args.out_dir, s_fn),
                os.path.join(args.out_dir, g_fn),
                require_t122=False,
            )
            print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
