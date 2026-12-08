#!/usr/bin/env python3
"""V023 BBH:S1 Closer from cached v023_hit1_ckpt.m64 (rel=1539, BB80 hp=2 -> (951,50,1516)):
Stage 1 (50f): Run south around Big Boo, hit Big Boo #2 at k=49 (rel=1589) facing north-west (-27500)
               so Big Boo flies right to ~(710, 50, 1100) [US: (709, 50, 1116)]!
Stage 2 (50f): During Big Boo's 50f invulnerability, run/Long-Jump cleanly onto EXACT US u=30880
               (903.9, 0.0, 866.2, fv=41.4, yaw=21014, act=0x04808459)!
Stage 3 (275f): Replay verbatim US 7310M u=30881..31156 (Hit #3 + East Wall-Kick to 2F + Star Grab + L26A1)!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT = f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64'
random.seed(7)

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def rotate_pad(p, dcam):
    if p.stick_x == 0 and p.stick_y == 0:
        return p
    rad = dcam * math.pi / 32768.0
    mag = math.hypot(p.stick_x, p.stick_y)
    a = math.atan2(p.stick_x, -p.stick_y) + rad
    return GamePad(p.button, max(-128, min(127, int(round(mag * math.sin(a))))),
                             max(-128, min(127, int(round(-mag * math.cos(a))))))

# 1. Record US 7310M reference u=30875..31162
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30875): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30875, 31162):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)

# 2. Load cached v023_hit1_ckpt.m64
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ckpt_pads = C.load_m64(CKPT)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ckpt_pads: gj.step_game(p)
ch_hit1 = C.dump_mutable(jp_gen, gj)
print(f"Loaded ch_hit1 (rel={len(ckpt_pads)-len(pads22)}): pos={[round(x,1) for x in sj.pos]}", flush=True)

# 3. Stage 1 (50f): Hit Big Boo #2 at k=49 (the exact frame BB80 becomes vulnerable!) knocking BB80 toward (709, 50, 1116)!
# Strategy: k=0..13 neutral landing -> k=14..45 run around east/south of BB80 (951,1516) to ~(1080,1680)
# -> k=46..48 turn toward (-27500) -> k=49 Dive/Kick (0x4000)!
# Notice Big Boo becomes act=1 at k=48, so k=49 or k=50 hits him! Let's sweep approach & attack angle cleanly!
best_h2 = None
# Fly WIDE EAST (x=1450..1600, >450u clear of Big Boo's 337u hitbox at x=951!) with LJ@17 -> land at ~(1380, 1800) by k=41
# -> dive NORTH-WEST into Big Boo's south-east side at k=48..52 -> knocks Big Boo straight NORTH-WEST to (709, 50, 1116)!
for lj_k in (17, 18):
    for wp_x, wp_z in [(1450, 1850), (1550, 1850), (1500, 1950), (1400, 1950), (1600, 1780), (1380, 1880)]:
        for hit_k in (48, 49, 50, 51, 52, 53):
            for start_atk in (0, 2, 4):
                C.restore_mutable(jp_gen, gj, ch_hit1)
                seq = []
                hit_at = None; saw_act1 = False
                for k in range(hit_k + 3):
                    cy = cam_yaw(gj, C.JP)
                    if k < 14:
                        p = GamePad(0, 0, 0)
                    elif k < 41:
                        dx = wp_x - sj.pos[0]; dz = wp_z - sj.pos[2]
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x2000 if k == lj_k else (0xa000 if k == lj_k + 1 else 0)
                        p = GamePad(b, sx, sy)
                    else:
                        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
                        bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
                        dx = bx - sj.pos[0]; dz = bz - sj.pos[2]
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x4000 if k == hit_k - start_atk else 0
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
                    d_bb = math.hypot(bx2 - 709.0, bz2 - 1116.0)
                    sc = d_bb + (hit_at - 48) * 30.0
                    if best_h2 is None or sc < best_h2[0]:
                        best_h2 = (sc, d_bb, hit_at, bhp2, (bx2, by2, bz2), seq, ch_h2, sj.pos)

assert best_h2 is not None, "No Hit #2 found!"
sc, d_bb, hit_k, bhp2, bb_settle, h2_pads, ch_h2, _ = best_h2
C.restore_mutable(jp_gen, gj, ch_h2)
print(f"STAGE 1 HIT #2!! hit_k={hit_k} (rel={len(ckpt_pads)-len(pads22)+len(h2_pads)}), bhp_after={bhp2}, BB80 settles at {[round(x,1) for x in bb_settle]} (US [709,50,1116], d={d_bb:.1f}u), Mario={[round(x,1) for x in sj.pos]}", flush=True)

# 4. Stage 2 (49f): Steer Mario from ch_h2 to EXACT US u=30880 (903.9, 0.0, 866.2, fv=41.4, yaw=21014, act=0x04808459)
#    Wait: check Big Boo's settle position! If BB80 is within ~180u of (709, 50, 1116), US u=30881 (937.7, 0.0, 850.1)
#    ALREADY hits Big Boo (since BB80 hitbox radius is 337u!!)!
#    Let's check dist from (937.7, 850.1) to bb_settle:
d_hit3_check = math.hypot(937.7 - bb_settle[0], 850.1 - bb_settle[2])
print(f"Dist from US u=30881 (937.7, 850.1) to BB80 settle ({bb_settle[0]:.0f},{bb_settle[2]:.0f}) = {d_hit3_check:.1f}u (hitbox ~337u)!", flush=True)

# Build a 49-frame Long-Jump + Crouch-Slide seed from ch_h2 -> EXACT US u=30880 (903.9, 0.0, 866.2, fv=41.4, yaw=21014)!
# Note: US u=30880 has fv=41.4 (from a Long-Jump/Wall-kick!). Wait: does Mario NEED fv=41.4 at u=30880?
# Look at US u=30880..30913:
#   u=30880: (903.9, 0, 866.2) fv=41.4 yaw=21014 act=0x04808459 (Z crouch-slide!)
#   u=30881: (937.7, 0, 850.1) fv=37.4 yaw=21014 act=0x04000445 (Hits BB80 #3!)
#   u=30882: (967.5, 20, 834.9) fv=33.5 yaw=21014 act=0x018008ac (Jump-Kick!)
#   u=30892: (1277.6, 0, 687.7) fv=35.0 -> u=30893 Double Jump -> u=30904 East Wall Kick -> u=30913 2F (1326.9, 879.0, 445.7)!
# With a Long Jump (fv=48 -> lands at fv=45!) toward (903.9, 866.2) at yaw=21014, Mario arrives at u=30880 with EXACT fv=41.4!!
t_pos_880, t_fv_880, _, t_yaw_880, t_cam_880, t_act_880, _, _ = us_ref[30880]

# Run 49 frames (k=0..48 -> u=30880 eq, then u=30881 is Hit #3!)
best_s2 = None
for lj_k in range(18, 30):
    for wp_off in [(-500, 250), (-600, 300), (-700, 350), (-400, 200)]:
        # Run first to launch point southwest of (903.9, 866.2) along -yaw=21014, then Long Jump at lj_k along yaw=21014!
        lx = t_pos_880[0] + wp_off[0]; lz = t_pos_880[2] + wp_off[1]
        C.restore_mutable(jp_gen, gj, ch_h2)
        s_try = []
        for k in range(49):
            cy = cam_yaw(gj, C.JP)
            if k < lj_k - 3:
                dx = lx - sj.pos[0]; dz = lz - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                sx, sy = stick_for_yaw(ty, cy, 127)
                b = 0
            elif k < lj_k:
                sx, sy = stick_for_yaw(t_yaw_880, cy, 127)
                b = 0
            elif k == lj_k:
                sx, sy = stick_for_yaw(t_yaw_880, cy, 127)
                b = 0x2000
            elif k == lj_k + 1:
                sx, sy = stick_for_yaw(t_yaw_880, cy, 127)
                b = 0xa000 # Long Jump at yaw=21014 -> lands with fv ~ 44!
            else:
                sx, sy = stick_for_yaw(t_yaw_880, cy, 127)
                b = 0x2000 if k == 48 else 0
            s_try.append([b, sx, sy])
            gj.step_game(GamePad(b, sx, sy))
        dp = math.hypot(sj.pos[0]-t_pos_880[0], sj.pos[2]-t_pos_880[2])
        dfv = abs(sj.fvel - t_fv_880)
        dy = abs(yaw_diff(sj.yaw, t_yaw_880))
        sc = dp + 5.0 * dfv + 0.05 * dy + (0.0 if sj.action == t_act_880 else 500.0)
        if best_s2 is None or sc < best_s2[0]:
            best_s2 = (sc, dp, dfv, dy, f"lj={lj_k},off={wp_off}", s_try, sj.pos, sj.fvel, sj.action)

print(f"Stage 2 seed ({best_s2[4]}): dp={best_s2[1]:.1f}u dfv={best_s2[2]:.1f} dy={best_s2[3]} act={best_s2[8]:#x} pos={[round(x,1) for x in best_s2[6]]} fv={best_s2[7]:.1f}", flush=True)
s2_seq = best_s2[5]

def eval_s2(s):
    C.restore_mutable(jp_gen, gj, ch_h2)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    dp = math.sqrt((sj.pos[0]-t_pos_880[0])**2 + (sj.pos[1]-t_pos_880[1])**2 + (sj.pos[2]-t_pos_880[2])**2)
    dfv = abs(sj.fvel - t_fv_880)
    dy = abs(yaw_diff(sj.yaw, t_yaw_880))
    act_pen = 0.0 if sj.action == t_act_880 else 1000.0
    # Also step u=30881 (Hit #3!) and require BB80 act == 3 (DEAD!)
    dcam = yaw_diff(t_cam_880, cam_yaw(gj, C.JP))
    gj.step_game(rotate_pad(pads_u[30881], dcam))
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    bpen = 0.0 if bact == 3 else 2000.0
    return dp + 10.0 * dfv + 0.08 * dy + act_pen + bpen, dp, dfv, dy, bact

s2res = eval_s2(s2_seq)
for it in range(1200):
    sig = max(0.8, 35.0 * (0.993 ** it))
    for _ in range(24):
        cand = [list(x) for x in s2_seq]
        if random.random() < 0.35:
            a = random.randint(0, len(cand)-1)
            b = min(len(cand), a + random.randint(1, 12))
            dsx = int(round(random.gauss(0, sig))); dsy = int(round(random.gauss(0, sig)))
            for j in range(a, b):
                cand[j][1] = max(-128, min(127, cand[j][1] + dsx))
                cand[j][2] = max(-128, min(127, cand[j][2] + dsy))
        else:
            for _m in range(random.randint(1, 4)):
                j = random.randint(0, len(cand)-1)
                cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_s2(cand)
        if r[0] < s2res[0]: s2res = r; s2_seq = cand
    if s2res[1] < 0.2 and s2res[2] < 0.2 and s2res[3] < 20 and s2res[4] == 3:
        break

print(f"Stage 2 ES u=30880: dp={s2res[1]:.3f}u dfv={s2res[2]:.3f} dy={s2res[3]} BB_hit3_act={s2res[4]}", flush=True)
s2_pads = [GamePad(b, sx, sy) for b, sx, sy in s2_seq]
C.restore_mutable(jp_gen, gj, ch_h2)
for p in s2_pads: gj.step_game(p)
ch_880 = C.dump_mutable(jp_gen, gj)
print(f"At u=30880: pos={[round(x,2) for x in sj.pos]} fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:#x} cam={cam_yaw(gj,C.JP)} (US {t_cam_880})", flush=True)

# 5. Stage 3: Replay verbatim US 7310M u=30881..31170 (Hit #3 + East Wall-Kick to 2F + Star Grab + L26A1)!
for mode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_880)
    tail = []
    for u in range(30881, 31180):
        if u < len(pads_u):
            if mode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31161)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30881, 30893, 30905, 30913, 31033, 31040, 31042, 31156):
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            dp = math.dist(sj.pos, us_ref[min(u, 31161)][0])
            print(f"  [{mode}] u={u} st={sj.stars} lvl={sj.level}.{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.2f}u | BB80 act={bact}", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(ckpt_pads) + h2_pads + s2_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_bigboo.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* REACHED [{mode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
