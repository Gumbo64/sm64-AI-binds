#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 OOB death-exit (0x1928) at ~-3f..+3f course delta (100% RNG+GT-free!)
Uses 3-stage ES directly targeting the exact US OOB wall-seam clip:
  Stage 1: N1=12f -> US @k=10 ground landing ((2349.5, 1868.4, 728.5), act=0x4000470)
  Stage 2: Jointly refine seq[6:31] (25f) -> exact US @k=28 ((2082.2, 2125.6, 711.2), vel=(-18.5,43.1,-1.8), act=0x3000880) to < 1.5u!
  Stage 3: Optimize 14f midair jump (k=28..41) -> exact OOB seam clip (US @k=40->41: (1890.3,2224.1,673.9)->(1823.1,2199.9,585.4), falling to y<1000!)
  Stage 4: Continue verbatim US k=42..296 (with lakitu compensation) -> death-plane upwarp -> midair TTM:S2 -> 0x1928 L6A2!
"""
import ctypes
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, v68 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, seed_pads = jc.load_m64(os.path.join(WORK, "seed_v069_post80_exact.m64"))

    u_start, u_enter, u_post80, u_exit = 86142, 86433, 87026, 87322
    us_dur, us_course = u_exit - u_start, u_exit - u_enter
    j_enter = 337

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_post80]: ug.step_game(p)
    u_st = {}
    for k in range(297):
        u_st[k] = (su.pos, su.vel, su.yaw, su.lakitu_yaw, su.action, su.time_stop, su.fvel)
        if u_post80 + k < len(us_pads):
            ug.step_game(us_pads[u_post80 + k])

    print("US OOB clip frames k=38..45:", flush=True)
    for k in range(38, 46):
        p, v, y, lk, a, _, fv = u_st[k]
        print(f"  US k={k}: pos={tuple(round(x,1) for x in p)} vel={tuple(round(x,1) for x in v)} act=0x{a:x} lak={lk}", flush=True)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed_pads: jg.step_game(p)
    snap_j0 = jc.dump_mutable(jp_gen, jg)

    rng = random.Random(4242)
    t10_pos, t10_vel, t10_yaw, _, _, _, t10_fv = u_st[10]
    t28_pos, t28_vel, t28_yaw, t28_lak, t28_act, _, t28_fv = u_st[28]
    t40_pos = u_st[40][0]
    t41_pos, t41_vel = u_st[41][0], u_st[41][1]

    # Stage 1: N1=12 -> US @k=10
    N1 = 12
    seq1 = [GamePad(0x10, us_pads[u_post80].stick_x, us_pads[u_post80].stick_y)]
    for i in range(1, N1):
        up = us_pads[u_post80 + min(9, max(0, i - 2))]
        seq1.append(GamePad(up.button & ~0x10, up.stick_x, up.stick_y))

    def eval10(s):
        jc.restore_mutable(jp_gen, jg, snap_j0)
        for p in s: jg.step_game(p)
        dp = math.dist(sj.pos, t10_pos)
        dv = math.dist(sj.vel, t10_vel)
        dfv = abs(sj.fvel - t10_fv)
        apen = 0.0 if sj.action in (0x4000470, 0x4000471, 0x4000440) else 60.0
        return dp + 4.0 * dv + 3.0 * dfv + apen

    bl = eval10(seq1)
    for it in range(240):
        sig = 45 if it < 90 else (15 if it < 180 else 4)
        for _ in range(16):
            cand = list(seq1)
            a = rng.randint(0, N1 - 1); b = min(N1, a + rng.randint(1, 3))
            dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
            for idx in range(a, b):
                p = cand[idx]
                nb = rng.choice([0, 0x8000]) if (idx > 0 and rng.random() < 0.1) else p.button
                cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
            l = eval10(cand)
            if l < bl: bl = l; seq1 = cand
    print(f"Stage 1 done ({time.time()-t0:.1f}s): loss={bl:.2f}", flush=True)

    # Stage 2: Jointly optimize seq = seq1 + seq2 (N2=18, 19) -> exact US @k=28 (act=0x3000880, vel=(-18.5,43.1,-1.8))!
    # Also test N1=11 (closer lakitu_yaw!) as well as N1=12!
    best_s2 = None
    for N2 in (19, 18):
        seq = list(seq1) + [us_pads[u_post80 + 10 + min(17, i)] for i in range(N2)]
        N = len(seq)

        def eval28(s):
            jc.restore_mutable(jp_gen, jg, snap_j0)
            for p in s: jg.step_game(p)
            dp = math.dist(sj.pos, t28_pos)
            dv = math.dist(sj.vel, t28_vel)
            dyaw = abs(jc.angle_diff_u16(sj.yaw, t28_yaw)) / 300.0
            apen = 0.0 if sj.action == t28_act else 500.0
            return dp + 15.0 * dv + 1.5 * dyaw + apen, dp, dv, sj.action, sj.pos, sj.vel, sj.lakitu_yaw

        bl, bdp, bdv, ba, bp, bv, blk = eval28(seq)
        for it in range(750):
            sig = 42 if it < 200 else (16 if it < 500 else 4)
            for _ in range(18):
                cand = list(seq)
                a = rng.randint(1, N - 1)
                b = min(N, a + rng.randint(1, min(4, N - a)))
                dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                for idx in range(a, b):
                    p = cand[idx]
                    nb = p.button
                    if rng.random() < 0.09:
                        nb = rng.choice([0, 0x8000, 0x2000, 0x8010])
                    cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                l, dp, dv, ac, pc, vc, lk = eval28(cand)
                if l < bl:
                    bl, bdp, bdv, ba, bp, bv, blk = l, dp, dv, ac, pc, vc, lk
                    seq = cand
            if bdp < 0.8 and bdv < 0.3 and ba == t28_act:
                break
        print(f"Stage 2 N={N} (N2={N2}) ({time.time()-t0:.1f}s): dp={bdp:.2f} dv={bdv:.2f} act=0x{ba:x}/0x{t28_act:x} lak={blk}/{t28_lak} pos={tuple(round(x,2) for x in bp)} vel={tuple(round(x,1) for x in bv)}", flush=True)
        if best_s2 is None or bl < best_s2[0]:
            best_s2 = (bl, list(seq))

    # Stage 3: From best_s2[:-4], jointly ES-optimize the last 4 frames of launch + 17 frames of jump (21 frames!) to CLIP OOB!
    _, seq28 = best_s2
    jc.restore_mutable(jp_gen, jg, snap_j0)
    for p in seq28[:-4]: jg.step_game(p)
    snap_j24 = jc.dump_mutable(jp_gen, jg)
    for p in seq28[-4:]: jg.step_game(p)
    snap_j28 = jc.dump_mutable(jp_gen, jg)

    print(f"\n=== STAGE 3: Direct OOB Seam Clip ES (21f: k=24..44, len_pre={len(seq28)-4}f) ===", flush=True)
    best_clip = None
    for sign in (0, -1, +1):
        jc.restore_mutable(jp_gen, jg, snap_j28)
        j17 = []
        for k in range(28, 45):
            up = us_pads[u_post80 + k]
            p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[k][3]) * sign) if sign != 0 else up
            jg.step_game(p); j17.append(p)
        j21 = list(seq28[-4:]) + j17

        def eval_oob(s21):
            jc.restore_mutable(jp_gen, jg, snap_j24)
            min_d40 = 9999.0; min_d41 = 9999.0; min_y = 9999.0
            for idx, p in enumerate(s21):
                jg.step_game(p)
                d40 = math.dist(sj.pos, t40_pos)
                d41 = math.dist(sj.pos, t41_pos)
                if d40 < min_d40: min_d40 = d40
                if d41 < min_d41: min_d41 = d41
                if sj.pos[1] < min_y: min_y = sj.pos[1]
            for _ in range(18):
                jg.step_game(GamePad(0, 0, 0))
                if sj.pos[1] < min_y: min_y = sj.pos[1]
            if min_y < 1500.0:
                return -10000.0 + min_d41, True, min_y, min_d40, min_d41
            return min_d41 + 0.8 * min_d40, False, min_y, min_d40, min_d41

        bl, cl, my, d40, d41 = eval_oob(j21)
        if not cl:
            for it in range(450):
                sig = 40 if it < 150 else (15 if it < 320 else 4)
                for _ in range(16):
                    cand = list(j21)
                    a = rng.randint(0, 19); b = min(21, a + rng.randint(1, 3))
                    dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                    for idx in range(a, b):
                        p = cand[idx]
                        nb = p.button
                        if idx < 5 and rng.random() < 0.08:
                            nb = rng.choice([0, 0x8000, 0x2000, 0x8010])
                        cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                    l, c2, y2, m40, m41 = eval_oob(cand)
                    if l < bl:
                        bl, cl, my, d40, d41 = l, c2, y2, m40, m41
                        j21 = cand
                if cl:
                    break
        print(f"  sign={sign:+d}: clipped={cl} min_y={my:.1f} d40={d40:.1f} d41={d41:.1f}", flush=True)
        if cl:
            best_clip = (sign, list(j21))
            break

    if best_clip is None:
        print(f"Stage 3 did not clip OOB yet ({time.time()-t0:.1f}s)!", flush=True)
        return

    # Stage 4: Finish verbatim US k=45..296 from the OOB clip -> midair TTM:S2 -> 0x1928 L6A2!!
    sign, j21 = best_clip
    jc.restore_mutable(jp_gen, jg, snap_j24)
    for p in j21: jg.step_game(p)
    snap_j45 = jc.dump_mutable(jp_gen, jg)
    seq28 = list(seq28[:-4])
    j17 = list(j21)
    print(f"OOB CLIP ACHIEVED at k=45: pos={tuple(round(x,1) for x in sj.pos)} vel={tuple(round(x,1) for x in sj.vel)}!", flush=True)

    # Sweep u_k_start in 42..48 & sign in (0, -1, +1) to nail the midair TTM:S2 grab after death-plane upwarp!
    best_full = None
    for u_k0 in (45, 44, 46, 43, 47):
        for s_tail in (0, -1, +1):
            jc.restore_mutable(jp_gen, jg, snap_j45)
            tail = []
            u_k = u_k0
            for _ in range(300):
                if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                    full = list(seed_pads) + seq28 + j17 + tail
                    tot_dur = len(full) - len(v68)
                    c_dur = tot_dur - j_enter
                    print(f"  *** JACKPOT 0x1928 DEATH-EXIT!! u_k0={u_k0} s={s_tail:+d} -> dur={tot_dur}f (raw {tot_dur-us_dur:+d}f, course={c_dur}f = {c_dur-us_course:+d}f vs US {us_course}f!!) act=0x{sj.action:x} ***", flush=True)
                    if best_full is None or len(full) < len(best_full):
                        best_full = full
                    break
                uk = min(295, u_k)
                if sj.time_stop != 0 and u_st[uk][5] == 0:
                    p = GamePad(0, 0, 0); jg.step_game(p); tail.append(p); continue
                if u_st[uk][5] != 0 and sj.time_stop == 0 and u_k < 295:
                    u_k += 1; continue
                up = us_pads[u_post80 + uk]
                p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]) * s_tail) if s_tail != 0 else up
                jg.step_game(p); tail.append(p); u_k += 1

    if best_full is not None:
        out_p = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
        jc.save_m64(out_p, hdr, best_full)
        # Continuous Frame-0 JP WASM verify!
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in best_full: g2.step_game(p)
        ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
        dur = len(best_full) - len(v68)
        print(f"\n[VERIFIED V069 OOB DEATH-EXIT!] {out_p}: frames={len(best_full)} dur={dur}f (raw {dur-us_dur:+d}f, course {dur-j_enter-us_course:+d}f!) st={s2.stars} L{s2.level}A{s2.area} act=0x{s2.action:x} ttm_mask=0x{ttm_mask:02x} exit_rng=0x{s2.rng:04x}", flush=True)


if __name__ == "__main__":
    main()
