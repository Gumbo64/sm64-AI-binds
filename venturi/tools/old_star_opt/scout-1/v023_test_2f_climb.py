#!/usr/bin/env python3
"""V023 BBH:S1:
1. Hit #2 from SOUTH of Big Boo (951, 50, 1516) -> knocks Big Boo NORTH to z~1000!
2. Hit #3 at k=48 right near (1050, 0, 900) heading NE!
3. Clean Double-Jump (0x03000881) into East Wall (1588, 465, 515) -> Wall-Kick (y=879) -> 2F (y=819) -> Star S1 (980, 1100, 250) -> L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT1 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64'
CKPT3 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64'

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

# Check Mario's recovery right after Hit #1 (first 16 frames)
print("Post-Hit1 recovery trace:")
for k in range(16):
    gj.step_game(GamePad(0, 0, 0))
    if k < 10:
        print(f"  k={k} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw}")

# Wait: Mario hits Big Boo #1 with negative fv jump-kick, lands at k=3..4!
# Let's run SOUTH-EAST right after landing (k>=3) using a Long Jump (Z+A) to z~1800, then turn NORTH and Hit #2!
best_h2 = None
for lj_k in (5, 7, 9, 11, 13, 99):
    for wp_x, wp_z in [(1220, 1780), (1180, 1850), (1050, 1900), (720, 1800), (780, 1880), (1180, 1680)]:
        for sw_k in (32, 36, 40):
            for atk_k in (45, 47, 48):
                C.restore_mutable(jp_gen, gj, ch_h1)
                seq = []; hit_at = None; saw_act1 = False
                for k in range(54):
                    cy = cam_yaw(gj, C.JP)
                    if k < 4:
                        p = GamePad(0, 0, 0)
                    elif k < sw_k:
                        dx = wp_x - sj.pos[0]; dz = wp_z - sj.pos[2]
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if k == lj_k: b = 0x2000
                        elif k == lj_k + 1: b = 0xa000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
                        bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
                        dx = bx - sj.pos[0]; dz = bz - sj.pos[2]
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x4000 if k == atk_k else 0
                        p = GamePad(b, sx, sy)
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
                    # Prefer bz2 <= 1150 (NORTH!) and earliest hit_at!
                    sc = hit_at * 30.0 + math.hypot(bx2 - 1050.0, bz2 - 900.0)
                    if bhp2 == 1 and (best_h2 is None or sc < best_h2[0]):
                        best_h2 = (sc, hit_at, (bx2, by2, bz2), seq, ch_h2, mp2, (lj_k, wp_x, wp_z, sw_k, atk_k))

assert best_h2 is not None
_, h2_k, bb2, h2_pads, ch_h2, mp2, h2_cfg = best_h2
rel2 = rel1 + len(h2_pads)
print(f"BEST HIT #2 @ rel={rel2} (k={h2_k}) cfg={h2_cfg}: BB80 settles at {[round(x,1) for x in bb2]}, Mario={[round(x,1) for x in mp2]}", flush=True)

# Step 2: Hit #3 at k=48..50 right near bb2, heading NE toward (1277.6, 0, 687.7)!
best_h3 = None
for wp_off in [(-220, 180), (-150, 150), (-100, 220), (0, 220), (-250, 100), (100, 180), (-180, 60)]:
    for mode in ('jk', 'dive', 'punch'):
        for atk_k in (44, 46, 47, 48, 49):
            C.restore_mutable(jp_gen, gj, ch_h2)
            seq = []; hit_at = None; saw_act1 = False
            for k in range(54):
                cy = cam_yaw(gj, C.JP)
                mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
                if k < atk_k - 10:
                    tx = bb2[0] + wp_off[0]; tz = bb2[2] + wp_off[1]
                    dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    b = 0x8000 if (sj.action in (0x00880456, 0x00000478) and k % 2 == 0) else 0
                    p = GamePad(b, sx, sy)
                else:
                    tx = bx + (60.0 if mode == 'jk' else 0.0)
                    tz = bz - (40.0 if mode == 'jk' else 0.0)
                    dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    if mode == 'jk':
                        if k == atk_k - 2: b = 0x8000
                        elif k == atk_k - 1: b = 0x4000
                        else: b = 0
                    elif mode == 'dive':
                        b = 0x4000 if k == atk_k - 1 else 0
                    else:
                        b = 0x4000 if k == atk_k else 0
                    p = GamePad(b, sx, sy)
                gj.step_game(p); seq.append(p)
                bact2 = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0]
                if bact2 == 1: saw_act1 = True
                if saw_act1 and bact2 == 3:
                    hit_at = k; break
            if hit_at is not None:
                ch_h3 = C.dump_mutable(jp_gen, gj)
                mp = sj.pos; mact = sj.action; mfv = sj.fvel; myaw = sj.yaw
                gj.step_game(GamePad(0, 0, 0))
                bhp3 = struct.unpack_from('<i', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x184)[0]
                if bhp3 == 0:
                    dist_ew = math.hypot(mp[0] - 1277.6, mp[2] - 687.7)
                    pen = 0 if mact in (0x018008ac, 0x04000440) else 150
                    sc = hit_at * 50.0 + dist_ew + pen
                    if best_h3 is None or sc < best_h3[0]:
                        best_h3 = (sc, hit_at, mode, seq, ch_h3, mp, mact, mfv, myaw)

assert best_h3 is not None
_, h3_k, h3_mode, h3_pads, ch_h3, mp3, mact3, mfv3, myaw3 = best_h3
rel3 = rel2 + len(h3_pads)
print(f"BEST HIT #3 ({h3_mode}, DEAD hp=0) @ rel={rel3} (k={h3_k}): Mario={[round(x,1) for x in mp3]} act={mact3:#x} fv={mfv3:.1f} yaw={myaw3}", flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64', hdr22, list(ck1_pads) + h2_pads + h3_pads)

# Step 3: Exact 2-stage climb from ch_h3:
#   Stage 3A: Reach (1240..1310, 0, 650..720) -> Single-Jump -> land -> DOUBLE-JUMP (0x03000881) at yaw~21014 into East Wall (1588, 465, 515)
#             -> Wall-Kick (0x03000886) holding A until y>=850 -> Dive (0xc000) onto 2F ledge (y=819)!
#   Stage 3B: On 2F (y>=800), run to (980, 250) and Double-Jump/Sideflip/Jump-Dive into Star S1 (980, 1100, 250) -> wait for L26A1!
best_2f = None
for j1_dist in (220, 270, 320, 370, 420):
    for launch_x, launch_z in [(1277, 687), (1250, 700), (1300, 660), (1230, 720)]:
        for dj_yaw in (20000, 21014, 22000):
            C.restore_mutable(jp_gen, gj, ch_h3)
            seq = []; state = 0; max_y = 0.0; on2f_k = None; star_k = None; exit_k = None
            prev_a = False
            for k in range(340):
                cy = cam_yaw(gj, C.JP)
                act = sj.action; px, py, pz = sj.pos
                if py > max_y: max_y = py
                if sj.stars >= 27:
                    if star_k is None: star_k = k
                    p = GamePad(0, 0, 0)
                elif sj.level == 26:
                    exit_k = k; break
                elif state == 0:
                    # Run to launch point; when within j1_dist, tap Single Jump (1f A) -> land -> Double Jump!
                    dx = launch_x - px; dz = launch_z - pz
                    dist = math.hypot(dx, dz)
                    if act == 0x03000881: # DOUBLE JUMP active!
                        state = 1
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        p = GamePad(0x8000, sx, sy)
                    elif act in (0x04000470, 0x04000471): # JUMP_LAND -> DOUBLE JUMP!
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        p = GamePad(0x8000, sx, sy)
                    elif act == 0x03000880: # SINGLE JUMP -> release A so we land quickly at launch spot!
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if dist > 50 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    elif act in (0x00880456, 0x00000478, 0x0188088a): # dive/slide -> rollout
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                    else:
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if dist > 60 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        # Trigger Single Jump when approaching launch_x, launch_z at walking speed
                        want_j1 = (dist < j1_dist and act == 0x04000440 and sj.fvel > 20.0 and not prev_a)
                        p = GamePad(0x8000 if want_j1 else 0, sx, sy)
                elif state == 1:
                    # In Double Jump -> hit East Wall (x~1588) -> Wall-Kick!
                    if act == 0x000008a7: # AIR_HIT_WALL!
                        sx, sy = stick_for_yaw(-21014, cy, 127)
                        p = GamePad(0x8000, sx, sy)
                        state = 2
                    elif act == 0x03000881:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        p = GamePad(0x8000, sx, sy)
                    else:
                        # Missed wall -> reset to state 0
                        state = 0
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        p = GamePad(0, sx, sy)
                elif state == 2:
                    # Wall-Kick Air -> hold A until y>=850, then Dive onto 2F (x<=1400, z~460)!
                    dx = 980.0 - px; dz = 250.0 - pz
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    if act == 0x03000886: # WALL_KICK_AIR
                        sx, sy = stick_for_yaw(-21014, cy, 127)
                        b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                        p = GamePad(b, sx, sy)
                    elif py >= 800:
                        state = 3
                        if on2f_k is None: on2f_k = k
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    else:
                        # Dropped off -> back to state 0
                        if py < 200: state = 0
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                else:
                    # On 2F (y >= 800)! Grab Star S1 at (980, 1100, 250)!
                    dx = 980.0 - px; dz = 250.0 - pz
                    dist = math.hypot(dx, dz)
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    if act in (0x00880456, 0x00000478): # dive slide -> rollout
                        p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                    elif act == 0x0100088c: # dive rollout / airborne toward star
                        p = GamePad(0xa000 if dist < 95 else 0, sx, sy) # GP right under/at star!
                    elif act in (0x04000470, 0x04000471): # JUMP_LAND -> Double Jump!
                        p = GamePad(0x8000, sx, sy)
                    elif act in (0x03000880, 0x03000881): # Jumping up to star
                        p = GamePad(0x8000, sx, sy)
                    elif py < 835 and dist < 240:
                        p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                    else:
                        p = GamePad(0, sx, sy)
                prev_a = bool(p.button & 0x8000)
                gj.step_game(p); seq.append(p)
                if sj.level == 26:
                    exit_k = len(seq)
                    break
            if exit_k is not None:
                dur = rel3 + exit_k
                print(f"*** SOLVED V023 L26A1!! dur={dur} (delta={dur-1842:+d}f) on2f={on2f_k} star={star_k} cfg=({j1_dist},{launch_x},{launch_z},{dj_yaw}) ***", flush=True)
                if best_2f is None or dur < best_2f[0]:
                    best_2f = (dur, seq, (j1_dist, launch_x, launch_z, dj_yaw))
            elif best_2f is None and max_y > 700:
                print(f"  near-hit: max_y={max_y:.1f} on2f={on2f_k} star={star_k} end=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:#x} cfg=({j1_dist},{launch_x},{launch_z},{dj_yaw})", flush=True)

if best_2f is not None:
    dur, seq, cfg = best_2f
    full = list(ck1_pads) + h2_pads + h3_pads + seq
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_fast.m64'
    C.save_m64(out, hdr22, full)
    print(f"SAVED {out}: len={len(full)} dur={dur} delta={dur-1842:+d}f (saved {2305-dur:+d}f vs OPT3!)", flush=True)
else:
    print("No full solve yet — inspect trace!", flush=True)
