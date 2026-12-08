#!/usr/bin/env python3
"""Solve V023 BBH:S1 from v023_hit3_ne_dead.m64 (rel=1,655, ts74=+31..+148):
Hit East Wall (x=1998) at z <= 1020, y >= 430 -> Wall-Kick NW directly onto 2F balcony (z<=869, y=819) -> Dive straight into S1 (1069.6, 903.7, 269.3) -> L26A1!
Target: dur <= 1,950f (-30f+ vs v023_opt_v2 1,980f!)"""
import sys, math, struct
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(C.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr_ne, pads_ne = C.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64")
    V23_0 = 42373
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads_ne: gj.step_game(p)
    sn0 = C.dump_mutable(jp_gen, gj)

    # Note: In SM64, yaw=+32768/-32768 is -Z (North), yaw=+16384 is +X (East)!
    # Mario lands at (1491, 0, 1206). East wall target for 2F balcony is (1998, 460..540, 750..1020) -> yaw ~ +23000..+26500 (ENE/NE)!
    # Strategy: Run/Jump #1 NORTH-NORTHWEST (yaw1 = -26000..-32000 or +27000..+32000) to get to (1400..1600, 0, 800..1050)
    # -> Double Jump EAST-NORTHEAST (yaw2 = 17500..24000) into East Wall x=1998 at z=650..1020, y=440..540!
    wk_states = []
    for yaw1 in (-28000, -31000, 31000, 28000, 25500):
        for t_run1 in (0, 3, 6, 9, 12):
            for j1_h in (1, 3, 6):
                for yaw2 in (17000, 19000, 21000, 23000, 25000):
                    C.restore_mutable(jp_gen, gj, sn0)
                    seq = []; prev_a = False
                    st = 0; live = 0; lk_live = None; j1_live = None
                    for k in range(215):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        else:
                            live += 1
                            if act == 0x000008a7 and py >= 420 and pz <= 1050:
                                wk_states.append((k, -py, round(px), round(py), round(pz), (yaw1, t_run1, j1_h, yaw2), list(seq), C.dump_mutable(jp_gen, gj)))
                                break
                            if st == 0:
                                if py <= 1.0 and lk_live is None: lk_live = live
                                sx, sy = stick_for_yaw(yaw1, cy, 127)
                                if lk_live is not None and live >= lk_live + t_run1 and py <= 1.0 and not prev_a:
                                    j1_live = live; st = 1; p = GamePad(0x8000, sx, sy)
                                else:
                                    p = GamePad(0, sx, sy)
                            elif st == 1:
                                # Turn toward yaw2 midway through Jump #1 so landing faces East!
                                sx, sy = stick_for_yaw(yaw1 if live < j1_live + 4 else yaw2, cy, 127)
                                if py <= 1.0 and live > j1_live + 4:
                                    st = 2; p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                else:
                                    p = GamePad(0x8000 if live < j1_live + j1_h else 0, sx, sy)
                            else:
                                sx, sy = stick_for_yaw(yaw2, cy, 127)
                                if py <= 1.0 and act in (0x04000440,0x04000470,0x04000471,0x04000472,0x0c400201,0x04000445,0x0c000232):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                else:
                                    b = 0x8000 if (px < 1925 and sj.vel[1] > 0) else 0
                                    p = GamePad(b, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq.append(p)

    # Also test fast Run North -> Backflip (Z+A) into East Wall (x=1998, z<=1020) — can hit WK BEFORE ts=74 (k <= 30)!!
    for yaw1 in (22000, 24000, 26000, 28000):
        for x_bf in (1800, 1840, 1880, 1920):
            for z_max in (1100, 1000, 900):
                C.restore_mutable(jp_gen, gj, sn0)
                seq = []; prev_a = False; st = 0; bf_live = 0; live = 0
                for k in range(215):
                    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                    if sj.time_stop & 0x48:
                        p = GamePad(0, 0, 0)
                    else:
                        live += 1
                        if act == 0x000008a7 and py >= 420 and pz <= 1050:
                            wk_states.append((k, -py, round(px), round(py), round(pz), ("BF", yaw1, x_bf, z_max), list(seq), C.dump_mutable(jp_gen, gj)))
                            break
                        if st == 0:
                            sx, sy = stick_for_yaw(yaw1, cy, 127)
                            if px >= x_bf and pz <= z_max and py <= 1.0:
                                st = 1; bf_live = live; p = GamePad(0x2000, 0, 0)
                            else:
                                p = GamePad(0, sx, sy)
                        elif st == 1:
                            # Turn to face WEST (-16384) while crouching, then Z+A backflips EAST into wall!
                            dt = live - bf_live
                            if dt <= 2:
                                sxw, syw = stick_for_yaw(-18000, cy, 80)
                                p = GamePad(0x2000, sxw, syw)
                            elif dt == 3:
                                p = GamePad(0xA000, 0, 0); st = 2
                            else:
                                p = GamePad(0x2000, 0, 0)
                        else:
                            sx, sy = stick_for_yaw(18000, cy, 127)
                            b = 0x8000 if (px < 1935 and sj.vel[1] > 0) else 0
                            p = GamePad(b, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)

    wk_states.sort(key=lambda x: (x[0], x[1]))
    print(f"Found {len(wk_states)} East WKs (py>=420, z<=1050)! Top 12 earliest:", flush=True)
    for w in wk_states[:12]:
        print(f"  k={w[0]:3d} (rel={len(pads_ne)+w[0]-V23_0}) pos=({w[2]},{w[3]},{w[4]}) cfg={w[5]}", flush=True)

    # Stage 2: From top 40 earliest/highest WKs, sweep post-WK dive & steer straight into S1 (1069.6, 903.7, 269.3)!
    best = None
    seen = set()
    for wk_k, neg_py, wpx, wpy, wpz, wcfg, seq_pre, sn_wk in wk_states:
        key = (wk_k, wpy // 8, wpz // 25)
        if key in seen: continue
        seen.add(key)
        if len(seen) > 40: break

        for wk_yoff in (-6000, -3000, 0, 3000, 6000):
            for dive_dt in (None, 8, 11, 14, 17):
                for dive_yoff in (-2500, 0, 2500):
                    C.restore_mutable(jp_gen, gj, sn_wk)
                    seq2 = []; prev_a = False; star_r = None; dt_live = 0
                    for t in range(220):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.stars >= 27:
                            if star_r is None: star_r = len(pads_ne) + len(seq_pre) + t - V23_0
                            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                        elif sj.time_stop & 0x48:
                            p = GamePad(0, 0, 0)
                        else:
                            dt_live += 1
                            dx = 1069.6 - px; dz = 269.3 - pz; dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            if dt_live == 1:
                                sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127)
                                p = GamePad(0x8000, sx, sy)
                            elif act == 0x03000886:
                                if dive_dt is not None and dt_live == dive_dt:
                                    sx, sy = stick_for_yaw(ty + dive_yoff, cy, 127)
                                    p = GamePad(0x4000, sx, sy)
                                else:
                                    sx, sy = stick_for_yaw(ty + wk_yoff, cy, 127)
                                    p = GamePad(0x8000, sx, sy)
                            elif act in (0x00880456, 0x00800457, 0x00000478):
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif py >= 780:
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if dist < 185 and py < 865 and not prev_a: p = GamePad(0x8000, sx, sy)
                                elif dist > 260 and sj.fvel > 25 and py < 835 and act == 0x04000440: p = GamePad(0x4000, sx, sy)
                                else: p = GamePad(0, sx, sy)
                            else:
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if dt_live > 35 and py < 400: break
                                p = GamePad(0, sx, sy)
                        prev_a = bool(p.button & 0x8000)
                        gj.step_game(p); seq2.append(p)
                        if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x192b:
                            dur = len(pads_ne) + len(seq_pre) + len(seq2) - V23_0
                            if best is None or dur < best[0]:
                                best = (dur, star_r, (wk_k, wpx, wpy, wpz), (wcfg, wk_yoff, dive_dt, dive_yoff), sj.rng, list(pads_ne) + seq_pre + seq2)
                                print(f"*** JACKPOT!! dur={dur}f (US=1842f {dur-1842:+d}f!! SAVED {1980-dur}f vs v023_opt_v2!!) star={star_r} wk=({wk_k},{wpx},{wpy},{wpz}) exit_rng=0x{sj.rng:04x} ***", flush=True)
                            break

    if best is not None:
        dur, star_r, wk_info, cfg, erng, full = best
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v023_bbh_s1_fast.m64"
        C.save_m64(out_p, hdr_ne, full)
        print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US=1842f {dur-1842:+d}f, SAVED {1980-dur}f vs v023_opt_v2!) star={star_r} wk={wk_info} exit_rng=0x{erng:04x}")
    else:
        print("\nNO HIT YET")

if __name__ == "__main__":
    main()
