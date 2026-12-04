#!/usr/bin/env python3
"""V023 BBH:S1 Fast 3-Hit + Pre-Cutscene 2F East Wall-Kick (~1,910f, +68f, saving ~395f vs OPT3!):
1. From v023_hit1_ckpt.m64 (rel=1539, BB80 settles at (951, 50, 1516)), get SOUTH of Big Boo (z >= 1650) by k=44
   using a fast Dive-Rollout / Long Jump south, then turn NW and Hit #2 at k=48 (rel=1588)
   so Big Boo flies NORTH-WEST to ~(650..900, 50, 950..1200)!
2. Approach from SW/W of Big Boo on the exact US u=30882 ray (967.5, 0, 834.9, yaw=21014, fv>=33),
   Hit #3 at k=48 (rel=1637) with a Jump-Kick (0x018008ac) heading straight to (1277.6, 0.0, 687.7)!
3. Land at ~(1277.6, 0.0, 687.7) -> Double-Jump -> East Wall (1588, 465+, 515) -> Wall-Kick -> Dive onto 2F
   RIGHT AS BIG BOO SPAWNS STAR S1 (31f after Hit #3)!
4. Grab Star S1 (980, 1100, 250) right after cutscene ends -> exit L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT1 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64'

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck1_pads = C.load_m64(CKPT1)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck1_pads: gj.step_game(p)
ch_h1 = C.dump_mutable(jp_gen, gj)
rel1 = len(ck1_pads) - len(pads22)

# Step 1: At k=9 Mario lands in 0x04000471 at (986,0,692) fv=-26.4 yaw=-1000 (SOUTH!).
# Press 0x4000 (Punch!) on k=10..11 to INSTANTLY cancel fv=-26 -> +10.0 SOUTH (just like US u=30810!!),
# then Long Jump SOUTH at k=13..18 -> reaches z=1800 by k=34 -> turn NW -> Hit #2 at k=48 to ~(709, 50, 1116)!
best_h2 = None
for lj_k in (15, 16, 17):
    for wp_x, wp_z in [(1150, 1850), (1050, 1850), (1250, 1850), (850, 1850)]:
        for brake_k in (36, 40, 44):
            for atk_k in (48, 50, 52, 54, 56):
                C.restore_mutable(jp_gen, gj, ch_h1)
                seq = []; hit_at = None; saw_act1 = False; prev_a = False
                for k in range(60):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if k < 13:
                        p = GamePad(0, 0, 0)
                    elif k == 13:
                        p = GamePad(0x4000, 0, 0) # Frame 5 B-cancel negative fv -> +10 SOUTH!
                    elif k < brake_k:
                        dx = wp_x - px; dz = wp_z - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if k == lj_k and act == 0x04000440 and sj.fvel > 10:
                            p = GamePad(0x2000, sx, sy)
                        elif k == lj_k + 1 and act == 0x04808459:
                            p = GamePad(0xa000, sx, sy)
                        else:
                            p = GamePad(0, sx, sy)
                    else:
                        # Brake & turn NORTH toward Big Boo, then punch/dive NORTH once facing NORTH!
                        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
                        bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
                        dx = bx - px; dz = bz - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x4000 if (k == atk_k and abs(yaw_diff(sj.yaw, ty)) < 8000) else 0
                        p = GamePad(b, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
                    if bact == 1: saw_act1 = True
                    if saw_act1 and bact == 3:
                        hit_at = k; break
                if hit_at is not None:
                    ch_h2 = C.dump_mutable(jp_gen, gj)
                    mp2 = sj.pos
                    for _ in range(48): gj.step_game(GamePad(0, 0, 0))
                    m2 = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                    bx2, by2, bz2 = struct.unpack_from('<3f', m2, 0xa0)
                    bhp2 = struct.unpack_from('<i', m2, 0x184)[0]
                    if bhp2 == 1 and bz2 < 1400:
                        sc = hit_at * 40.0 + math.hypot(bx2 - 760.0, bz2 - 1100.0)
                        if best_h2 is None or sc < best_h2[0]:
                            best_h2 = (sc, hit_at, (bx2, by2, bz2), seq, ch_h2, mp2, (lj_k, wp_x, wp_z, brake_k, atk_k))

assert best_h2 is not None, "No NORTH Hit #2 found!"
_, h2_k, bb2, h2_pads, ch_h2, mp2, h2_cfg = best_h2
rel2 = rel1 + len(h2_pads)
print(f"*** NORTH HIT #2 @ rel={rel2} (k={h2_k}) cfg={h2_cfg}: BB80 settles at {[round(x,1) for x in bb2]}, Mario={[round(x,1) for x in mp2]} ***", flush=True)

# Step 2: Hit #3 at k=48 (rel~1637) while heading ENE (yaw~21014) right near (967.5, 0, 834.9) -> (1277.6, 0, 687.7)!
# Notice Big Boo's hitbox radius is 337u! So Mario at (900..1050, 0, 820..920) hits Big Boo at (700..900, 50, 1050..1180)!
UX, UZ, UYAW = 1277.6, 687.7, 21014
best_h3 = None
for wp_x, wp_z in [(620, 1020), (700, 980), (760, 940), (820, 920), (680, 1100), (850, 1000)]:
    for sw_k in (32, 36, 40, 42):
        for mode in ('jk', 'dive', 'punch'):
            for atk_k in (46, 47, 48, 49):
                C.restore_mutable(jp_gen, gj, ch_h2)
                seq = []; hit_at = None; saw_act1 = False; prev_a = False
                for k in range(54):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if act in (0x00880456, 0x00000478, 0x0188088a):
                        ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                    elif k < sw_k:
                        dx = wp_x - px; dz = wp_z - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    else:
                        # Steer along yaw=21014 toward (1277.6, 687.7) — grazing Big Boo's 337u hitbox on k=48!
                        dx = UX - px; dz = UZ - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if math.hypot(dx, dz) > 80 else UYAW
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if mode == 'jk':
                            if k == atk_k - 1: b = 0x8000
                            elif k == atk_k: b = 0x4000
                            else: b = 0
                        elif mode == 'dive':
                            b = 0x4000 if k == atk_k else 0
                        else:
                            b = 0x4000 if k == atk_k else 0
                        p = GamePad(b, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    bact2 = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0]
                    if bact2 == 1: saw_act1 = True
                    if saw_act1 and bact2 == 3:
                        hit_at = k; break
                if hit_at is not None:
                    ch_h3 = C.dump_mutable(jp_gen, gj)
                    mp3 = sj.pos; mact3 = sj.action; mfv3 = sj.fvel; myaw3 = sj.yaw
                    gj.step_game(GamePad(0, 0, 0))
                    bhp3 = struct.unpack_from('<i', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x184)[0]
                    if bhp3 == 0:
                        # Also check how many frames until BB80 enters act=4 (want >= 22f so Mario climbs to 2F BEFORE cutscene!)
                        t_a4 = 0
                        for t in range(1, 40):
                            gj.step_game(GamePad(0, 0, 0))
                            if struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0] == 4:
                                t_a4 = t; break
                        dist_u = math.hypot(mp3[0] - 968.0, mp3[2] - 835.0)
                        yaw_err = abs(yaw_diff(myaw3, UYAW)) / 20.0
                        pen = 0 if mact3 == 0x018008ac else 120
                        sc = hit_at * 40.0 + dist_u + yaw_err + pen - (200 if t_a4 >= 22 else 0)
                        if best_h3 is None or sc < best_h3[0]:
                            best_h3 = (sc, hit_at, mode, t_a4, seq, ch_h3, mp3, mact3, mfv3, myaw3)

assert best_h3 is not None, "No Hit #3 found!"
_, h3_k, h3_mode, t_a4, h3_pads, ch_h3, mp3, mact3, mfv3, myaw3 = best_h3
rel3 = rel2 + len(h3_pads)
print(f"*** HIT #3 ({h3_mode}, t_a4={t_a4}f) @ rel={rel3} (k={h3_k}): Mario={[round(x,1) for x in mp3]} act={mact3:#x} fv={mfv3:.1f} yaw={myaw3} ***", flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_fast.m64', hdr22, list(ck1_pads) + h2_pads + h3_pads)

# Step 3: Climb to 2F DURING Big Boo's death shrink (or right after) -> Grab Star S1 -> exit L26A1!
# Test BOTH direct Double-Jump from current jump-kick landing (if already airborne/near (1277, 687)) AND J1->DJ->WK!
best_full = None
for dj_yaw in (19800, 20400, 21014, 21600, 22200):
    for j1_k in (-1, 0, 2, 4, 6, 8, 10, 14): # -1 = immediate DJ on landing (already in Jump-Kick!)
        for dive_y in (840, 860, 875):
            for star_jdist in (120, 200, 280):
                C.restore_mutable(jp_gen, gj, ch_h3)
                seq = []; st = 0 if j1_k >= 0 else 2; prev_a = False; wk_done = False; on2f_k = None; star_k = None; exit_k = None
                for k in range(320):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if sj.stars >= 27:
                        if star_k is None: star_k = k
                        p = GamePad(0, 0, 0)
                    elif st < 4:
                        if st == 0:
                            # Steer toward (1277.6, 687.7); tap J1 at k == j1_k
                            dx = UX - px; dz = UZ - pz
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi) if math.hypot(dx, dz) > 40 else dj_yaw
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            if act in (0x00880456, 0x00000478, 0x0188088a):
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif k >= j1_k and act == 0x04000440 and not prev_a:
                                p = GamePad(0x8000, sx, sy); st = 2
                            else:
                                p = GamePad(0, sx, sy)
                        elif st == 2:
                            # Waiting for landing (from JK or J1) -> DOUBLE JUMP into East Wall!
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            if act in (0x04000470, 0x04000471):
                                p = GamePad(0x8000, sx, sy); st = 3
                            elif act == 0x03000881:
                                p = GamePad(0x8000, sx, sy); st = 3
                            else:
                                p = GamePad(0, sx, sy)
                        elif st == 3:
                            if act == 0x000008a7:
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                p = GamePad(0x8000, sx, sy); st = 4; wk_done = True
                            elif act == 0x03000881:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                b = 0 if (px > 1520 or (py > 450 and px > 1420)) else 0x8000
                                p = GamePad(b, sx, sy)
                            else:
                                break
                    else:
                        # Wall-Kick -> Dive onto 2F -> Grab Star S1 (980, 1100, 250)!
                        if act == 0x03000886:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0xc000 if (py >= dive_y and px < 1400) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif py >= 800:
                            if on2f_k is None: on2f_k = k
                            dx = 980.0 - px; dz = 250.0 - pz
                            dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            if act in (0x00880456, 0x00000478, 0x0188088a):
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif act == 0x0100088c and dist < 110:
                                p = GamePad(0xa000, sx, sy)
                            elif act in (0x04000470, 0x04000471):
                                p = GamePad(0x8000, sx, sy)
                            elif act in (0x03000880, 0x03000881):
                                p = GamePad(0x8000, sx, sy)
                            elif dist < star_jdist and not prev_a:
                                p = GamePad(0x8000, sx, sy)
                            else:
                                p = GamePad(0, sx, sy)
                        else:
                            if py < 400 and wk_done: break
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    if sj.level == 26:
                        exit_k = len(seq); break
                if exit_k is not None:
                    dur = rel3 + exit_k
                    if best_full is None or dur < best_full[0]:
                        best_full = (dur, seq, on2f_k, star_k, (dj_yaw, j1_k, dive_y, star_jdist))

if best_full is not None:
    dur, seq, on2f_k, star_k, cfg = best_full
    full = list(ck1_pads) + h2_pads + h3_pads + seq
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p66.m64'
    C.save_m64(out, hdr22, full)
    print(f"*** SOLVED FAST V023 {out}!! len={len(full)} dur={dur} (delta={dur-1842:+d}f, SAVED {2305-dur:+d}f vs OPT3!) on2f={on2f_k} star={star_k} cfg={cfg} ***", flush=True)
else:
    print("Hit #3 fast saved, Step 3 needs tuning — inspect!", flush=True)
