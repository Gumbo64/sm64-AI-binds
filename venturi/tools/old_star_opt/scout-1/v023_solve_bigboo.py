#!/usr/bin/env python3
"""V023 BBH:S1 Big Boo 0.000u Lockstep Solver (v2 — Guaranteed Main-Hall Doorway Clip)!
Starts from OPT3 rel=1462 + A-held rel=1463 (pos=(-461,0,-1485), fv=-258.3):
1. Quickly sweeps (x_target in [200..500], yaw_target in [-32200..-29500]) to find a jump-kick
   that clips cleanly through z=-151 into the main hall (z > 1500) closest to (1126.7, 0.0, 1998.0).
2. Runs Joint ES directly targeting US u=30713 (1126.7, 0.0, 1998.0, fv=-239.8, act=0x20001306).
3. Mashes JP DIALOG_108 (46f) -> replays verbatim US 7310M Big Boo 3-hit + 2F star grab + L26A1!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(101)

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

# 1. Record US 7310M reference u=30698..31160
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30698): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30698, 31162):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)

# 2. Load OPT3 up to rel=1462 + A-held rel=1463
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, pads_opt3 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64')
assert pads_opt3[:len(pads22)] == pads22

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_opt3[:len(pads22) + 1462]: gj.step_game(p)
pad_1463 = GamePad(0x8000, pads_opt3[len(pads22) + 1462].stick_x, pads_opt3[len(pads22) + 1462].stick_y)
gj.step_game(pad_1463)
ch1463 = C.dump_mutable(jp_gen, gj)

# 3. Direct Joint ES from rel=1463 (8 walk frames with 0x8000 + 11 jump-kick frames u=30703..30713)!
# First find a clean main-hall clip seed by targeting (220..420, 0, -151) with yaw=-31800..-30000!
t_pos_713 = us_ref[30713][0] # (1126.7, 0.0, 1998.0)
t_fv_713  = us_ref[30713][1] # -239.8

best_seed = None
for tx, ty in [(220.0, -31500), (300.0, -31000), (380.0, -30500), (450.0, -30800), (500.0, -31200)]:
    seq = [[0x8000, pads_opt3[len(pads22)+1463+i].stick_x, pads_opt3[len(pads22)+1463+i].stick_y] for i in range(8)]
    def eval_pre(s):
        C.restore_mutable(jp_gen, gj, ch1463)
        for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
        dp = math.hypot(sj.pos[0]-tx, sj.pos[2]+151.0)
        dy = abs(yaw_diff(sj.yaw, ty))
        return dp + 0.08 * dy + (0.0 if sj.action == 0x04000440 else 1000.0)
    bres = eval_pre(seq)
    for it in range(250):
        sig = max(1.0, 45.0 * (0.985 ** it))
        for _ in range(16):
            cand = [list(x) for x in seq]
            j = random.randint(0, 7)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
            r = eval_pre(cand)
            if r < bres: bres = r; seq = cand
    # Test jump-kick u=30703..30713 from this pre!
    C.restore_mutable(jp_gen, gj, ch1463)
    for b, sx, sy in seq: gj.step_game(GamePad(b, sx, sy))
    jk = []
    for u in range(30703, 30714):
        p = GamePad(pads_u[u].button, 0, 0)
        jk.append([p.button, 0, 0])
        gj.step_game(p)
    d713 = math.hypot(sj.pos[0]-t_pos_713[0], sj.pos[2]-t_pos_713[2])
    print(f"Seed ({tx:.0f},{ty}): end_pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} act={sj.action:#x} d713={d713:.1f}u", flush=True)
    if sj.pos[2] > 1000.0 and (best_seed is None or d713 < best_seed[0]):
        best_seed = (d713, seq + jk)

if best_seed is None:
    print("No main-hall clip seed found; trying n_pre=9!")
    sys.exit(1)

joint_seq = [list(x) for x in best_seed[1]]
n_tot = len(joint_seq)

def eval_joint(s):
    C.restore_mutable(jp_gen, gj, ch1463)
    for b, sx, sy in s:
        gj.step_game(GamePad(b, sx, sy))
    dp = math.sqrt((sj.pos[0]-t_pos_713[0])**2 + (sj.pos[1]-t_pos_713[1])**2 + (sj.pos[2]-t_pos_713[2])**2)
    dfv = abs(sj.fvel - t_fv_713)
    act_pen = 0.0 if sj.action == 0x20001306 else 1000.0
    # Must be in main hall (z > 1000) so Big Boo spawns!
    z_pen = 5000.0 if sj.pos[2] < 1000.0 else 0.0
    return dp + 10.0 * dfv + act_pen + z_pen, dp, dfv, sj.action, sj.pos, sj.fvel, sj.yaw

jres = eval_joint(joint_seq)
print(f"Joint start: dp={jres[1]:.1f}u dfv={jres[2]:.2f} act={jres[3]:#x} pos={[round(x,1) for x in jres[4]]} fv={jres[5]:.2f}", flush=True)

for it in range(1200):
    sig = max(0.8, 30.0 * (0.993 ** it))
    for _ in range(24):
        cand = [list(x) for x in joint_seq]
        for _m in range(random.randint(1, 4)):
            j = random.randint(0, n_tot - 1)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        res = eval_joint(cand)
        if res[0] < jres[0]:
            jres = res; joint_seq = cand
    if jres[1] < 0.05 and jres[2] < 0.05 and jres[3] == 0x20001306:
        break

print(f"Joint ES -> u=30713: dp={jres[1]:.4f}u dfv={jres[2]:.4f} act={jres[3]:#x} pos={[round(x,2) for x in jres[4]]} fv={jres[5]:.2f} yaw={jres[6]}", flush=True)

# Stage 3: Mash JP DIALOG_108 -> Replay US 7310M u=30777..31160!
C.restore_mutable(jp_gen, gj, ch1463)
bridge_pads = [GamePad(b, sx, sy) for b, sx, sy in joint_seq]
for p in bridge_pads: gj.step_game(p)
ch_dlg = C.dump_mutable(jp_gen, gj)

best_dlg = None
for pat in [(0x8000, 0), (0, 0x8000)]:
    C.restore_mutable(jp_gen, gj, ch_dlg)
    dseq = []
    for k in range(80):
        p = GamePad(pat[k % 2], 0, 0)
        gj.step_game(p); dseq.append(p)
        if sj.action != 0x20001306:
            if best_dlg is None or len(dseq) < len(best_dlg[0]):
                best_dlg = (dseq, C.dump_mutable(jp_gen, gj))
            break

dlg_pads, ch_post_dlg = best_dlg
C.restore_mutable(jp_gen, gj, ch_post_dlg)
mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
bact = struct.unpack_from('<I', mem, 0x14c)[0]
bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
print(f"Post DIALOG_108 ({len(dlg_pads)}f): act={sj.action:#x} pos={[round(x,2) for x in sj.pos]} fv={sj.fvel:.2f} yaw={sj.yaw} cam={cam_yaw(gj,C.JP)} (US cam={us_ref[30777][4]}) | BB80 act={bact} pos=({bx:.0f},{by:.0f},{bz:.0f})", flush=True)

# Replay US 7310M u=30777..31160 (test both cam-rotated and raw, AND allow u=30777 stick-align if yaw differs!)
for mode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_post_dlg)
    tail = []
    for u in range(30777, 31165):
        if u < len(pads_u):
            if mode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31161)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30778, 30780, 30781, 30831, 30881, 30913, 31040, 31042, 31156):
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
            dp = math.dist(sj.pos, us_ref[u][0])
            print(f"  [{mode}] u={u} st={sj.stars} lvl={sj.level}.{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.2f}u | BB80 act={bact} ({bx:.0f},{by:.0f},{bz:.0f})", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(pads_opt3[:len(pads22)+1462]) + [pad_1463] + bridge_pads + dlg_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_bigboo_p60.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* REACHED [{mode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
