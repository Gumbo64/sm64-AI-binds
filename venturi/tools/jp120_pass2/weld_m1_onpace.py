#!/usr/bin/env python3
"""4T Milestone-1 (`V000..V028`, 33*) On-Pace Welder.

Starts from Frame-0 verified `anchor_21star_v018_fast.m64` (23,478f, +73f vs US 23,405f,
-598f vs fast_30star_v026_v2; includes #359 V002+V003, #352 V004 + CCM snow-dial -> exact 0xa335,
OUR apply_v014_exact 1,847f, V015..V017 exact US RNG, OUR v18_fast_1262 -33f),
then searches cheap in-place V018 summit micro-actions for verbatim #324 V019 (2,852f) passes
and chains V020..V022 -> #359 apply_v023_exact (1,980f) -> BBH reorder (V026 us1289) -> #346 apply_v027_exact (2,961f) -> V028.
"""
from __future__ import annotations

import itertools
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-2/v023_exact_rng"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import select_act_and_enter
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, load_snapshot, save_snapshot
from jp120_pass2.compile_m1_master import extract_bbh_parts, verify_m1_frame0
import apply_v023_exact as a23
import apply_v027_exact as a27

N = jp_core.NEUTRAL_PAD
A = jp_core.GamePad(0x8000, 0, 0)
B = jp_core.GamePad(0x4000, 0, 0)
Z = jp_core.GamePad(0x2000, 0, 0)


def rdist(a: int, b: int) -> int:
    return int((RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN)


def build_cands():
    cands = []
    # 1. Pure neutral waits w=0..150 (0..150f, all cheap!)
    for w in range(0, 150):
        cands.append((f"w{w}", [(0, 0, 0)] * w))
    # 2. Crouch-wait Z*k + N*w
    for k in (1, 3, 6, 10, 15):
        for w in range(2, 32, 3):
            cands.append((f"z{k}_w{w}", [(0x2000, 0, 0)] * k + [(0, 0, 0)] * w))
    # 3. Single jump + wait
    for jh in (1, 3, 6):
        for w in range(20, 48, 2):
            cands.append((f"j{jh}_w{w}", [(0x8000, 0, 0)] * jh + [(0, 0, 0)] * w))
    # 4. Ground pound + wait
    for w in range(36, 60, 2):
        cands.append((f"gp_w{w}", [(0x8000, 0, 0), (0, 0, 0), (0, 0, 0), (0x2000, 0, 0)] + [(0, 0, 0)] * w))
    # 5. Punch + wait
    for w in range(14, 42, 2):
        cands.append((f"b_w{w}", [(0x4000, 0, 0)] + [(0, 0, 0)] * w))
    # 6. Pre-wait + jump + wait
    for w0 in (2, 5, 9, 14):
        for w1 in range(22, 42, 3):
            cands.append((f"w{w0}_j_w{w1}", [(0, 0, 0)] * w0 + [(0x8000, 0, 0)] + [(0, 0, 0)] * w1))
    return cands


def _worker_scan_v19(chunk):
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    _, a21 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/anchor_21star_v018_fast.m64"))
    _, v19s2 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64"))
    _, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    sl19_s2 = list(v19s2[24076:])
    sl19_f30 = list(f30[24076:26954])
    bob_raw = {20: list(f30[26954:28002]), 21: list(f30[28002:28836]), 22: list(f30[28836:30095])}

    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in a21[:23352]:
        g.step_game(p)
    sn52 = save_snapshot(g)

    seen_pre = set()
    hits = []
    best_c = (0, None)
    for tag, ins_t in chunk:
        ins = [jp_core.GamePad(*t) for t in ins_t]
        load_snapshot(g, sn52)
        for p in ins:
            g.step_game(p)
        if s.action != 0x0C400201:
            continue
        for p in a21[23352:]:
            g.step_game(p)
        if s.level != 6 or s.stars != 21 or s.action != 0x1926:
            continue
        sn18 = save_snapshot(g)
        # Test 4 zero-extra-frame BoB prefixes before V019: (), (20,), (22,), (20,22)!
        for pre_bob in ((), (20,), (22,), (20, 22)):
            load_snapshot(g, sn18)
            st0 = 21
            ok_pre = True
            for vi in pre_bob:
                for p in bob_raw[vi]:
                    g.step_game(p)
                if s.level != 6 or s.stars != st0 + 1:
                    ok_pre = False
                    break
                st0 = int(s.stars)
            if not ok_pre:
                continue
            r_pre = int(s.rng)
            key = (r_pre, len(pre_bob))
            if key in seen_pre:
                continue
            seen_pre.add(key)
            sn_pre = save_snapshot(g)
            for mtag, sl in (("s2_2852", sl19_s2), ("f30_2878", sl19_f30)):
                load_snapshot(g, sn_pre)
                for i, p in enumerate(sl):
                    g.step_game(p)
                    if i == 1780 and s.coins < 79:
                        break
                    if i == 2050 and s.coins < 92:
                        break
                if s.coins > best_c[0]:
                    best_c = (int(s.coins), (tag, len(ins), pre_bob, mtag, f"0x{r_pre:04x}", int(s.stars), int(s.level)))
                if s.level == 6 and s.stars == st0 + 2:
                    tot = len(a21) + len(ins) + sum(len(bob_raw[v]) for v in pre_bob) + len(sl)
                    hits.append((len(ins) + len(sl), tot, tag, ins_t, pre_bob, mtag, r_pre, int(s.rng)))
    return hits, best_c, len(seen_pre)


def main():
    t0 = time.time()
    cands = build_cands()
    chunks = [cands[i::4] for i in range(4)]
    ctx = mp.get_context("fork")
    with ctx.Pool(4) as pool:
        res = pool.map(_worker_scan_v19, chunks)

    all_hits = []
    best_c = (0, None)
    tot_r = 0
    for h, bc, nr in res:
        all_hits.extend(h)
        tot_r += nr
        if bc[0] > best_c[0]:
            best_c = bc
    all_hits.sort(key=lambda x: x[0])
    print(f"[{time.time()-t0:.1f}s] Scanned {len(cands)} cands ({tot_r} RNGs) -> V019 HITS={len(all_hits)}, best_c={best_c}", flush=True)
    for h in all_hits[:10]:
        print(f"  V019 HIT: cost19={h[0]} tot={h[1]} tag={h[2]} (+{len(h[3])}f) pre_bob={h[4]} {h[5]} r_pre=0x{h[6]:04x} exit=0x{h[7]:04x}", flush=True)
    if not all_hits:
        return

    # Now weld remaining BoB + V023 + BBH + V027_exact on top of ALL V019 hits!
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr, a21 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/anchor_21star_v018_fast.m64"))
    _, v19s2 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64"))
    _, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_pads = jp_core.load_m64("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64")
    sl19_map = {"s2_2852": list(v19s2[24076:]), "f30_2878": list(f30[24076:26954])}
    bob_raw = {20: list(f30[26954:28002]), 21: list(f30[28002:28836]), 22: list(f30[28836:30095])}
    parts, us26_a1 = extract_bbh_parts(gen_jp, us_pads)
    hub_cands = [list(f30[32284:32659]), list(parts[25][1])]

    best_m1 = None  # (total_frames, pads, info)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)

    for cost19, tot19, tag, ins_t, pre_bob, mtag, r_pre, r19 in all_hits[:16]:
        ins = [jp_core.GamePad(*t) for t in ins_t]
        p_pre_bob = []
        for vi in pre_bob:
            p_pre_bob.extend(bob_raw[vi])
        p_to_19 = list(a21[:23352]) + ins + list(a21[23352:]) + p_pre_bob + sl19_map[mtag]
        g = gen_jp.create_game()
        s = jp_core.FastState(g, jp_core.JP)
        for p in p_to_19:
            g.step_game(p)
        sn19 = save_snapshot(g)

        rem_bob = [v for v in (20, 21, 22) if v not in pre_bob]
        for perm_b in itertools.permutations(rem_bob):
            load_snapshot(g, sn19)
            p_bob = []
            st0 = int(s.stars)
            ok_b = True
            for vi in perm_b:
                p_bob.extend(bob_raw[vi])
            for p in p_bob[:-1]:
                g.step_game(p)
            if s.stars != 26:
                continue
            mem22 = jp_core.dump_mutable(gen_jp, g)
            ok23, p23, m23 = a23.dial_v023_from_l6a1(gen_jp, mem22, max_extra_f=250)
            if not ok23:
                continue
            p_to_23 = p_to_19 + p_bob[:-1] + list(p23)
            for p in p23:
                g.step_game(p)
            sn23 = save_snapshot(g)
            print(f"  -> {tag} pre={pre_bob} {mtag} post_bob={perm_b} V023 PASS! len={len(p_to_23)} ({m23['dur']}f, {m23['tag']}) rng=0x{s.rng:04x}", flush=True)

            # Try ALL 24 BBH permutations of (24,25,26,28) before V027_exact + 3-star subsets (V028 after V027_exact)!
            for k_pre in (3, 4):
                for perm_h in itertools.permutations((24, 25, 26, 28), k_pre):
                    rem_h = [v for v in (24, 25, 26, 28) if v not in perm_h]
                    load_snapshot(g, sn23)
                    okh = True
                    p_pre_h = []
                    for vi in perm_h:
                        sn = save_snapshot(g)
                        tact, _, a1 = parts[vi]
                        cands_a1 = [("us26", us26_a1), ("ch26", a1)] if vi == 26 else [("ch", a1)]
                        got = None
                        for ctag, t_pads in cands_a1:
                            for h0 in hub_cands:
                                load_snapshot(g, sn)
                                st0 = s.stars
                                out = []
                                for p in h0:
                                    g.step_game(p)
                                    out.append(p)
                                    if s.level == 4:
                                        break
                                if s.level != 4:
                                    continue
                                sel = select_act_and_enter(g, s, 4, tact)
                                if sel is None:
                                    continue
                                out.extend(sel)
                                for p in t_pads:
                                    g.step_game(p)
                                    out.append(p)
                                if s.level == 26 and s.stars == st0 + 1:
                                    got = out
                                    break
                            if got is not None:
                                break
                        if got is None:
                            okh = False
                            break
                        p_pre_h.extend(got)
                    if not okh:
                        continue
                    r27 = a27.dial_v027_exact(s.rng, max_extra_f=210)
                    if r27 is None:
                        continue
                    # Run V027_exact!
                    for p in r27["pads"]:
                        g.step_game(p)
                    if s.level != 26 or s.stars != 27 + k_pre + 2:
                        continue
                    p_post_h = []
                    ok_post = True
                    for vi in rem_h:
                        sn = save_snapshot(g)
                        tact, _, a1 = parts[vi]
                        cands_a1 = [("us26", us26_a1), ("ch26", a1)] if vi == 26 else [("ch", a1)]
                        got = None
                        for ctag, t_pads in cands_a1:
                            for h0 in hub_cands:
                                load_snapshot(g, sn)
                                st0 = s.stars
                                out = []
                                for p in h0:
                                    g.step_game(p)
                                    out.append(p)
                                    if s.level == 4:
                                        break
                                if s.level != 4:
                                    continue
                                sel = select_act_and_enter(g, s, 4, tact)
                                if sel is None:
                                    continue
                                out.extend(sel)
                                for p in t_pads:
                                    g.step_game(p)
                                    out.append(p)
                                if s.level == 26 and s.stars == st0 + 1:
                                    got = out
                                    break
                            if got is not None:
                                break
                        if got is None:
                            ok_post = False
                            break
                        p_post_h.extend(got)
                    if not ok_post:
                        continue
                    full_m1 = p_to_23 + p_pre_h + list(r27["pads"]) + p_post_h
                    tot = len(full_m1)
                    info = {
                        "total_frames": tot,
                        "delta_vs_us": tot - 38751,
                        "v18_tag": tag,
                        "v18_extra": len(ins),
                        "v19_tag": mtag,
                        "bob_perm": perm_b,
                        "v23": m23,
                        "bbh_pre": perm_h,
                        "bbh_post": rem_h,
                        "v27_dur": r27["total_frames"],
                        "v27_extra": r27["extra_f"],
                        "v27_tag": r27["tag"],
                    }
                    print(f"    *** FULL 33* M1 HIT!! tot={tot}f ({tot-38751:+d}f vs US 38751, SAVED {41208-tot:+d}f vs old M1!!) v27={r27['total_frames']}f pre={perm_h} post={rem_h}", flush=True)
                    if best_m1 is None or tot < best_m1[0]:
                        best_m1 = (tot, full_m1, info)

    if best_m1 is not None:
        tot, full_m1, info = best_m1
        out_m64 = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v27_exact.m64")
        jp_core.save_m64(out_m64, hdr, full_m1)
        fix_jp_m64_header(out_m64)
        ver = verify_m1_frame0(gen_jp, out_m64)
        rep = {"info": info, "verify": ver}
        with open(os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v27_exact_report.json"), "w") as f:
            json.dump(rep, f, indent=2)
        print(f"\nSAVED & FRAME-0 VERIFIED {out_m64}:", json.dumps(ver), flush=True)
    else:
        print("\nNo full 33* V027_exact hit yet (try widening V019 hits or V023 ladder).", flush=True)


if __name__ == "__main__":
    main()
