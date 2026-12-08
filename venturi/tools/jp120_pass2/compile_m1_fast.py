#!/usr/bin/env python3
"""Milestone-1 (`V000..V028`, 33★) Pass-2 Compiler & BBH Courtyard `0x0e25` Reorder Scanner.

1. Immediately verifies & compiles `runs/jp120_pass2/m1_33star_v27s3.m64` (~41,200f, -5,000f vs 46,214f!)
   by splicing V028 onto @scout-3's #322 `v027_fast30v2_opt.m64` (40,014f).
2. Welds #296 `scout-2/v014_welded_fast.m64` (-453f live!) -> `scout-1/v015_opt` (-455f live!) ->
   V016..V022 -> #302 `scout-1/v023_opt_v2.m64` (-211f!) -> V024..V026 into
   `runs/jp120_pass2/fast_30star_v026_v3.m64` (~35,170f, only ~+487f over US 34,683f!!).
3. Scans BBH Courtyard orderings of {V024, V025, V026, V028} after V023 to find which ordering lands
   closest to `L26A1 0x0e25` for @scout-3's incoming #323 `V027` Exact-RNG (`<= 2,950f`) package!
"""
from __future__ import annotations

import itertools
import json
import math
import os
import sys
import time
from typing import List, Tuple

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/jp120_pass2")
os.makedirs(OUT_DIR, exist_ok=True)

sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_fast_v026 import try_door_gp_wide
from gpu_matrix.compile_m1_v028 import find_obj, steer_to
from gpu_matrix.pass2_compiler import (
    extract_chain_specs,
    read_save_stars_bytes,
    star_mask_superset,
    try_hub_gp_reenter,
    try_lockstep_us,
    try_shifted_slice,
    verify_slice_on_state,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, load_snapshot, save_snapshot


def rng_dist(a: int, b: int) -> int:
    return (RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN


def load_sl(rel: str, prev_vi: int) -> List[jp_core.GamePad]:
    plen = (os.path.getsize(os.path.join(ROOT, f"tools/jp_port/chain/v{prev_vi:03d}.m64")) - 1024) // 4
    _, ps = jp_core.load_m64(os.path.join(ROOT, rel))
    return ps[plen:]


def splice_v028_on_v027(gen, hdr, f27_path: str, out_m64: str):
    """Splice V028 BBH:S6 onto any verified 32★ V027 Courtyard exit."""
    _, p27 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v027.m64"))
    _, p28 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v028.m64"))
    sl28 = p28[len(p27):]
    _, f27 = jp_core.load_m64(f27_path)

    g0 = gen.create_game()
    s0 = jp_core.FastState(g0, jp_core.JP)
    for p in p27:
        g0.step_game(p)
    m_before = read_save_stars_bytes(s0)
    as_idx = None
    target_act = 2
    for idx, p in enumerate(sl28):
        if as_idx is None and s0.level == 4 and jp_core.read_i16(s0.base, jp_core.JP["sActSelectorMenuTimer"]) >= 11:
            as_idx = idx
        g0.step_game(p)
        if as_idx is not None and idx == as_idx + 4:
            target_act = jp_core.read_i16(s0.base, jp_core.JP["sLoadedActNum"]) or 2
    m_after = read_save_stars_bytes(s0)
    dm28 = [a & ~b for a, b in zip(m_after, m_before)]

    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in f27:
        g.step_game(p)

    # First try verbatim sl28 (with small neutral sync) for exact US pace (~1,193f)
    sn0 = save_snapshot(g)
    for sh in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        load_snapshot(g, sn0)
        cand = ([jp_core.NEUTRAL_PAD] * sh + sl28) if sh > 0 else (sl28[-sh:] if sh < 0 else sl28)
        for p in cand:
            g.step_game(p)
        m = read_save_stars_bytes(sj)
        if sj.level == 26 and sj.area == 1 and star_mask_superset(m, dm28):
            out = list(f27) + list(cand)
            jp_core.save_m64(out_m64, hdr, out)
            fix_jp_m64_header(out_m64)
            print(f"[PART 1 VERBATIM V028!] {out_m64}: {len(out):,}f (v028={len(cand)}f, sh={sh:+d}) st={sj.stars} BBH=0x{m[5]:02x} rng=0x{sj.rng:04x}", flush=True)
            return out, len(out), sj.rng

    # Fallback: live Courtyard boo-chase (same proven logic as compile_m1_v028.py)
    load_snapshot(g, sn0)
    walk_pads: List[jp_core.GamePad] = []
    for k in range(420):
        if sj.level == 4:
            break
        boo = find_obj(sj, 0x7F7300)
        cage = find_obj(sj, 0x7F61A0)
        if sj.pos[2] > -1500.0 and sj.pos[0] > -900.0:
            tx, tz = -1500.0, -1900.0
            btn = jp_core.A_BTN if (k % 25 in (0, 1)) else 0
        elif boo is not None:
            tx, tz = boo[0], boo[2]
            dist = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
            if dist < 260.0:
                btn = jp_core.B_BTN if (k % 6 in (0, 1)) else (jp_core.A_BTN if (k % 6 == 3) else 0)
            else:
                btn = jp_core.A_BTN if (k % 22 in (0, 1)) else 0
        elif cage is not None:
            tx, tz = cage[0], cage[2]
            btn = jp_core.A_BTN if (k % 14 in (0, 1)) else 0
        else:
            tx, tz, btn = -1444.6, -2343.1, 0
        p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        walk_pads.append(p)
    assert sj.level == 4, f"Failed L4 entry for V028: L{sj.level}A{sj.area}"
    as_pads: List[jp_core.GamePad] = []
    while jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"]) < 1 and len(as_pads) < 40:
        g.step_game(jp_core.NEUTRAL_PAD); as_pads.append(jp_core.NEUTRAL_PAD)
    init_act = jp_core.read_i8(sj.base, jp_core.JP["sInitSelectedActNum"])
    diff = target_act - init_act
    for _ in range(abs(diff)):
        sx = 127 if diff > 0 else -128
        for p in (jp_core.GamePad(0, sx, 0), jp_core.NEUTRAL_PAD):
            g.step_game(p); as_pads.append(p)
    while jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"]) < 11 and len(as_pads) < 60:
        g.step_game(jp_core.NEUTRAL_PAD); as_pads.append(jp_core.NEUTRAL_PAD)
    sn_as = save_snapshot(g)
    for w_as in range(16):
        load_snapshot(g, sn_as)
        wp = [jp_core.NEUTRAL_PAD] * w_as + [jp_core.GamePad(jp_core.A_BTN, 0, 0)]
        for p in wp: g.step_game(p)
        for p in sl28[as_idx + 1:]: g.step_game(p)
        m = read_save_stars_bytes(sj)
        if sj.level == 26 and sj.area == 1 and star_mask_superset(m, dm28):
            out = list(f27) + walk_pads + as_pads + wp + list(sl28[as_idx + 1:])
            jp_core.save_m64(out_m64, hdr, out)
            fix_jp_m64_header(out_m64)
            print(f"[PART 1 BOO-CHASE V028!] {out_m64}: {len(out):,}f (v028={len(out)-len(f27)}f, w={w_as}) st={sj.stars} BBH=0x{m[5]:02x} rng=0x{sj.rng:04x}", flush=True)
            return out, len(out), sj.rng
    raise RuntimeError("Failed splicing V028 onto v027_fast30v2_opt!")


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    specs, hdr = extract_chain_specs(gen_jp, 14, 28)

    # =========================================================================
    # PART 1: Immediate Milestone-1 Baseline (`v027_fast30v2_opt` + `V028` -> ~41,200f!)
    # =========================================================================
    print("=== PART 1: Compiling m1_33star_v27s3.m64 (v027_fast30v2_opt + V028) ===", flush=True)
    m1_s3_path = os.path.join(OUT_DIR, "m1_33star_v27s3.m64")
    f27_s3 = os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_bbh_100c/v027_fast30v2_opt.m64")
    m1_pads, m1_len, m1_rng = splice_v028_on_v027(gen_jp, hdr, f27_s3, m1_s3_path)
    # Independent Frame-0 check
    gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
    for p in m1_pads: gv.step_game(p)
    mv = read_save_stars_bytes(sv)
    assert sv.stars == 33 and mv[5] == 0x7F and sv.level == 26 and sv.area == 1
    print(f"  [VERIFIED FRAME-0] {m1_s3_path}: {m1_len:,}f (SAVED -{46214-m1_len:,}f vs 46,214f! delta vs US 38,750f = {m1_len-38750:+d}f) st={sv.stars} BBH=0x{mv[5]:02x}", flush=True)

    # =========================================================================
    # PART 2: Weld #296 `v014_welded_fast.m64` -> V015..V026 (`#302` `v023_opt_v2.m64`!)
    # =========================================================================
    print("\n=== PART 2: Welding fast_30star_v026_v3.m64 (#296 v014_welded_fast + #302 v023_opt_v2) ===", flush=True)
    v14_path = os.path.join(ROOT, "runs/old_star_opt/scout-2/v014_welded_fast.m64")
    _, v14_pads = jp_core.load_m64(v14_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in v14_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(v14_pads)
    logs = [{"visit": "V000..V014_weld", "variant": "scout2_v014_welded_fast", "dur_f": len(compiled), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}]
    print(f"  Booted v014_welded_fast: {len(compiled):,}f stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)

    def splice_visit(vi: int, cands: List[Tuple[str, List[jp_core.GamePad]]], allow_wide_door: bool = False):
        spec = specs[vi]
        snap = save_snapshot(g)
        load_snapshot(g, snap); slv = int(sj.level); cl = None
        for kf in range(260):
            if kf > 5 and sj.level == slv and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x1327):
                cl = kf; break
            g.step_game(jp_core.NEUTRAL_PAD)
        cr = spec.get("ctrl_ref")
        cd = (cl - cr) if (cl is not None and cr is not None) else 0

        for cname, cpads in cands:
            synced = ([jp_core.NEUTRAL_PAD] * cd + cpads) if cd > 0 else (cpads[-cd:] if cd < 0 and len(cpads) > (-cd) + 20 else cpads)
            ok, out_p, _ = verify_slice_on_state(g, sj, snap, cpads, spec)
            if ok:
                return cname, "direct", out_p
            for off in (cd, cd + 1, cd - 1, 1, -1, 2, -2, 3, -3, 4, -4):
                if off == 0 or abs(off) > 80:
                    continue
                mp = ([jp_core.NEUTRAL_PAD] * off + cpads) if off > 0 else (cpads[-off:] if len(cpads) > (-off) + 20 else None)
                if mp is None:
                    continue
                ok, out_p, _ = verify_slice_on_state(g, sj, snap, mp, spec)
                if ok:
                    return cname, f"sync_{off:+d}f", out_p
            if allow_wide_door:
                ok, lbl, out_p, _ = try_door_gp_wide(g, sj, snap, synced, spec, max_ngp=16)
                if ok:
                    return cname, lbl, out_p
            ok, lbl, out_p, _ = try_hub_gp_reenter(g, sj, snap, synced, spec)
            if ok:
                return cname, lbl, out_p
            ok, lbl, out_p, _ = try_shifted_slice(g, sj, snap, synced, spec, max_wait=32)
            if ok:
                return cname, lbl, out_p
        # Clean ACT_IDLE wait sweep (0.0u drift, +4 RNG/f in L26A1 Courtyard!)
        for cname, cpads in cands:
            load_snapshot(g, snap)
            idle_i = None; saw_d = False
            for idx, p in enumerate(cpads[:240]):
                if sj.action == 0x1327: saw_d = True
                if sj.action == jp_core.ACT_IDLE and (saw_d or idx > 100):
                    idle_i = idx; break
                g.step_game(p)
            if idle_i is not None:
                for w_id in range(1, 33):
                    mp = cpads[:idle_i] + [jp_core.NEUTRAL_PAD] * w_id + cpads[idle_i:]
                    ok, out_p, _ = verify_slice_on_state(g, sj, snap, mp, spec)
                    if ok:
                        return cname, f"idle_w+{w_id}f", out_p
        ok, out_p, _ = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap, cands[-1][1], spec)
        if ok:
            return cands[-1][0], "lockstep", out_p
        return "", "", []

    # V015..V017 (if V017 misses Chain Chomp RNG, auto-dial V016's L24A1 act-selector by +1..+16f!)
    sn14 = save_snapshot(g)
    c15, m15, p15 = splice_visit(15, [("v015_scout1_opt", load_sl("runs/old_star_opt/scout-1/v015_opt.m64", 14)), ("chain", load_sl("tools/jp_port/chain/v015.m64", 14))])
    assert p15, "Failed V015!"
    load_snapshot(g, sn14)
    for p in p15: g.step_game(p)
    compiled.extend(p15)
    logs.append({"visit": "V015", "variant": c15, "mode": m15, "dur_f": len(p15), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
    print(f"  [OK] V015 {c15:22s} ({m15:10s}) dur={len(p15):4d}f cum={len(compiled):6d}f st={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)

    sn15 = save_snapshot(g)
    sl16 = load_sl("tools/jp_port/chain/v016.m64", 15)
    sl17 = load_sl("tools/jp_port/chain/v017.m64", 16)
    as16 = None
    for idx_k, pk in enumerate(sl16):
        if as16 is None and sj.level == 24 and jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"]) >= 11 and (pk.button & jp_core.A_BTN):
            as16 = idx_k
        g.step_game(pk)
    assert as16 is not None
    v16_17_ok = False
    for w16 in range(0, 20):
        cand16 = sl16[:as16] + [jp_core.NEUTRAL_PAD] * w16 + sl16[as16:]
        ok16, op16, _ = verify_slice_on_state(g, sj, sn15, cand16, specs[16])
        if not ok16:
            continue
        load_snapshot(g, sn15)
        for p in op16: g.step_game(p)
        sn16 = save_snapshot(g)
        c17, m17, op17 = splice_visit(17, [("chain", sl17)])
        if op17:
            load_snapshot(g, sn15)
            for p in op16: g.step_game(p)
            compiled.extend(op16)
            logs.append({"visit": "V016", "variant": "chain", "mode": f"as_w+{w16}f", "dur_f": len(op16), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V016 {'chain':22s} (as_w+{w16}f   ) dur={len(op16):4d}f cum={len(compiled):6d}f st={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)
            for p in op17: g.step_game(p)
            compiled.extend(op17)
            logs.append({"visit": "V017", "variant": c17, "mode": m17, "dur_f": len(op17), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V017 {c17:22s} ({m17:10s}) dur={len(op17):4d}f cum={len(compiled):6d}f st={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)
            v16_17_ok = True
            break
    assert v16_17_ok, "Failed V016+V017!"

    # V018+V019+V022 weld (try #324 scout-2 v019_bob_100c_s2_welded_fast (-26f!) FIRST, then scout-1 weld!)
    sn17 = save_snapshot(g)
    _, w19_full = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-1/v018_to_v019_weld.m64"))
    _, s2_v19_full = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64"))
    plen17 = (os.path.getsize(os.path.join(ROOT, "tools/jp_port/chain/v017.m64")) - 1024) // 4
    weld18_cands = [
        ("scout2_v019_fast_weld", list(s2_v19_full[plen17:]) + list(w19_full[26954:])),
        ("scout1_v018_v019_weld", list(w19_full[plen17:])),
    ]
    weld18_ok = False
    for wname, wsl in weld18_cands:
        for sh in (0, 1, -1, 2, -2):
            load_snapshot(g, sn17)
            cand = ([jp_core.NEUTRAL_PAD] * sh + wsl) if sh > 0 else (wsl[-sh:] if sh < 0 else wsl)
            for p in cand: g.step_game(p)
            rm = read_save_stars_bytes(sj)
            if sj.stars == 24 and rm[1] == 0x73 and sj.level == 6 and sj.area == 1:
                weld18_ok = True
                compiled.extend(cand)
                logs.append({"visit": "V018+V019+V022", "variant": wname, "mode": f"sh{sh:+d}", "dur_f": len(cand), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
                print(f"  [OK] V018+V019+V022 {wname:18s} (sh{sh:+d}) dur={len(cand):4d}f cum={len(compiled):6d}f st={sj.stars:2d} bob=0x{rm[1]:02x} rng=0x{sj.rng:04x}", flush=True)
                break
        if weld18_ok:
            break
    if not weld18_ok:
        load_snapshot(g, sn17)
        c18, m18, p18 = splice_visit(18, [("v018_opt", load_sl("runs/old_star_opt/scout-4/v018_opt.m64", 17)), ("chain", load_sl("tools/jp_port/chain/v018.m64", 17))])
        assert p18
        load_snapshot(g, sn17)
        for p in p18: g.step_game(p)
        compiled.extend(p18)
        sn18 = save_snapshot(g)
        c19, m19, p19 = splice_visit(19, [
            ("v019_scout1", load_sl("runs/old_star_opt/scout-1/v019_opt.m64", 18)),
            ("v019_scout6", load_sl("runs/old_star_opt/scout-6/v019_opt.m64", 18)),
            ("v019_rng_free", load_sl("runs/old_star_opt/scout-6/v019_opt_rng_free.m64", 18)),
        ])
        assert p19
        load_snapshot(g, sn18)
        for p in p19: g.step_game(p)
        compiled.extend(p19)
        print(f"  [OK] V018+V019 split: {c18}({len(p18)}f) + {c19}({len(p19)}f) cum={len(compiled):6d}f st={sj.stars} rng=0x{sj.rng:04x}", flush=True)

    # V020..V022 (auto-skip V022 if bob=0x73!)
    for vi in (20, 21, 22):
        rm = read_save_stars_bytes(sj)
        if star_mask_superset(rm, specs[vi]["delta_mask"]):
            print(f"  [SKIP] V{vi:03d} already satisfied!", flush=True)
            continue
        sn = save_snapshot(g)
        cname, mode, out_p = splice_visit(vi, [("chain", load_sl(f"tools/jp_port/chain/v{vi:03d}.m64", vi - 1))])
        assert out_p, f"Failed V{vi:03d}!"
        load_snapshot(g, sn)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": f"V{vi:03d}", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V{vi:03d} {cname:22s} ({mode:10s}) dur={len(out_p):4d}f cum={len(compiled):6d}f st={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)

    # V023..V026 with #302 `scout-1/v023_opt_v2.m64` FIRST!
    v23_cands = [
        ("v023_scout1_opt_v2",      load_sl("runs/old_star_opt/scout-1/v023_opt_v2.m64", 22)),
        ("v023_scout1_opt_p155",    load_sl("runs/old_star_opt/scout-1/v023_opt.m64", 22)),
        ("v023_scout1_opt_ne_p164", load_sl("runs/old_star_opt/scout-1/v023_opt_ne.m64", 22)),
        ("v023_bbh_s1_opt3",        load_sl("runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64", 22)),
    ]
    v26_cands = [
        ("v026_opt",   load_sl("runs/old_star_opt/tas120-explorer/v026_opt.m64", 25)),
        ("v026_chain", load_sl("tools/jp_port/chain/v026.m64", 25)),
    ]
    sn22 = save_snapshot(g)
    base_len = len(compiled)
    best_30 = None
    for v23_name, v23_sl in v23_cands:
        load_snapshot(g, sn22)
        c23, m23, p23 = splice_visit(23, [(v23_name, v23_sl)], allow_wide_door=True)
        if not p23:
            continue
        load_snapshot(g, sn22)
        for p in p23: g.step_game(p)
        tail_pads = list(p23)
        tail_logs = [{"visit": "V023", "variant": c23, "mode": m23, "dur_f": len(p23), "cum_frames": base_len + len(tail_pads), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}]
        print(f"  [TRY] V023 {c23:24s} ({m23:10s}) dur={len(p23):4d}f cum={base_len+len(tail_pads):6d}f rng=0x{sj.rng:04x}", flush=True)
        sn_after_v23 = save_snapshot(g)
        ok_rest = True
        for vi in (24, 25, 26):
            sn = save_snapshot(g)
            cands_i = v26_cands if vi == 26 else [("chain", load_sl(f"tools/jp_port/chain/v{vi:03d}.m64", vi - 1))]
            cn, md, op = splice_visit(vi, cands_i)
            if not op:
                print(f"    [BACKTRACK] V{vi:03d} blocked after {v23_name}", flush=True)
                ok_rest = False; break
            load_snapshot(g, sn)
            for p in op: g.step_game(p)
            tail_pads.extend(op)
            tail_logs.append({"visit": f"V{vi:03d}", "variant": cn, "mode": md, "dur_f": len(op), "cum_frames": base_len + len(tail_pads), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V{vi:03d} {cn:22s} ({md:10s}) dur={len(op):4d}f cum={base_len+len(tail_pads):6d}f st={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)
        if ok_rest:
            tot = base_len + len(tail_pads)
            if best_30 is None or tot < best_30[0]:
                best_30 = (tot, list(compiled) + tail_pads, list(logs) + tail_logs, int(sj.rng), sn_after_v23, list(compiled) + list(p23))
            break
    assert best_30 is not None, "Failed V023..V026!"
    tot30, pads30, logs30, rng30, sn_after_v23, pads_after_v23 = best_30

    out30 = os.path.join(OUT_DIR, "fast_30star_v026_v3.m64")
    jp_core.save_m64(out30, hdr, pads30)
    fix_jp_m64_header(out30)

    # Independent Frame-0 check
    gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
    for p in pads30: gv.step_game(p)
    mv = read_save_stars_bytes(sv)
    passed30 = (sv.stars == 30 and mv[1] == 0x7F and mv[2] == 0x7F and mv[4] == 0x7F and sv.level == 26 and sv.area == 1)
    rep30 = {
        "out_m64": out30, "passed_frame0": passed30, "total_frames": len(pads30),
        "saved_vs_v2_35836f": 35836 - len(pads30), "delta_vs_us_34683f": len(pads30) - 34683,
        "stars": int(sv.stars), "end_rng": f"0x{sv.rng:04x}", "dist_to_0x0e25": rng_dist(sv.rng, 0x0E25),
        "visits": logs30, "elapsed_s": round(time.time() - t0, 1),
    }
    json.dump(rep30, open(os.path.join(OUT_DIR, "fast_30star_v026_v3_report.json"), "w"), indent=2)
    print(f"\n=== fast_30star_v026_v3 VERIFIED={passed30} ===", flush=True)
    print(f"  Total: {len(pads30):,}f (SAVED -{35836-len(pads30)}f vs v2 35,836f! delta vs US 34,683f = {len(pads30)-34683:+d}f)", flush=True)
    print(f"  End L26A1 rng=0x{sv.rng:04x} (dist to V027 target 0x0e25 = {rng_dist(sv.rng, 0x0E25)} ticks)", flush=True)

    # =========================================================================
    # PART 3: Quick BBH Courtyard Reorder Scan (`{V024, V025, V026, V028}` -> closest to `L26A1 0x0e25`!)
    # =========================================================================
    print("\n=== PART 3: BBH Courtyard Reorder Scan (`{V024, V025, V026, V028}` after V023) toward L26A1 0x0e25 ===", flush=True)
    sl_map = {
        24: load_sl("tools/jp_port/chain/v024.m64", 23),
        25: load_sl("tools/jp_port/chain/v025.m64", 24),
        26: load_sl("runs/old_star_opt/tas120-explorer/v026_opt.m64", 25),
        28: load_sl("tools/jp_port/chain/v028.m64", 27),
    }
    # Check all 24 permutations of (24, 25, 26, 28) AND 6 permutations of (24, 25, 26)
    hits = []
    for perm in list(itertools.permutations([24, 25, 26])) + list(itertools.permutations([24, 25, 26, 28])):
        load_snapshot(g, sn_after_v23)
        ok_p = True
        tot_p = len(pads_after_v23)
        for vi in perm:
            sn = save_snapshot(g)
            # Direct/sync check only (fast!)
            ok = False
            for sh in (0, 1, -1, 2, -2):
                load_snapshot(g, sn)
                sl = sl_map[vi]
                cand = ([jp_core.NEUTRAL_PAD] * sh + sl) if sh > 0 else (sl[-sh:] if sh < 0 else sl)
                ok_v, out_p, _ = verify_slice_on_state(g, sj, sn, cand, specs[vi])
                if ok_v:
                    load_snapshot(g, sn)
                    for p in out_p: g.step_game(p)
                    tot_p += len(out_p)
                    ok = True
                    break
            if not ok:
                ok_p = False
                break
        if ok_p:
            d0e25 = rng_dist(sj.rng, 0x0E25)
            d_rev = rng_dist(0x0E25, sj.rng)
            hits.append((d0e25, d_rev, perm, tot_p, f"0x{sj.rng:04x}", int(sj.stars)))
    hits.sort()
    print(f"  Found {len(hits)} working BBH Courtyard permutations! Top 8 closest BEFORE 0x0e25:", flush=True)
    for d, dr, perm, tot_p, rng_h, st_p in hits[:8]:
        print(f"    perm={perm} stars={st_p} tot={tot_p:,}f rng={rng_h} dist_to_0x0e25={d:5d}t (overshoot={dr:5d}t)", flush=True)


if __name__ == "__main__":
    main()
