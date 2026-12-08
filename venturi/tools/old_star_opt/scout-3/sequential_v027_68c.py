#!/usr/bin/env python3
"""1T (nice -n 10) Zero-Extra-Frame In-Flight Micro-Perturbation RNG Dialer for V027!
Starts from verbatim base_court (487f, +5f vs US) and sequentially locks in EVERY blue coin
along US 7310M (u=35167..36572) by perturbing 1-2 frames right BEFORE each missed Boo (cost +0..+4f!)
and re-syncing via LockstepSession:
  Stage 1 (u=35167..35600): perturb u in [35300..35495] -> lock 19/19c (Boo1 + Boo2 + Boo3 + 2 Reds)
  Stage 2 (u=35600..35920): perturb u in [35680..35895] -> lock 31/31c (Boo4 + Red3 + Boo5!)
  Stage 3 (u=35920..36572): Attic (+25c), perturb u in [36410..36522] -> lock 68/68c (Boo11 + Boo12 + Red4!)
Total target: 68/68c at rel=1405 with ef <= +15f (<= +20f vs US 7310M), ZERO RAM edits, d=0.00u!
"""
from __future__ import annotations

import ctypes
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
    n_court = len(all_pads)
    base_court = list(all_pads)
    snap_jp_l4 = C.dump_mutable(jp_gen, g_jp)
    snap_us_l4 = C.dump_mutable(us_gen, g_us)
    print(f"L4A1 entry: n_court={n_court} (+{n_court-482}f vs US) jp_rng=0x{sess.sj.rng:04x}", flush=True)

    # Record US snaps every frame in [35167..36572] (only keep pos for all, snaps at checkpoints we need)
    C.restore_mutable(us_gen, g_us, snap_us_l4)
    su = C.FastState(g_us, C.US)
    us_pos = {}
    us_snaps = {}
    snap_us_set = set([35167, 35600, 35920, 36430, 36572])
    # Also pre-snapshot every 4 frames inside our 3 perturbation windows!
    for u in range(35206, 35500, 4): snap_us_set.add(u)
    for u in range(35610, 35905, 4): snap_us_set.add(u)
    for u in range(36410, 36526, 4): snap_us_set.add(u)
    for u in range(35167, 36573):
        us_pos[u] = tuple(su.pos)
        if u in snap_us_set:
            us_snaps[u] = C.dump_mutable(us_gen, g_us)
        if u < 36572:
            g_us.step_game(us_all[u])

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

    def solve_stage(name, snap_start, pads_prefix, u_start, u_end, u_win_lo, u_win_hi, target_c, min_ok_c, max_hits=3, budget_s=18.0):
        """Record base lockstep trajectory [u_start..u_end], then perturb 1..5 frames at checkpoints in [u_win_lo..u_win_hi]."""
        st_t0 = time.time()
        print(f"\n=== {name}: u=[{u_start}..{u_end}] win=[{u_win_lo}..{u_win_hi}] target={target_c}c ===", flush=True)
        C.restore_mutable(jp_gen, gj, snap_start); sj.refresh_base()
        C.restore_mutable(us_gen, gu, us_snaps[u_start])
        base_out = []
        s = C.LockstepSession(gu, u_start, gj, us_all, jp_pads_out=base_out, prev_jp_btn=pads_prefix[-1].button if pads_prefix else 0, jp_gen=jp_gen)
        jp_ckpts = {}  # u -> (snap_j, len_base_out, rng, prev_btn)
        while s.u_idx < u_end and len(base_out) <= (u_end - u_start) + 15:
            if u_win_lo <= s.u_idx <= u_win_hi and s.u_idx in us_snaps and s.u_idx not in jp_ckpts:
                jp_ckpts[s.u_idx] = (C.dump_mutable(jp_gen, gj), len(base_out), sj.rng, base_out[-1].button if base_out else 0)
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
            if sj.coins >= target_c and ef <= 2:
                return hits

        perts = [
            ("ins_0_1", "ins", [GamePad(0, 0, 0)]),
            ("ins_0_2", "ins", [GamePad(0, 0, 0)]*2),
            ("ins_0_3", "ins", [GamePad(0, 0, 0)]*3),
            ("ins_0_4", "ins", [GamePad(0, 0, 0)]*4),
            ("ins_0_5", "ins", [GamePad(0, 0, 0)]*5),
            ("ins_z1",  "ins", [GamePad(Z, 0, 0)]),
            ("ins_b1",  "ins", [GamePad(B, 0, 0)]),
            ("ins_st1", "ins", [GamePad(0, 80, 0)]),
            ("ins_st2", "ins", [GamePad(0, -80, 0)]),
            ("ins_st3", "ins", [GamePad(0, 0, 80)]),
            ("ins_st4", "ins", [GamePad(0, 0, -80)]),
            ("rep_0",   "rep", [(0, 0, 0)]),
            ("rep_dx",  "rep", [(0, 45, 0)]),
            ("rep_mx",  "rep", [(0, -45, 0)]),
            ("rep_dy",  "rep", [(0, 0, 45)]),
            ("rep_my",  "rep", [(0, 0, -45)]),
            ("rep_z",   "rep", [(Z, 0, 0)]),
            ("rep_b",   "rep", [(B, 0, 0)]),
        ]
        ck_us = sorted(jp_ckpts.keys(), reverse=True)
        tried = 0
        for u_ck in ck_us:
            if len([h for h in hits if -h[0] >= target_c]) >= max_hits or (time.time() - st_t0 > budget_s):
                break
            snap_ck, idx_ck, r_ck, pbtn = jp_ckpts[u_ck]
            u_next = u_ck + 4
            if u_next not in us_snaps:
                continue
            orig4 = base_out[idx_ck:idx_ck+4]
            if len(orig4) < 4: continue
            for plab, mode, spec in perts:
                if time.time() - st_t0 > budget_s:
                    break
                C.restore_mutable(jp_gen, gj, snap_ck); sj.refresh_base()
                if mode == "ins":
                    mod = list(spec)
                    u_resume = u_ck
                else:
                    db, dx, dy = spec[0]
                    p0 = orig4[0]
                    mod = [GamePad(p0.button ^ db, clamp8(p0.stick_x + dx), clamp8(p0.stick_y + dy))] + list(orig4[1:])
                    u_resume = u_next
                for p in mod: gj.step_game(p)
                if sj.level != 4 or sj.area != 1: continue
                tried += 1
                r = run_ls_range(C.dump_mutable(jp_gen, gj), u_resume, u_end, prev_btn=mod[-1].button, max_extra=10)
                if not r: continue
                c, n_ls, d, end_r, ls_pads, snap_end = r
                full_stage_pads = base_out[:idx_ck] + mod + ls_pads
                ef = len(full_stage_pads) - (u_end - u_start)
                if (c, end_r) in seen_end:
                    continue
                if c >= target_c and ef <= 10:
                    seen_end.add((c, end_r))
                    print(f"  >>> {name} TARGET HIT c={c}!! u={u_ck} {plab:8s} ef={ef:+3d}f d={d:.2f}u rng=0x{end_r:04x} (tried={tried}, {time.time()-t0:.1f}s)", flush=True)
                    hits.append((-c, ef, pads_prefix + full_stage_pads, snap_end, f"u{u_ck}_{plab}(ef{ef:+d})", end_r))
                    if len([h for h in hits if -h[0] >= target_c]) >= max_hits:
                        break
                elif c >= min_ok_c and ef <= 6 and len(hits) < 8:
                    seen_end.add((c, end_r))
                    hits.append((-c, ef, pads_prefix + full_stage_pads, snap_end, f"u{u_ck}_{plab}(c={c},ef{ef:+d})", end_r))
        hits.sort(key=lambda x: (x[0], x[1]))
        print(f"  {name} done (tried={tried}, {time.time()-st_t0:.1f}s): {len(hits)} distinct-rng cands, best c={-hits[0][0] if hits else 0}, ef={hits[0][1] if hits else 999:+d}f", flush=True)
        return hits

    # STAGE 1: u=35167..35600 -> 19/19c! (Boo1 at u=35502 -> perturb [35206..35496])
    s1 = solve_stage("S1", snap_jp_l4, [], 35167, 35600, 35206, 35496, target_c=19, min_ok_c=14, max_hits=3, budget_s=18.0)
    if not s1:
        print("S1 failed!"); return

    # STAGE 2: u=35600..35920 -> 31/31c (or 26/31c)!
    s2_all = []
    seen_s2 = set()
    for neg_c1, ef1, pads1, snap1, tag1, r1 in s1[:3]:
        c1 = -neg_c1
        s2 = solve_stage(f"S2({tag1})", snap1, pads1, 35600, 35920, 35740, 35900, target_c=c1+12, min_ok_c=c1+7, max_hits=2, budget_s=14.0)
        for neg_c2, ef2, pads2, snap2, tag2, r2 in s2:
            if (-neg_c2, r2) not in seen_s2:
                seen_s2.add((-neg_c2, r2))
                s2_all.append((neg_c2, ef1 + ef2, pads2, snap2, f"{tag1}|{tag2}", r2))
        if any(-x[0] >= 31 for x in s2_all):
            break
    s2_all.sort(key=lambda x: (x[0], x[1]))
    if not s2_all:
        print("S2 failed!"); return

    # STAGE 3: u=35920..36572 -> 68/68c (or 63/68c)!
    best_final = None
    for neg_c2, ef2, pads2, snap2, tag2, r2 in s2_all[:3]:
        c2 = -neg_c2
        s3 = solve_stage(f"S3(c2={c2})", snap2, pads2, 35920, 36572, 36410, 36524, target_c=c2+37, min_ok_c=c2+32, max_hits=2, budget_s=14.0)
        for neg_c3, ef3, pads3, snap3, tag3, r3 in s3:
            tot_ef = ef2 + ef3
            cand = (neg_c3, tot_ef, pads3, f"{tag2}|{tag3}")
            if best_final is None or cand[:2] < best_final[:2]:
                best_final = cand
        if best_final and -best_final[0] >= 68:
            break

    if best_final:
        neg_c, tot_ef, l4_pads, tag = best_final
        c_f = -neg_c
        full = p26 + base_court + l4_pads
        # Independently verify from snap_jp_l4!
        C.restore_mutable(jp_gen, gj, snap_jp_l4); sj.refresh_base()
        for p in l4_pads: gj.step_game(p)
        d_ver = math.dist(sj.pos, us_pos[36572])
        v27_1405 = len(base_court) + len(l4_pads)
        out_p = os.path.join(OUT_DIR, f"seed_v2_inflight_c{c_f}_ef{v27_1405-1887:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={sj.coins}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) d={d_ver:.2f}u ({time.time()-t0:.1f}s)")
        print(f"  tag={tag}")


if __name__ == "__main__":
    main()
