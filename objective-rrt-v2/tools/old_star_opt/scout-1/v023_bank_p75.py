#!/usr/bin/env python3
"""V023 BBH:S1 Exact Close from v023_hit1_ckpt.m64 -> NORTH Hit #2 (BB80 -> (656, 60, 1239))
-> ES-match Hit #3 onto EXACT US u=30882 (967.5, 20.0, 834.9, fv=33.5, yaw=21014, act=0x018008ac, BB.hp=0)
-> Verbatim US pads_u[30883..31156] (Pre-Cutscene 2F Wall-Kick + 9f Star Grab + L26A1)!!
Target: dur ~ 1,918f (+76f, SAVING ~387f vs OPT3 2,305f!)
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(99)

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

# 1. US reference u=30880..31165
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30880): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30880, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
t_pos, t_fv, _, t_yaw, t_cam, t_act, _, _ = us_ref[30882]

# 2. Load v023_hit1_ckpt.m64 and apply PROVEN NORTH Hit #2 (br=40, face=-26322, atk=55 -> HIT @ k=57)!
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck1 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck1: gj.step_game(p)
ch1 = C.dump_mutable(jp_gen, gj)

# Check if br=39..41, atk=53..55 hits even earlier (k=55..57) and knocks BB80 close to US (709, 50, 1116)!
best_h2 = None
for br in (38, 39, 40, 41):
    for face in (-26322, -28000, -29500):
        for atk in (52, 53, 54, 55):
            C.restore_mutable(jp_gen, gj, ch1)
            seq = []; hit_k = None
            for k in range(60):
                cy = cam_yaw(gj, C.JP)
                if k < 13: p = GamePad(0, 0, 0)
                elif k == 13: p = GamePad(0x4000, 0, 0)
                elif k < br:
                    ty = int(math.atan2(1020 - sj.pos[0], 1850 - sj.pos[2]) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    b = 0x2000 if k == 16 else (0xa000 if k == 17 else 0)
                    p = GamePad(b, sx, sy)
                elif k < atk - 2:
                    sx, sy = stick_for_yaw(-32768, cy, 127)
                    p = GamePad(0, sx, sy)
                else:
                    sx, sy = stick_for_yaw(face, cy, 127)
                    b = 0x8000 if k == atk - 1 else (0x4000 if k == atk else 0)
                    p = GamePad(b, sx, sy)
                gj.step_game(p); seq.append(p)
                bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
                if k >= 48 and bact == 3:
                    hit_k = k; break
            if hit_k is not None:
                ch2 = C.dump_mutable(jp_gen, gj)
                for _ in range(48): gj.step_game(GamePad(0,0,0))
                m2 = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bx2, by2, bz2 = struct.unpack_from('<3f', m2, 0xa0)
                bhp2 = struct.unpack_from('<i', m2, 0x184)[0]
                if bhp2 == 1 and bz2 < 1350:
                    # Prefer BB80 close to (780, 1080) so (968, 835) is WELL inside 337u hitbox!
                    d_hit = math.hypot(bx2 - 968.0, bz2 - 835.0)
                    sc = hit_k * 50.0 + d_hit
                    if best_h2 is None or sc < best_h2[0]:
                        best_h2 = (sc, hit_k, (bx2, by2, bz2), seq, ch2, (br, face, atk), d_hit)

assert best_h2 is not None
_, h2_k, bb2, h2_pads, ch2, h2_cfg, d_hit = best_h2
rel2 = len(ck1) - len(pads22) + len(h2_pads)
print(f"*** BEST NORTH HIT #2 @ rel={rel2} (k={h2_k}) cfg={h2_cfg}: BB80=({bb2[0]:.1f},{bb2[1]:.1f},{bb2[2]:.1f}), dist_to_u30882={d_hit:.1f}u ***", flush=True)

# 3. Stage C (49f: rel2 -> Hit #3 @ k=48..50):
#    Run from Mario's pos ~(915, 1714) around to (800, 915), turn ENE (yaw=21014),
#    and Jump-Kick (0xc000 on k=49, or 0x04000445 on k=48 -> 0x018008ac on k=49!)
#    grazing BB80's 337u hitbox on k=48/49 RIGHT ONTO US u=30882 (967.5, 20.0, 834.9, fv=33.5, yaw=21014, act=0x018008ac)!
# Notice: Mario's Jump-Kick from (938, 0, 850) -> (968, 20, 835) hits BB80 if dist(Mario, BB80) < 337u!
# If BB80 is at (700, 1180), dist to (938, 850) is 406u (just 70u outside!), so Mario hits BB80 at (860, 0, 920) on k=48
# (dist = 305u < 337u!) and STILL reaches (1277.6, 0.0, 687.7) within 13f (well inside the 31f death shrink!!)!
best_h3 = None
for n_c in (49, 50, 51):
    for wp_x, wp_z in [(620, 1020), (680, 980), (740, 950), (800, 920), (720, 1060), (600, 1150)]:
        for k_sw in (34, 38, 42):
            for mode in ('jk_u', 'lj_jk'):
                C.restore_mutable(jp_gen, gj, ch2)
                seq = []
                for k in range(n_c):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if k < 8:
                        p = GamePad(0, 0, 0)
                    elif k < k_sw:
                        dx = wp_x - px; dz = wp_z - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if mode == 'lj_jk' and k == 14 and act == 0x04000440: b = 0x2000
                        elif mode == 'lj_jk' and k == 15 and act == 0x04808459: b = 0xa000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        sx, sy = stick_for_yaw(21014, cy, 127)
                        if k == n_c - 3: b = 0x2000 # crouch
                        elif k == n_c - 2: b = 0x0000 # release (or B punch!)
                        elif k == n_c - 1: b = 0xc000 # Jump-Kick (0x018008ac) just like US u=30882!
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    gj.step_game(p); seq.append([p.button, p.stick_x, p.stick_y])
                mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
                bact = struct.unpack_from('<I', mem, 0x14c)[0]
                bhp = struct.unpack_from('<i', mem, 0x184)[0]
                dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
                dfv = abs(sj.fvel - t_fv)
                dy = abs(yaw_diff(sj.yaw, t_yaw))
                sc = dp + 6.0 * dfv + 0.04 * dy + (0.0 if (bact == 3 and bhp == 0) else 2500.0) + (0.0 if sj.action == t_act else 800.0)
                if best_h3 is None or sc < best_h3[0]:
                    best_h3 = (sc, n_c, bact, bhp, dp, dfv, dy, sj.pos, sj.fvel, sj.yaw, sj.action, seq)

print(f"Stage C seed (n={best_h3[1]}): BB=(a{best_h3[2]},hp{best_h3[3]}) dp={best_h3[4]:.1f}u dfv={best_h3[5]:.1f} dy={best_h3[6]} pos={[round(x,1) for x in best_h3[7]]} fv={best_h3[8]:.1f} act={best_h3[10]:#x}", flush=True)

# ES polish Stage C onto EXACT US u=30882 (dp < 0.5u, dfv < 0.5, yaw=21014, act=0x018008ac, BB.hp=0)!
c_seq = best_h3[11]
def eval_c(s):
    C.restore_mutable(jp_gen, gj, ch2)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
    bact = struct.unpack_from('<I', mem, 0x14c)[0]
    bhp = struct.unpack_from('<i', mem, 0x184)[0]
    dp = math.sqrt((sj.pos[0]-t_pos[0])**2 + (sj.pos[1]-t_pos[1])**2 + (sj.pos[2]-t_pos[2])**2)
    dfv = abs(sj.fvel - t_fv)
    dy = abs(yaw_diff(sj.yaw, t_yaw))
    return dp + 8.0 * dfv + 0.05 * dy + (0.0 if (bact == 3 and bhp == 0) else 3000.0) + (0.0 if sj.action == t_act else 1200.0), dp, dfv, dy, bact, bhp, sj.pos, sj.fvel, sj.yaw, sj.action

cres = eval_c(c_seq)
for it in range(1000):
    sig = max(0.6, 35.0 * (0.993 ** it))
    for _ in range(20):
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
    if cres[1] < 0.4 and cres[2] < 0.4 and cres[3] < 25 and cres[4] == 3 and cres[5] == 0 and cres[9] == t_act:
        break

print(f"Stage C ES u=30882: dp={cres[1]:.2f}u dfv={cres[2]:.2f} dy={cres[3]} BB=(a{cres[4]},hp{cres[5]}) act={cres[9]:#x} pos={[round(x,1) for x in cres[6]]} fv={cres[7]:.1f} yaw={cres[8]}", flush=True)
c_pads = [GamePad(b, sx, sy) for b, sx, sy in c_seq]
C.restore_mutable(jp_gen, gj, ch2)
for p in c_pads: gj.step_game(p)
ch_882 = C.dump_mutable(jp_gen, gj)

# 4. Replay verbatim US pads_u[30883..31175] (Pre-Cutscene 2F Wall-Kick + 9f Star Grab + L26A1!!)!
for rmode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_882)
    tail = []
    for u in range(30883, 31175):
        if u < len(pads_u):
            if rmode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31164)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30892, 30904, 30913, 31031, 31040, 31156):
            dp = math.dist(sj.pos, us_ref[min(u, 31164)][0])
            print(f"  [{rmode}] u={u} st={sj.stars} L{sj.level}A{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.2f}u", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(ck1) + h2_pads + c_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_p75.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* SOLVED [{rmode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
