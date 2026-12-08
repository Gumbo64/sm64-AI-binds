#!/usr/bin/env python3
"""V023 BBH:S1 9-Frame L-Slide at fv=-225 onto EXACT US u=30781 -> Verbatim US 375f Big Boo + 2F Wall-Kick!
Target: dur ~ 1,914f (+72f vs US 1,842f, SAVING ~391f vs OPT3 2,305f!)
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(2026)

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

# 1. US reference u=30780..31165
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30780): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30780, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
t_pos, t_fv, _, t_yaw, t_cam, t_act, _, _ = us_ref[30781]

# 2. Rebuild ch_post_dlg (takes ~4s) & save v023_post_dlg_ckpt.m64!
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, pads_opt3 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_opt3[:len(pads22) + 1462]: gj.step_game(p)
pad_1463 = GamePad(0x8000, pads_opt3[len(pads22) + 1462].stick_x, pads_opt3[len(pads22) + 1462].stick_y)
gj.step_game(pad_1463)
ch1463 = C.dump_mutable(jp_gen, gj)

jk_btns = [pads_u[u].button for u in range(30703, 30714)]
seq_pre = [[0x8000, pads_opt3[len(pads22)+1463+i].stick_x, pads_opt3[len(pads22)+1463+i].stick_y] for i in range(8)]
def eval_pre(s):
    C.restore_mutable(jp_gen, gj, ch1463)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    return math.hypot(sj.pos[0]-260.0, sj.pos[2]+151.0) + 0.08 * abs(yaw_diff(sj.yaw, -31200)) + (0.0 if sj.action == 0x04000440 else 1000.0)
bres = eval_pre(seq_pre)
for it in range(200):
    sig = max(1.0, 45.0 * (0.985 ** it))
    for _ in range(14):
        cand = [list(x) for x in seq_pre]
        j = random.randint(0, 7)
        cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
        cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_pre(cand)
        if r < bres: bres = r; seq_pre = cand

jk_seq = [list(x) for x in seq_pre] + [[b, 0, 0] for b in jk_btns]
def eval_pull(s):
    C.restore_mutable(jp_gen, gj, ch1463)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    if sj.pos[2] < 800.0 or sj.action != 0x20001306: return 1e6
    return math.hypot(sj.pos[0]-620.0, sj.pos[2]-1960.0) + max(0.0, sj.pos[2]-1998.0)*20.0 + abs(sj.fvel+235.0)*12.0
pres = eval_pull(jk_seq)
for it in range(300):
    sig = max(1.0, 40.0 * (0.99 ** it))
    for _ in range(16):
        cand = [list(x) for x in jk_seq]
        for _m in range(random.randint(1, 3)):
            j = random.randint(0, len(cand)-1)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_pull(cand)
        if r < pres: pres = r; jk_seq = cand

bridge = [GamePad(b, sx, sy) for b, sx, sy in jk_seq]
C.restore_mutable(jp_gen, gj, ch1463)
for p in bridge: gj.step_game(p)
ch_dlg = C.dump_mutable(jp_gen, gj)

best_dlg = None
for pat in [(0x8000, 0), (0, 0x8000)]:
    C.restore_mutable(jp_gen, gj, ch_dlg)
    dseq = []
    for k in range(80):
        p = GamePad(pat[k % 2], 0, 0); gj.step_game(p); dseq.append(p)
        if sj.action != 0x20001306:
            if best_dlg is None or len(dseq) < len(best_dlg[0]):
                best_dlg = (dseq, C.dump_mutable(jp_gen, gj))
            break
dlg_pads, ch_post_dlg = best_dlg
C.restore_mutable(jp_gen, gj, ch_post_dlg)
btim0 = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x154)[0]
prefix_pd = list(pads_opt3[:len(pads22)+1462]) + [pad_1463] + bridge + dlg_pads
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_post_dlg_ckpt.m64', hdr22, prefix_pd)
print(f"Post-DIALOG_108 rel={len(prefix_pd)-len(pads22)}: pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#x} BB.t={btim0}", flush=True)

# 3. 9-11 frame L-slide: slide EAST along south wall (yaw=-16384 -> -20000) for k_e frames, then curve to yaw=143 shooting NORTH into Big Boo at oTimer>=10!
# Remember: SM64 turning rate in ACT_WALKING with negative fv is ~2048/frame!
# Wait: from yaw=-16384 to yaw=+143 is 16527 = 8 frames! Wait: if we start at yaw=-12000 (moving ENE/ESE into south wall!),
# turning from -12000 -> +143 is ONLY 6 frames!
best_seed = None
for n_al in (10, 11, 12):
    for y0 in (-16384, -14000, -12000, -10000, -8000):
        for k_turn in (1, 2, 3, 4):
            C.restore_mutable(jp_gen, gj, ch_post_dlg)
            seq = []
            for i in range(n_al):
                cy = cam_yaw(gj, C.JP)
                ty = y0 if i < k_turn else 143
                sx, sy = stick_for_yaw(ty, cy, 127)
                b = 0xe000 if i == n_al - 1 else (0x2000 if i == n_al - 2 else 0)
                gj.step_game(GamePad(b, sx, sy))
                seq.append([b, sx, sy])
            bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
            dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
            dfv = abs(sj.fvel - t_fv)
            dy = abs(yaw_diff(sj.yaw, t_yaw))
            sc = dp + 6.0 * dfv + 0.05 * dy + (0.0 if bact == 3 else 2000.0) + (0.0 if sj.action == t_act else 1500.0)
            if best_seed is None or sc < best_seed[0]:
                best_seed = (sc, n_al, y0, k_turn, bact, dp, dfv, dy, sj.pos, sj.fvel, sj.yaw, sj.action, seq)

print(f"L-slide seed (n={best_seed[1]}, y0={best_seed[2]}, kt={best_seed[3]}): BB.a={best_seed[4]} dp={best_seed[5]:.1f}u dfv={best_seed[6]:.1f} dy={best_seed[7]} pos={[round(x,1) for x in best_seed[8]]} fv={best_seed[9]:.1f} yaw={best_seed[10]} act={best_seed[11]:#x}", flush=True)

# 4. ES polish L-slide onto exact US u=30781!
seq = best_seed[12]
def eval_h1(s):
    C.restore_mutable(jp_gen, gj, ch_post_dlg)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
    dfv = abs(sj.fvel - t_fv)
    dy = abs(yaw_diff(sj.yaw, t_yaw))
    return dp + 6.0 * dfv + 0.06 * dy + (0.0 if bact == 3 else 3000.0) + (0.0 if sj.action == t_act else 2000.0), dp, dfv, dy, bact, sj.pos, sj.fvel, sj.yaw

r0 = eval_h1(seq)
for it in range(1000):
    sig = max(0.5, 40.0 * (0.993 ** it))
    for _ in range(18):
        cand = [list(x) for x in seq]
        for _m in range(random.randint(1, 3)):
            j = random.randint(0, len(cand)-1)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_h1(cand)
        if r[0] < r0[0]: r0 = r; seq = cand
    if r0[1] < 0.5 and r0[2] < 0.5 and r0[3] < 30 and r0[4] == 3: break

print(f"Polished L-slide Hit #1: dp={r0[1]:.2f}u dfv={r0[2]:.2f} dy={r0[3]} BB.a={r0[4]} pos={[round(x,1) for x in r0[5]]} fv={r0[6]:.1f} yaw={r0[7]}", flush=True)
h1_pads = [GamePad(b, sx, sy) for b, sx, sy in seq]
C.restore_mutable(jp_gen, gj, ch_post_dlg)
for p in h1_pads: gj.step_game(p)
ch_h1 = C.dump_mutable(jp_gen, gj)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_us_speed.m64', hdr22, prefix_pd + h1_pads)

# 5. Replay verbatim US pads_u[30782..31170] (rot & raw)!
for rmode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_h1)
    tail = []
    for u in range(30782, 31175):
        if u < len(pads_u):
            if rmode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31164)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30796, 30810, 30831, 30881, 30913, 31040, 31156):
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            bhp = struct.unpack_from('<i', mem, 0x184)[0]
            dp = math.dist(sj.pos, us_ref[min(u, 31164)][0])
            print(f"  [{rmode}] u={u} st={sj.stars} L{sj.level}A{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.1f}u BB=(a{bact},hp{bhp})", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = prefix_pd + h1_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_usbigboo.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* SOLVED [{rmode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
