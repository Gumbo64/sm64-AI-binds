#!/usr/bin/env python3
"""V023 BBH:S1 Fast Closer from cached v023_hit1_ckpt.m64 (rel=1539, BB80 hp=2):
1. Hit #2 at rel=1588 (proven!) -> BB80 hp=1 settles at (722.8, 50.0, 1947.0).
2. Hit #3 at rel=1637 (49f later!) -> BB80 hp=0 dies at rel=1669, spawns Star S1 at (980, 1100, 250)!
3. During 32f Big Boo death, Long-Jump north-east right to the East Wall (1277, 0, 687) -> Double-Jump + Wall-Kick up to 2F!
4. Grab Star S1 (980, 1100, 250) -> exit L26A1!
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

# 1. Proven Hit #2 at k=48 (rel=1588)!
best_h2 = None
for wp_x, wp_z in [(1180, 1680), (1100, 1680), (1250, 1650), (1150, 1580)]:
    for start_atk in (0, 2, 4):
        C.restore_mutable(jp_gen, gj, ch_hit1)
        seq = []
        hit_at = None; saw_act1 = False
        for k in range(52):
            cy = cam_yaw(gj, C.JP)
            if k < 14:
                p = GamePad(0, 0, 0)
            elif k < 48 - start_atk - 4:
                dx = wp_x - sj.pos[0]; dz = wp_z - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                sx, sy = stick_for_yaw(ty, cy, 127)
                p = GamePad(0, sx, sy)
            else:
                mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
                bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
                dx = bx - sj.pos[0]; dz = bz - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                sx, sy = stick_for_yaw(ty, cy, 127)
                b = 0x4000 if k == 48 - start_atk else 0
                p = GamePad(b, sx, sy)
            gj.step_game(p); seq.append(p)
            bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
            if bact == 1: saw_act1 = True
            if saw_act1 and bact == 3:
                hit_at = k
                break
        if hit_at is not None:
            ch_h2 = C.dump_mutable(jp_gen, gj)
            for _ in range(48): gj.step_game(GamePad(0, 0, 0))
            m2 = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
            bx2, by2, bz2 = struct.unpack_from('<3f', m2, 0xa0)
            bhp2 = struct.unpack_from('<i', m2, 0x184)[0]
            # Prefer smallest hit_at and smallest z (closer to north/2F!)
            sc = hit_at * 100.0 + bz2
            if best_h2 is None or sc < best_h2[0]:
                best_h2 = (sc, hit_at, bhp2, (bx2, by2, bz2), seq, ch_h2)

assert best_h2 is not None
_, hit2_k, bhp2, bb2, h2_pads, ch_h2 = best_h2
C.restore_mutable(jp_gen, gj, ch_h2)
print(f"HIT #2 @ rel={len(ckpt_pads)-len(pads22)+len(h2_pads)} (k={hit2_k}): bhp={bhp2}, BB80 settles at {[round(x,1) for x in bb2]}, Mario={[round(x,1) for x in sj.pos]}", flush=True)

# 2. Hit #3 at k=48..50 (rel~1637) -> BB80 hp=0!
# Run around/toward bb2 so Mario dives NORTH-EAST (+21000) into Big Boo on the EXACT frame BB80 becomes act=1!
best_h3 = None
for start_atk in (0, 2, 4, 6):
    for off_x, off_z in [(0, 120), (-120, 120), (-150, 0), (0, 0), (120, 100)]:
        C.restore_mutable(jp_gen, gj, ch_h2)
        seq = []
        hit_at = None; saw_act1 = False
        for k in range(54):
            cy = cam_yaw(gj, C.JP)
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
            bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            if k < 48 - start_atk - 4:
                tx = bb2[0] + off_x; tz = bb2[2] + off_z
                dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                sx, sy = stick_for_yaw(ty, cy, 127)
                # Press A if diving/sliding on ground to recover quickly!
                b = 0x8000 if (sj.action in (0x00880456, 0x00000478) and k % 2 == 0) else 0
                p = GamePad(b, sx, sy)
            else:
                dx = bx - sj.pos[0]; dz = bz - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                sx, sy = stick_for_yaw(ty, cy, 127)
                b = 0x4000 if k == 48 - start_atk else 0
                p = GamePad(b, sx, sy)
            gj.step_game(p); seq.append(p)
            bact2 = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0]
            if bact2 == 1: saw_act1 = True
            if saw_act1 and bact2 == 3:
                hit_at = k
                break
        if hit_at is not None:
            ch_h3 = C.dump_mutable(jp_gen, gj)
            # Check hp == 0!
            gj.step_game(GamePad(0, 0, 0))
            bhp3 = struct.unpack_from('<i', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x184)[0]
            sc = hit_at * 100.0 + sj.pos[2] # prefer earlier hit & further north!
            if bhp3 == 0 and (best_h3 is None or sc < best_h3[0]):
                best_h3 = (sc, hit_at, seq, ch_h3, sj.pos)

assert best_h3 is not None, "No Hit #3 found!"
_, hit3_k, h3_pads, ch_h3, m_h3 = best_h3
C.restore_mutable(jp_gen, gj, ch_h3)
print(f"HIT #3 (DEAD!! hp=0) @ rel={len(ckpt_pads)-len(pads22)+len(h2_pads)+len(h3_pads)} (k={hit3_k}): Mario={[round(x,1) for x in sj.pos]} act={sj.action:#x}", flush=True)

# 3. During Big Boo's 32f death (rel~1637..1669), recover & Long-Jump NORTH-EAST toward East Wall (1277, 0, 687) / stairs!
# Wait: save a clean checkpoint right at Hit #3 (rel~1637) AND after star-spawn (rel~1675) so atlas_search or our wall-kick script finishes in 10s!
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_dead.m64', hdr22, list(ckpt_pads) + h2_pads + h3_pads)
print(f"Saved v023_hit3_dead.m64 (rel={len(ckpt_pads)-len(pads22)+len(h2_pads)+len(h3_pads)})!", flush=True)

# Also run 35f steering toward (1277, 0, 687) (US u=30892 launch spot for East Wall-Kick to 2F!)
C.restore_mutable(jp_gen, gj, ch_h3)
run_ne = []
for k in range(36):
    cy = cam_yaw(gj, C.JP)
    dx = 1277.0 - sj.pos[0]; dz = 687.0 - sj.pos[2]
    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
    sx, sy = stick_for_yaw(ty, cy, 127)
    if sj.action in (0x00880456, 0x00000478, 0x0188088a):
        b = 0x8000 if k % 2 == 0 else 0
    elif k == 14: b = 0x2000
    elif k == 15: b = 0xa000 # Long Jump NE!
    else: b = 0
    p = GamePad(b, sx, sy)
    gj.step_game(p); run_ne.append(p)
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200), 0x14c)[0]
    if k in (10, 20, 30, 31, 32, 33, 34, 35):
        print(f"  post-H3 k={k:2d} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} BB.act={bact}", flush=True)
