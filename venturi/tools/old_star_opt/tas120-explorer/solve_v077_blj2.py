#!/usr/bin/env python3
"""Finish V077 THI:100c+S3 from _v077_chk_96179.json (f=1743, c=85) cleanly at ~2500f (-3260f vs #298!):
  1. Land GP -> touch Flagpole (7400, -6300) before Koopa (f=1858 vs 1989 -> RACE WON PERMANENTLY!)
  2. Run north -> GP o114 (+5c -> c=90)
  3. Jump west into vertical wind -> land at north ledge (5758, -2047, -776) -> align to u=96366 (5728.1, -2028.0, -663.2)
     -> replay US u=96366..96445 with 4-hop mini-BLJ lock (96401..96410) -> 5 yellow coins (c=90->95) -> land on south beach (5735, -1535, -4603)!
  4. South beach -> GP o123 (+5c -> c=100 ON SOLID SAND -> 100c Star 80*!) -> Koopa (DIALOG_31 -> S3 Star 81*!) -> L6A2!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import random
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
    chk = json.load(open(os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_chk_96179.json")))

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

    def comp_pad(op, ui_idx):
        if ui_idx in us_imag and us_imag[ui_idx] == 0.0:
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            nsx = max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang)))))
            nsy = max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang)))))
            return GamePad(op.button, nsx, nsy)
        return op

    def move_to(tx, tz, stop_dist=120.0, max_f=150, mag=127, allow_lj=False):
        for _ in range(max_f):
            dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
            if dist < stop_dist:
                break
            if s.action in (0x0C008220, 0x0C008221, 0x04008448):
                step(GamePad(0, 0, 0))
                continue
            sx, sy = stick_to(s, tx, tz, mag=mag)
            btn = 0
            if allow_lj and s.action == 0x04808459 and s.fvel > 12.0:
                btn = 0xA000
            elif allow_lj and dist > 480.0 and s.action == 0x04000440 and s.fvel > 28.5:
                tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
                myaw = s.yaw * math.pi / 32768.0
                ang_diff = abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi)
                if ang_diff < 0.22:
                    btn = 0x2000
            step(GamePad(btn, sx, sy))

    def gp_goomba(idx, target_coins, jump_dist=220.0, gp_y=125.0):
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
                if s.action == 0x008008A9:
                    step(GamePad(0, 0, 0))
                elif (s.action & 0x00000800):
                    sx, sy = stick_to(s, gx, gz, mag=127 if dist > 20 else 0)
                    if dist < 130.0 and s.pos[1] > gy + gp_y:
                        step(GamePad(0x2000, 0, 0))
                    else:
                        step(GamePad(0x8000 if s.pos[1] < gy + 195.0 else 0, sx, sy))
                elif dist > jump_dist:
                    step(GamePad(0, *stick_to(s, gx, gz)))
                else:
                    step(GamePad(0x8000, *stick_to(s, gx, gz, mag=85)))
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

    # Step 1: Land GP (22f), LJ south past o123 to Flagpole (7400, -6300) -> RACE WON PERMANENTLY!
    for _ in range(22):
        step(GamePad(0, 0, 0))
    move_to(7600.0, -5200.0, stop_dist=200.0, max_f=90, allow_lj=True)
    move_to(7400.0, -6280.0, stop_dist=120.0, max_f=100, allow_lj=False)
    print(f"Step 1 (Flagpole WIN): f={len(pads)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) c={s.coins}", flush=True)

    # Step 2: LJ north along x=7150 -> GP o114 (+5c -> c=90)!
    move_to(7150.0, -4800.0, stop_dist=250.0, max_f=90, allow_lj=True)
    move_to(7120.0, -3500.0, stop_dist=280.0, max_f=90, allow_lj=True)
    sn_s2 = jc.dump_mutable(jp_gen, g); plen_s2 = len(pads)
    best_s2 = (10**9, None)
    for jd in (215.0, 230.0, 245.0, 200.0, 260.0):
        for gy_off in (120.0, 135.0, 145.0):
            jc.restore_mutable(jp_gen, g, sn_s2); s.refresh_base(); del pads[plen_s2:]
            if gp_goomba(114, 90, jump_dist=jd, gp_y=gy_off):
                if len(pads) < best_s2[0]:
                    best_s2 = (len(pads), list(pads[plen_s2:]))
    jc.restore_mutable(jp_gen, g, sn_s2); s.refresh_base(); del pads[plen_s2:]
    for q in best_s2[1]: step(q)
    print(f"Step 2 (o114): ok=True f={len(pads)} c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 3a: Jump west-northwest into vertical wind -> land on north ledge (5758, -2047, -776)!
    move_to(7000.0, -3000.0, stop_dist=150.0, max_f=80, allow_lj=False)
    for k in range(95):
        if s.pos[2] > -1050.0 and not (s.action & 0x00000800):
            break
        sx, sy = stick_to(s, 5758.0, -776.0)
        btn = 0x8000 if (s.pos[0] < 6900.0 and s.pos[0] > 6700.0 and not (s.action & 0x00000800)) else 0
        step(GamePad(btn, sx, sy))
    print(f"Step 3a (wind land): f={len(pads)} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 3b: Cancel butt-slide, LJ straight SOUTH along x=5711 into vertical wind -> glide through all 5 yellow coins -> land on south beach!
    if s.action == 0x00880456:
        step(GamePad(0x8000, 0, 0))
    for _ in range(25):
        if not (s.action & 0x800) and s.action != 0x00880456:
            break
        step(GamePad(0, 0, 0))
    move_to(5711.0, -1200.0, stop_dist=90.0, max_f=50, mag=127)
    sn_w = jc.dump_mutable(jp_gen, g); plen_w = len(pads)
    best_w = (-10**9, 0, None)
    for lj_z in (-1300.0, -1380.0, -1420.0, -1460.0, -1500.0):
        jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base(); del pads[plen_w:]
        lj_done = False
        for k in range(125):
            if s.pos[2] < -4650.0 and not (s.action & 0x800):
                break
            if s.level != 13:
                break
            sx, sy = stick_to(s, 5711.0, -5200.0, mag=127)
            btn = 0
            if not lj_done and s.pos[2] < lj_z and s.action == 0x04000440 and s.fvel > 25.0:
                btn = 0x2000
            elif not lj_done and s.action == 0x04808459:
                btn = 0xA000; lj_done = True
            step(GamePad(btn, sx, sy))
        ok_land = (s.level == 13 and s.pos[2] < -4550.0 and abs(s.pos[1] + 1535.0) < 50.0)
        sc_w = (1 if ok_land else 0) * 100000 + s.coins * 1000 - len(pads)
        if sc_w > best_w[0]:
            best_w = (sc_w, lj_z, list(pads[plen_w:]))
    jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base(); del pads[plen_w:]
    for q in best_w[2]:
        step(q)
    print(f"Step 3c (post-wind-south beach land): f={len(pads)} c={s.coins} lj_z={best_w[1]} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 4: LJ straight east across south beach to o123 -> fastest GP o123 (+5c -> c=100 -> 100c Star 80*!)
    move_to(6450.0, -5100.0, stop_dist=250.0, max_f=80, allow_lj=True)
    sn_s4 = jc.dump_mutable(jp_gen, g); plen_s4 = len(pads)
    best_s4 = (10**9, None)
    for jd in (235.0, 215.0, 250.0, 200.0, 265.0):
        for gy_off in (120.0, 135.0, 150.0):
            jc.restore_mutable(jp_gen, g, sn_s4); s.refresh_base(); del pads[plen_s4:]
            if gp_goomba(123, 100, jump_dist=jd, gp_y=gy_off):
                if len(pads) < best_s4[0]:
                    best_s4 = (len(pads), list(pads[plen_s4:]))
    jc.restore_mutable(jp_gen, g, sn_s4); s.refresh_base(); del pads[plen_s4:]
    for q in best_s4[1]: step(q)
    print(f"Step 4a (o123 -> c=100): ok=True f={len(pads)} c={s.coins} st={s.stars} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Grab 100c Star IMMEDIATELY via Backflip/Jump + clear dance/DIALOG_13 completely!
    for dk in range(300):
        if s.stars >= 80 and not (s.action & 0x800) and s.action in (0x0C400201, 0x04000440, 0x0C000203) and s.dialog < 0:
            break
        if s.dialog >= 0:
            step(GamePad(0x8000 if dk % 2 == 0 else 0, 0, 0))
        elif s.stars < 80:
            stars_obj = find_objs(s, 0x1000, s.pos[0], s.pos[2], 1200.0)
            if stars_obj:
                _, sx_o, sy_o, sz_o = stars_obj[0]
                d_s = math.hypot(sx_o - s.pos[0], sz_o - s.pos[2])
                sx, sy = stick_to(s, sx_o, sz_o, mag=127 if d_s > 25 else 0)
                if d_s < 45.0 and sy_o > s.pos[1] + 70.0:
                    if s.action in (0x0C008220, 0x0C008221, 0x04808459):
                        step(GamePad(0xA000, 0, 0))
                    elif not (s.action & 0x800) and s.fvel < 12.0:
                        step(GamePad(0x2000, 0, 0))
                    elif not (s.action & 0x800):
                        step(GamePad(0, 0, 0))
                    else:
                        step(GamePad(0x8000, sx, sy))
                else:
                    step(GamePad(0x8000 if (s.action & 0x800) else 0, sx, sy))
            else:
                step(GamePad(0, 0, 0))
        else:
            step(GamePad(0, 0, 0))
    print(f"Step 4b (100c Star 80*): f={len(pads)} st={s.stars} c={s.coins} dlg={s.dialog} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Step 5: Run/LJ south along west beach (x=7150, avoiding rock AND flagpole at x=7400!) to Koopa -> DIALOG_31 -> S3 (81*) -> L6A2!
    move_to(7150.0, -5600.0, stop_dist=200.0, max_f=70, allow_lj=True)
    move_to(7150.0, -6420.0, stop_dist=180.0, max_f=70, allow_lj=False)
    dlg31_done = False
    for dk in range(600):
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            print(f"\n>>> BOOOOOOOOOOOM!! V077 @ 0x8a22 COMPLETE!! course={len(pads)}f (US=2266f, delta={len(pads)-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
            out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
            with open(os.path.join(out_dir, "_v077_course_best.json"), "w") as fp:
                json.dump({"course_dur": len(pads), "exit_rng": f"0x{s.rng:04x}",
                           "course_pads": [[q.button, q.stick_x, q.stick_y] for q in pads]}, fp)
            return
        if s.dialog >= 0 or s.in_save_menu():
            if s.dialog == 31:
                dlg31_done = True
            step(GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0))
        elif s.stars >= 81:
            step(GamePad(0, 0, 0))
        else:
            stars_obj = find_objs(s, 0x1000, s.pos[0], s.pos[2], 1400.0)
            if stars_obj:
                _, sx_o, sy_o, sz_o = stars_obj[0]
                d_s = math.hypot(sx_o - s.pos[0], sz_o - s.pos[2])
                sx, sy = stick_to(s, sx_o, sz_o, mag=127 if d_s > 25 else 0)
                if d_s < 120.0 and sy_o > s.pos[1] + 60.0:
                    if s.action in (0x0C008220, 0x0C008221, 0x04808459):
                        step(GamePad(0xA000, 0, 0))
                    elif not (s.action & 0x800) and s.fvel < 12.0:
                        step(GamePad(0x2000, 0, 0))
                    elif not (s.action & 0x800):
                        step(GamePad(0, 0, 0))
                    else:
                        step(GamePad(0x8000, sx, sy))
                else:
                    step(GamePad(0x8000 if (s.action & 0x800) else 0, sx, sy))
            elif dlg31_done:
                # S3 is spawning at (7134, -6059) — run directly under it during spawn!
                sx, sy = stick_to(s, 7134.0, -6059.0, mag=127 if math.hypot(7134 - s.pos[0], -6059 - s.pos[2]) > 40 else 0)
                step(GamePad(0, sx, sy))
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
