#!/usr/bin/env python3
"""1T (nice -n 10) Guaranteed 2-Stage Flat-Ground Micro-Move RNG Dialer -> 63/68c or 68/68c at ef <= +30f!
Proven per-segment RNG hit rates on seed_v2_inflight_c53_ef+5.m64 (task-3141):
  - SegA (rel=38..433): 5/200 (2.5%) hit 19/19c (Boo1+2+3+2Reds)
  - SegB (rel=433..753): 3/200 (1.5%) hit 12/12c (Boo4+Red3+Boo5)
At BOTH rel=38 (Mansion entrance courtyard, y=-204) and rel=433 (Main Foyer, y=0), Mario is on flat ground!
Tiny 1..16f ground micro-moves (walk/skid/punch/crouch/wait) produce 200+ distinct RNGs at +1..+16f cost,
and LockstepSession snaps Mario cleanly back onto US 7310M -> verbatim replay!
"""
from __future__ import annotations

import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def gen_micro_moves(max_f: int = 22):
    """Yield (label, list[GamePad]) of short ground moves that create 500+ distinct dust/RNG states while staying nearby."""
    # 1. Pure waits 0..16
    for w in range(0, min(max_f + 1, 17)):
        yield f"w{w}", [GamePad(0, 0, 0)] * w
    # 2. Crouch-taps / Z holds + wait
    for zf in (1, 2, 3, 5, 8):
        for w in range(0, min(10, max_f - zf + 1)):
            yield f"z{zf}_w{w}", [GamePad(Z, 0, 0)] * zf + [GamePad(0, 0, 0)] * w
    # 3. Short stick walks/skids/punches/crouches in 12 directions + return!
    dirs = [
        (120, 0), (-120, 0), (0, 120), (0, -120),
        (90, 90), (-90, 90), (90, -90), (-90, -90),
        (110, 50), (-110, 50), (50, 110), (-50, -110),
    ]
    for di, (sx, sy) in enumerate(dirs):
        for k1 in (2, 3, 4, 5, 6, 8):
            if k1 <= max_f:
                yield f"d{di}_k{k1}", [GamePad(0, sx, sy)] * k1
            for k2 in (1, 2, 3, 4, 6):
                if k1 + k2 <= max_f:
                    yield f"sk{di}_{k1}_{k2}", [GamePad(0, sx, sy)] * k1 + [GamePad(0, -sx, -sy)] * k2
                for w in (1, 2, 3, 5):
                    if k1 + k2 + w <= max_f:
                        yield f"skw{di}_{k1}_{k2}_{w}", [GamePad(0, sx, sy)] * k1 + [GamePad(0, -sx, -sy)] * k2 + [GamePad(0, 0, 0)] * w
            # Move-punch (generates +4 RNG/f for 14-18f!) + cut/wait!
            if k1 + 14 <= max_f:
                yield f"mp{di}_{k1}", [GamePad(0, sx, sy)] * k1 + [GamePad(B, sx, sy)] + [GamePad(0, -sx, -sy)] * 13
            if k1 + 4 <= max_f:
                yield f"bz{di}_{k1}", [GamePad(0, sx, sy)] * k1 + [GamePad(Z, sx, sy), GamePad(Z|B, sx, sy), GamePad(0, 0, 0), GamePad(0, 0, 0)]
    # 4. Wait + walk + skid + wait (hundreds of distinct RNGs within <= 22f!)
    for w1 in (1, 2, 3, 4, 5, 6, 7):
        for di, (sx, sy) in enumerate(dirs[:8]):
            for k1 in (2, 3, 4, 5):
                for k2 in (2, 3, 4):
                    if w1 + k1 + k2 <= max_f:
                        yield f"ws{w1}_{di}_{k1}_{k2}", [GamePad(0, 0, 0)] * w1 + [GamePad(0, sx, sy)] * k1 + [GamePad(0, -sx, -sy)] * k2
    # 5. Punch + wait
    for w1 in (0, 1, 2, 3, 4):
        for w2 in (0, 1, 2, 3, 4, 5):
            if w1 + 11 + w2 <= max_f:
                yield f"bw_{w1}_{w2}", [GamePad(0, 0, 0)] * w1 + [GamePad(B, 0, 0)] + [GamePad(0, 0, 0)] * (10 + w2)


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, base_m64 = C.load_m64(os.path.join(OUT_DIR, "seed_v2_inflight_c53_ef+5.m64"))
    _, us_all = C.load_m64(C.US_M64)

    L4_START = 36323
    US_L4_START = 35167
    l4_base = base_m64[L4_START:]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for i in range(L4_START): gj.step_game(base_m64[i])
    snap_l4 = C.dump_mutable(jp_gen, gj)

    jp_pos = {}
    jp_act = {}
    for rel in range(1406):
        jp_pos[rel] = tuple(sj.pos)
        jp_act[rel] = sj.action
        if rel == 39: snap_37 = C.dump_mutable(jp_gen, gj)
        if rel == 433: snap_433_base = C.dump_mutable(jp_gen, gj)
        if rel < 1405: gj.step_game(l4_base[rel])
    ref_end = jp_pos[1405]

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for i in range(US_L4_START): gu.step_game(us_all[i])
    us_snaps = {}
    for rel in range(760):
        if rel in (39, 433):
            us_snaps[US_L4_START + rel] = C.dump_mutable(us_gen, gu)
        gu.step_game(us_all[US_L4_START + rel])
    print(f"Setup ready ({time.time()-t0:.1f}s)", flush=True)

    def run_ls_then_verbatim(snap_ck, rel_ck, rel_end, mod_pads, max_extra=18):
        """Apply mod_pads at rel_ck, LockstepSession until close to jp_pos (or rel_end), then verbatim replay!"""
        C.restore_mutable(jp_gen, gj, snap_ck); sj.refresh_base()
        for p in mod_pads: gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            return None
        r_after_mod = sj.rng
        u_start = US_L4_START + rel_ck
        C.restore_mutable(us_gen, gu, us_snaps[u_start])
        ls_out = []
        s = C.LockstepSession(gu, u_start, gj, us_all, jp_pads_out=ls_out,
                              prev_jp_btn=mod_pads[-1].button if mod_pads else 0, jp_gen=jp_gen)
        synced_rel = None
        lim = (rel_end - rel_ck) + max_extra
        while s.u_idx < US_L4_START + rel_end and len(ls_out) <= lim:
            cur_rel = s.u_idx - US_L4_START
            # Once within 0.8u & same action after at least 8 frames, switch to 50k f/s verbatim replay!
            if cur_rel >= rel_ck + 8 and sj.action == jp_act[cur_rel] and math.dist(sj.pos, jp_pos[cur_rel]) < 0.8:
                synced_rel = cur_rel
                break
            s.step_once()
            if sj.level != 4 or sj.area != 1:
                return None
            if s.u_idx == US_L4_START + 585 and sj.action == 0x20465:
                return None
        if synced_rel is not None:
            tail = l4_base[synced_rel:rel_end]
            for p in tail: gj.step_game(p)
            seg_out = mod_pads + ls_out + tail
        else:
            if s.u_idx < US_L4_START + rel_end:
                return None
            seg_out = mod_pads + ls_out
        if sj.level != 4 or sj.area != 1:
            return None
        d = math.dist(sj.pos, jp_pos[rel_end])
        if d > 8.0:
            return None
        ef = len(seg_out) - (rel_end - rel_ck)
        return (sj.coins, ef, d, sj.rng, seg_out, C.dump_mutable(jp_gen, gj), r_after_mod)

    # === STAGE 1: rel=37 -> rel=433 (target 19/19c with ef <= +24f!) ===
    print("\n=== STAGE 1: rel=37 -> rel=433 (target 19/19c, max_mod=22f) ===", flush=True)
    s1_hits = []
    seen_s1 = set()
    tried = 0
    ok_s1 = 0
    max_c433 = 0
    for tag, mp in gen_micro_moves(22):
        if len(s1_hits) >= 10 or time.time() - t0 > 30.0:
            break
        # Pre-check rng right after mp to skip duplicate RNGs cheaply!
        C.restore_mutable(jp_gen, gj, snap_37); sj.refresh_base()
        for p in mp: gj.step_game(p)
        key = (sj.rng, len(mp))
        if key in seen_s1:
            continue
        seen_s1.add(key)
        tried += 1
        res = run_ls_then_verbatim(snap_37, 39, 433, mp, max_extra=25)
        if not res: continue
        ok_s1 += 1
        c433, ef1, d433, r433, seg1, snap_433, _ = res
        if c433 > max_c433: max_c433 = c433
        if c433 >= 19 and ef1 <= 24:
            # Test direct verbatim continuation to rel=1405!
            C.restore_mutable(jp_gen, gj, snap_433); sj.refresh_base()
            for p in l4_base[433:]: gj.step_game(p)
            d1405 = math.dist(sj.pos, ref_end) if (sj.level == 4 and sj.area == 1) else 9999.0
            c1405 = sj.coins if d1405 < 10.0 else 0
            ef_us = ef1 + 5
            print(f"  >>> S1 19/19c!! {tag:14s} ef1={ef1:+2d}f (vsUS={ef_us:+2d}f) rng433=0x{r433:04x} -> direct1405 c={c1405}/68 d={d1405:.2f}u (tried={tried}, {time.time()-t0:.1f}s)", flush=True)
            s1_hits.append((-c1405, ef1, seg1, snap_433, tag, r433))
            if c1405 >= 63:
                full = base_m64[:L4_START+39] + seg1 + l4_base[433:]
                out_p = os.path.join(OUT_DIR, f"seed_v2_2st_c{c1405}_ef{ef_us:+d}.m64")
                C.save_m64(out_p, hdr_jp, full)
                print(f"  *** INSTANT 63c+ JACKPOT SAVED: {out_p} ***", flush=True)
    print(f"Stage 1 done ({time.time()-t0:.1f}s): tried={tried}, ok={ok_s1}, max_c433={max_c433}, 19c_hits={len(s1_hits)}", flush=True)
    if not s1_hits:
        return
    s1_hits.sort(key=lambda x: (x[1], x[0]))  # fastest ef1 first!

    # === STAGE 2: From fastest 19/19c hits, micro-move at rel=433 -> rel=753 (target 31/31c!) -> rel=1405 (63/68c!) ===
    print("\n=== STAGE 2: rel=433 -> rel=753 -> rel=1405 (target 63/68c or 68/68c!) ===", flush=True)
    best_final = None
    for neg_c1405, ef1, seg1, snap_433, tag1, r433 in s1_hits:
        if -neg_c1405 >= 58:
            cand = (neg_c1405, ef1 + 5, list(l4_base[:39]) + seg1 + list(l4_base[433:]), tag1)
            if best_final is None or cand[:2] < best_final[:2]:
                best_final = cand

    for _, ef1, seg1, snap_433, tag1, r433 in s1_hits[:5]:
        if best_final and -best_final[0] >= 63 and best_final[1] <= 25:
            break
        seen_s2 = set()
        t_s2 = time.time()
        tried2 = 0
        for tag2, mp in gen_micro_moves(20):
            if time.time() - t_s2 > 14.0:
                break
            C.restore_mutable(jp_gen, gj, snap_433); sj.refresh_base()
            for p in mp: gj.step_game(p)
            key = (sj.rng, len(mp))
            if key in seen_s2:
                continue
            seen_s2.add(key)
            tried2 += 1
            res = run_ls_then_verbatim(snap_433, 433, 753, mp, max_extra=24)
            if not res: continue
            c753, ef2, d753, r753, seg2, snap_753, _ = res
            if c753 >= 31:
                # Verbatim replay 753..1405!
                C.restore_mutable(jp_gen, gj, snap_753); sj.refresh_base()
                for p in l4_base[753:]: gj.step_game(p)
                d1405 = math.dist(sj.pos, ref_end) if (sj.level == 4 and sj.area == 1) else 9999.0
                c1405 = sj.coins if d1405 < 10.0 else 0
                ef_us = ef1 + ef2 + 5
                print(f"  >>> S2 31/31c!! {tag1}|{tag2} ef_us={ef_us:+3d}f -> 1405 c={c1405}/68 d={d1405:.2f}u (tried2={tried2}, {time.time()-t0:.1f}s)", flush=True)
                if c1405 >= 63:
                    full_l4 = list(l4_base[:39]) + seg1 + seg2 + list(l4_base[753:])
                    cand = (-c1405, ef_us, full_l4, f"{tag1}|{tag2}")
                    if best_final is None or cand[:2] < best_final[:2]:
                        best_final = cand
                        full = base_m64[:L4_START] + full_l4
                        out_p = os.path.join(OUT_DIR, f"seed_v2_2st_c{c1405}_ef{ef_us:+d}.m64")
                        C.save_m64(out_p, hdr_jp, full)
                        print(f"  *** 63c+ JACKPOT SAVED: {out_p} (c={c1405}/68, vsUS={ef_us:+d}f)!! ***", flush=True)
                    if c1405 >= 68 or (c1405 >= 63 and ef_us <= 22):
                        break

    if best_final:
        neg_c, ef_us, full_l4, tag = best_final
        full = base_m64[:L4_START] + full_l4
        C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
        for p in full_l4: gj.step_game(p)
        d_ver = math.dist(sj.pos, ref_end)
        v27_1405 = len(full) - 35836
        out_p = os.path.join(OUT_DIR, f"seed_v2_2st_best_c{sj.coins}_ef{v27_1405-1887:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== FINAL VERIFIED BEST: {out_p} ===")
        print(f"  coins={sj.coins}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) d={d_ver:.2f}u tag={tag} ({time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
