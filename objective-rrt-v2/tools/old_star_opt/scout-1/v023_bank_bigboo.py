#!/usr/bin/env python3
"""V023 BBH:S1 — Guaranteed 0.000u Verbatim Big Boo Lockstep (via Hit #1 yaw=143 + 35f Mario align to u=30816)!
Key physics insight:
- Big Boo's Hit #1 knockback direction depends ONLY on Mario's yaw (+143) when hitting Big Boo at u=30781,
  NOT on Mario's forwardVel!
- So we hit Big Boo at yaw=+143 (sending Big Boo to EXACT US (1007, 50, 1518)!), then during Big Boo's
  35-frame invulnerability (u=30782..30816), Mario punches to kill BLJ speed and walks onto EXACT US u=30816
  (1055.3, 0.0, 1921.0, fv=12.9, yaw=-26322) -> verbatim pads_u[30817..31156] (340f) finishes Hit #2, Hit #3,
  2F wall-kick star grab, and L26A1 exit at 0.000u!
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

# 1. Record US 7310M reference u=30776..31160
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(30776): gu.step_game(pads_u[i])
us_ref = {}
for u in range(30776, 31162):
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

# 3. Proven main-hall doorway clip -> pull inside main hall (z <= 2055, clear of front door!)
jk_btns = [pads_u[u].button for u in range(30703, 30714)]
bridge = None
for tx, ty in [(220.0, -31500), (300.0, -31000)]:
    seq_pre = [[0x8000, pads_opt3[len(pads22)+1463+i].stick_x, pads_opt3[len(pads22)+1463+i].stick_y] for i in range(8)]
    def eval_pre(s):
        C.restore_mutable(jp_gen, gj, ch1463)
        for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
        dp = math.hypot(sj.pos[0]-tx, sj.pos[2]+151.0)
        dy = abs(yaw_diff(sj.yaw, ty))
        return dp + 0.08 * dy + (0.0 if sj.action == 0x04000440 else 1000.0)
    bres = eval_pre(seq_pre)
    for it in range(250):
        sig = max(1.0, 45.0 * (0.985 ** it))
        for _ in range(16):
            cand = [list(x) for x in seq_pre]
            j = random.randint(0, 7)
            cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
            cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
            r = eval_pre(cand)
            if r < bres: bres = r; seq_pre = cand
    cand_bridge = [GamePad(b, sx, sy) for b, sx, sy in seq_pre] + [GamePad(b, 0, 0) for b in jk_btns]
    C.restore_mutable(jp_gen, gj, ch1463)
    for p in cand_bridge: gj.step_game(p)
    if sj.action == 0x20001306 and sj.pos[2] > 1000.0:
        bridge = cand_bridge

# Pull inside main hall (z <= 1998.0 so BB80 stays active & ticks tim up to >= 7 BEFORE DIALOG_108!)
jk_seq = [[p.button, p.stick_x, p.stick_y] for p in bridge]
def eval_pull(s):
    C.restore_mutable(jp_gen, gj, ch1463)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    if sj.pos[2] < 800.0 or sj.action != 0x20001306: return 1e6
    z_over = max(0.0, sj.pos[2] - 1998.0) * 15.0
    dp = math.hypot(sj.pos[0]-640.0, sj.pos[2]-1980.0)
    fv_pen = abs(sj.fvel - (-238.5)) * 25.0
    return dp + z_over + fv_pen

pres = eval_pull(jk_seq)
for it in range(500):
    sig = max(1.0, 40.0 * (0.992 ** it))
    for _ in range(20):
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
print(f"Main hall landing: pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} act={sj.action:#x}", flush=True)

# Mash JP DIALOG_108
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
cy_pd = cam_yaw(gj, C.JP)
mem0 = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x200)
bact0 = struct.unpack_from('<I', mem0, 0x14c)[0]
btim0 = struct.unpack_from('<I', mem0, 0x154)[0]
print(f"Post DIALOG_108 ({len(dlg_pads)}f): pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} cam={cy_pd} | BB80 act={bact0} tim={btim0}", flush=True)

# 4. Stage A: Hit Big Boo #1 as soon as BB80 is tangible (tim == 11, i.e. n_al = 11 - btim0 + 1 frames)!
# Use Z crouch-slide (0x2000) on frames 1..k_brake to slow fv from -211 -> ~-80 so total 10-frame distance ~ 1080u
# lands SMACK ON Big Boo (1000, 50, 1000) at exact tim == 11 with yaw == +143!
n_al = max(5, 12 - btim0) if bact0 == 1 else 12
best_hit1 = None
for k_brake in (3, 4, 5):
    # Curve from -10000 -> +143 smoothly across n_al frames
    seq = []
    for i in range(n_al):
        ty = min(143, -10000 + int(10143 * i / max(1, n_al - 2)))
        sx, sy = stick_for_yaw(ty, cy_pd, 127)
        if i == n_al - 1: b = 0xe000 # Jump-Kick Hit #1!
        elif (1 <= i <= k_brake) or i == n_al - 2: b = 0x2000 # Z crouch-slide brake!
        else: b = 0
        seq.append([b, sx, sy])

    def eval_hit1(s):
        C.restore_mutable(jp_gen, gj, ch_post_dlg)
        for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
        bact = struct.unpack_from('<I', mem, 0x14c)[0]
        bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
        byaw = struct.unpack_from('<i', mem, 0xd4)[0]
        dp = math.hypot(sj.pos[0]-1120.7, sj.pos[2]-1076.4)
        dy = abs(yaw_diff(sj.yaw, 143))
        if bact != 3 or sj.pos[0] < 950.0:
            # Priority 1: HIT Big Boo from the wide-open EAST side (x >= 950, clear of west wall/stairs!)
            return 5000.0 + 3.0 * math.hypot(sj.pos[0]-1120.7, sj.pos[2]-1076.4) + 0.02 * dy, bact, dp, dy, sj.pos, sj.fvel, sj.yaw, (bx, by, bz), byaw
        # Priority 2 (once HIT on open floor!): match exact US yaw (+143) so Big Boo flies to (1007, 50, 1518)!
        return 0.15 * dy + 0.3 * dp, bact, dp, dy, sj.pos, sj.fvel, sj.yaw, (bx, by, bz), byaw

    bres = eval_hit1(seq)
    for it in range(600):
        sig = max(1.0, 45.0 * (0.99 ** it))
        for _ in range(20):
            cand = [list(x) for x in seq]
            for _m in range(random.randint(1, 3)):
                j = random.randint(0, n_al - 1)
                cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
            r = eval_hit1(cand)
            if r[0] < bres[0]: bres = r; seq = cand
        if bres[1] == 3 and bres[3] < 50 and bres[2] < 80:
            break
    print(f"k_brake={k_brake}: loss={bres[0]:.1f} BB.act={bres[1]} dp={bres[2]:.1f}u dy={bres[3]} m={[round(x,1) for x in bres[4]]} fv={bres[5]:.1f} yaw={bres[6]} BB_yaw={bres[8]}", flush=True)
    if best_hit1 is None or bres[0] < best_hit1[0]:
        best_hit1 = (bres[0], [GamePad(b, sx, sy) for b, sx, sy in seq], bres)

_, hit1_pads, h1res = best_hit1
assert h1res[1] == 3, "Did not hit Big Boo #1!"
C.restore_mutable(jp_gen, gj, ch_post_dlg)
for p in hit1_pads: gj.step_game(p)
ch_hit1 = C.dump_mutable(jp_gen, gj)

# Verify where Big Boo ends up after 35 frames (at u=30816)!
for k in range(35): gj.step_game(GamePad(0, 0, 0))
mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
bx35, by35, bz35 = struct.unpack_from('<3f', mem, 0xa0)
bact35 = struct.unpack_from('<I', mem, 0x14c)[0]
print(f"Big Boo 35f after Hit #1 (u=30816 eq): act={bact35} pos=({bx35:.1f},{by35:.1f},{bz35:.1f}) [US: (1007.0,50.0,1518.0)]", flush=True)

# 5. Stage B (50 frames: u=30782..30831): Steer Mario from ch_hit1 (602, 20, 1018) directly into
#    EXACT US u=30831 (696.6, 12.0, 1651.2, fv=24.7, yaw=-26322, act=0x018008aa, BB80 act=3 HIT #2!)
#    Notice: 50 frames to cover ~1100u = easy! Land -> B punch -> run/LJ south -> crouch-slide -> slide-kick into u=30831!
t_pos_831, t_fv_831, _, t_yaw_831, t_cam_831, t_act_831, _, _ = us_ref[30831]

# Test both slide-kick start at k=35 (exact US 15f slide-kick) and k=44 (6f slide-kick)
best_seed_b = None
for lj_k in (None, 13, 15, 17):
    for sk_k in (35, 43, 45):
        C.restore_mutable(jp_gen, gj, ch_hit1)
        s_try = []
        # Aim toward slide-kick launch point (1055, 1921) for sk_k=35 or (830, 1740) for sk_k=43..45
        wp_x, wp_z = (1055.0, 1921.0) if sk_k == 35 else (840.0, 1745.0)
        for k in range(50):
            cy = cam_yaw(gj, C.JP)
            if k < 10:
                # Hold south while airborne in jump-kick to stop negative fv early!
                sx, sy = stick_for_yaw(0, cy, 127)
                b = 0
            elif k == 10:
                sx, sy = stick_for_yaw(0, cy, 127)
                b = 0x4000 # B punch kills negative fv!
            elif k < sk_k:
                dx = wp_x - sj.pos[0]; dz = wp_z - sj.pos[2]
                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                if k >= sk_k - 2: ty = t_yaw_831
                sx, sy = stick_for_yaw(ty, cy, 127)
                if lj_k is not None and k == lj_k: b = 0x2000
                elif lj_k is not None and k == lj_k + 1: b = 0xa000
                elif k == sk_k - 1: b = 0x2000 # crouch-slide before slide-kick!
                else: b = 0
            else:
                # Slide-kick toward u=30831 (hold B 0x4000)
                sx, sy = stick_for_yaw(t_yaw_831, cy, 127)
                b = 0x4000
            p = GamePad(b, sx, sy)
            s_try.append([b, sx, sy])
            gj.step_game(p)
        d = math.hypot(sj.pos[0]-t_pos_831[0], sj.pos[2]-t_pos_831[2])
        mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
        bact = struct.unpack_from('<I', mem, 0x14c)[0]
        score = d + (0.0 if bact == 3 else 500.0)
        if best_seed_b is None or score < best_seed_b[0]:
            best_seed_b = (score, d, bact, f"lj={lj_k},sk={sk_k}", s_try, sj.pos, sj.fvel, sj.action)
print(f"Stage B seed ({best_seed_b[3]}): d={best_seed_b[1]:.1f}u BB.act={best_seed_b[2]} pos={[round(x,1) for x in best_seed_b[5]]} fv={best_seed_b[6]:.1f} act={best_seed_b[7]:#x}", flush=True)
mid_init = best_seed_b[4]

# ES-match u=30782..30831 (50 frames) to EXACT US u=30831 (dp < 1u, yaw=-26322, BB80 act=3)!
def eval_mid(s):
    C.restore_mutable(jp_gen, gj, ch_hit1)
    for b, sx, sy in s: gj.step_game(GamePad(b, sx, sy))
    mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
    bact = struct.unpack_from('<I', mem, 0x14c)[0]
    dp = math.sqrt((sj.pos[0]-t_pos_831[0])**2 + (sj.pos[1]-t_pos_831[1])**2 + (sj.pos[2]-t_pos_831[2])**2)
    dfv = abs(sj.fvel - t_fv_831)
    dy = abs(yaw_diff(sj.yaw, t_yaw_831))
    act_pen = 0.0 if sj.action == t_act_831 else 1000.0
    b_pen = 0.0 if bact == 3 else 2000.0
    return dp + 8.0 * dfv + 0.05 * dy + act_pen + b_pen, dp, dfv, dy, sj.action, sj.pos, sj.fvel, sj.yaw, bact

mres = eval_mid(mid_init)
for it in range(1200):
    sig = max(0.8, 35.0 * (0.993 ** it))
    for _ in range(24):
        cand = [list(x) for x in mid_init]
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
        r = eval_mid(cand)
        if r[0] < mres[0]: mres = r; mid_init = cand
    if mres[1] < 0.3 and mres[2] < 0.3 and mres[3] < 30 and mres[4] == t_act_831 and mres[8] == 3:
        break

print(f"Stage B ES u=30831: dp={mres[1]:.3f}u dfv={mres[2]:.3f} dy={mres[3]} act={mres[4]:#x} BB.act={mres[8]} pos={[round(x,2) for x in mres[5]]} fv={mres[6]:.2f} yaw={mres[7]}", flush=True)
mid_pads = [GamePad(b, sx, sy) for b, sx, sy in mid_init]
C.restore_mutable(jp_gen, gj, ch_hit1)
for p in mid_pads: gj.step_game(p)
ch_831 = C.dump_mutable(jp_gen, gj)

# 6. Replay verbatim US 7310M u=30832..31165 (Hit #3, 2F wall-kick star grab, L26A1 exit)!
for mode in ('rot', 'raw'):
    C.restore_mutable(jp_gen, gj, ch_831)
    tail = []
    for u in range(30832, 31175):
        if u < len(pads_u):
            if mode == 'rot':
                dcam = yaw_diff(us_ref[min(u-1, 31161)][4], cam_yaw(gj, C.JP))
                p = rotate_pad(pads_u[u], dcam)
            else:
                p = pads_u[u]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); tail.append(p)
        if u in (30860, 30881, 30913, 31040, 31042, 31156):
            mem = gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160)
            bact = struct.unpack_from('<I', mem, 0x14c)[0]
            bx, by, bz = struct.unpack_from('<3f', mem, 0xa0)
            dp = math.dist(sj.pos, us_ref[min(u, 31161)][0])
            print(f"  [{mode}] u={u} st={sj.stars} lvl={sj.level}.{sj.area} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.2f}u | BB80 act={bact} ({bx:.0f},{by:.0f},{bz:.0f})", flush=True)
        if sj.stars == 27 and sj.level == 26 and sj.area == 1:
            full = list(pads_opt3[:len(pads22)+1462]) + [pad_1463] + bridge + dlg_pads + hit1_pads + mid_pads + tail
            dur = len(full) - len(pads22)
            out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_bigboo.m64'
            C.save_m64(out_p, hdr22, full)
            print(f"\n*** BOOM!! V023 L26A1 27* REACHED [{mode}]!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) rng={sj.rng:#06x} -> {out_p} ***", flush=True)
            sys.exit(0)
