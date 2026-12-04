#!/usr/bin/env python3
"""V023 BBH:S1 Exact Close via WIDE-WEST Hit #2 -> BB80=(~707, 60, 1168) [52u from US (709,50,1116)!]
-> Stage 2 (49f clean run+LJ onto EXACT US u=30880 + ES polish)
-> Stage 3 (Verbatim US u=30881..31156: Hit #3 + 32f Pre-Cutscene East Wall-Kick to 2F + 8f Star Grab + L26A1)!
Target: dur ~ 1,910..1,920f (-77..-87f vs v023_opt 1,997f, +68..+78f vs US 1,842f)!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT = f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64'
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

# 2. Load v023_hit1_ckpt.m64 (rel=1539, BB80 hp=2)
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ckpt_pads = C.load_m64(CKPT)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ckpt_pads: gj.step_game(p)
ch_hit1 = C.dump_mutable(jp_gen, gj)
rel1 = len(ckpt_pads) - len(pads22)

# 3. Stage 1: Fast West Hit #2 -> BB80 lands near (709, 50, 1116) (within 337u of US u=30881 (937.7, 850.1)!)
best_h2 = None
for wx, wz in [(550, 1760), (600, 1720), (640, 1680), (580, 1660), (660, 1640), (700, 1640)]:
    for br in (34, 37, 39, 41):
        for face in (-30000, -28500, -27000, -25500):
            for atk_k in (49, 51, 53, 55):
                C.restore_mutable(jp_gen, gj, ch_hit1)
                seq = []
                hit_at = None; saw_act1 = False
                for k in range(atk_k + 4):
                    cy = cam_yaw(gj, C.JP)
                    if k < 13:
                        p = GamePad(0, 0, 0)
                    elif k == 13:
                        p = GamePad(0x4000, 0, 0)
                    elif k < br:
                        ty = int(math.atan2(wx - sj.pos[0], wz - sj.pos[2]) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0x2000 if k == 16 else (0xa000 if k == 17 else 0)
                        p = GamePad(b, sx, sy)
                    elif k < atk_k - 2:
                        sx, sy = stick_for_yaw(-32768, cy, 127)
                        p = GamePad(0, sx, sy)
                    else:
                        sx, sy = stick_for_yaw(face, cy, 127)
                        b = 0x8000 if k == atk_k - 1 else (0x4000 if k == atk_k else 0)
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
                    # Want BB80 close to (709, 1116) AND within 335u of US u=30881 (937.7, 850.1)!
                    d_hit3 = math.hypot(937.7 - bx2, 850.1 - bz2)
                    d_bb = math.hypot(bx2 - 709.0, bz2 - 1116.0)
                    sc = d_bb + max(0.0, d_hit3 - 320.0) * 5.0 + (hit_at - 48) * 35.0
                    if best_h2 is None or sc < best_h2[0]:
                        best_h2 = (sc, d_bb, d_hit3, hit_at, bhp2, (bx2, by2, bz2), seq, ch_h2, (wx, wz, br, face, atk_k))

assert best_h2 is not None, "No West Hit #2 found!"
sc, d_bb, d_hit3, hit_k, bhp2, bb_settle, h2_pads, ch_h2, cfg2 = best_h2
C.restore_mutable(jp_gen, gj, ch_h2)
print(f"STAGE 1 WEST HIT #2!! hit_k={hit_k} (rel={rel1+len(h2_pads)}), bhp={bhp2}, BB80 settles at {[round(x,1) for x in bb_settle]} (d_us={d_bb:.1f}u, d_hit3={d_hit3:.1f}u), cfg={cfg2}, Mario={[round(x,1) for x in sj.pos]}", flush=True)

# 4. Stage 2 (65..72f): Natural dive-land @ k=27 -> A rollout (ends ~k=43) -> run + LONG JUMP (Z+A, fv=48, 22f flight!)
#    -> land ON THE GROUND (y=0.0!) DEAD ON US u=30880 (903.9, 0, 866.2, fv=41.4, yaw=21014, act=0x04808459)!
t_pos_880, t_fv_880, _, t_yaw_880, t_cam_880, t_act_880, _, _ = us_ref[30880]
best_s2 = None
for n_s2 in (65, 67, 69, 71):
    for air_y in (-16384, -8000, 0, 8000, 16384):
        for lj_k in range(44, n_s2 - 19):
            C.restore_mutable(jp_gen, gj, ch_h2)
            s_try = []
            for k in range(n_s2):
                cy = cam_yaw(gj, C.JP)
                if k < 27:
                    sx, sy = stick_for_yaw(air_y, cy, 127); b = 0
                elif sj.action == 0x00880456:
                    sx, sy = stick_for_yaw(t_yaw_880, cy, 127); b = 0x8000 # DIVE ROLLOUT!
                elif k < lj_k:
                    sx, sy = stick_for_yaw(t_yaw_880, cy, 127); b = 0
                elif k == lj_k:
                    sx, sy = stick_for_yaw(t_yaw_880, cy, 127); b = 0x2000
                elif k == lj_k + 1:
                    sx, sy = stick_for_yaw(t_yaw_880, cy, 127); b = 0xa000 # LONG JUMP (fv=48!)
                else:
                    sx, sy = stick_for_yaw(t_yaw_880, cy, 127)
                    b = 0x2000 if k == n_s2 - 1 else 0
                s_try.append([b, sx, sy])
                gj.step_game(GamePad(b, sx, sy))
            dp = math.sqrt((sj.pos[0]-t_pos_880[0])**2 + (sj.pos[1]-t_pos_880[1])**2 + (sj.pos[2]-t_pos_880[2])**2)
            dfv = abs(sj.fvel - t_fv_880)
            dy = abs(yaw_diff(sj.yaw, t_yaw_880))
            sc2 = dp + 8.0 * dfv + 0.05 * dy + (0.0 if sj.action == t_act_880 else 600.0) + (n_s2 - 65) * 4.0
            if best_s2 is None or sc2 < best_s2[0]:
                best_s2 = (sc2, dp, dfv, dy, f"n={n_s2},ay={air_y},lj={lj_k}", s_try, sj.pos, sj.fvel, sj.action)

print(f"Stage 2 seed ({best_s2[4]}): dp={best_s2[1]:.1f}u dfv={best_s2[2]:.1f} dy={best_s2[3]} act={best_s2[8]:#x} pos={[round(x,1) for x in best_s2[6]]} fv={best_s2[7]:.1f}", flush=True)
s2_seq = best_s2[5]

def eval_s2(s):
    C.restore_mutable(jp_gen, gj, ch_h2)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    dp = math.sqrt((sj.pos[0]-t_pos_880[0])**2 + (sj.pos[1]-t_pos_880[1])**2 + (sj.pos[2]-t_pos_880[2])**2)
    dfv = abs(sj.fvel - t_fv_880)
    dy = abs(yaw_diff(sj.yaw, t_yaw_880))
    act_pen = 0.0 if sj.action == t_act_880 else 1000.0
    bact_hit = 0
    for u_chk in (30881, 30882):
        dcam = yaw_diff(us_ref[u_chk - 1][4], cam_yaw(gj, C.JP))
        gj.step_game(C.turned_pad(pads_u[u_chk], dcam) if abs(dcam) >= 16 else pads_u[u_chk])
        ba = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
        if ba == 3: bact_hit = 3
    bpen = 0.0 if bact_hit == 3 else 2000.0
    return dp + 10.0 * dfv + 0.08 * dy + act_pen + bpen, dp, dfv, dy, bact_hit

s2res = eval_s2(s2_seq)
for it in range(350):
    sig = max(0.8, 30.0 * (0.985 ** it))
    for _ in range(18):
        cand = [list(x) for x in s2_seq]
        if random.random() < 0.35:
            a = random.randint(0, len(cand)-1)
            b = min(len(cand), a + random.randint(1, 10))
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
    if s2res[1] < 0.3 and s2res[2] < 0.3 and s2res[3] < 30 and s2res[4] == 3:
        break

print(f"Stage 2 ES u=30880: dp={s2res[1]:.3f}u dfv={s2res[2]:.3f} dy={s2res[3]} BB_hit3_act={s2res[4]}", flush=True)
s2_pads = [GamePad(b, sx, sy) for b, sx, sy in s2_seq]
C.restore_mutable(jp_gen, gj, ch_h2)
for p in s2_pads: gj.step_game(p)
ch_880 = C.dump_mutable(jp_gen, gj)
print(f"At u=30880: pos={[round(x,2) for x in sj.pos]} fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:#x} cam={cam_yaw(gj,C.JP)} (US {t_cam_880})", flush=True)

# 5. Stage 3: Replay verbatim US 7310M u=30881..31170!
for mode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_880)
    tail = []
    for u in range(30881, 31185):
        if u < len(pads_u):
            if mode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31161)][4], cam_yaw(gj, C.JP))
                p = C.turned_pad(pads_u[u], dcam) if abs(dcam) >= 16 else pads_u[u]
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
        if sj.stars == 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
            full = list(ckpt_pads) + h2_pads + s2_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* REACHED [{mode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={1997-dur}f vs v023_opt!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
