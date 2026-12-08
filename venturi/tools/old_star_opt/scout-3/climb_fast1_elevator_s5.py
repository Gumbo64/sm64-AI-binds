#!/usr/bin/env python3
"""1T (nice -n 10) PUSH THE FAST=1 PING-PONG ROCKET ELEVATOR ALL THE WAY TO y = +2,500+ (LEVEL WITH S5!)
AND ALSO SAVE CLEAN HIGH-ALTITUDE SEEDS FOR BOTH V104 (S2 @ y=+300) AND V105 (S5 @ y=+2400)!!"""
from __future__ import annotations

import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/ttc_rocket_fast1")


def steer_yaw(sj, target_fyaw, btn=0, mag=127.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    hdr, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146509):
        gj.step_game(r_pads[f])
    out = list(r_pads[:146509])
    p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)

    # Climb cleanly to wk=7 (f=146609, y=+471.5, pos=(1200.0, 471.5, -1671.3), fv=288.8)!
    prev_a = False; wkc = 0
    for step in range(120):
        if sj.action == 0x000008A7:
            if wkc == 7:
                break
            if prev_a:
                p = GamePad(0, 0, 0); prev_a = False
            else:
                p = GamePad(0x8000, 0, 0); prev_a = True; wkc += 1
        elif sj.action == 0x03000886:
            vy_rel = 10.0 if wkc < 5 else 20.0
            p = steer_yaw(sj, sj.yaw, btn=0x8000 if sj.vel[1] > vy_rel else 0, mag=127.0)
            prev_a = (sj.vel[1] > vy_rel)
        else:
            p = GamePad(0, 0, 0); prev_a = False
        gj.step_game(p); out.append(p)

    print(f"AT wk=7 f={len(out)}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} fy={sj.yaw} act=0x{sj.action:08x}", flush=True)
    # Save S2 high-altitude seed right at f=146609 (y=+471.5, +171u above S2!)
    s2_seed = os.path.join(OUT_DIR, "fast1_s2_seed_wk7.m64")
    jc.save_m64(s2_seed, hdr, out)
    print(f"Saved S2 seed: {s2_seed} (len={len(out)}, y={sj.pos[1]:.1f})", flush=True)

    # Now beam-search the ping-pong elevator from wk=7 (y=+471.5) ALL THE WAY UP TO y >= +2,500 (level with S5 @ (-1050, 2400, -790)!)
    # At each wall-kick flight, vary air-steer offset (-12000..+12000) & A-release vy threshold (8..32) to dodge obstacles
    # and hit clean walls -> climb +450u per wall-kick straight past y = +2,500!!
    snap_wk7 = jc.dump_mutable(jp_gen, gj)
    beam = [(sj.pos[1], snap_wk7, list(out), False, 7)]  # (y, snap, pads, prev_a, wkc)
    best_y = (sj.pos[1], None, None)

    for leg in range(8):  # up to 8 more wall-kicks (+3,500u)!
        nxt = []
        seen = set()
        for y0, sn, ps, pa, wkc in beam:
            for steer_off in (0, 6000, -6000, 12000, -12000, 16384, -16384, 32768):
                for vy_rel in (12.0, 20.0, 28.0, 38.0, 48.0, 56.0):
                    jc.restore_mutable(jp_gen, gj, sn)
                    c = list(ps)
                    cur_pa = pa
                    # Wall-kick off current 0x8a7!
                    if sj.action == 0x000008A7:
                        if cur_pa:
                            p = GamePad(0, 0, 0); gj.step_game(p); c.append(p); cur_pa = False
                        p = GamePad(0x8000, 0, 0); gj.step_game(p); c.append(p); cur_pa = True
                    # Fly until next 0x8a7 (or grounded landing with high fv, or S5 grab!)
                    for t in range(22):
                        if sj.stars > 95 and (sj.course_stars[13] & 0x10):
                            print(f"⭐⭐⭐ DIRECT S5 GRAB AT f={len(c)}!! ⭐⭐⭐", flush=True)
                            jc.save_m64(os.path.join(OUT_DIR, "fast1_s5_direct_grab.m64"), hdr, c)
                            return
                        if sj.action == 0x000008A7:
                            if sj.pos[1] > best_y[0]:
                                best_y = (sj.pos[1], jc.dump_mutable(jp_gen, gj), list(c))
                            key = (int(sj.pos[0]//150), int(sj.pos[1]//120), int(sj.pos[2]//150), int(sj.yaw//4096))
                            if key not in seen and sj.fvel > 150.0:
                                seen.add(key)
                                nxt.append((sj.pos[1] + 0.5 * sj.fvel, jc.dump_mutable(jp_gen, gj), list(c), cur_pa, wkc + 1))
                            break
                        if sj.action in (0x04000470, 0x04000471, 0x04000472) and sj.fvel > 120.0:
                            # Bonus double-jump!
                            p = steer_yaw(sj, sj.yaw + steer_off, btn=0x8000, mag=127.0); cur_pa = True
                        elif sj.action in (0x03000886, 0x03000880, 0x03000881, 0x03000882):
                            hold_a = (sj.vel[1] > vy_rel)
                            p = steer_yaw(sj, sj.yaw + steer_off, btn=0x8000 if hold_a else 0, mag=127.0)
                            cur_pa = hold_a
                        else:
                            if sj.pos[1] > best_y[0]:
                                best_y = (sj.pos[1], jc.dump_mutable(jp_gen, gj), list(c))
                            break
                        gj.step_game(p); c.append(p)
        nxt.sort(key=lambda x: x[0], reverse=True)
        beam = nxt[:14]
        if beam:
            jc.restore_mutable(jp_gen, gj, beam[0][1])
            print(f"  leg={leg+1} (wk={beam[0][4]}): n={len(beam)} top_y={sj.pos[1]:.1f} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} f={len(beam[0][2])}", flush=True)
            if sj.pos[1] >= 2450.0:
                s5_seed = os.path.join(OUT_DIR, "fast1_s5_seed_y2450.m64")
                jc.save_m64(s5_seed, hdr, beam[0][2])
                print(f"\n🚀🚀🚀 REACHED S5 ALTITUDE!! Saved {s5_seed} (len={len(beam[0][2])}, y={sj.pos[1]:.1f}, rel={len(beam[0][2])-146239}) 🚀🚀🚀", flush=True)
                return
        else:
            break
    if best_y[2] is not None:
        s5_seed = os.path.join(OUT_DIR, "fast1_s5_seed_best.m64")
        jc.save_m64(s5_seed, hdr, best_y[2])
        print(f"Saved highest reached seed: {s5_seed} (len={len(best_y[2])}, y={best_y[0]:.1f})", flush=True)


if __name__ == "__main__":
    main()
