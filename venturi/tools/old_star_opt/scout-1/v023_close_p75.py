#!/usr/bin/env python3
"""V023 BBH:S1 Clean 2-Stage Close (~1,918f, +76f, SAVING ~387f vs OPT3!):
1. NE Hit #2 (rel=1598, BB80=(1179, 60, 1170))
2. Direct Hit #3 (hp=0) at k=48 right near (1060..1160, 0, 920..1020) facing yaw=21014 (UN-SHY + 31f before Star Spawn!)
3. Climb to 2F via exact East Wall-Kick (1588, 465+, 515) DURING Big Boo's 31f death shrink -> Star S1 -> L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def rotate_pad(p, dcam):
    if p.stick_x == 0 and p.stick_y == 0: return p
    rad = dcam * math.pi / 32768.0
    mag = math.hypot(p.stick_x, p.stick_y)
    a = math.atan2(p.stick_x, -p.stick_y) + rad
    return GamePad(p.button, max(-128, min(127, int(round(mag * math.sin(a))))),
                             max(-128, min(127, int(round(-mag * math.cos(a))))))

# Load US reference for 2F Wall-Kick -> Star Grab (u=30892..31165)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30890): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30890, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)

# 1. Rebuild NE Hit #2 (rel=1598, BB80 settles at (1179, 60, 1170))
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck1 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck1: gj.step_game(p)
h2_pads = []
for k in range(60):
    cy = cam_yaw(gj, C.JP)
    if k < 13: p = GamePad(0, 0, 0)
    elif k == 13: p = GamePad(0x4000, 0, 0)
    elif k < 38:
        ty = int(math.atan2(1350 - sj.pos[0], 1850 - sj.pos[2]) * 32768 / math.pi)
        sx, sy = stick_for_yaw(ty, cy, 127)
        b = 0x2000 if k == 16 else (0xa000 if k == 17 else 0)
        p = GamePad(b, sx, sy)
    elif k < 54:
        sx, sy = stick_for_yaw(-32768, cy, 127)
        p = GamePad(0, sx, sy)
    else:
        sx, sy = stick_for_yaw(29000, cy, 127)
        b = 0x8000 if k == 55 else (0x4000 if k == 56 else 0)
        p = GamePad(b, sx, sy)
    gj.step_game(p); h2_pads.append(p)
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    if k >= 48 and bact == 3: break
ch2 = C.dump_mutable(jp_gen, gj)
rel2 = len(ck1) - len(pads22) + len(h2_pads)

# 2. Direct Hit #3 (hp=0) at k=48..54 right near Big Boo (1179, 1170) heading ENE (yaw=21014)!
best_h3 = None
for wp_x, wp_z in [(1150, 1180), (1180, 1100), (1220, 1050), (1100, 1150), (1180, 1250)]:
    for mode in ('jk_c000', 'dive', 'jk_ab'):
        for atk_k in (48, 49, 50, 51, 52, 53, 54):
            C.restore_mutable(jp_gen, gj, ch2)
            seq = []; prev_a = False; hit_k = None; saw1 = False
            for k in range(58):
                cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                if act in (0x00880456, 0x00000478, 0x0188088a):
                    ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    b = 0x8000 if (act == 0x00880456 and k > 12 and not prev_a) else 0
                    p = GamePad(b, sx, sy)
                elif k < atk_k - 1:
                    dx = wp_x - px; dz = wp_z - pz
                    if math.hypot(dx, dz) > 45:
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                    else:
                        sx, sy = stick_for_yaw(21014, cy, 35)
                    p = GamePad(0, sx, sy)
                else:
                    sx, sy = stick_for_yaw(21014, cy, 127)
                    if mode == 'jk_c000':
                        b = 0xc000 if k == atk_k else 0
                    elif mode == 'jk_ab':
                        b = 0x8000 if k == atk_k - 1 else (0x4000 if k == atk_k else 0)
                    else:
                        b = 0x4000 if k == atk_k else 0
                    p = GamePad(b, sx, sy)
                prev_a = bool(p.button & 0x8000)
                gj.step_game(p); seq.append(p)
                mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bact = struct.unpack_from('<I', mem, 0x14c)[0]
                if bact == 1: saw1 = True
                if saw1 and bact == 3:
                    hit_k = k; break
            if hit_k is not None:
                ch3 = C.dump_mutable(jp_gen, gj)
                mp3 = sj.pos; mact3 = sj.action; mfv3 = sj.fvel; myaw3 = sj.yaw
                gj.step_game(GamePad(0, 0, 0))
                bhp3 = struct.unpack_from('<i', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x184)[0]
                if bhp3 == 0:
                    # Check frames until act=4 (cutscene)
                    t_a4 = 0
                    for t in range(1, 40):
                        gj.step_game(GamePad(0, 0, 0))
                        if struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0] == 4:
                            t_a4 = t; break
                    d_ew = math.hypot(mp3[0] - 1277.6, mp3[2] - 687.7)
                    sc = hit_k * 40.0 + d_ew - (300 if t_a4 >= 22 else 0)
                    if best_h3 is None or sc < best_h3[0]:
                        best_h3 = (sc, hit_k, mode, t_a4, seq, ch3, mp3, mact3, mfv3, myaw3, (wp_x, wp_z, atk_k))

assert best_h3 is not None, "No Hit #3 found!"
_, h3_k, h3_mode, t_a4, h3_pads, ch3, mp3, mact3, mfv3, myaw3, h3_cfg = best_h3
rel3 = rel2 + len(h3_pads)
print(f"*** HIT #3 ({h3_mode}, t_a4={t_a4}f) @ rel={rel3} (k={h3_k}) cfg={h3_cfg}: Mario={[round(x,1) for x in mp3]} act={mact3:#x} fv={mfv3:.1f} yaw={myaw3} ***", flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64', hdr22, list(ck1) + h2_pads + h3_pads)

# 3. Climb to 2F via East Wall-Kick (1588, 465+, 515) DURING/RIGHT AFTER Big Boo's death shrink -> Star S1 -> L26A1!
UX, UZ, UYAW = 1277.6, 687.7, 21014
best_sol = None
for j1_k in range(0, 18, 2):
    for dj_yaw in (19800, 20500, 21014, 21600):
        for j_mode in ('j1', 'jk'):
            for star_jdist in (120, 180, 260):
                C.restore_mutable(jp_gen, gj, ch3)
                seq = []; st = 0; prev_a = False; jk_c = 0; on2f_k = None; star_k = None; exit_k = None
                for k in range(320):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if sj.stars >= 27:
                        if star_k is None: star_k = k
                        p = GamePad(0, 0, 0)
                    elif st == 0:
                        # Recover & steer toward (1277.6, 687.7) — or if already airborne/landing at x>1180, immediate DJ!
                        dx = UX - px; dz = UZ - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if math.hypot(dx, dz) > 50 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if act in (0x00880456, 0x00000478, 0x0188088a):
                            p = GamePad(0x8000 if (act == 0x00880456 and not prev_a) else 0, sx, sy)
                        elif act in (0x04000470, 0x04000471) and px >= 1200 and pz <= 760:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 2
                        elif k >= j1_k and act == 0x04000440 and not prev_a and px < 1180:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 1; jk_c = 1
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 1:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        if act in (0x04000470, 0x04000471):
                            p = GamePad(0x8000, sx, sy); st = 2
                        elif j_mode == 'jk' and jk_c == 1 and act == 0x03000880:
                            jk_c = 2; p = GamePad(0x4000, sx, sy)
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 2:
                        if act == 0x000008a7:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 3
                        elif act == 0x03000881:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            b = 0 if (px > 1520 or (py > 450 and px > 1420)) else 0x8000
                            p = GamePad(b, sx, sy)
                        else:
                            # If cutscene froze Mario or DJ missed, fallback after cutscene!
                            if py < 10 and k > 120:
                                st = 0
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            p = GamePad(0, sx, sy)
                    elif st == 3:
                        if act == 0x03000886:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif py >= 800 and px < 1400:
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
                            if py < 200: break
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    if sj.level == 26:
                        exit_k = len(seq); break
                if exit_k is not None:
                    dur = rel3 + exit_k
                    if best_sol is None or dur < best_sol[0]:
                        best_sol = (dur, seq, on2f_k, star_k, (j1_k, dj_yaw, j_mode, star_jdist))

if best_sol is not None:
    dur, seq, on2f_k, star_k, cfg = best_sol
    full = list(ck1) + h2_pads + h3_pads + seq
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p75.m64'
    C.save_m64(out, hdr22, full)
    print(f"\n*** BOOM!! V023 L26A1 27* SOLVED {out}!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} star={star_k} cfg={cfg} ***", flush=True)
else:
    print("Hit #3 saved, inspect climb!", flush=True)
