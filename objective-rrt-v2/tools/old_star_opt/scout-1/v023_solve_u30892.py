#!/usr/bin/env python3
"""V023 BBH:S1 Exact Close via Hit #2 NE -> BB80=(1179, 60, 1170) -> Hit #3 Jump-Kick grazing BB80
-> Land DEAD ON US u=30892 (1277.6, 0.0, 687.7, fv=35.0, yaw=21014, act=0x04000471, BB.hp=0)
-> Verbatim US pads_u[30893..31156] (Double Jump -> East Wall-Kick -> Pre-Cutscene 2F -> 9f Star Grab -> L26A1)!!
Target: dur ~ 1,917f (+75f, SAVING ~388f vs OPT3 2,305f!)
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(123)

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

# 1. US reference u=30890..31165
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30890): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30890, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
t_pos, t_fv, _, t_yaw, t_cam, t_act, _, _ = us_ref[30892]

# 2. Load v023_hit1_ckpt.m64 and apply PROVEN NE Hit #2 (wx=1350, br=38, face=29000, atk=56 -> k=58, BB80=(1179, 1170))!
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
print(f"NE Hit #2 @ rel={rel2}: Mario={[round(x,1) for x in sj.pos]} act={sj.action:#x}", flush=True)

# 3. Stage C (56..61 frames): Rollout cleanly from ACT_DIVE (0x0188088a), run to (980..1140, 860..960),
#    Jump-Kick at k=48/49 facing yaw=21014 (hitting Big Boo (1179, 1170) -> hp=0!)
#    and land DEAD ON US u=30892 (1277.6, 0.0, 687.7, fv=35.0, yaw=21014, act=0x04000471)!
best_c = None
for n_c in (58, 59, 60):
    for wp_x, wp_z in [(840, 1040), (900, 1020), (960, 1000), (880, 1120), (960, 1100), (1020, 1060)]:
        for k_sw in (38, 41, 44):
            for jk_k in (48, 49, 50):
                C.restore_mutable(jp_gen, gj, ch2)
                seq = []; prev_a = False
                for k in range(n_c):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if act in (0x00880456, 0x00000478, 0x0188088a):
                        dx = wp_x - px; dz = wp_z - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x8000 if (act == 0x00880456 and not prev_a) else 0
                        p = GamePad(b, sx, sy)
                    elif k < k_sw:
                        dx = wp_x - px; dz = wp_z - pz
                        dist = math.hypot(dx, dz)
                        if dist > 45:
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                        else:
                            sx, sy = (0, 0) # wait right at launch point until k_sw!
                        p = GamePad(0, sx, sy)
                    else:
                        sx, sy = stick_for_yaw(21014, cy, 127)
                        if k == jk_k - 1: b = 0x8000
                        elif k == jk_k: b = 0x4000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append([p.button, p.stick_x, p.stick_y])
                mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bact = struct.unpack_from('<I', mem, 0x14c)[0]
                bhp = struct.unpack_from('<i', mem, 0x184)[0]
                dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
                dfv = abs(sj.fvel - t_fv)
                dy = abs(yaw_diff(sj.yaw, t_yaw))
                ap = 0.0 if sj.action in (0x04000470, 0x04000471) else 600.0
                sc = dp + 6.0 * dfv + 0.04 * dy + ap + (0.0 if bhp == 0 else 3000.0)
                if best_c is None or sc < best_c[0]:
                    best_c = (sc, n_c, jk_k, bact, bhp, dp, dfv, dy, sj.pos, sj.fvel, sj.yaw, sj.action, seq)

print(f"Stage C seed (n={best_c[1]}, jk={best_c[2]}): BB=(a{best_c[3]},hp{best_c[4]}) dp={best_c[5]:.1f}u dfv={best_c[6]:.1f} dy={best_c[7]} pos={[round(x,1) for x in best_c[8]]} fv={best_c[9]:.1f} yaw={best_c[10]} act={best_c[11]:#x}", flush=True)

# ES polish Stage C onto EXACT US u=30892 (1277.6, 0.0, 687.7, fv>=33.5, yaw=21014, act=0x04000471, BB.hp=0)!
c_seq = best_c[12]
def eval_c(s):
    C.restore_mutable(jp_gen, gj, ch2)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
    bact = struct.unpack_from('<I', mem, 0x14c)[0]
    bhp = struct.unpack_from('<i', mem, 0x184)[0]
    dp = math.sqrt((sj.pos[0]-t_pos[0])**2 + (sj.pos[1]-t_pos[1])**2 + (sj.pos[2]-t_pos[2])**2)
    dfv = abs(sj.fvel - t_fv)
    dy = abs(yaw_diff(sj.yaw, t_yaw))
    ap = 0.0 if sj.action in (0x04000470, 0x04000471) else 1000.0
    return dp + 8.0 * dfv + 0.05 * dy + ap + (0.0 if bhp == 0 else 4000.0), dp, dfv, dy, bact, bhp, sj.pos, sj.fvel, sj.yaw, sj.action

cres = eval_c(c_seq)
for it in range(400):
    sig = max(0.8, 35.0 * (0.99 ** it))
    for _ in range(16):
        cand = [list(x) for x in c_seq]
        if random.random() < 0.35:
            a = random.randint(0, len(cand)-1); b = min(len(cand), a + random.randint(1, 10))
            dsx = int(round(random.gauss(0, sig))); dsy = int(round(random.gauss(0, sig)))
            for j in range(a, b):
                cand[j][1] = max(-128, min(127, cand[j][1] + dsx))
                cand[j][2] = max(-128, min(127, cand[j][2] + dsy))
        else:
            for _m in range(random.randint(1, 4)):
                j = random.randint(0, len(cand)-1)
                cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_c(cand)
        if r[0] < cres[0]: cres = r; c_seq = cand
    if cres[1] < 0.8 and cres[2] < 0.8 and cres[3] < 40 and cres[5] == 0 and cres[9] in (0x04000470, 0x04000471):
        break

print(f"Stage C ES u=30892: dp={cres[1]:.2f}u dfv={cres[2]:.2f} dy={cres[3]} BB=(a{cres[4]},hp{cres[5]}) act={cres[9]:#x} pos={[round(x,1) for x in cres[6]]} fv={cres[7]:.1f} yaw={cres[8]}", flush=True)
c_pads = [GamePad(b, sx, sy) for b, sx, sy in c_seq]
C.restore_mutable(jp_gen, gj, ch2)
for p in c_pads: gj.step_game(p)
ch_892 = C.dump_mutable(jp_gen, gj)

# 4. Replay verbatim US pads_u[30893..31175] -> Double Jump -> East Wall-Kick -> Pre-Cutscene 2F -> 9f Star Grab -> L26A1!!
# Note: since Big Boo may enter act=4 (cutscene) 1-3f earlier or later than u=30913, detect cutscene start & pause US index during cutscene!
for rmode in ('sync', 'rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_892)
    tail = []
    u = 30893
    prev_pos = sj.pos
    in_cut = False
    for step_k in range(320):
        if rmode == 'sync':
            # Detect cutscene freeze: hold u=30914..31030 while frozen, resume u=31031 when unfrozen!
            bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
            if bact == 4 and not in_cut:
                in_cut = True
            if in_cut and sj.pos == prev_pos and step_k > 5:
                p = pads_u[30920] # frozen cutscene frame
            else:
                if in_cut and u < 31031:
                    u = 31031 # jump straight to post-cutscene star grab!
                if u < len(pads_u):
                    dcam = yaw_diff(us_ref[min(u-1, 31164)][4], cam_yaw(gj, C.JP))
                    p = rotate_pad(pads_u[u], dcam)
                    u += 1
                else:
                    p = GamePad(0, 0, 0)
        elif rmode == 'rot':
            if u < len(pads_u):
                dcam = yaw_diff(us_ref[min(u-1, 31164)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
                u += 1
            else: p = GamePad(0, 0, 0)
        else:
            p = pads_u[u] if u < len(pads_u) else GamePad(0, 0, 0)
            u += 1
        prev_pos = sj.pos
        gj.step_game(p); tail.append(p)
        if step_k in (11, 12, 20, 140, 148, 263):
            print(f"  [{rmode}] k={step_k:3d} u={u} st={sj.stars} L{sj.level}A{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(ck1) + h2_pads + c_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p75.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* SOLVED [{rmode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
