#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180) TO <= +25f AND 10/10 RNG+GT-FREE!!
Exact 4-segment geometry of Huge Island beach:
  1. rel=80..122: double_jump s=102..103 flies CLEANLY OVER Huge Goomba slot 63 -> (-6466, -2969, 7115)!
  2. (-6466, 7115) -> (-5071, 6492): fast dive-rollout along narrow flat ridge!
  3. (-5071, 6492) -> (-4114, -3118, 6188): Jump / Long-Jump #1 over Gap #1 onto peninsula!
  4. (-4114, -3118, 6188) -> (-2841.37, -3157.77, 5452.56): LONG JUMP #2 over Water Bay #2 ->
     exact stop at US rel=198 ACT_IDLE (u=92858) -> verbatim LockstepSession Slope BLJ -> THI:S2 -> L6A2!"""
from __future__ import annotations

import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_ocean_blj as sv75o
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)

    gu = gen_us.create_game()
    for i in range(92660):
        gu.step_game(us_pads[i])

    out98 = list(sp)
    ls0 = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out98, jp_gen=gen_jp)
    while ls0.u_idx < 92660 + 98:
        ls0.step_once()
    snap_j98 = jp_core.dump_mutable(gen_jp, gj)

    # Exact US state at u=92858 (rel=198 ACT_IDLE, right before Slope BLJ!)
    gu_198 = gen_us.create_game()
    for i in range(92858):
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)

    best = None
    for start_rel in (102, 103):
        for gap1_x in (-5250.0, -5120.0, -5020.0):
            for bay2_x in (-4220.0, -4114.0, -4020.0):
                for use_dive_seg2 in (False, True):
                    jp_core.restore_mutable(gen_jp, gj, snap_j98)
                    out = list(out98)
                    # Segment 1: double_jump cleanly over Huge Goomba slot 63!
                    for step_i in range(24):
                        rel = 98 + step_i
                        up = us_pads[92660 + rel]
                        if start_rel <= rel < start_rel + 10:
                            p = GamePad(0x8000, up.stick_x, up.stick_y)
                        else:
                            p = sv75o.steer(sj, -5787.0, 6768.0, btn=0, mag=80.0)
                        gj.step_game(p); out.append(p)

                    # Segment 2 -> 3 -> 4:
                    # phase 0: run/dive to (gap1_x, 6500)
                    # phase 1: jump over Gap #1 toward (-4114, 6188) until landed at x > -4450
                    # phase 2: run to (bay2_x, 6188) then LONG JUMP (Z -> Z+A) over Water Bay #2 toward (-2841.37, 5452.56)!
                    # phase 3: fine-converge onto (tx_idle, tz_idle) and stop cleanly!
                    phase = 0
                    z_arm = False
                    lj2_done = False
                    arrived = False
                    for t in range(160):
                        d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                        if phase == 3 and d_goal <= 2.5 and sj.fvel < 2.0 and not (sj.action & 0x00000800):
                            arrived = True
                            break
                        if sj.action in (0x300022c2, 0x380022c0):  # Fell in water -> abort
                            break

                        btn = 0
                        if phase == 0:
                            tx, tz = gap1_x, 6500.0
                            if sj.pos[0] >= gap1_x - 120.0:
                                phase = 1
                            elif use_dive_seg2:
                                if sj.action == 0x00880456: btn = 0x8000
                                elif not (sj.action & 0x00000800) and sj.fvel > 26.0 and sj.pos[0] < gap1_x - 450.0:
                                    btn = 0x4000
                            mag = 80.0
                        elif phase == 1:
                            tx, tz = -4114.0, 6188.0
                            if sj.pos[0] > -4450.0 and not (sj.action & 0x00000800):
                                phase = 2
                            elif not (sj.action & 0x00000800) and sj.pos[0] < -4700.0:
                                btn = 0x8000
                            elif (sj.action & 0x00000800) and sj.pos[0] < -4700.0:
                                btn = 0x8000
                            mag = 80.0
                        elif phase == 2:
                            tx, tz = tx_idle, tz_idle
                            if not lj2_done:
                                if sj.pos[0] >= bay2_x - 80.0 and not (sj.action & 0x00000800) and sj.fvel > 16.0:
                                    if not z_arm:
                                        btn = 0x2000; z_arm = True
                                    else:
                                        btn = 0xA000; z_arm = False; lj2_done = True
                            else:
                                if sj.pos[0] > -3150.0 and not (sj.action & 0x00000800):
                                    phase = 3
                            mag = 80.0
                        else:  # phase 3: fine stop at (tx_idle, tz_idle)
                            tx, tz = tx_idle, tz_idle
                            if d_goal > 60.0:
                                mag = min(80.0, max(22.0, d_goal * 0.45))
                            elif sj.fvel > 4.0 and d_goal < 18.0:
                                p = GamePad(0, 0, 0); gj.step_game(p); out.append(p); continue
                            else:
                                mag = max(14.0, min(42.0, d_goal * 1.4))
                        p = sv75o.steer(sj, tx, tz, btn=btn, mag=mag)
                        gj.step_game(p); out.append(p)

                    rel_arr = len(out) - len(sp)
                    d_end = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if arrived or phase >= 2:
                        print(f"[s={start_rel} g1={gap1_x:.0f} b2={bay2_x:.0f} dive={use_dive_seg2}] ph={phase} arr={arrived} rel={rel_arr} d={d_end:.1f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}", flush=True)
                    if arrived:
                        snap_arr = jp_core.dump_mutable(gen_jp, gj)
                        for settle in (0, 1, 2):
                            for pd_b in (None, (2.0, 0.6, 15.0)):
                                jp_core.restore_mutable(gen_jp, gj, snap_arr)
                                jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                                cand = list(out)
                                for _ in range(settle):
                                    p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                                ls_b = jp_core.LockstepSession(gu_198, 92858, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd_b)
                                while ls_b.u_idx <= 93180 and (len(cand) - len(sp)) < 620:
                                    ls_b.step_once()
                                    if sj.level == 6 and sj.area == 2: break
                                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                    dur = len(cand) - len(sp)
                                    print(f"  *** V075 HIT!! s={start_rel} g1={gap1_x} b2={bay2_x} d={use_dive_seg2} set={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                    if best is None or dur < best[0]:
                                        best = (dur, list(cand), f"s={start_rel},g1={gap1_x},b2={bay2_x},dive={use_dive_seg2},set={settle},pd={pd_b}")

    if best:
        dur, out, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
