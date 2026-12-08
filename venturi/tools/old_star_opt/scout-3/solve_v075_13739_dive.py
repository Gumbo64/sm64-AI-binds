#!/usr/bin/env python3
"""CRUSH V075 THI:S2 FROM +80f -> ~+18f..+25f USING node=13739's fv=48.1 PENINSULA STATE!!
node=13739 dodged Goomba slot 63 with ZERO wait (w=0) and reached the peninsula (-4259,-2991,6176) at rel=185 with fv=48.1!
Instead of node=13739's ACT_LONG_JUMP (which slides in 0x479), we do US's exact JUMP (A) + DIVE (B) from
rel=170..184 (fv=48!) -> lands in ACT_DIVE_SLIDE right on (-2841.37,-3157.77,5452.56) -> 1-FRAME STOP (0x0c000232, fv=0!)
-> verbatim Slope BLJ (u=92858..93180) -> THI:S2 (78★, 0x02) -> L6A2!!"""
from __future__ import annotations

import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_ocean_blj as sv75o
import solve_v075_bank_and_opt as sv75b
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
    _, mp = jp_core.load_m64("/tmp/v075_13739.m64")

    gu_198 = gen_us.create_game()
    for i in range(92858):
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)
    snaps = {}
    for i, p in enumerate(mp[len(sp):]):
        gj.step_game(p)
        r = i + 1
        if 172 <= r <= 185:
            print(f"13739 rel={r} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act=0x{sj.action:x}", flush=True)
            snaps[r] = (list(mp[:len(sp) + r]), jp_core.dump_mutable(gen_jp, gj))

    best = None
    # Sweep launching Jump+Dive from any ground/peninsula frame rel=174..184!
    for cut_r in range(174, 185):
        pref, sn = snaps[cut_r]
        for dive_gap in (1, 2, 3, 5, 7):
            for az in (5380.0, 5420.0, 5452.6):
                jp_core.restore_mutable(gen_jp, gj, sn)
                out = list(pref)
                # If currently airborne, wait to land or press B directly!
                jumped = (sj.action & 0x00000800) != 0
                dived = False
                landed = False
                arrived = False
                jump_t = 0
                land_info = None
                for t in range(85):
                    if sj.action & 0x00002000:
                        break
                    dg = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if landed and dg <= 2.2 and sj.fvel < 1.5 and not (sj.action & 0x00000800) and sj.action != 0x00880456:
                        arrived = True
                        break
                    if not jumped:
                        if not (sj.action & 0x00000800):
                            btn = 0x8000
                            jumped = True
                            jump_t = t
                        else:
                            btn = 0
                        p = sv75o.steer(sj, tx_idle, az, btn=btn, mag=80.0)
                    elif not dived:
                        if t >= jump_t + dive_gap:
                            p = sv75o.steer(sj, tx_idle, az, btn=0x4000, mag=80.0)  # B -> ACT_DIVE!
                            dived = True
                        else:
                            p = sv75o.steer(sj, tx_idle, az, btn=0x8000, mag=80.0)
                    elif not landed:
                        if sj.action == 0x00880456:  # ACT_DIVE_SLIDE!
                            landed = True
                            land_info = (len(out) - len(sp), round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1))
                            # US rel=195 trick: press A + pull backstick -> INSTANT 0x0c000232 fv=0 STOP!!
                            p = sv75o.steer(sj, tx_idle - 400.0, tz_idle - 400.0, btn=0x8000, mag=80.0)
                        elif not (sj.action & 0x00000800):
                            landed = True
                            land_info = (len(out) - len(sp), round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1))
                            p = GamePad(0, 0, 0)
                        else:
                            p = sv75o.steer(sj, tx_idle, az, btn=0, mag=80.0)
                    else:
                        if sj.action in (0x00880456, 0x0c000232):
                            p = GamePad(0, 0, 0)
                        elif sj.action & 0x00000800:
                            p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=40.0 if dg > 18.0 else 0.0)
                        elif dg <= 2.0 or (sj.fvel > 4.0 and dg < 16.0):
                            p = GamePad(0, 0, 0)
                        else:
                            p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=min(80.0, max(12.0, dg * 1.1)))
                    gj.step_game(p); out.append(p)

                if arrived:
                    rel_arr = len(out) - len(sp)
                    print(f"[ARRIVED!! cut={cut_r} dg={dive_gap} az={az:.0f}] land={land_info} arr_rel={rel_arr} (+{rel_arr-198}f) pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x}", flush=True)
                    snap_arr = jp_core.dump_mutable(gen_jp, gj)
                    for settle in (0, 1, 2):
                        jp_core.restore_mutable(gen_jp, gj, snap_arr)
                        jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                        cand = list(out)
                        for _ in range(settle):
                            p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                        for u_i in range(92858, 93181):
                            up = us_pads[u_i]
                            jp = sv75b.exact_cam_pad(up, su_198.lakitu_yaw, sj.lakitu_yaw) if u_i < 92660 + 280 else up
                            gu_198.step_game(up); gj.step_game(jp); cand.append(jp)
                            if sj.level == 6 and sj.area == 2: break
                        if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                            dur = len(cand) - len(sp)
                            print(f"  *** CRUSHED V075!! cut={cut_r} dg={dive_gap} az={az:.0f} set={settle}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                            if best is None or dur < best[0]:
                                best = (dur, list(cand), f"cut={cut_r},dg={dive_gap},az={az:.0f},set={settle}")
                            break
                elif land_info is not None and az == 5420.0 and dive_gap in (2, 5):
                    print(f"  [land cut={cut_r} dg={dive_gap}] land={land_info} end=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}", flush=True)

    if best:
        dur, cand, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, cand)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
        print(f"\n>>> NEW CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
