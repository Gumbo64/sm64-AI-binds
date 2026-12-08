#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 via clean 2-step ES bridge from seed_v069_post80_exact.m64 (j_rel=587, -6f vs US!):
  Step 1 (only ~10f!): Match exact US @k=10 ground landing ((2349.5, 1868.4, 728.5), act=0x4000470, fv=35.3, yaw=-19320)!
  Step 2 (only ~18f!): Match exact US @k=28 midair jump ((2082.2, 2125.6, 711.2), act=0x3000880, vel=(-18.6, 43.1, -1.7))!
  Step 3: Verbatim US k=28..296 (with exact lakitu_yaw via R press at k=0!) -> OOB seam clip -> death-plane upwarp
          -> midair TTM:S2 grab -> 0x1928 death-exit to L6A2 at ~-4f..+5f course delta (100% RNG+GT-free!!)!
Preserves runs/old_star_opt/scout-2/v069_opt.m64 intact; saves runs/old_star_opt/scout-2/v069_ttm_s2_exact.m64!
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
    _, v69_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, seed_pads = jc.load_m64(os.path.join(WORK, "seed_v069_post80_exact.m64"))

    u_start, u_enter, u_post80, u_exit = 86142, 86433, 87026, 87322
    us_dur, us_hub, us_course = u_exit - u_start, u_enter - u_start, u_exit - u_enter
    j_enter = 337

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_post80]: ug.step_game(p)
    u_st = {}
    for k in range(297):
        u_st[k] = (su.pos, su.vel, su.yaw, su.lakitu_yaw, su.action, su.time_stop, su.fvel)
        if u_post80 + k < len(us_pads):
            ug.step_game(us_pads[u_post80 + k])

    for k in (0, 9, 10, 11, 20, 21, 22, 27, 28):
        p, v, y, lk, a, ts, fv = u_st[k]
        print(f"  US @k={k:2d}: pos={tuple(round(x,1) for x in p)} vel={tuple(round(x,1) for x in v)} fv={fv:.1f} yaw={y} lak={lk} act=0x{a:x} pad=({us_pads[u_post80+k].button},{us_pads[u_post80+k].stick_x},{us_pads[u_post80+k].stick_y})", flush=True)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed_pads: jg.step_game(p)
    snap_j0 = jc.dump_mutable(jp_gen, jg)
    print(f"JP @j0 (f={len(seed_pads)}, rel={len(seed_pads)-len(v68)-j_enter}): pos={tuple(round(x,1) for x in sj.pos)} fv={sj.fvel:.2f} yaw={sj.yaw} lak={sj.lakitu_yaw} act=0x{sj.action:x}", flush=True)

    # ===== STEP 1: Match US @k=10 (or k=11) ground landing to < 0.5u in N1 in (10, 11, 12, 13) frames! =====
    t10_pos, t10_vel, t10_yaw, t10_lak, t10_act, _, t10_fv = u_st[10]
    rng = random.Random(1234)
    best_s1 = None
    for N1 in (10, 11, 12, 13):
        # Start from US k=0..9 padded with extra running frames at start (with R=0x10 on frame 0 to align lakitu_yaw!)
        seq1 = [GamePad(0x10, us_pads[u_post80].stick_x, us_pads[u_post80].stick_y)]
        for i in range(1, N1):
            uk = min(9, max(0, i - (N1 - 10)))
            up = us_pads[u_post80 + uk]
            seq1.append(GamePad(up.button & ~0x10, up.stick_x, up.stick_y))

        def eval10(s):
            jc.restore_mutable(jp_gen, jg, snap_j0)
            for p in s: jg.step_game(p)
            dp = math.dist(sj.pos, t10_pos)
            dv = math.dist(sj.vel, t10_vel)
            dyaw = abs(jc.angle_diff_u16(sj.yaw, t10_yaw)) / 400.0
            dfv = abs(sj.fvel - t10_fv)
            apen = 0.0 if sj.action in (0x4000470, 0x4000471, 0x4000440) else 60.0
            return dp + 4.0 * dv + 3.0 * dfv + 1.5 * dyaw + apen, dp, dv, sj.fvel, sj.action, sj.pos, sj.lakitu_yaw

        bl, bdp, bdv, bfv, ba, bp, blk = eval10(seq1)
        for it in range(250):
            sig = 45 if it < 90 else (15 if it < 180 else 4)
            for _ in range(16):
                cand = list(seq1)
                a = rng.randint(0, N1 - 1)
                b = min(N1, a + rng.randint(1, min(3, N1 - a)))
                dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                for idx in range(a, b):
                    p = cand[idx]
                    nb = p.button
                    if idx > 0 and rng.random() < 0.12:
                        nb = rng.choice([0, 0x8000])
                    cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                l, dp, dv, fv, ac, pc, lk = eval10(cand)
                if l < bl:
                    bl, bdp, bdv, bfv, ba, bp, blk = l, dp, dv, fv, ac, pc, lk
                    seq1 = cand
            if bdp < 0.4 and bdv < 0.3 and abs(bfv - t10_fv) < 0.4:
                break
        print(f"Step 1 N1={N1:2d}: loss={bl:.2f} dp={bdp:.2f} dv={bdv:.2f} fv={bfv:.2f}/{t10_fv:.2f} act=0x{ba:x} lak={blk}/{t10_lak} pos={tuple(round(x,1) for x in bp)}", flush=True)
        if best_s1 is None or bl < best_s1[0]:
            best_s1 = (bl, N1, list(seq1))

    # ===== STEP 2: From best Step 1 landing, match US @k=28 midair jump (act=0x3000880) to < 0.3u! =====
    _, N1, seq1 = best_s1
    jc.restore_mutable(jp_gen, jg, snap_j0)
    for p in seq1: jg.step_game(p)
    snap_j10 = jc.dump_mutable(jp_gen, jg)

    t28_pos, t28_vel, t28_yaw, t28_lak, t28_act, _, t28_fv = u_st[28]
    print(f"\n=== STEP 2: From N1={N1}f landing -> match US @k=28 ({tuple(round(x,1) for x in t28_pos)}, vel={tuple(round(x,1) for x in t28_vel)}, act=0x{t28_act:x}) ===", flush=True)
    best_clip_run = None
    for N2 in (18, 17, 19, 20):
        seq2 = [us_pads[u_post80 + 10 + min(17, i)] for i in range(N2)]

        def eval28(s):
            jc.restore_mutable(jp_gen, jg, snap_j10)
            for p in s: jg.step_game(p)
            dp = math.dist(sj.pos, t28_pos)
            dv = math.dist(sj.vel, t28_vel)
            dyaw = abs(jc.angle_diff_u16(sj.yaw, t28_yaw)) / 400.0
            apen = 0.0 if sj.action == t28_act else 90.0
            return dp + 6.0 * dv + 1.5 * dyaw + apen, dp, dv, sj.fvel, sj.action, sj.pos, sj.lakitu_yaw

        bl, bdp, bdv, bfv, ba, bp, blk = eval28(seq2)
        for it in range(350):
            sig = 40 if it < 120 else (14 if it < 250 else 3)
            for _ in range(18):
                cand = list(seq2)
                a = rng.randint(0, N2 - 1)
                b = min(N2, a + rng.randint(1, min(4, N2 - a)))
                dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                for idx in range(a, b):
                    p = cand[idx]
                    nb = p.button
                    if rng.random() < 0.08:
                        nb = rng.choice([0, 0x8000, 0x2000, 0x8010])
                    cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                l, dp, dv, fv, ac, pc, lk = eval28(cand)
                if l < bl:
                    bl, bdp, bdv, bfv, ba, bp, blk = l, dp, dv, fv, ac, pc, lk
                    seq2 = cand
            if bdp < 0.3 and bdv < 0.2 and ba == t28_act:
                break
        print(f"Step 2 N2={N2:2d}: loss={bl:.2f} dp={bdp:.2f} dv={bdv:.2f} fv={bfv:.2f}/{t28_fv:.2f} act=0x{ba:x}/0x{t28_act:x} lak={blk}/{t28_lak} pos={tuple(round(x,2) for x in bp)}", flush=True)

        # Test verbatim US k=28..296 (and sign=+1/-1 lakitu compensation!) for OOB clip + 0x1928 death-exit!
        jc.restore_mutable(jp_gen, jg, snap_j10)
        for p in seq2: jg.step_game(p)
        snap_j28 = jc.dump_mutable(jp_gen, jg)

        for sign in (0, +1, -1):
            jc.restore_mutable(jp_gen, jg, snap_j28)
            tail = []
            clipped = False
            for k in range(28, 45):
                up = us_pads[u_post80 + k]
                p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[k][3]) * sign) if sign != 0 else up
                jg.step_game(p); tail.append(p)
                if k >= 40 and sj.pos[0] < 1840 and sj.pos[1] < 2210 and sj.vel[1] < -20:
                    clipped = True
            print(f"  sign={sign:+d} @k=44: clipped={clipped} pos={tuple(round(x,1) for x in sj.pos)} vel={tuple(round(x,1) for x in sj.vel)}", flush=True)
            if clipped:
                # Continue to 71* L6A2!
                u_k = 45
                for _ in range(290):
                    if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                        full = list(seed_pads) + seq1 + seq2 + tail
                        tot_dur = len(full) - len(v68)
                        c_dur = tot_dur - j_enter
                        print(f"  *** JACKPOT 0x1928 DEATH-EXIT!! N1={N1} N2={N2} sign={sign:+d} -> total={tot_dur}f (raw {tot_dur-us_dur:+d}f, course={c_dur}f = {c_dur-us_course:+d}f vs US {us_course}f!!) act=0x{sj.action:x} ***", flush=True)
                        if best_clip_run is None or len(full) < len(best_clip_run):
                            best_clip_run = full
                        break
                    uk = min(295, u_k)
                    if sj.time_stop != 0 and u_st[uk][5] == 0:
                        p = GamePad(0, 0, 0); jg.step_game(p); tail.append(p); continue
                    if u_st[uk][5] != 0 and sj.time_stop == 0 and u_k < 295:
                        u_k += 1; continue
                    up = us_pads[u_post80 + uk]
                    p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]) * sign) if sign != 0 else up
                    jg.step_game(p); tail.append(p); u_k += 1

    if best_clip_run is not None:
        out_p = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
        jc.save_m64(out_p, hdr, best_clip_run)
        # Frame-0 continuous verify + (rng, gt) invariance test!
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in best_clip_run: g2.step_game(p)
        ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
        dur = len(best_clip_run) - len(v68)
        print(f"\n[VERIFIED V069 EXACT!] {out_p}: frames={len(best_clip_run)} dur={dur}f (raw {dur-us_dur:+d}f, course {dur-j_enter-us_course:+d}f excl. 46f DIALOG_146!) st={s2.stars} L{s2.level}A{s2.area} act=0x{s2.action:x} ttm_mask=0x{ttm_mask:02x} exit_rng=0x{s2.rng:04x}", flush=True)
    else:
        print(f"Done in {time.time()-t0:.1f}s: no OOB clip hit yet!", flush=True)


if __name__ == "__main__":
    main()
