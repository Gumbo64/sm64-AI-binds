#!/usr/bin/env python3
"""V023 BBH:S1 High-Speed Hit #1 (k_brake=2, fv~-135) -> US u=30796 Backwards Jump-Kick SOUTH to z~1950
-> B-cancel -> Slide-Kick Hit #2 NW onto EXACT US u=30831 -> Verbatim US pads_u[30832..31156] -> L26A1 27*!
Target: dur ~ 1,913f (+71f, SAVING ~392f vs OPT3 2,305f!)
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

# 1. US reference u=30820..31165
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30820): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30820, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
t_pos_831, t_fv_831, _, t_yaw_831, t_cam_831, t_act_831, _, _ = us_ref[30831]

# 2. Load cached v023_post_dlg_ckpt.m64 (rel=1528, pos=[603.1, 0, 1920.4], fv=-235.0, BB.t=1)
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, pd_pads = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_post_dlg_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pd_pads: gj.step_game(p)
ch_pd = C.dump_mutable(jp_gen, gj)
rel_pd = len(pd_pads) - len(pads22)
cy_pd = cam_yaw(gj, C.JP)

# 3. Stage A: Hit #1 at n_al=11 (oTimer=12) on wide-open east floor (x~1050..1150, z~1050..1100)
#    keeping fv <= -110 (k_brake=2 or 3!) so Mario rockets to north wall z=50 in 6f and 180-deg BLJ-kick SOUTH!
best_h1 = None
for n_al in (10, 11):
    for k_br in (2, 3):
        seq = []
        for i in range(n_al):
            ty = min(143, -10000 + int(10143 * i / max(1, n_al - 2)))
            sx, sy = stick_for_yaw(ty, cy_pd, 127)
            b = 0xe000 if i == n_al - 1 else (0x2000 if (1 <= i <= k_br or i == n_al - 2) else 0)
            seq.append([b, sx, sy])
        def eval_h1(s):
            C.restore_mutable(jp_gen, gj, ch_pd)
            for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
            bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
            dp = math.hypot(sj.pos[0]-1100.0, sj.pos[2]-1070.0)
            dy = abs(yaw_diff(sj.yaw, 143))
            # Want fv <= -110 (strongly negative for fast return south!) AND bact==3 AND x >= 980!
            fv_pen = max(0.0, sj.fvel + 130.0) * 15.0
            if bact != 3 or sj.pos[0] < 980.0 or sj.action != 0x018008ac:
                return 5000.0 + 3.0 * dp + 0.02 * dy + fv_pen
            return 0.15 * dy + 0.3 * dp + fv_pen
        r0 = eval_h1(seq)
        for it in range(350):
            sig = max(1.0, 45.0 * (0.988 ** it))
            for _ in range(16):
                cand = [list(x) for x in seq]
                for _m in range(random.randint(1, 3)):
                    j = random.randint(0, n_al - 1)
                    cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                    cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
                r = eval_h1(cand)
                if r < r0: r0 = r; seq = cand
        C.restore_mutable(jp_gen, gj, ch_pd)
        for b, sx, sy in seq: gj.step_game(GamePad(b, sx, sy))
        bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
        if bact == 3 and sj.action == 0x018008ac and sj.fvel < -90.0:
            print(f"  H1 (n={n_al}, k_br={k_br}): pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} yaw={sj.yaw}", flush=True)
            if best_h1 is None or r0 < best_h1[0]:
                best_h1 = (r0, seq, C.dump_mutable(jp_gen, gj), sj.pos, sj.fvel, sj.yaw)

assert best_h1 is not None, "No high-speed Hit #1!"
_, h1_seq, ch_h1, hp1, hfv1, hyaw1 = best_h1
h1_pads = [GamePad(b, sx, sy) for b, sx, sy in h1_seq]
print(f"*** HIGH-SPEED HIT #1 @ rel={rel_pd+len(h1_pads)}: pos={[round(x,1) for x in hp1]} fv={hfv1:.1f} yaw={hyaw1} ***", flush=True)

# Check where Big Boo settles from this Hit #1!
C.restore_mutable(jp_gen, gj, ch_h1)
for _ in range(48): gj.step_game(GamePad(0, 0, 0))
mbb = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
bb1_pos = struct.unpack_from('<3f', mbb, 0xa0)
print(f"  BB80 settles at {[round(x,1) for x in bb1_pos]} (US: [1007.0, 50.0, 1518.0])", flush=True)

# 4. Stage B (50f: u=30782..30831):
#    k=0..9: Air Jump-Kick finishes -> lands at north wall z~50 with fv~-120!
#    k=10..13: 4f ACT_FREEFALL_LAND (neutral) -> k=14: ACT_WALKING!
#    k=15: 0xc000 holding NORTH (yaw=-32768) -> 180-deg Backwards Jump-Kick rockets Mario SOUTH across mansion (z=50 -> z=1850 in 10f!)
#    k=25..28: 4f ACT_FREEFALL_LAND -> k=29: 0x4000 (B-punch cancels fv -> +10 NORTH!)
#    k=30..35: Run NW & turn to yaw=-26322 -> k=36..49: Slide-Kick (0x2000 then 0x4000) into Big Boo #2 onto EXACT US u=30831!
best_sb = None
for k_kick in (13, 14, 15):
    for kick_yaw in (-32768, -31000, -29500, 31000):
        for k_b in (28, 29, 30):
            for k_sk in (35, 38, 41, 44):
                C.restore_mutable(jp_gen, gj, ch_h1)
                s_try = []
                for k in range(50):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if k < k_kick - 1:
                        p = GamePad(0, 0, 0)
                    elif k == k_kick - 1:
                        sx, sy = stick_for_yaw(kick_yaw, cy, 127)
                        p = GamePad(0, sx, sy)
                    elif k == k_kick:
                        sx, sy = stick_for_yaw(kick_yaw, cy, 127)
                        p = GamePad(0xc000, sx, sy) # 180-deg backwards Jump-Kick SOUTH!
                    elif k < k_b:
                        p = GamePad(0, 0, 0)
                    elif k == k_b:
                        p = GamePad(0x4000, 0, 0) # B-punch cancels negative fv -> +10 NORTH!
                    elif k < k_sk - 1:
                        # Steer toward US u=30816 (1055, 1921) or (820, 1730) then turn to -26322!
                        tx = 696.6 + (k_sk - k) * 26.0
                        tz = 1651.2 + (k_sk - k) * 18.0
                        ty = int(math.atan2(tx - px, tz - pz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    elif k == k_sk - 1:
                        sx, sy = stick_for_yaw(t_yaw_831, cy, 127)
                        p = GamePad(0x2000, sx, sy)
                    else:
                        sx, sy = stick_for_yaw(t_yaw_831, cy, 127)
                        p = GamePad(0x4000, sx, sy)
                    gj.step_game(p); s_try.append([p.button, p.stick_x, p.stick_y])
                bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
                d = math.hypot(sj.pos[0]-t_pos_831[0], sj.pos[2]-t_pos_831[2])
                dy = abs(yaw_diff(sj.yaw, t_yaw_831))
                sc = d + 0.05 * dy + (0.0 if bact == 3 else 600.0) + (0.0 if sj.action == t_act_831 else 1500.0) + (0.0 if sj.pos[2] > 1200 else 3000.0)
                if best_sb is None or sc < best_sb[0]:
                    best_sb = (sc, d, bact, (k_kick, kick_yaw, k_b, k_sk), s_try, sj.pos, sj.fvel, sj.yaw, sj.action)

print(f"Stage B seed {best_sb[3]}: d={best_sb[1]:.1f}u BB.a={best_sb[2]} pos={[round(x,1) for x in best_sb[5]]} fv={best_sb[6]:.1f} yaw={best_sb[7]} act={best_sb[8]:#x}", flush=True)

# 5. ES polish Stage B (50f) onto EXACT US u=30831 (dp < 0.5u, dfv < 0.5, dy < 30, BB.a == 3)!
mid_seq = best_sb[4]
def eval_mid(s):
    C.restore_mutable(jp_gen, gj, ch_h1)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    dp = math.sqrt((sj.pos[0]-t_pos_831[0])**2 + (sj.pos[1]-t_pos_831[1])**2 + (sj.pos[2]-t_pos_831[2])**2)
    dfv = abs(sj.fvel - t_fv_831)
    dy = abs(yaw_diff(sj.yaw, t_yaw_831))
    return dp + 8.0 * dfv + 0.05 * dy + (0.0 if sj.action == t_act_831 else 1200.0) + (0.0 if bact == 3 else 2000.0), dp, dfv, dy, sj.action, sj.pos, sj.fvel, sj.yaw, bact

mres = eval_mid(mid_seq)
for it in range(1000):
    sig = max(0.8, 35.0 * (0.993 ** it))
    for _ in range(20):
        cand = [list(x) for x in mid_seq]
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
        r = eval_mid(cand)
        if r[0] < mres[0]: mres = r; mid_seq = cand
    if mres[1] < 0.4 and mres[2] < 0.4 and mres[3] < 30 and mres[4] == t_act_831 and mres[8] == 3:
        break

print(f"Stage B ES u=30831: dp={mres[1]:.2f}u dfv={mres[2]:.2f} dy={mres[3]} act={mres[4]:#x} BB.a={mres[8]} pos={[round(x,1) for x in mres[5]]} fv={mres[6]:.1f} yaw={mres[7]}", flush=True)
mid_pads = [GamePad(b, sx, sy) for b, sx, sy in mid_seq]
C.restore_mutable(jp_gen, gj, ch_h1)
for p in mid_pads: gj.step_game(p)
ch_831 = C.dump_mutable(jp_gen, gj)

# 6. Replay verbatim US pads_u[30832..31175] -> Hit #3 NE -> Pre-Cutscene 2F Wall-Kick -> Star S1 -> L26A1!!
for rmode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_831)
    tail = []
    for u in range(30832, 31175):
        if u < len(pads_u):
            if rmode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31164)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30860, 30881, 30913, 31040, 31156):
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            bhp = struct.unpack_from('<i', mem, 0x184)[0]
            dp = math.dist(sj.pos, us_ref[min(u, 31164)][0])
            print(f"  [{rmode}] u={u} st={sj.stars} L{sj.level}A{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.1f}u BB=(a{bact},hp{bhp})", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(pd_pads) + h1_pads + mid_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p70.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* SOLVED [{rmode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
