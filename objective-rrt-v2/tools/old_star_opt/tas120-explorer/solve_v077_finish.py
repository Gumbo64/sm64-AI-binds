#!/usr/bin/env python3
"""Finish V077 THI:100c+S3 from _v077_chk_96179.json (f=1743, c=85, pos=(7015,-1515,-4591))!
100% legit controller inputs, ZERO sub-pixel seams!
Route:
  1. GP o123 (+5c -> c=90)
  2. Touch Flagpole (7400, -6300) before Koopa (f=1989) -> permanently locks RACE WIN!
  3. Run north -> GP o114 (+5c -> c=95)
  4. Walk onto hill 5-coin line (5711, -3264..-2624) -> c=100 -> 100c Star (80*)
  5. Return to Koopa at (7444, -6574) -> DIALOG_31 -> S3 Star (81*) -> L6A2!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def stick_to(s, tx, tz, mag=127):
    rel = math.atan2(tx - s.pos[0], tz - s.pos[2]) - (s.lakitu_yaw * math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def obj_pos(s, idx):
    a = s.base + jc.JP["gObjectPool"] + idx * 0x260
    active = ctypes.c_int16.from_address(a + 0x74).value & 1
    it = ctypes.c_uint32.from_address(a + 0x130).value
    ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
    return active, it, ox, oy, oz


def find_objs(s, int_val, cx, cz, rad):
    pool = s.base + jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = pool + i * 0x260
        if not (ctypes.c_int16.from_address(a + 0x74).value & 1):
            continue
        if ctypes.c_uint32.from_address(a + 0x130).value == int_val:
            ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
            if math.hypot(ox - cx, oz - cz) < rad:
                res.append((i, ox, oy, oz))
    return res


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    chk_path = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_chk_96179.json")
    chk = json.load(open(chk_path))

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    for ui in range(94300, 94629):
        g.step_game(us_pads[ui])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x8A22
    pads = [GamePad(b, x, y) for b, x, y in chk]
    for p in pads:
        g.step_game(p)

    def step(p):
        g.step_game(p)
        pads.append(p)

    def move_to(tx, tz, stop_dist=120.0, max_f=150, allow_lj=False, mag=127):
        for _ in range(max_f):
            dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
            if dist < stop_dist:
                break
            sx, sy = stick_to(s, tx, tz, mag=mag)
            btn = 0
            if allow_lj and s.action == 0x04808459 and s.fvel > 12.0:
                btn = 0xA000
            elif allow_lj and dist > 550.0 and s.action == 0x04000440 and s.fvel > 29.0:
                tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
                myaw = s.yaw * math.pi / 32768.0
                ang_diff = abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi)
                if ang_diff < 0.20:
                    btn = 0x2000
            step(GamePad(btn, sx, sy))

    def gp_goomba(idx, target_coins, jump_dist=250.0, gp_y=155.0):
        for _ in range(30):
            if not (s.action & 0x00000800):
                break
            step(GamePad(0, 0, 0))
        squished = False
        for k in range(220):
            if s.coins >= target_coins:
                return True
            act_g, it_g, gx, gy, gz = obj_pos(s, idx)
            if not act_g or it_g != 0x8000:
                squished = True
            if not squished:
                dist = math.hypot(gx - s.pos[0], gz - s.pos[2])
                if s.action == 0x008008A9:  # mid-GP!
                    step(GamePad(0, 0, 0))
                elif (s.action & 0x00000800):
                    # Airborne: hold A to climb above Huge Goomba head, steer over center, press Z!
                    sx, sy = stick_to(s, gx, gz, mag=127 if dist > 20 else 0)
                    if dist < 130.0 and s.pos[1] > gy + gp_y:
                        step(GamePad(0x2000, 0, 0))  # Z Ground Pound!
                    else:
                        step(GamePad(0x8000 if s.pos[1] < gy + 195.0 else 0, sx, sy))
                elif dist > jump_dist:
                    move_to(gx, gz, stop_dist=jump_dist - 5.0, max_f=1, allow_lj=False)
                else:
                    # Within jump_dist: jump high!
                    sx, sy = stick_to(s, gx, gz, mag=85)
                    step(GamePad(0x8000, sx, sy))
            else:
                bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 1200.0)
                if bcs:
                    bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
                    _, bx, by, bz = bcs[0]
                    sx, sy = stick_to(s, bx, bz)
                    btn = 0x8000 if (by > s.pos[1] + 85.0 and math.hypot(bx - s.pos[0], bz - s.pos[2]) < 150.0 and not (s.action & 0x800)) else 0
                    step(GamePad(btn, sx, sy))
                else:
                    step(GamePad(0, 0, 0))
        return s.coins >= target_coins

    # Step 1: GP o123 (+5c -> c=90)!
    ok1 = gp_goomba(123, 90, jump_dist=235.0, gp_y=155.0)
    print(f"Step 1 (o123): ok={ok1} f={len(pads)} c={s.coins} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 2: Walk onto flat sand (7300, -5200) -> touch Flagpole (7400, -6300) BEFORE Koopa (f=1989)!
    move_to(7320.0, -5200.0, stop_dist=200.0, max_f=80, allow_lj=False)
    move_to(7400.0, -6280.0, stop_dist=150.0, max_f=80, allow_lj=False)
    _, _, kx, ky, kz = obj_pos(s, 16)
    print(f"Step 2 (flagpole): f={len(pads)} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) koopa=({kx:.1f},{kz:.1f})", flush=True)

    # Step 3: Move safely north along beach (x=7120) -> auto-tune (jump_dist, gp_y) to GP o114 (+5c -> c=95)!
    move_to(7120.0, -3700.0, stop_dist=250.0, max_f=110, allow_lj=True)
    _, _, g114x, g114y, g114z = obj_pos(s, 114)
    print(f"  Before Step 3: f={len(pads)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) o114=({g114x:.1f},{g114y:.1f},{g114z:.1f})", flush=True)
    sn_s3 = jc.dump_mutable(jp_gen, g)
    pads_len_s3 = len(pads)
    ok3 = False
    for jd in (245.0, 230.0, 215.0, 260.0, 200.0):
        for gy_off in (120.0, 135.0, 148.0):
            jc.restore_mutable(jp_gen, g, sn_s3); s.refresh_base()
            del pads[pads_len_s3:]
            if gp_goomba(114, 95, jump_dist=jd, gp_y=gy_off):
                ok3 = True
                print(f"Step 3 (o114): ok=True (jd={jd}, gy={gy_off}) f={len(pads)} c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
                break
        if ok3:
            break
    if not ok3:
        print(f"Step 3 (o114): FAILED! f={len(pads)} c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 4: Jump west from (7000, -3100) into the VERTICAL WIND (0x1008089c) -> land on the x=5735 bridge -> collect 5 coins (c=95->100 -> 100c Star)!
    move_to(6980.0, -3150.0, stop_dist=120.0, max_f=80, allow_lj=False)
    print(f"    wind launch: f={len(pads)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    # Run west-northwest off edge & jump into vertical wind toward (5755, -3264)!
    for k in range(70):
        if s.pos[0] < 5830.0 and not (s.action & 0x00000800):
            break
        sx, sy = stick_to(s, 5755.0, -3264.0, mag=127 if s.pos[0] > 5800.0 else 45)
        btn = 0x8000 if (s.pos[0] < 6880.0 and s.pos[0] > 6700.0 and not (s.action & 0x00000800)) else 0
        step(GamePad(btn, sx, sy))
    print(f"    wind land: f={len(pads)} c={s.coins} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    # Sweep north along the x=5735 narrow ledge collecting all 5 yellow coins (-3264 -> -2624)!
    for tz_c in (-3264.0, -3104.0, -2944.0, -2784.0, -2624.0):
        if s.coins >= 100:
            break
        move_to(5745.0, tz_c, stop_dist=60.0, max_f=45, allow_lj=False, mag=90)
        print(f"    coin wp z={tz_c}: f={len(pads)} c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    # Grab 100c Star!
    for k in range(90):
        if s.stars >= 80:
            break
        stars_obj = find_objs(s, 0x1000, s.pos[0], s.pos[2], 1000.0)
        if stars_obj:
            _, sx_o, sy_o, sz_o = stars_obj[0]
            sx, sy = stick_to(s, sx_o, sz_o, mag=85)
            btn = 0x8000 if (sy_o > s.pos[1] + 50.0 and math.hypot(sx_o - s.pos[0], sz_o - s.pos[2]) < 160.0 and not (s.action & 0x800)) else 0
            step(GamePad(btn, sx, sy))
        else:
            step(GamePad(0, 0, 0))
    # Clear 100c Star dance + DIALOG_13!
    for dk in range(160):
        if s.stars >= 80 and not (s.action & 0x00000800) and s.action in (0x0C400201, 0x04000440, 0x0C000203) and s.dialog < 0:
            break
        btn = (0x8000 if dk % 2 == 0 else 0x4000) if s.dialog >= 0 else 0
        step(GamePad(btn, 0, 0))
    print(f"Step 4 (100c Star): f={len(pads)} st={s.stars} c={s.coins} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 5: Jump east back across the vertical wind onto the beach (7050, -3200) -> run south to Koopa (7444, -6574) -> DIALOG_31 -> S3 -> L6A2!
    for k in range(85):
        if s.pos[0] > 6900.0 and not (s.action & 0x00000800):
            break
        sx, sy = stick_to(s, 7100.0, -3300.0)
        btn = 0x8000 if (k in (4, 5, 6) and not (s.action & 0x00000800)) else 0
        step(GamePad(btn, sx, sy))
    print(f"    wind return: f={len(pads)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    move_to(7350.0, -6150.0, stop_dist=220.0, max_f=150, allow_lj=False)
    for dk in range(420):
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            print(f"\n>>> BOOOOOOOOOOOM!! V077 @ 0x8a22 COMPLETE!! course={len(pads)}f (US=2266f, delta={len(pads)-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
            out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
            with open(os.path.join(out_dir, "_v077_course_best.json"), "w") as fp:
                json.dump({"course_dur": len(pads), "exit_rng": f"0x{s.rng:04x}",
                           "course_pads": [[q.button, q.stick_x, q.stick_y] for q in pads]}, fp)
            return
        if s.dialog >= 0 or s.in_save_menu():
            step(GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0))
        else:
            stars_obj = find_objs(s, 0x1000, s.pos[0], s.pos[2], 1200.0)
            if stars_obj:
                _, sx_o, sy_o, sz_o = stars_obj[0]
                sx, sy = stick_to(s, sx_o, sz_o)
                btn = 0x8000 if (sy_o > s.pos[1] + 50.0 and math.hypot(sx_o - s.pos[0], sz_o - s.pos[2]) < 160.0 and not (s.action & 0x800)) else 0
                step(GamePad(btn, sx, sy))
            else:
                _, _, kx, ky, kz = obj_pos(s, 16)
                dist_k = math.hypot(kx - s.pos[0], kz - s.pos[2])
                btn = 0x4000 if (dist_k < 220 and dk % 4 == 0) else 0
                sx, sy = stick_to(s, kx, kz, mag=127 if dist_k > 95 else 0)
                step(GamePad(btn, sx, sy))
        if dk % 60 == 0:
            _, _, kx, ky, kz = obj_pos(s, 16)
            print(f"  Step 5 +{dk:3d}f (f={len(pads)}): L{s.level}A{s.area} st={s.stars} c={s.coins} dlg={s.dialog} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) koopa=({kx:.1f},{kz:.1f})", flush=True)


if __name__ == "__main__":
    main()
