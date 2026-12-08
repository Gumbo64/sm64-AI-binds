#!/usr/bin/env python3
"""V023 BBH:S1 Big Boo 0.000u Lockstep Bridge!
Starts from OPT3 rel=1463 (after slot 76 DIALOG_107, pos=(-461,0,-1485), fv=-258.3, slot 79 dying),
steers Mario at BLJ speed directly to US u=30777 (1126.7, 0.0, 1998.0, fv=-239.8) as DIALOG_108 triggers,
then replays verbatim US 7310M Big Boo 3-hit + 2F wall-kick star grab + L26A1 exit (u=30777..31156)!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(42)

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x06, 2))[0] if ptr else 0

def rotate_pad(p, dcam):
    if p.stick_x == 0 and p.stick_y == 0:
        return p
    rad = dcam * math.pi / 32768.0
    mag = math.hypot(p.stick_x, p.stick_y)
    a = math.atan2(p.stick_x, -p.stick_y) + rad
    return GamePad(p.button, max(-128, min(127, int(round(mag * math.sin(a))))),
                             max(-128, min(127, int(round(-mag * math.cos(a))))))

# 1. Record US 7310M reference states u=30776..31160
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30776): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30776, 31162):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
print(f"US u=30777: pos={[round(x,1) for x in us_ref[30777][0]]} fv={us_ref[30777][1]:.1f} yaw={us_ref[30777][3]} cam={us_ref[30777][4]}", flush=True)
print(f"US u=30778: pos={[round(x,1) for x in us_ref[30778][0]]} fv={us_ref[30778][1]:.1f} yaw={us_ref[30778][3]} cam={us_ref[30778][4]}", flush=True)
print(f"US u=30780: pos={[round(x,1) for x in us_ref[30780][0]]} fv={us_ref[30780][1]:.1f} yaw={us_ref[30780][3]} cam={us_ref[30780][4]}", flush=True)

# 2. Load OPT3 up to rel=1463 (post slot 76 DIALOG_107) AND rel=1524 (post slot 79 DIALOG_108)
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, pads_opt3 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64')
assert pads_opt3[:len(pads22)] == pads22

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_opt3[:len(pads22) + 1463]: gj.step_game(p)
ch1463 = C.dump_mutable(jp_gen, gj)
print(f"JP rel=1463: pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} yaw={sj.yaw} cam={cam_yaw(gj,C.JP)} act={sj.action:#x}", flush=True)

# Check Big Boo slot 80 state at rel=1463..1526 in OPT3!
for k in range(1463, 1525):
    gj.step_game(pads_opt3[len(pads22)+k])
    if k in (1475, 1476, 1477, 1523, 1524):
        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
        bact = struct.unpack_from('<I', mem, 0x14c)[0]
        bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
        print(f"  OPT3 rel={k+1}: m=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act={sj.action:#x} | BB80 act={bact} pos=({bx:.0f},{by:.0f},{bz:.0f})", flush=True)
ch1524 = C.dump_mutable(jp_gen, gj)

# 3. Quick steering probe from rel=1463: fly at fv=-258.3 toward (1126.7, 0.0, 1998.0) across rel=1464..1485!
# Remember: when fv < 0, Mario moves OPPOSITE to face_angle[1] (i.e. along yaw + 32768)!
# To move from (-461, -1485) to (1126.7, 1998.0): dx=+1587.7, dz=+3483.0 -> travel angle = atan2(1587.7, 3483.0) = +24.5 deg = +4460!
# So Mario wants face_angle[1] = 4460 - 32768 = -28308!
# Also note: we can jump on rel=1475 (or stay airborne!) so DIALOG_108 doesn't interrupt until Mario lands at (1126.7, 0.0, 1998.0)!
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

# Test pure steering from rel=1463 toward (1126.7, 0, 1998.0) with optional jump!
best_land = None
for jump_k in (None, 10, 11, 12, 13, 14):
    for ty in range(-31000, -24000, 500):
        C.restore_mutable(jp_gen, gj, ch1463)
        seq = []
        dlg_hit = False
        for k in range(30):
            cy = cam_yaw(gj, C.JP)
            sx, sy = stick_for_yaw(ty, cy, 127)
            btn = 0x8000 if (jump_k is not None and k == jump_k) else 0
            if sj.action == 0x20001306:
                dlg_hit = True
                break
            p = GamePad(btn, sx, sy)
            gj.step_game(p); seq.append(p)
        if dlg_hit:
            d = math.hypot(sj.pos[0]-1126.7, sj.pos[2]-1998.0)
            if best_land is None or d < best_land[0]:
                best_land = (d, k, jump_k, ty, sj.pos, sj.fvel, list(seq))
if best_land:
    print(f"Best coarse rel=1463->DIALOG_108: d={best_land[0]:.1f}u k={best_land[1]} jump_k={best_land[2]} ty={best_land[3]} pos={[round(x,1) for x in best_land[4]]} fv={best_land[5]:.1f}", flush=True)

# ALSO test from rel=1524 (post DIALOG_108, pos=(769,0,-151), fv=-207.3): fly straight to (1126.7, 0, 1998.0) in ~10f!
# dx = 1126.7 - 769 = +357.7, dz = 1998 - (-151) = +2149 -> travel angle = atan2(357.7, 2149) = +1720 -> face_yaw = -31048!
best_1524 = None
for nsteps in range(7, 16):
    for ty in range(-32768, -28000, 300):
        C.restore_mutable(jp_gen, gj, ch1524)
        for k in range(nsteps):
            cy = cam_yaw(gj, C.JP)
            sx, sy = stick_for_yaw(ty, cy, 127)
            gj.step_game(GamePad(0, sx, sy))
        d = math.hypot(sj.pos[0]-1126.7, sj.pos[2]-1998.0)
        if best_1524 is None or d < best_1524[0]:
            best_1524 = (d, nsteps, ty, sj.pos, sj.fvel)
if best_1524:
    print(f"Best coarse rel=1524->(1126.7,1998): d={best_1524[0]:.1f}u n={best_1524[1]} ty={best_1524[2]} pos={[round(x,1) for x in best_1524[3]]} fv={best_1524[4]:.1f}", flush=True)

# ALSO check hitting Big Boo DIRECTLY from rel=1524 -> (1000, 50, 1000) in 6 frames!
for nsteps in range(4, 10):
    for ty in range(-32000, -28000, 400):
        C.restore_mutable(jp_gen, gj, ch1524)
        for k in range(nsteps):
            cy = cam_yaw(gj, C.JP)
            sx, sy = stick_for_yaw(ty, cy, 127)
            gj.step_game(GamePad(0, sx, sy))
        d = math.hypot(sj.pos[0]-1120.7, sj.pos[2]-1076.4)
        if d < 120:
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            print(f"  Direct rel=1524->BB80 n={nsteps} ty={ty} pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} d={d:.1f}u BB80.act={bact}", flush=True)
            break
