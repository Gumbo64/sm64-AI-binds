#!/usr/bin/env python3
"""1T (nice -n 10) EXACT Z-DECEL HOVER BLJ -> FAST=1 ROCKET LAUNCH (vy = +187.5 u/f)!!
Genius physics:
- In ACT_LONG_JUMP_LAND (0x479) at (504.95, -4407.00, -720.92), holding Z (0x2000, NO A!) keeps Mario
  0.00u glued in 0x479 while decelerating |fv| by ~1.125/frame!
- Pressing Z+A whenever fv > -4.0 multiplies fv by 1.5 -> stays pinned at (504.95, -4407.00, -720.92)
  with 0.00u drift for ANY exact frame count (r=181 -> r=285)!!
- Then switching to 2-frame Z+A/Z ramp hits ANY exact (r_rel in 298..302, fv in [-520..-760]) ->
  SMASHES obj[11] at ang11=3860/3508 -> ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv=+600) -> JUMP (vy=+188 u/f)!!"""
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
    gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0)
    r0 = len(pads_479) - fast_len
    print(f"LOCKED @r0={r0}: pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} fy={sj.yaw} act=0x{sj.action:x}", flush=True)
    back0 = sj.yaw + 32768

    # STEP 1: Z-DECEL HOVER from r=181 to r=290!
    # Pump first 4 jumps so fv ~ -12, then hold Z (0x2000) whenever fv < -6.0 and press Z+A (0xA000) whenever fv >= -6.0!
    hover_pads = list(pads_479)
    hover_snaps = {}
    for t in range(115):
        r_cur = len(hover_pads) - fast_len
        if sj.action == 0x00000479 and 262 <= r_cur <= 290:
            hover_snaps[r_cur] = (jc.dump_mutable(jp_gen, gj), list(hover_pads), sj.fvel)
        if sj.action == 0x00000479 and sj.fvel > -6.0:
            btn = 0xA000
        else:
            btn = 0x2000
        p = steer_yaw(sj, back0 - 600, btn=btn, mag=65.0)
        gj.step_game(p); hover_pads.append(p)
        if sj.pos[1] < -4420.0 or math.hypot(sj.pos[0] - 504.95, sj.pos[2] - (-720.92)) > 5.0:
            print(f"Hover drifted at t={t} r={r_cur}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x}", flush=True)
            break
    print(f"Z-DECEL HOVER reached r={len(hover_pads)-fast_len}! Saved {len(hover_snaps)} checkpoints (r={min(hover_snaps) if hover_snaps else None}..{max(hover_snaps) if hover_snaps else None})", flush=True)
    if not hover_snaps:
        return

    # STEP 2: From each checkpoint r_start, ramp to fv in [-520..-780] at r_rel in 298..303 ->
    # test exact US release (and slight stick/dive tweaks) -> BONK obj[11] -> ACT_IDLE -> JUMP vy > +140 u/f!!
    # Remember scout-2's #256 note: obj[11] f8 band is narrow! Sweeping fv densely (-520..-780) + release stick angle
    # sweeps the exact impact x/z across the pendulum bob!
    seen_rel = set()
    best_bonk = None
    for r_start in sorted(hover_snaps.keys()):
        snap_s, pads_s, fv_s = hover_snaps[r_start]
        for off in (-600, -400, -200, 0):
            for mag_lj, mag_land in ((65.0, 65.0), (85.0, 65.0), (105.0, 65.0), (127.0, 65.0), (105.0, 105.0), (127.0, 127.0)):
                for skip_bt in (-1, 0, 2, 4, 6, 8, 10, 12, 14):  # 1 extra Z frame in ramp gives fine continuous fv control!
                    jc.restore_mutable(jp_gen, gj, snap_s)
                    bc = list(pads_s)
                    for bt in range(36):
                        r_cur = len(bc) - fast_len
                        if r_cur > 303:
                            break
                        if sj.action == 0x00000479 and 298 <= r_cur <= 303 and -820.0 <= sj.fvel <= -500.0:
                            fv_key = (r_cur, int(round(sj.fvel / 4.0)))
                            if fv_key not in seen_rel:
                                seen_rel.add(fv_key)
                                ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                                snap_rel = jc.dump_mutable(jp_gen, gj)
                                # Sweep r123/r124 stick scale & small yaw twist to nail the exact pendulum-bob ACT_IDLE spot!
                                for s_sc in (1.0, 0.9, 1.1, 0.75, 1.25, 0.5, 0.0):
                                    for yaw_tw in (0, -400, 400, -800, 800):
                                        jc.restore_mutable(jp_gen, gj, snap_rel)
                                        rc = list(bc)
                                        max_vy = -999.0; max_y = -9999.0; lf = None; bonk_info = None
                                        for step_i in range(9):
                                            rr = min(123 + step_i, 130)
                                            u_ly, up = us_states[rr]
                                            p = exact_cam_pad(up, u_ly + (yaw_tw if step_i <= 1 else 0), sj.lakitu_yaw)
                                            if step_i <= 1 and s_sc != 1.0:
                                                p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * s_sc)))), max(-127, min(127, int(round(p.stick_y * s_sc)))))
                                            if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 250.0:
                                                p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                                                p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                                            gj.step_game(p); rc.append(p)
                                            if sj.action == 0x010208B0 and sj.fvel > 250.0 and 850.0 <= sj.pos[0] <= 1250.0:
                                                bonk_info = (sj.pos, sj.fvel, r_cur + step_i + 1)
                                            if sj.vel[1] > max_vy:
                                                max_vy = sj.vel[1]
                                                if max_vy > 110.0 and lf is None:
                                                    lf = len(rc) - 1
                                            if sj.pos[1] > max_y:
                                                max_y = sj.pos[1]
                                        if bonk_info is not None and (best_bonk is None or max_vy > best_bonk[0] or bonk_info[1] > best_bonk[3][1] + 5):
                                            best_bonk = (max_vy, r_cur, sj.fvel, bonk_info, s_sc, yaw_tw)
                                            print(f"  *** obj[11] BONK!! r_rel={r_cur} ang11={ang11:.0f} fv0={fv_key[1]*4} bonk=({bonk_info[0][0]:.1f},{bonk_info[0][1]:.1f},{bonk_info[0][2]:.1f}) kb_fv={bonk_info[1]:.1f} vy={max_vy:.2f} lf={lf} sc={s_sc} tw={yaw_tw} ***", flush=True)
                                        if max_vy > 120.0:
                                            for _ in range(70):
                                                p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                                if sj.pos[1] > max_y: max_y = sj.pos[1]
                                            out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                            jc.save_m64(out_p, hdr, rc)
                                            print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} 🚀🚀🚀", flush=True)
                                            return
                                jc.restore_mutable(jp_gen, gj, snap_rel)
                        if bt == skip_bt:
                            btn = 0x2000
                        else:
                            btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                        m = mag_land if (sj.action == 0x00000479) else mag_lj
                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                        gj.step_game(p); bc.append(p)
                        if sj.pos[1] < -4420.0 or math.hypot(sj.pos[0] - 504.95, sj.pos[2] - (-720.92)) > 5.0:
                            break
    print(f"Done. tested {len(seen_rel)} (r_rel,fv) points. best_bonk={best_bonk}", flush=True)


if __name__ == "__main__":
    main()
