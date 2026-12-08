#!/usr/bin/env python3
"""Solve V075 THI:S2 (us_dur=521f, u=92660..93180) from exact chain/v074.m64!
1. Fine Path A: micro-steer rel=82..102 (2..12 deg) OR 1-frame jump over Goomba slot 63 -> +0f!
2. Path B (100% RNG+GT-free!): Ocean-side beach run (-6400, 6550) -> (-5071, 6520) ->
   LONG JUMP over the z=6399 ledge/gap onto (-4114, 6188) -> exact stop at US rel=198 ACT_IDLE
   (-2841.37, -3157.77, 5452.56) -> verbatim LockstepSession(u=92858..93180) Slope BLJ -> THI:S2 -> L6A2!"""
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

    out80 = list(sp)
    ls0 = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out80, jp_gen=gen_jp)
    while ls0.u_idx < 92660 + 80:
        ls0.step_once()
    snap_j80 = jp_core.dump_mutable(gen_jp, gj)

    # Exact US state at u=92858 (rel=198 ACT_IDLE, right before Slope BLJ!)
    gu_198 = gen_us.create_game()
    for i in range(92858):
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)

    # Also US state at u=92825 (rel=165 on lower beach (-4114,-3118,6188)!)
    gu_165 = gen_us.create_game()
    for i in range(92825):
        gu_165.step_game(us_pads[i])
    su_165 = jp_core.FastState(gu_165, jp_core.US)
    snap_u165 = jp_core.dump_mutable(gen_us, gu_165)

    # PATH B: Clean beach run (-6400, 6520) -> (-5120, 6540) -> JUMP/LONG-JUMP over z=6399 gap -> (-4114, 6188) -> (-2841.37, 5452.56)!
    best = None
    for wp1 in ((-6450.0, 6520.0), (-6400.0, 6650.0), (-6500.0, 6420.0)):
        for jump_x in (-5250.0, -5120.0, -5020.0):
            for jump_type in ("jump", "longjump"):
                jp_core.restore_mutable(gen_jp, gj, snap_j80)
                out = list(out80)
                wps = [
                    (wp1[0], wp1[1], 320.0),
                    (jump_x, 6540.0, 220.0),
                    (-4114.0, 6188.0, 320.0),
                    (tx_idle, tz_idle, 1.8),
                ]
                wi = 0
                arrived = False
                z_arm = False
                jumped_gap = False
                for t in range(180):
                    d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if wi == 3 and d_goal <= 2.2 and sj.fvel < 1.5 and not (sj.action & 0x00000800):
                        arrived = True
                        break
                    if wi < 3 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
                        wi += 1
                    tx, tz, _ = wps[wi]
                    btn = 0
                    if wi == 2 and not jumped_gap and sj.pos[0] > jump_x - 200.0 and sj.pos[0] < -4450.0:
                        # JUMP / LONG-JUMP OVER THE (-4800, 6400) GAP/LEDGE!
                        if jump_type == "longjump":
                            if not (sj.action & 0x00000800):
                                if not z_arm:
                                    btn = 0x2000; z_arm = True
                                else:
                                    btn = 0xA000; z_arm = False; jumped_gap = True
                        else:
                            if not (sj.action & 0x00000800):
                                btn = 0x8000; jumped_gap = True
                        mag = 80.0
                    elif wi == 2 and sj.action & 0x00000800:
                        btn = 0x8000 if jump_type == "jump" else 0
                        mag = 80.0
                    elif d_goal > 380.0:
                        # Fast dive-rollout on flat beach!
                        if sj.action == 0x00880456:
                            btn = 0x8000
                        elif not (sj.action & 0x00000800) and sj.fvel > 26.0 and wi != 1:
                            btn = 0x4000
                        elif sj.action == 0x00001325:
                            btn = 0x8000
                        mag = 80.0
                    elif d_goal > 65.0:
                        if sj.action == 0x00880456:
                            btn = 0x8000
                        mag = min(80.0, max(22.0, d_goal * 0.45))
                    else:
                        if sj.fvel > 4.0 and d_goal < 18.0:
                            p = GamePad(0, 0, 0)
                            gj.step_game(p); out.append(p); continue
                        mag = max(14.0, min(42.0, d_goal * 1.4))
                    p = sv75o.steer(sj, tx, tz, btn=btn, mag=mag)
                    gj.step_game(p); out.append(p)

                rel_arr = len(out) - len(sp)
                d_end = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                if arrived or d_end < 800.0:
                    print(f"[wp1={wp1} jx={jump_x} {jump_type}] arr={arrived} rel={rel_arr} d={d_end:.2f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} fyaw={sj.yaw}", flush=True)
                if arrived:
                    snap_arr = jp_core.dump_mutable(gen_jp, gj)
                    for settle in (0, 1, 2):
                        for pd_b in (None, (2.0, 0.6, 15.0), (3.5, 1.0, 25.0)):
                            jp_core.restore_mutable(gen_jp, gj, snap_arr)
                            jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                            cand = list(out)
                            for _ in range(settle):
                                p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                            ls_b = jp_core.LockstepSession(gu_198, 92858, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd_b)
                            while ls_b.u_idx <= 93180 and (len(cand) - len(sp)) < 620:
                                ls_b.step_once()
                                if sj.level == 6 and sj.area == 2:
                                    break
                            if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                dur = len(cand) - len(sp)
                                print(f"  *** V075 HIT!! wp1={wp1} jx={jump_x} {jump_type} s={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                if best is None or dur < best[0]:
                                    best = (dur, list(cand), f"wp1={wp1},jx={jump_x},{jump_type},s={settle},pd={pd_b}")
                            elif settle == 1 and pd_b is None:
                                print(f"    post-BLJ: L{sj.level}A{sj.area} stars={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) fv={sj.fvel:.0f}", flush=True)

    if best:
        dur, out, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> WINNER V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
