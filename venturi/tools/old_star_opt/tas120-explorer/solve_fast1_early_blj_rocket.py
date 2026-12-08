#!/usr/bin/env python3
"""PATH B (#297): Build an EARLIEST-CYCLE FAST=1 (20/20 RNG+GT-free!) bottom-stair BLJ ->
giant pendulum mega-rocket (vy ~ +187.5, fv ~ +478.5, exact 7310M physics!) hitting:
  - Cycle 1: rel ~ 110 (pend_ang = +3860.0 -> 15f FASTER than US 7310M's rel=125!!)
  - Cycle 2: rel ~ 178 (pend_ang = +3860.0 -> 37f faster than our old rel=215 + vy=+187.5 vs +132.4!)
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
LAUNCH_M64 = os.path.join(OUT_DIR, "_fast1_rocket_launch.m64")
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def stick_for_yaw(target_yaw, cam_yaw, mag=127):
    diff = (target_yaw - cam_yaw) * (math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff)))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, jp_pads = jc.load_m64(LAUNCH_M64)
    _, us_pads = jc.load_m64(US_M64)

    # Find exact first frame inside L14A1!
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    l14_f = None
    for i, p in enumerate(jp_pads[:146290]):
        g.step_game(p)
        if l14_f is None and s.level == 14 and s.area == 1:
            l14_f = i + 1
            break
    base_pads = list(jp_pads[:l14_f])
    spd = ctypes.c_int16.from_address(s.base + jc.JP["gTTCSpeedSetting"]).value
    print(f"Exact L14A1 entry @ f={l14_f} (visit={l14_f-145950}f): spd={spd} pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)

    # Advance entry drop freeze (until act==0xc400201 IDLE!)
    pre = []
    for k in range(45):
        p = us_pads[120349 + k]
        g.step_game(p); pre.append(p)
        if s.action == 0x0C400201:
            break
    print(f"Control @ rel={len(pre)} (f={l14_f+len(pre)}): pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)
    sn_ctrl = jc.dump_mutable(jp_gen, g)

    # Step 1: Beam-search from spawn (1384.7, -4822.0, -514.6) to EXACT BLJ corner (504.9, -4407.0, -721.0)!
    # Use 7310M's intermediate waypoint (955, -4523, -736) -> (705, -4477, -900) -> (505, -4407, -721)!
    tx, ty, tz = 504.9, -4407.0, -721.0
    beam = [(9999.0, sn_ctrl, [], tuple(round(v, 1) for v in s.pos))]
    arrivals = []  # collect fastest arrival AND arrivals up to rel=125!
    for step in range(28):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            rads = [ang0, ang0 + 0.35, ang0 - 0.35, ang0 + 0.75, ang0 - 0.75, ang0 + 1.25, ang0 - 1.25]
            for rad in rads:
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and (s.action & 0x800) != 0 and math.hypot(s.pos[0] - tx, s.pos[2] - tz) > 180:
                        continue
                    chunk = []; ok = True
                    for j in range(4):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                            p = steer(s, ax, az, b, 127)
                        elif btn0 == 0x2000:
                            p = GamePad(0x2000 if j < 2 else 0, 0, 0)
                        elif btn0 == 0x8000:
                            p = steer(s, ax, az, 0x8000 if j < 3 else 0, 127)
                        else:
                            p = steer(s, ax, az, btn0 if j < 2 else 0, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5100 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        d_xy = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
                        if d_xy < 35.0 and abs(s.pos[1] - ty) < 8.0 and (s.action & 0x800) == 0 and abs(s.fvel) < 25.0:
                            rel_now = len(pre) + len(ps_b) + len(chunk)
                            arrivals.append((rel_now, d_xy, tuple(round(v, 1) for v in s.pos), s.yaw, s.fvel, ps_b + chunk, jc.dump_mutable(jp_gen, g)))
                            break
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.6) ** 2 + (s.pos[2] - tz) ** 2)
                    key = (int(s.pos[0] // 85), int(s.pos[1] // 85), int(s.pos[2] // 85))
                    if key not in nxt or d3 < nxt[key][0]:
                        nxt[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
        if arrivals:
            arrivals.sort(key=lambda x: (x[0], x[1]))
            print(f"  step={step+1:2d}: FOUND {len(arrivals)} corner arrivals! fastest rel={arrivals[0][0]} d={arrivals[0][1]:.1f} pos={arrivals[0][2]} fv={arrivals[0][4]:.1f}", flush=True)
            if len(arrivals) >= 6 or step >= 20:
                break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:48]
        if (step + 1) % 6 == 0 and beam:
            print(f"  step={step+1:2d} (rel={len(pre)+(step+1)*4:3d}): best d3={beam[0][0]:6.1f} pos={beam[0][3]}", flush=True)

    assert arrivals, "Did not reach BLJ corner (504.9, -4407.0, -721.0)!"
    arr0 = arrivals[0]
    rel_arr = arr0[0]
    print(f"\n>>> FASTEST BLJ CORNER ARRIVAL: rel={rel_arr} pos={arr0[2]} yaw={arr0[3]} fv={arr0[4]:.1f} (dt={time.time()-t0:.1f}s) <<<", flush=True)

    # Step 2: Settle Mario dead-center into the corner (504.9, -4407.0, -721.0) facing yaw=-8218 (NW, back to pendulum!),
    # then sweep (wait_frames, n_blj_cycles, yaw_offset, release_mode) to BONK the giant pendulum at rel=110 OR rel=178!
    best_launch = None
    for arr in arrivals[:3]:
        rel_a, _, _, _, _, ps_a, sn_a = arr
        jc.restore_mutable(jp_gen, g, sn_a); s.refresh_base()
        # Walk gently NW into the corner (504.9, -4407.0, -721.0) for 2..12f to align yaw ~ -8218 and wedge into corner!
        for settle in range(2, 16, 2):
            jc.restore_mutable(jp_gen, g, sn_a); s.refresh_base()
            ps_set = []
            for k in range(settle):
                sx, sy = stick_for_yaw(-8218, s.lakitu_yaw, 45 if k < settle - 2 else 0)
                p = GamePad(0x2000 if k == settle - 1 else 0, sx, sy)
                g.step_game(p); ps_set.append(p)
            if abs(s.pos[1] - ty) > 10.0 or math.hypot(s.pos[0] - tx, s.pos[2] - tz) > 40.0:
                continue
            sn_set = jc.dump_mutable(jp_gen, g)
            rel_set = rel_a + settle

            # Sweep wait (holding Z crouch) + BLJ cycles to hit BOTH rel=110 (if rel_set<=95) AND rel=178!
            max_wait = max(1, 160 - rel_set)
            for wait in range(0, min(max_wait, 75), 1):
                # Only test waits whose launch rel lands near 110 (104..116) or 178 (170..186) or 128 (122..134) or 160 (154..166)!
                target_rels = [r for r in (110, 128, 160, 178) if 14 <= (r - (rel_set + wait)) <= 34]
                if not target_rels:
                    continue
                jc.restore_mutable(jp_gen, g, sn_set); s.refresh_base()
                ps_w = []
                for _ in range(wait):
                    p = GamePad(0x2000, 0, 0); g.step_game(p); ps_w.append(p)
                if abs(s.pos[1] - ty) > 10.0:
                    continue
                sn_w = jc.dump_mutable(jp_gen, g)
                for tr in target_rels:
                    # Run BLJ until rel = tr - 3, then test US 7310M's exact dive/release!
                    n_blj = (tr - 3) - (rel_set + wait)
                    if n_blj < 12:
                        continue
                    for yaw_tgt in (-8218, -8192, -8300, -8050):
                        jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base()
                        ps_b = []
                        ok_b = True
                        for k in range(n_blj):
                            # Exact 7310M BLJ: alternate Z+A (even) and Z (odd), stick pointing forward (yaw_tgt) to hold in corner,
                            # wait: on k==0 start longjump with slight backward or forward stick so fv goes negative!
                            sx, sy = stick_for_yaw(yaw_tgt, s.lakitu_yaw, 127)
                            if k == 0:
                                # Backflip/longjump backwards into corner: hold stick toward corner (-8218) + Z+A
                                p = GamePad(0xA000, sx, sy)
                            elif k % 2 == 1:
                                p = GamePad(0x2000, -sx, -sy)
                            else:
                                p = GamePad(0xA000, -sx, -sy)
                            g.step_game(p); ps_b.append(p)
                            if s.pos[1] < -4500.0:
                                ok_b = False; break
                        if not ok_b or s.fvel > -180.0:
                            continue
                        fv_peak = s.fvel
                        # Release: 1f Z+A, 1f Z (slide back out), 1f Z+B (dive into pendulum!), 1f Z (bonk!), 1f Z (land!), 1f A (MEGA JUMP!)
                        sn_rel = jc.dump_mutable(jp_gen, g)
                        for extra_z in (0, 1, 2):
                            for dive_b in (0x6000, 0x2000, 0x0000):
                                jc.restore_mutable(jp_gen, g, sn_rel); s.refresh_base()
                                ps_r = []
                                max_vy = -999.0; peak_fv = 0.0; bonked = False; launch_rel = 0
                                for rk in range(10):
                                    if rk < extra_z:
                                        p = GamePad(0x2000, 0, 0)
                                    elif rk == extra_z:
                                        p = GamePad(dive_b, 0, 0)
                                    elif s.fvel > 100.0 and (s.action & 0x800) == 0:
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0x2000 if rk < extra_z + 3 else 0x8000, 0, 0)
                                    g.step_game(p); ps_r.append(p)
                                    if s.fvel > 120.0: bonked = True; peak_fv = max(peak_fv, s.fvel)
                                    if s.vel[1] > max_vy:
                                        max_vy = s.vel[1]; launch_rel = len(pre) + len(ps_a) + len(ps_set) + len(ps_w) + len(ps_b) + len(ps_r)
                                if max_vy > 90.0:
                                    cand = (launch_rel, -max_vy, max_vy, peak_fv, fv_peak, tr, ps_a + ps_set + ps_w + ps_b + ps_r)
                                    if best_launch is None or (cand[0] < best_launch[0] - 10 and cand[2] >= 120.0) or (abs(cand[0] - best_launch[0]) <= 15 and cand[2] > best_launch[2]):
                                        best_launch = cand
                                        print(f"  *** HIT MEGA-ROCKET!! launch_rel={launch_rel} (tr={tr}) vy=+{max_vy:.1f} fv_bonk=+{peak_fv:.1f} blj_fv={fv_peak:.1f} ***", flush=True)

    if best_launch:
        launch_rel, _, max_vy, peak_fv, fv_peak, tr, ps_full = best_launch
        out_pads = base_pads + pre + ps_full
        out_m64 = os.path.join(OUT_DIR, "_fast1_early_mega_rocket.m64")
        jc.save_m64(out_m64, hdr_jp, out_pads)
        print(f"\n>>> BOOOOOOM!! SAVED {out_m64}: launch_rel={launch_rel} (len={len(out_pads)}, visit={len(out_pads)-145950}f!!) vy=+{max_vy:.1f} fv=+{peak_fv:.1f} (dt={time.time()-t0:.1f}s) <<<", flush=True)
    else:
        print(f"\nNo mega-rocket hit yet (arr_rel={rel_arr}, dt={time.time()-t0:.1f}s). Checking BLJ speed build...", flush=True)


if __name__ == "__main__":
    main()
