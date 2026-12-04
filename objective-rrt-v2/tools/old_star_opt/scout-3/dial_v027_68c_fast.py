#!/usr/bin/env python3
"""1T (nice -n 10) Dense 3-Stage In-Flight RNG Dialer for V027 -> 68/68c (or 63/68c) at ef <= +15f!
Anchored verbatim on runs/pass2_compile/fast_30star_v026_v2.m64 (35,836f) + base_court (487f, +5f vs US).
Stages (zero RAM edits, LockstepSession d < 8u):
  Stage 1: u=35167..35600 -> 19/19c (Boo1 + Boo2 + Boo3 + 2 Reds), perturb [35190..35488]
  Stage 2: u=35600..35920 -> 31/31c (Boo4 + Red3 + Boo5), perturb [35605..35898]
  Stage 3: u=35920..36420 (Attic +25c -> 56c, lockstep!), then u=36420..36572 -> 68/68c (Boo11 + Boo12 + Red4!), perturb [36420..36522]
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
    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26: g_jp.step_game(p)
    g_us = us_gen.create_game()
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    base_court = list(all_pads)
    snap_jp_l4 = C.dump_mutable(jp_gen, g_jp)
    snap_us_l4 = C.dump_mutable(us_gen, g_us)
    print(f"L4A1 entry: n_court={len(base_court)} (+{len(base_court)-482}f vs US) jp_rng=0x{sess.sj.rng:04x}", flush=True)

    # Pre-snapshot EVERY US frame in [35167..36572] (only 1406 frames -> takes ~1.5s and ~30MB!)
    C.restore_mutable(us_gen, g_us, snap_us_l4)
    su = C.FastState(g_us, C.US)
    us_pos = {}
    us_snaps = {}
    snap_needed = set([35167, 35600, 35920, 36420, 36572])
    for u in range(35190, 35495): snap_needed.add(u)
    for u in range(35605, 35905): snap_needed.add(u)
    for u in range(36420, 36535): snap_needed.add(u)
    for u in range(35167, 36573):
        us_pos[u] = tuple(su.pos)
        if u in snap_needed:
            us_snaps[u] = C.dump_mutable(us_gen, g_us)
        if u < 36572:
            g_us.step_game(us_all[u])
    print(f"Pre-snapped {len(us_snaps)} US frames ({time.time()-t0:.1f}s)", flush=True)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    gu = us_gen.create_game()

    def run_ls_range(snap_j, u_from, u_to, prev_btn=0, max_extra=12):
        C.restore_mutable(jp_gen, gj, snap_j); sj.refresh_base()
        C.restore_mutable(us_gen, gu, us_snaps[u_from])
        out = []
        s = C.LockstepSession(gu, u_from, gj, us_all, jp_pads_out=out, prev_jp_btn=prev_btn, jp_gen=jp_gen)
        lim = (u_to - u_from) + max_extra
        while s.u_idx < u_to and len(out) <= lim:
            s.step_once()
            if sj.level != 4 or sj.area != 1:
                return None
            if s.u_idx == 35752 and sj.action == 0x20465:
                return None
        if s.u_idx < u_to:
            return None
        d = math.dist(sj.pos, us_pos[u_to])
        if d > 8.0:
            return None
        return (sj.coins, len(out), d, sj.rng, out, C.dump_mutable(jp_gen, gj))

    def solve_stage(name, snap_start, pads_prefix, u_start, u_end, u_win_lo, u_win_hi,
                    target_c, min_ok_c, max_hits=5, budget_s=22.0, step_u=2):
        st_t0 = time.time()
        print(f"\n=== {name}: u=[{u_start}..{u_end}] win=[{u_win_lo}..{u_win_hi}] target={target_c}c ===", flush=True)
        C.restore_mutable(jp_gen, gj, snap_start); sj.refresh_base()
        C.restore_mutable(us_gen, gu, us_snaps[u_start])
        base_out = []
        s = C.LockstepSession(gu, u_start, gj, us_all, jp_pads_out=base_out,
                              prev_jp_btn=pads_prefix[-1].button if pads_prefix else 0, jp_gen=jp_gen)
        jp_ckpts = {}
        while s.u_idx < u_end and len(base_out) <= (u_end - u_start) + 15:
            if u_win_lo <= s.u_idx <= u_win_hi and s.u_idx not in jp_ckpts:
                jp_ckpts[s.u_idx] = (C.dump_mutable(jp_gen, gj), len(base_out), sj.rng,
                                     base_out[-1].button if base_out else 0, sj.action)
            s.step_once()
            if sj.level != 4 or sj.area != 1: break

        hits = []
        seen_end = set()
        if s.u_idx == u_end and math.dist(sj.pos, us_pos[u_end]) < 8.0:
            ef = len(base_out) - (u_end - u_start)
            print(f"  base direct: c={sj.coins} ef={ef:+d}f d={math.dist(sj.pos, us_pos[u_end]):.2f}u rng=0x{sj.rng:04x}", flush=True)
            if sj.coins >= min_ok_c:
                seen_end.add((sj.coins, sj.rng))
                hits.append((-sj.coins, ef, pads_prefix + base_out, C.dump_mutable(jp_gen, gj), f"dir(c={sj.coins})", sj.rng))
            if sj.coins >= target_c and ef <= 0:
                return hits

        # Dense 0-extra-frame perturbations first, then +1..+4f inserts!
        perts = [
            ("r_dx15", "rep1", (0, 15, 0)),
            ("r_mx15", "rep1", (0, -15, 0)),
            ("r_dy15", "rep1", (0, 0, 15)),
            ("r_my15", "rep1", (0, 0, -15)),
            ("r_dx40", "rep1", (0, 40, 0)),
            ("r_mx40", "rep1", (0, -40, 0)),
            ("r_dy40", "rep1", (0, 0, 40)),
            ("r_my40", "rep1", (0, 0, -40)),
            ("r_dx80", "rep1", (0, 80, 0)),
            ("r_mx80", "rep1", (0, -80, 0)),
            ("r_0",    "rep1", (0, 0, 0)),
            ("r_z",    "rep1", (Z, 0, 0)),
            ("r_b",    "rep1", (B, 0, 0)),
            ("r2_dx",  "rep2", (0, 35, 0)),
            ("r2_mx",  "rep2", (0, -35, 0)),
            ("r2_dy",  "rep2", (0, 0, 35)),
            ("r2_my",  "rep2", (0, 0, -35)),
            ("i_0_1",  "ins",  [GamePad(0, 0, 0)]),
            ("i_0_2",  "ins",  [GamePad(0, 0, 0)]*2),
            ("i_0_3",  "ins",  [GamePad(0, 0, 0)]*3),
            ("i_z1",   "ins",  [GamePad(Z, 0, 0)]),
            ("i_b1",   "ins",  [GamePad(B, 0, 0)]),
            ("i_stx",  "ins",  [GamePad(0, 70, 0)]),
            ("i_smx",  "ins",  [GamePad(0, -70, 0)]),
        ]

        # Prioritize frames closer to end of window, and prefer ground frames!
        ck_us = [u for u in sorted(jp_ckpts.keys(), reverse=True) if (u - u_win_lo) % step_u == 0]
        tried = 0
        best_c_seen = -hits[0][0] if hits else 0
        for u_ck in ck_us:
            if len([h for h in hits if -h[0] >= target_c]) >= max_hits or (time.time() - st_t0 > budget_s):
                break
            snap_ck, idx_ck, r_ck, pbtn, act_ck = jp_ckpts[u_ck]
            if idx_ck + 2 >= len(base_out):
                continue
            for plab, mode, spec in perts:
                if time.time() - st_t0 > budget_s:
                    break
                C.restore_mutable(jp_gen, gj, snap_ck); sj.refresh_base()
                if mode == "ins":
                    mod = list(spec)
                    u_resume = u_ck
                elif mode == "rep1":
                    db, dx, dy = spec
                    p0 = base_out[idx_ck]
                    mod = [GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy))]
                    u_resume = u_ck + 1
                else:  # rep2
                    db, dx, dy = spec
                    p0, p1 = base_out[idx_ck], base_out[idx_ck+1]
                    mod = [
                        GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy)),
                        GamePad(p1.button ^ db, clamp8(p1.stick_x + dx), clamp8(p1.stick_y + dy)),
                    ]
                    u_resume = u_ck + 2
                if u_resume not in us_snaps:
                    continue
                for p in mod: gj.step_game(p)
                if sj.level != 4 or sj.area != 1: continue
                tried += 1
                r = run_ls_range(C.dump_mutable(jp_gen, gj), u_resume, u_end, prev_btn=mod[-1].button, max_extra=8)
                if not r: continue
                c, n_ls, d, end_r, ls_pads, snap_end = r
                full_stage_pads = base_out[:idx_ck] + mod + ls_pads
                ef = len(full_stage_pads) - (u_end - u_start)
                if (c, end_r) in seen_end:
                    continue
                if c > best_c_seen:
                    best_c_seen = c
                    print(f"  +new best c={c} u={u_ck} {plab:7s} ef={ef:+3d}f d={d:.2f}u rng=0x{end_r:04x} (tried={tried}, {time.time()-t0:.1f}s)", flush=True)
                if c >= target_c and ef <= 6:
                    seen_end.add((c, end_r))
                    print(f"  >>> {name} TARGET HIT c={c}!! u={u_ck} {plab:7s} ef={ef:+3d}f d={d:.2f}u rng=0x{end_r:04x} (tried={tried}, {time.time()-t0:.1f}s)", flush=True)
                    hits.append((-c, ef, pads_prefix + full_stage_pads, snap_end, f"u{u_ck}_{plab}(ef{ef:+d})", end_r))
                    if len([h for h in hits if -h[0] >= target_c]) >= max_hits:
                        break
                elif c >= min_ok_c and ef <= 4 and len(hits) < 12:
                    seen_end.add((c, end_r))
                    hits.append((-c, ef, pads_prefix + full_stage_pads, snap_end, f"u{u_ck}_{plab}(c={c},ef{ef:+d})", end_r))
        hits.sort(key=lambda x: (x[0], x[1]))
        print(f"  {name} done (tried={tried}, {time.time()-st_t0:.1f}s): {len(hits)} cands, best c={-hits[0][0] if hits else 0}, ef={hits[0][1] if hits else 999:+d}f", flush=True)
        return hits

    # STAGE 1: u=35167..35600 -> 19/19c!
    s1 = solve_stage("S1", snap_jp_l4, [], 35167, 35600, 35200, 35488, target_c=19, min_ok_c=14, max_hits=6, budget_s=22.0, step_u=2)
    if not s1:
        print("S1 failed!"); return

    # STAGE 2: u=35600..35920 -> 31/31c (or 26/31c)!
    s2_all = []
    seen_s2 = set()
    for neg_c1, ef1, pads1, snap1, tag1, r1 in s1[:6]:
        c1 = -neg_c1
        s2 = solve_stage(f"S2(c1={c1},{tag1})", snap1, pads1, 35600, 35920, 35610, 35898,
                         target_c=c1+12, min_ok_c=c1+7, max_hits=3, budget_s=14.0, step_u=2)
        for neg_c2, ef2, pads2, snap2, tag2, r2 in s2:
            if (-neg_c2, r2) not in seen_s2:
                seen_s2.add((-neg_c2, r2))
                s2_all.append((neg_c2, ef1 + ef2, pads2, snap2, f"{tag1}|{tag2}", r2))
        if len([x for x in s2_all if -x[0] >= 31]) >= 3:
            break
    s2_all.sort(key=lambda x: (x[0], x[1]))
    if not s2_all:
        print("S2 failed!"); return

    # STAGE 2.5: Attic lockstep u=35920..36420 (must collect all 5 Attic Blue Coins = +25c!)
    s25_all = []
    for neg_c2, ef2, pads2, snap2, tag2, r2 in s2_all[:8]:
        c2 = -neg_c2
        r = run_ls_range(snap2, 35920, 36420, prev_btn=pads2[-1].button, max_extra=12)
        if not r:
            print(f"  Attic FAIL for c2={c2} {tag2}", flush=True)
            continue
        c_att, n_ls, d_att, r_att, ls_att, snap_att = r
        ef_att = n_ls - (36420 - 35920)
        print(f"  Attic PASS: c2={c2} -> c_att={c_att} (+{c_att-c2}c) ef={ef2+ef_att:+d}f d={d_att:.2f}u rng=0x{r_att:04x} ({tag2})", flush=True)
        s25_all.append((-c_att, ef2 + ef_att, pads2 + ls_att, snap_att, tag2, r_att))
    s25_all.sort(key=lambda x: (x[0], x[1]))
    if not s25_all:
        print("Attic failed for all candidates!"); return

    # STAGE 3: Post-Attic u=36420..36572 -> +12c (Boo11 + Boo12 + Red4)!
    best_final = None
    for neg_ca, efa, padsa, snapa, taga, ra in s25_all[:5]:
        ca = -neg_ca
        s3 = solve_stage(f"S3(ca={ca})", snapa, padsa, 36420, 36572, 36420, 36526,
                         target_c=ca+12, min_ok_c=ca+7, max_hits=3, budget_s=12.0, step_u=1)
        for neg_c3, ef3, pads3, snap3, tag3, r3 in s3:
            tot_ef = efa + ef3
            cand = (neg_c3, tot_ef, pads3, f"{taga}|{tag3}")
            if best_final is None or cand[:2] < best_final[:2]:
                best_final = cand
        if best_final and -best_final[0] >= 68:
            break

    if best_final:
        neg_c, tot_ef, l4_pads, tag = best_final
        c_f = -neg_c
        full = p26 + base_court + l4_pads
        C.restore_mutable(jp_gen, gj, snap_jp_l4); sj.refresh_base()
        for p in l4_pads: gj.step_game(p)
        d_ver = math.dist(sj.pos, us_pos[36572])
        v27_1405 = len(base_court) + len(l4_pads)
        out_p = os.path.join(OUT_DIR, f"seed_v2_68dial_c{c_f}_ef{v27_1405-1887:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={sj.coins}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) d={d_ver:.2f}u ({time.time()-t0:.1f}s)")
        print(f"  tag={tag}")


if __name__ == "__main__":
    main()
