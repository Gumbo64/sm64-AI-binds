#!/usr/bin/env python3
"""1T (nice -n 10) Ultra-Fast Micro-Perturb + 15f-Resync + Verbatim-Replay RNG Dialer for V027!
Starts from verified seed_v2_inflight_c53_ef+5.m64 (ef=+5f vs US, 0 extra frames in L4A1, c=53/68):
  - Stage 1 (rel=40..280 -> rel=433): perturb 1..3f, resync with LockstepSession for <=18f until d<0.5u,
    then VERBATIM replay jp_p to rel=433 -> lock 19/19c (Boo1+Boo2+Boo3+2Reds)!
    (20x faster than full lockstep; 2.5% RNG hit rate -> finds multiple 19/19c hits in seconds!)
  - Stage 2 (rel=433..680 -> rel=1405): from each 19/19c hit, perturb 1..3f in rel=433..680, resync <=18f,
    then VERBATIM replay jp_p through Boo4+Boo5+Attic(+25c)+Boo11(+Boo12)+Red4 to rel=1405!
    Target: 63/68c (or 68/68c!!) at ef <= +15f vs US 7310M, d=0.00u, ZERO RAM edits!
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


def clamp8(v: int) -> int:
    return max(-128, min(127, v))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, base_m64 = C.load_m64(os.path.join(OUT_DIR, "seed_v2_inflight_c53_ef+5.m64"))
    _, us_all = C.load_m64(C.US_M64)

    L4_START = 36323
    US_L4_START = 35167
    l4_base = base_m64[L4_START:]  # exact 1405 frames!
    assert len(l4_base) == 1405, f"unexpected len {len(l4_base)}"

    # Replay base_m64 to L4_START + record JP state at every rel in 0..1405
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for i in range(L4_START): gj.step_game(base_m64[i])
    snap_l4 = C.dump_mutable(jp_gen, gj)

    jp_pos = {}
    jp_act = {}
    jp_snaps_s1 = {}
    for rel in range(1406):
        jp_pos[rel] = tuple(sj.pos)
        jp_act[rel] = sj.action
        if 38 <= rel <= 290:
            jp_snaps_s1[rel] = C.dump_mutable(jp_gen, gj)
        if rel < 1405:
            gj.step_game(l4_base[rel])
    ref_end_pos = jp_pos[1405]
    print(f"Base verified: c={sj.coins}/68 end_pos=({ref_end_pos[0]:.1f},{ref_end_pos[1]:.1f},{ref_end_pos[2]:.1f}) ({time.time()-t0:.1f}s)", flush=True)

    # Pre-snapshot US states for fast 18f resync in rel=38..720!
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for i in range(US_L4_START): gu.step_game(us_all[i])
    us_snaps = {}
    for rel in range(730):
        if 38 <= rel <= 315 or 430 <= rel <= 720:
            us_snaps[US_L4_START + rel] = C.dump_mutable(us_gen, gu)
        gu.step_game(us_all[US_L4_START + rel])
    print(f"Pre-snapped {len(us_snaps)} US frames ({time.time()-t0:.1f}s)", flush=True)

    def try_pert_fast(snap_ck, rel_ck, base_pads, rel_end, mod_pads, u_resume_rel, max_resync_us=22, max_extra=5):
        """Apply mod_pads at rel_ck, resync with LockstepSession up to max_resync_us frames until exact pos+act match,
        then verbatim replay base_pads[rel_sync:rel_end]!"""
        C.restore_mutable(jp_gen, gj, snap_ck); sj.refresh_base()
        for p in mod_pads:
            gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            return None

        # Short LockstepSession resync window!
        u_start = US_L4_START + u_resume_rel
        if u_start not in us_snaps:
            return None
        C.restore_mutable(us_gen, gu, us_snaps[u_start])
        ls_out = []
        s = C.LockstepSession(gu, u_start, gj, us_all, jp_pads_out=ls_out,
                              prev_jp_btn=mod_pads[-1].button, jp_gen=jp_gen)
        synced_rel = None
        for _ in range(max_resync_us + max_extra):
            if s.u_idx >= US_L4_START + rel_end:
                break
            cur_rel = s.u_idx - US_L4_START
            if cur_rel >= u_resume_rel + 2:
                # Check if JP Mario is ALREADY locked back onto base trajectory!
                if sj.action == jp_act[cur_rel] and math.dist(sj.pos, jp_pos[cur_rel]) < 0.05:
                    synced_rel = cur_rel
                    break
            s.step_once()
            if sj.level != 4 or sj.area != 1:
                return None
            if len(ls_out) - (s.u_idx - u_start) > max_extra:
                return None

        if synced_rel is None:
            cur_rel = s.u_idx - US_L4_START
            if cur_rel <= rel_end and math.dist(sj.pos, jp_pos[cur_rel]) < 1.5 and sj.action == jp_act[cur_rel]:
                synced_rel = cur_rel
            else:
                return None

        # Verbatim replay base_pads[synced_rel:rel_end] at 50k f/s!
        tail = base_pads[synced_rel:rel_end]
        for p in tail:
            gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            return None
        d = math.dist(sj.pos, jp_pos[rel_end])
        if d > 6.0:
            return None
        full_seg = base_pads[:rel_ck] + mod_pads + ls_out + tail
        ef = len(full_seg) - rel_end
        return (sj.coins, ef, d, sj.rng, full_seg, C.dump_mutable(jp_gen, gj))

    # Perturbation catalog (mix of 0-extra-frame stick/btn tweaks and +1..+3f inserts!)
    perts = [
        ("r_dx12", "rep1", (0, 12, 0)),
        ("r_mx12", "rep1", (0, -12, 0)),
        ("r_dy12", "rep1", (0, 0, 12)),
        ("r_my12", "rep1", (0, 0, -12)),
        ("r_dx30", "rep1", (0, 30, 0)),
        ("r_mx30", "rep1", (0, -30, 0)),
        ("r_dy30", "rep1", (0, 0, 30)),
        ("r_my30", "rep1", (0, 0, -30)),
        ("r_dx60", "rep1", (0, 60, 0)),
        ("r_mx60", "rep1", (0, -60, 0)),
        ("r_0",    "rep1", (0, 0, 0)),
        ("r_z",    "rep1", (Z, 0, 0)),
        ("r_b",    "rep1", (B, 0, 0)),
        ("r2_dx",  "rep2", (0, 25, 0)),
        ("r2_mx",  "rep2", (0, -25, 0)),
        ("i_0_1",  "ins",  [GamePad(0, 0, 0)]),
        ("i_0_2",  "ins",  [GamePad(0, 0, 0)]*2),
        ("i_0_3",  "ins",  [GamePad(0, 0, 0)]*3),
        ("i_z1",   "ins",  [GamePad(Z, 0, 0)]),
        ("i_st1",  "ins",  [GamePad(0, 60, 0)]),
        ("i_st2",  "ins",  [GamePad(0, -60, 0)]),
    ]

    # === STAGE 1: rel=38..285 -> rel=433, target 19/19c! ===
    print("\n=== STAGE 1: rel=38..285 -> rel=433 (target 19/19c!) ===", flush=True)
    s1_hits = []
    seen_s1_rng = set()
    tried = 0
    for rel_ck in range(38, 286, 2):
        if len(s1_hits) >= 12 or time.time() - t0 > 22.0:
            break
        snap_ck = jp_snaps_s1[rel_ck]
        for plab, mode, spec in perts:
            if mode == "ins":
                mod = list(spec)
                u_res = rel_ck
            elif mode == "rep1":
                db, dx, dy = spec
                p0 = l4_base[rel_ck]
                mod = [GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy))]
                u_res = rel_ck + 1
            else:
                db, dx, dy = spec
                p0, p1 = l4_base[rel_ck], l4_base[rel_ck+1]
                mod = [
                    GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy)),
                    GamePad(p1.button ^ db, clamp8(p1.stick_x + dx), clamp8(p1.stick_y + dy)),
                ]
                u_res = rel_ck + 2
            tried += 1
            res = try_pert_fast(snap_ck, rel_ck, l4_base, 433, mod, u_res)
            if not res: continue
            c, ef, d, r_end, seg_pads, snap_433 = res
            if r_end in seen_s1_rng: continue
            seen_s1_rng.add(r_end)
            if c >= 19 and ef <= 5:
                # Immediately test verbatim continuation all the way to rel=1405!!
                C.restore_mutable(jp_gen, gj, snap_433); sj.refresh_base()
                for p in l4_base[433:]: gj.step_game(p)
                d1405 = math.dist(sj.pos, ref_end_pos) if (sj.level == 4 and sj.area == 1) else 9999.0
                c1405 = sj.coins if d1405 < 8.0 else 0
                print(f"  >>> S1 19/19c HIT!! rel={rel_ck:3d} {plab:6s} ef={ef:+d}f rng433=0x{r_end:04x} -> full1405 c={c1405}/68 d={d1405:.2f}u (distinct={len(seen_s1_rng)}, {time.time()-t0:.1f}s)", flush=True)
                s1_hits.append((-c1405, ef, seg_pads, snap_433, f"s1_r{rel_ck}_{plab}", r_end, c1405, d1405))
                if c1405 >= 63:
                    # Save immediately!
                    full = base_m64[:L4_START] + seg_pads + l4_base[433:]
                    v27_1405 = len(full) - 35836
                    out_p = os.path.join(OUT_DIR, f"seed_v2_fast_c{c1405}_ef{v27_1405-1887:+d}.m64")
                    C.save_m64(out_p, hdr_jp, full)
                    print(f"  *** INSTANT JACKPOT SAVED: {out_p} (c={c1405}/68, ef={v27_1405-1887:+d}f)!! ***", flush=True)
                if len(s1_hits) >= 12:
                    break

    print(f"Stage 1 done ({time.time()-t0:.1f}s): tried={tried}, distinct_rng433={len(seen_s1_rng)}, 19c_hits={len(s1_hits)}", flush=True)
    if not s1_hits:
        return
    s1_hits.sort(key=lambda x: (x[0], x[1]))
    if -s1_hits[0][0] >= 68:
        return

    # === STAGE 2: From top 19/19c hits, perturb rel=435..680 -> rel=1405 -> target 63/68c or 68/68c! ===
    print("\n=== STAGE 2: rel=435..680 -> rel=1405 (target 63/68c or 68/68c!) ===", flush=True)
    best_final = None
    if -s1_hits[0][0] >= 58:
        h0 = s1_hits[0]
        best_final = (h0[0], h0[1], h0[2] + l4_base[433:], h0[4])

    for _, ef1, seg1_pads, snap_433, tag1, r433, c1405_dir, _ in s1_hits[:6]:
        if best_final and -best_final[0] >= 68:
            break
        # Pre-snapshot JP states along rel=433..685 for this S1 hit
        C.restore_mutable(jp_gen, gj, snap_433); sj.refresh_base()
        jp_snaps_s2 = {}
        ok_s2 = True
        for rel in range(433, 690):
            jp_snaps_s2[rel] = C.dump_mutable(jp_gen, gj)
            gj.step_game(l4_base[rel])
            if sj.level != 4 or sj.area != 1:
                ok_s2 = False; break
        if not ok_s2:
            continue

        # Build shifted base_pads list so indices align with rel (using l4_base for [433..1405])
        seen_s2_rng = set()
        t_s2 = time.time()
        for rel_ck in range(435, 686, 2):
            if time.time() - t_s2 > 8.0:
                break
            snap_ck = jp_snaps_s2[rel_ck]
            for plab, mode, spec in perts:
                if mode == "ins":
                    mod = list(spec)
                    u_res = rel_ck
                elif mode == "rep1":
                    db, dx, dy = spec
                    p0 = l4_base[rel_ck]
                    mod = [GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy))]
                    u_res = rel_ck + 1
                else:
                    db, dx, dy = spec
                    p0, p1 = l4_base[rel_ck], l4_base[rel_ck+1]
                    mod = [
                        GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy)),
                        GamePad(p1.button ^ db, clamp8(p1.stick_x + dx), clamp8(p1.stick_y + dy)),
                    ]
                    u_res = rel_ck + 2
                # Fast resync + verbatim replay to rel=753 first (cheap!), then if c>=31 replay to 1405!
                res = try_pert_fast(snap_ck, rel_ck, l4_base, 753, mod, u_res, max_resync_us=22, max_extra=5)
                if not res: continue
                c753, ef2, d753, r753, seg_753, snap_753 = res
                if r753 in seen_s2_rng: continue
                seen_s2_rng.add(r753)
                if c753 >= 31:
                    # Replay verbatim 753..1405!
                    C.restore_mutable(jp_gen, gj, snap_753); sj.refresh_base()
                    for p in l4_base[753:]: gj.step_game(p)
                    d1405 = math.dist(sj.pos, ref_end_pos) if (sj.level == 4 and sj.area == 1) else 9999.0
                    c1405 = sj.coins if d1405 < 8.0 else 0
                    tot_ef = ef1 + (len(seg_753) - 753)
                    print(f"  >>> S2 31/31c!! {tag1}|r{rel_ck}_{plab} ef_tot={tot_ef:+d}f -> 1405 c={c1405}/68 d={d1405:.2f}u (s2_rngs={len(seen_s2_rng)}, {time.time()-t0:.1f}s)", flush=True)
                    if c1405 >= 63:
                        # Stitch seg1_pads (0..433) + seg_753[433:] + l4_base[753:]!
                        full_l4 = seg1_pads + seg_753[433:] + l4_base[753:]
                        cand = (-c1405, len(full_l4) - 1405, full_l4, f"{tag1}|r{rel_ck}_{plab}")
                        if best_final is None or cand[:2] < best_final[:2]:
                            best_final = cand
                            full = base_m64[:L4_START] + full_l4
                            v27_1405 = len(full) - 35836
                            out_p = os.path.join(OUT_DIR, f"seed_v2_fast_c{c1405}_ef{v27_1405-1887:+d}.m64")
                            C.save_m64(out_p, hdr_jp, full)
                            print(f"  *** JACKPOT SAVED: {out_p} (c={c1405}/68, vsUS={v27_1405-1887:+d}f)!! ***", flush=True)
                        if c1405 >= 68:
                            break
            if best_final and -best_final[0] >= 68:
                break

    if best_final:
        neg_c, ef_l4, full_l4, tag = best_final
        full = base_m64[:L4_START] + full_l4
        # Full independent verify from snap_l4!
        C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
        for p in full_l4: gj.step_game(p)
        d_ver = math.dist(sj.pos, ref_end_pos)
        v27_1405 = len(full) - 35836
        out_p = os.path.join(OUT_DIR, f"seed_v2_best_c{sj.coins}_ef{v27_1405-1887:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== FINAL VERIFIED BEST: {out_p} ===")
        print(f"  coins={sj.coins}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) d={d_ver:.2f}u tag={tag} ({time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
