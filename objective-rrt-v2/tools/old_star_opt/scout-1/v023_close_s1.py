#!/usr/bin/env python3
"""V023 BBH:S1 Complete Fast Closer from v023_hit1_ckpt.m64 (rel=1539, BB80 hp=2):
1. Run SOUTH of Big Boo (z~1750..1900) during its 48f invuln, turn NORTH, and Hit #2 NORTH at k=48 (rel=1588)
   so Big Boo settles NORTH near (950..1100, 50, 900..1050)!
2. Hit #3 at k=48 (rel=1637) with a NORTH-EAST Jump-Kick / Dive right toward US u=30892 (1277.6, 0.0, 687.7)!
3. Double-Jump -> East Wall-Kick -> Dive onto 2F (1326.9, 879.0, 445.7) BEFORE/AT Star Spawn cutscene!
4. Grab Star S1 (980, 1100, 250) -> exit L26A1 (27*, bbh_mask |= 0x01)!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT = f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64'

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
_, ckpt_pads = C.load_m64(CKPT)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ckpt_pads: gj.step_game(p)
ch_hit1 = C.dump_mutable(jp_gen, gj)
rel0 = len(ckpt_pads) - len(pads22)
print(f"Loaded v023_hit1_ckpt.m64 rel={rel0} pos={[round(x,1) for x in sj.pos]} act={sj.action:#x}", flush=True)

# Step 1: Hit #2 from SOUTH pushing Big Boo NORTH!
# At rel=1539, Mario=(950,20,1060), BB80 settles at (951,50,1516).
best_h2 = None
for wp1 in [(1180, 1680), (1100, 1720), (1250, 1750), (1220, 1820), (1150, 1880), (750, 1750), (700, 1850), (1020, 1850), (960, 1920)]:
    for sw_off in (4, 6, 8, 12):
        for atk_k in (44, 46, 48):
            C.restore_mutable(jp_gen, gj, ch_hit1)
            seq = []; hit_at = None; saw_act1 = False
            for k in range(54):
                cy = cam_yaw(gj, C.JP)
                if k < 14:
                    p = GamePad(0, 0, 0)
                elif k < atk_k - sw_off:
                    dx = wp1[0] - sj.pos[0]; dz = wp1[1] - sj.pos[2]
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    p = GamePad(0, sx, sy)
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
                for _ in range(48): gj.step_game(GamePad(0, 0, 0))
                m2 = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bx2, by2, bz2 = struct.unpack_from('<3f', m2, 0xa0)
                bhp2 = struct.unpack_from('<i', m2, 0x184)[0]
                sc = hit_at * 40.0 + math.hypot(bx2 - 1050.0, bz2 - 900.0)
                if bhp2 == 1 and (best_h2 is None or sc < best_h2[0]):
                    best_h2 = (sc, hit_at, (bx2, by2, bz2), seq, ch_h2, sj.pos)

assert best_h2 is not None, "No Hit #2 found!"
_, h2_k, bb2, h2_pads, ch_h2, _ = best_h2
C.restore_mutable(jp_gen, gj, ch_h2)
rel2 = rel0 + len(h2_pads)
print(f"HIT #2 @ rel={rel2} (k={h2_k}): BB80 settles at {[round(x,1) for x in bb2]}, Mario={[round(x,1) for x in sj.pos]}", flush=True)

# Step 2: Hit #3 at k=48..50 right near bb2, heading NORTH-EAST (toward East Wall launch (1277.6, 0, 687.7))!
# Approach from SW of bb2 so Jump-Kick (A then B) or Dive hits BB80 on k=48 and carries Mario NE!
best_h3 = None
for wp_off in [(-220, 180), (-150, 150), (-100, 220), (0, 250), (-250, 100), (100, 200)]:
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
                    # Aim between BB80 and East Wall launch (1277, 687)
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
                    # Bonus if jump-kick or walking (fast recovery)
                    pen = 0 if mact in (0x018008ac, 0x04000440) else 200
                    sc = hit_at * 50.0 + dist_ew + pen
                    if best_h3 is None or sc < best_h3[0]:
                        best_h3 = (sc, hit_at, mode, seq, ch_h3, mp, mact, mfv, myaw)

assert best_h3 is not None, "No Hit #3 found!"
_, h3_k, h3_mode, h3_pads, ch_h3, mp3, mact3, mfv3, myaw3 = best_h3
rel3 = rel2 + len(h3_pads)
print(f"HIT #3 ({h3_mode}, DEAD hp=0) @ rel={rel3} (k={h3_k}): Mario={[round(x,1) for x in mp3]} act={mact3:#x} fv={mfv3:.1f} yaw={myaw3}", flush=True)

# Save new north checkpoint!
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64', hdr22, list(ckpt_pads) + h2_pads + h3_pads)

# Step 3: Reach 2F via East Wall-Kick (wall at x~1588, z~515, 2F ledge y=819 at x<=1420, z~460)
# AND grab Star S1 at (980, 1100, 250)!
# Notice: From ANY (x, 0, z) with x~1100..1350, z~600..900:
#   Double-Jump (0x03000881) or Triple-Jump toward East Wall x=1588 (yaw ~ 21000),
#   Wall-Kick (0x03000886) at x=1588, y~450..500 -> reaches y=879 at x=1326, z=445!
# Let's test getting onto 2F right BEFORE/DURING/AFTER the star cutscene (BB80 enters act=4 ~31f after Hit #3)!
def try_wallkick_to_star(ch_start, max_run=30):
    best = None
    # Try waiting/steering toward launch zone (1250..1330, 0, 620..730), then Double-Jump or Sideflip -> East Wall-Kick -> 2F -> Star!
    for tgt_x, tgt_z in [(1277, 687), (1290, 660), (1250, 700), (1310, 640), (1260, 640)]:
        for j1_k in range(0, 24, 2):
            for j2_yaw_off in (-2000, -1000, 0, 1000, 2000):
                C.restore_mutable(jp_gen, gj, ch_start)
                seq = []
                in_air_wall = False; wk_done = False; on_2f = False
                max_y = 0.0; star_grab = None
                for k in range(280):
                    cy = cam_yaw(gj, C.JP)
                    if sj.stars >= 27:
                        if star_grab is None: star_grab = k
                        p = GamePad(0, 0, 0)
                    elif not wk_done:
                        # Phase A: recover & run to launch spot, jump 1 -> jump 2 (double jump) into East Wall x=1588!
                        if sj.action in (0x00880456, 0x00000478, 0x0188088a):
                            dx = tgt_x - sj.pos[0]; dz = tgt_z - sj.pos[2]
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000 if k % 2 == 0 else 0
                        elif sj.action == 0x000008a7: # AIR_HIT_WALL -> WALL KICK!!
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0x8000
                            wk_done = True
                        elif sj.action == 0x03000881: # DOUBLE JUMP -> steer straight into East Wall!
                            ty = 21014 + j2_yaw_off
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000 # hold A for max height!
                        elif sj.action in (0x04000470, 0x04000471): # JUMP_LAND -> immediate DOUBLE JUMP!
                            ty = 21014 + j2_yaw_off
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000
                        elif sj.action == 0x03000880: # single jump -> hold toward target
                            dx = tgt_x - sj.pos[0]; dz = tgt_z - sj.pos[2]
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0 # release A so Mario lands fast for double jump!
                        else:
                            dx = tgt_x - sj.pos[0]; dz = tgt_z - sj.pos[2]
                            dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi) if dist > 40 else (21014 + j2_yaw_off)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000 if (k == j1_k or (dist < 180 and sj.pos[1] < 5 and k > j1_k + 8)) else 0
                        p = GamePad(b, sx, sy)
                    else:
                        # Post-wallkick: steer toward Star (980, 1100, 250)!
                        dx = 980.0 - sj.pos[0]; dz = 250.0 - sj.pos[2]
                        dist = math.hypot(dx, dz)
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if sj.action == 0x03000886: # WALL_KICK_AIR
                            # Hold A until y>=860 or vy<=0, then Dive toward 2F!
                            b = 0xc000 if (sj.pos[1] >= 840 and sj.pos[0] < 1400) else 0x8000
                        elif sj.action in (0x00880456, 0x00000478): # DIVE_SLIDE
                            b = 0x8000 if k % 2 == 0 else 0
                        elif sj.pos[1] >= 800 and dist < 110 and sj.pos[1] < 1060:
                            # Right under Star (980, 1100, 250) on 2F (y=819)! Jump / Dive / GP!
                            b = 0x8000 if sj.pos[1] < 830 else 0
                        elif sj.pos[1] >= 800 and sj.pos[1] < 830 and dist < 300:
                            b = 0x8000 if k % 15 == 0 else 0
                        else:
                            b = 0
                        p = GamePad(b, sx, sy)
                    gj.step_game(p); seq.append(p)
                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                    if sj.level == 26:
                        print(f"*** SOLVED V023 L26A1!! rel={rel3 + len(seq)} (dur={rel3 + len(seq)}, delta={rel3 + len(seq) - 1842:+d}f) tgt=({tgt_x},{tgt_z}) j1={j1_k} yoff={j2_yaw_off} star_k={star_grab} ***", flush=True)
                        return seq
                if best is None or max_y > best[0]:
                    best = (max_y, wk_done, tgt_x, tgt_z, j1_k, j2_yaw_off, sj.pos, sj.action, len(seq))
    print(f"Best wall-kick attempt: max_y={best[0]:.1f} wk={best[1]} tgt=({best[2]},{best[3]}) j1={best[4]} yoff={best[5]} end_pos={[round(x,1) for x in best[6]]} act={best[7]:#x}", flush=True)
    return None

sol = try_wallkick_to_star(ch_h3)
if sol is not None:
    full = list(ckpt_pads) + h2_pads + h3_pads + sol
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p70.m64'
    C.save_m64(out, hdr22, full)
    print(f"SAVED {out} len={len(full)} dur={len(full)-len(pads22)} delta={len(full)-len(pads22)-1842:+d}f!!", flush=True)
