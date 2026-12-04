#!/usr/bin/env python3
"""V023 BBH:S1 South-Wall Slide (yaw~-28000 along z=1998) from cached v023_post_dlg_ckpt.m64
-> EXACT US u=30781 (1120.7, 20.0, 1076.4, fv=-222.3, yaw=143, BB.a=3)
-> VERBATIM US pads_u[30782..31156] -> L26A1 27* at dur ~ 1,913f (+71f, SAVING 392f vs OPT3!!)!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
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
    if p.stick_x == 0 and p.stick_y == 0: return p
    rad = dcam * math.pi / 32768.0
    mag = math.hypot(p.stick_x, p.stick_y)
    a = math.atan2(p.stick_x, -p.stick_y) + rad
    return GamePad(p.button, max(-128, min(127, int(round(mag * math.sin(a))))),
                             max(-128, min(127, int(round(-mag * math.cos(a))))))

us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30775): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30775, 31165):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
t_pos, t_fv, _, t_yaw, t_cam, t_act, _, _ = us_ref[30781]

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, pd_pads = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_post_dlg_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pd_pads: gj.step_game(p)
ch_pd = C.dump_mutable(jp_gen, gj)
rel_pd = len(pd_pads) - len(pads22)
print(f"Loaded v023_post_dlg_ckpt.m64 rel={rel_pd} pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} yaw={sj.yaw}", flush=True)

# Step 1: Slide along south wall z=1998 (yaw ~ -31000..-24000 -> backwards = SE into z=1998 wall!) for k_wall frames
# so x reaches ~1126.7 at z=1998, THEN snap/turn to yaw~+21..+143 (shooting NORTH into Big Boo at oTimer>=10)!
# Notice: At k_wall, to snap yaw from -29000 -> +21 in 1 frame (like US u=30777->30778!), you just need ACT_IDLE or fast turn!
# Wait: from yaw=-29000 to yaw=+143 is 29143 — OR you can just slide at yaw=-31000 -> wait: ACT_WALKING with stick=0? No, stick=0 decelerates!
# Let's test BOTH:
#   (A) Slide east along z=1998 (yaw=-26000..-31500) for k_e frames, then press B/A? No, just steer stick to +143!
#       Wait: in SM64 ACT_WALKING with NEGATIVE fv, when abs(intendedYaw - faceAngle) > 16384 (180 deg turn!),
#       Mario DOES NOT turn slowly — check what Mario does when holding +143 from yaw=-30658 at u=30778!
#       At u=30777 Mario was in ACT_IDLE (0x0c400201) -> u=30778 snapped yaw instantly!
#       What if we use 1 frame of ACT_WALKING turning through -16384 -> -8000 -> 0? That's only ~6 frames!
# Let's test curving smoothly from yaw=-26000 (SE into z=1998) through -16000 -> -8000 -> +143 so Mario hits (1120.7, 20.0, 1076.4) at n_al=10..15!
best = None
for n_al in (10, 11, 12, 13, 14):
    for y_start in (-31500, -30000, -28000, -26000, -24000):
        for k_slide in (2, 3, 4, 5, 6):
            for turn_dir in (1, -1): # +1 turns via -16384->0, -1 turns via +32768->+16384->0
                C.restore_mutable(jp_gen, gj, ch_pd)
                seq = []
                for i in range(n_al):
                    cy = cam_yaw(gj, C.JP)
                    if i < k_slide:
                        ty = y_start
                    else:
                        # Interpolate yaw from y_start to +143 along chosen direction
                        frac = (i - k_slide + 1) / max(1, (n_al - 2 - k_slide))
                        frac = min(1.0, frac)
                        if turn_dir == 1:
                            ty = int(y_start + frac * (143 - y_start))
                        else:
                            # wrap through -32768/+32768 -> +16384 -> +143
                            span = (143 - (y_start + 65536))
                            ty = int(((y_start + frac * span) + 32768) % 65536 - 32768)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    b = 0xe000 if i == n_al - 1 else (0x2000 if i == n_al - 2 else 0)
                    gj.step_game(GamePad(b, sx, sy))
                    seq.append([b, sx, sy])
                bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
                dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
                dfv = abs(sj.fvel - t_fv)
                dy = abs(yaw_diff(sj.yaw, t_yaw))
                sc = dp + 5.0 * dfv + 0.04 * dy + (0.0 if bact == 3 else 2000.0) + (0.0 if sj.action == t_act else 1500.0)
                if best is None or sc < best[0]:
                    best = (sc, n_al, y_start, k_slide, turn_dir, bact, dp, dfv, dy, sj.pos, sj.fvel, sj.yaw, sj.action, seq)

print(f"Best wall-slide seed (n={best[1]}, y0={best[2]}, ks={best[3]}, td={best[4]}): BB.a={best[5]} dp={best[6]:.1f}u dfv={best[7]:.1f} dy={best[8]} pos={[round(x,1) for x in best[9]]} fv={best[10]:.1f} yaw={best[11]} act={best[12]:#x}", flush=True)

# Polish with ES onto EXACT US u=30781 (dp < 0.3u, dfv < 0.5, dy < 30, BB.a == 3)!
seq = best[13]
def eval_h1(s):
    C.restore_mutable(jp_gen, gj, ch_pd)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    dp = math.hypot(sj.pos[0]-t_pos[0], sj.pos[2]-t_pos[2])
    dfv = abs(sj.fvel - t_fv)
    dy = abs(yaw_diff(sj.yaw, t_yaw))
    return dp + 6.0 * dfv + 0.06 * dy + (0.0 if bact == 3 else 3000.0) + (0.0 if sj.action == t_act else 2000.0), dp, dfv, dy, bact, sj.pos, sj.fvel, sj.yaw

r0 = eval_h1(seq)
for it in range(1200):
    sig = max(0.5, 45.0 * (0.993 ** it))
    for _ in range(18):
        cand = [list(x) for x in seq]
        for _m in range(random.randint(1, 3)):
            j = random.randint(0, len(cand)-1)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
        r = eval_h1(cand)
        if r[0] < r0[0]: r0 = r; seq = cand
    if r0[1] < 0.4 and r0[2] < 0.5 and r0[3] < 25 and r0[4] == 3: break

print(f"Polished Wall-Slide Hit #1: dp={r0[1]:.2f}u dfv={r0[2]:.2f} dy={r0[3]} BB.a={r0[4]} pos={[round(x,1) for x in r0[5]]} fv={r0[6]:.1f} yaw={r0[7]}", flush=True)
h1_pads = [GamePad(b, sx, sy) for b, sx, sy in seq]
C.restore_mutable(jp_gen, gj, ch_pd)
for p in h1_pads: gj.step_game(p)
ch_h1 = C.dump_mutable(jp_gen, gj)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_us_speed.m64', hdr22, list(pd_pads) + h1_pads)

# Replay verbatim US pads_u[30782..31175]!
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
            full = list(pd_pads) + h1_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_usbigboo.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* SOLVED [{rmode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
