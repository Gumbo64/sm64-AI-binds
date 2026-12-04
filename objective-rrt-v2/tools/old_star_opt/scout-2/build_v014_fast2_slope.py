#!/usr/bin/env python3
"""Optimize V014 Stage 2 (post16 -> steep-slope S4 mega-jump -> L6A1):
Eliminate the z=1074 wall bonk at k=43 by steering straight through (2020, 1020) onto the slope at fv=35..48!
"""
import math, os, sys, time
ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT  = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

S4_X, S4_Y, S4_Z = 4552.9, 256.0, 2457.2

def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx*dx + dz*dz < 1e-9: return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx/m*mag)))), max(-128, min(127, int(round(sy/m*mag))))

def main():
    t0 = time.time()
    hdr, post16 = jc.load_m64(os.path.join(WORK, "seed_v014_fast2_post16.m64"))
    _, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in post16: jg.step_game(p)
    sn_post = jc.dump_mutable(jp_gen, jg)

    # Solid wall is z < 1074 at x=1957..2000! Aim SOUTH of z=1074 (exit_z=1095..1220) to fly cleanly around corner onto steep slope!
    slope_entries = []
    for k_lj in range(5, 9):
        for launch_z in range(1245, 1275, 5):
            for steer_z in (1450.0, 1550.0, 1650.0, 1800.0):
                for exit_z in (1095.0, 1130.0, 1170.0, 1230.0):
                    for land_z_switch in (1850.0, 1950.0, 2050.0):
                        jc.restore_mutable(jp_gen, jg, sn_post)
                        tail = []
                        entered = False
                        for k in range(56):
                            x, y, z = sj.pos
                            if sj.action in (0x00840452, 0x00840453) and x > 2050.0 and 1800.0 < y < 2520.0:
                                entered = True; break
                            if y < 1800: break
                            if k <= k_lj + 2:
                                tx, tz = 1480.0, float(launch_z)
                            elif x < land_z_switch:
                                tx, tz = 2400.0, steer_z
                            else:
                                tx, tz = 2400.0, exit_z
                            sx, sy = steer(sj, tx, tz)
                            btn = 0
                            if k == k_lj: btn = 0x2000
                            elif k == k_lj + 1: btn = 0xA000
                            elif k == k_lj + 2: btn = 0x8000
                            p = GamePad(btn, sx, sy)
                            jg.step_game(p); tail.append(p)
                        if entered:
                            fv = math.hypot(sj.vel[0], sj.vel[2])
                            slope_entries.append((len(tail) - fv / 6.0, len(tail), fv, (k_lj, launch_z, steer_z, exit_z, land_z_switch), list(tail), jc.dump_mutable(jp_gen, jg), sj.pos, sj.yaw))

    slope_entries.sort(key=lambda x: x[0])
    seen = set(); top_ent = []
    for e in slope_entries:
        key = (e[1], int(e[2]//4), int(e[6][2]//15))
        if key not in seen:
            seen.add(key); top_ent.append(e)
    print(f"Found {len(slope_entries)} ({len(top_ent)} unique) FAST steep-slope entries! Top 12:", flush=True)
    for e in top_ent[:12]:
        print(f"  eff={e[0]:4.1f} k={e[1]:2d} fv={e[2]:4.1f} cfg={e[3]} pos={tuple(round(v,1) for v in e[6])} yaw={e[7]}", flush=True)

    # Sweep slide duration + jump + mid-air steering into S4 -> L6A1!
    best_s4 = None
    best_dist = 9999.0
    for _, k_ent, fv_ent, cfg, tail_a, sn_a, _, _ in top_ent[:16]:
        for slide_z in (1100.0, 1500.0, 2100.0, 2800.0, 3500.0):
            for n_slide in range(9, 18):
                for air_z in (2100.0, 2457.2, 2850.0, 3300.0):
                    for hold_a in (1, 3):
                        jc.restore_mutable(jp_gen, jg, sn_a)
                        tail = list(tail_a)
                        ok_slide = True
                        for k in range(n_slide):
                            if sj.action not in (0x00840452, 0x00840453):
                                ok_slide = False; break
                            sx, sy = steer(sj, 4552.9, slide_z)
                            p = GamePad(0, sx, sy)
                            jg.step_game(p); tail.append(p)
                        if not ok_slide: continue
                        min_d = 9999.0; hit_s4 = False
                        for k in range(48):
                            if sj.stars >= 17:
                                hit_s4 = True; break
                            d3 = math.sqrt((sj.pos[0]-S4_X)**2 + (sj.pos[1]-S4_Y)**2 + (sj.pos[2]-S4_Z)**2)
                            if d3 < min_d: min_d = d3
                            if sj.pos[1] < 180.0: break
                            dh = math.hypot(sj.pos[0]-S4_X, sj.pos[2]-S4_Z)
                            sx, sy = steer(sj, S4_X, air_z if dh > 450 else S4_Z)
                            btn = 0x8000 if k < hold_a else 0
                            p = GamePad(btn, sx, sy)
                            jg.step_game(p); tail.append(p)
                        if min_d < best_dist: best_dist = min_d
                        if hit_s4:
                            for k in range(180):
                                if sj.level == 6 and sj.area == 1: break
                                p = GamePad(0x8000 if (sj.time_stop != 0 and k % 2 == 0) else 0, 0, 0)
                                jg.step_game(p); tail.append(p)
                            if sj.level == 6 and sj.area == 1:
                                tot_len = len(post16) + len(tail)
                                if best_s4 is None or tot_len < best_s4[0]:
                                    best_s4 = (tot_len, len(tail), k_ent, fv_ent, n_slide, cfg, list(tail))
                                    dur = tot_len - len(v13)
                                    print(f"  *** HIT S4 -> L6A1!! len={tot_len} dur={dur}f ({dur-1835:+d}f vs US, saved {2066-dur:+d}f vs fast14!) | post16+{len(tail)}f (ent={k_ent} fv={fv_ent:.1f} slide={n_slide})", flush=True)

    print(f"Closest 3D miss to S4: {best_dist:.1f}u | elapsed={time.time()-t0:.1f}s", flush=True)
    if best_s4 is not None:
        tot_len, tlen, k_ent, fv_ent, n_slide, cfg, tail = best_s4
        full_pads = list(post16) + tail
        out_p = os.path.join(WORK, "seed_v014_fast2_slope_v2.m64")
        jc.save_m64(out_p, hdr, full_pads)
        print(f"Saved {out_p} (len={len(full_pads)}, dur={len(full_pads)-len(v13)}f)", flush=True)

if __name__ == "__main__":
    main()
