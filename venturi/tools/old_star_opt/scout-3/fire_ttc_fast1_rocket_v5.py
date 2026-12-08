#!/usr/bin/env python3
"""1T (nice -n 10) EXACT FAST=1 ROCKET LAUNCH AT r_bonk = 204..206 (obj[11] ang=4498..3860)!!
In task-2072, releasing at r=208 with fv=-633.76 hit EXACT (1051.06,-4407.00,-1252.94) at r=210 (just 5f late for obj[11]!).
Now shift arrival 3..6 frames earlier via:
  (A) Bigger initial negative fv0 at r0=181..182 (earlier air pull k_br=4..10 -> fv0=-3..-12 -> reaches fv=-630 at r=202..204!)
  (B) Earlier w = 59..64 (or w=65+91=156 next cycle as fallback -> hits r_bonk=301!)
The instant Mario hits obj[11] at (1049,-4411,-1248) -> ACT_IDLE (fv=+598) -> JUMP vy=+187.5 u/f,
save TTC_rocket_launch_only.m64 AND test V104 (S2), V105 (S5), and V103 (S1) immediately!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, steer_yaw, build_corner_lock, OUT_DIR, SEED_M64
from sm64_binds import SM64GameGenerator, GamePad


def try_exact_us_release(jp_gen, gj, sj, bc, us_states):
    """Exact US r=123..128 release -> check for (1049,-4411,-1248) obj[11] bonk -> ACT_IDLE -> JUMP vy>+120!"""
    snap_r = jc.dump_mutable(jp_gen, gj)
    # Test 0..2f slight stick scale on r=123/124 + auto-A on ACT_IDLE!
    for sc in (1.0, 0.9, 1.1, 0.0):
        jc.restore_mutable(jp_gen, gj, snap_r)
        rc = list(bc)
        max_vy = -999.0; max_y = -9999.0; lf = None; kb_fv = 0.0; kb_pos = None
        for step_i in range(9):
            rr = min(123 + step_i, 130)
            u_ly, up = us_states[rr]
            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            if step_i in (0, 1) and sc != 1.0:
                p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))), max(-127, min(127, int(round(p.stick_y * sc)))))
            if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 250.0:
                u_ly7, up7 = us_states[127]
                p7 = exact_cam_pad(up7, u_ly7, sj.lakitu_yaw)
                p = GamePad(0x8000, p7.stick_x, p7.stick_y)
            gj.step_game(p); rc.append(p)
            if sj.action == 0x010208B0 and sj.fvel > 250.0 and 850.0 <= sj.pos[0] <= 1250.0:
                kb_fv = sj.fvel; kb_pos = sj.pos
            if sj.vel[1] > max_vy:
                max_vy = sj.vel[1]
                if max_vy > 110.0 and lf is None:
                    lf = len(rc) - 1
            if sj.pos[1] > max_y:
                max_y = sj.pos[1]
        if max_vy > 110.0:
            for _ in range(70):
                p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                if sj.pos[1] > max_y: max_y = sj.pos[1]
            return ("ROCKET", max_vy, max_y, lf, kb_fv, kb_pos, sc, rc)
        if kb_pos is not None:
            return ("BONK_OBJ11", max_vy, max_y, lf, kb_fv, kb_pos, sc, rc)
    jc.restore_mutable(jp_gen, gj, snap_r)
    return None


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, fast_pads = jc.load_m64(SEED_M64)
    fast_len = len(fast_pads)

    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.lakitu_yaw, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260

    # First: TEST DIRECTLY! Starting from our EXACT r181_y275 seed, what if we simply do 1-2 extra BLJ-pump frames
    # OR change k_br/b_mag/wait_f/turn_f to arrive at (504.95,-720.92) at r0=176..180 OR with fv0=-3..-12?!
    # AND ALSO test w=65+91=156 (next obj11 cycle, where r_rel=299 arrives at r=301 -> obj11=4190 EXACTLY!!)!
    candidates = []
    # (A) Earlier r0 / faster fv0 at w=65:
    for w in (65, 64, 63, 62, 61, 60, 156, 155, 157, 158, 159, 160, 161):
        for wait_f, yoff, tmag, turn_f, k_br, byo, bm in [
            (4, 275, 38.0, 8, 9, -400, 105.0),
            (5, 300, 38.0, 7, 10, -400, 105.0),
            (4, 300, 38.0, 8, 9, -400, 105.0),
            (3, 275, 42.0, 7, 8, -400, 105.0),
            (3, 300, 40.0, 7, 9, -400, 105.0),
            (4, 275, 38.0, 7, 8, -400, 120.0),
            (4, 275, 40.0, 7, 9, -400, 120.0),
            (4, 275, 38.0, 8, 7, -400, 120.0),
            (4, 300, 38.0, 7, 8, -400, 115.0),
        ]:
            candidates.append((w, wait_f, yoff, tmag, turn_f, k_br, byo, bm))

    for cfg in candidates:
        w, wait_f, yoff, tmag, turn_f, k_br, byo, bm = cfg
        gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=w, wait_f=wait_f, yoff=yoff, tmag=tmag, turn_f=turn_f, k_br=k_br, b_yaw_off=byo, b_mag=bm)
        d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
        if sj.action != 0x00000479 or d_c > 2.0:
            continue
        r0 = len(pads_479) - fast_len
        print(f"LOCKED cfg={cfg[:5]}: r0={r0} d_c={d_c:.2f} fv0={sj.fvel:.2f} fy={sj.yaw}", flush=True)
        snap_479 = jc.dump_mutable(jp_gen, gj)
        back0 = sj.yaw + 32768

        for off in (-200, -400, -600, 0):
            for mag_lj, mag_land in ((127.0, 65.0), (127.0, 127.0), (127.0, 95.0), (105.0, 80.0), (85.0, 65.0), (65.0, 65.0)):
                jc.restore_mutable(jp_gen, gj, snap_479)
                bc = list(pads_479)
                for bt in range(32):
                    r_cur = len(bc) - fast_len
                    # Check release when fv in [-720, -540] AND obj[11] is approaching 4190 in 2 frames!
                    if sj.action == 0x00000479 and -720.0 <= sj.fvel <= -540.0:
                        ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                        if 3500.0 <= ang11 <= 5400.0 and vel11 < -150.0:
                            res = try_exact_us_release(jp_gen, gj, sj, bc, us_states)
                            if res is not None:
                                tag, max_vy, max_y, lf, kb_fv, kb_pos, sc, rc = res
                                print(f"  *** {tag}!! cfg={cfg[:4]} off={off} m=({mag_lj},{mag_land}) r={r_cur} fv={sj.fvel:.1f} ang11={ang11:.0f} kb_fv={kb_fv:.1f} kb_pos={kb_pos} vy={max_vy:.2f} y={max_y:.1f} lf={lf} ***", flush=True)
                                if tag == "ROCKET":
                                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                    jc.save_m64(out_p, hdr, rc)
                                    print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                    return
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    m = mag_land if (sj.action == 0x00000479) else mag_lj
                    p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                    gj.step_game(p); bc.append(p)
                    if sj.pos[1] < -4420.0:
                        break
    print("Done.")


if __name__ == "__main__":
    main()
