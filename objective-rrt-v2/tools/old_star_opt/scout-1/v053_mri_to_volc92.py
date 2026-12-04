#!/usr/bin/env python3
"""Surgical closer for V053 LLL:100c+S5 <= +30f EXACT RECONVERGENCE!
Starts from v053_exact92_progress3.m64[:95600] (rel=1229, u=67150, c=59/59, d=12.6u, hp=0x880):
1. Tightens approach to Mr. I (f=95600..95665, u=67150..67215) by ~13u so obj #28 hits oAction=2 @k=25 -> oAction=3 (DYING!) @k=60!
2. Tracks US 7310M u=67215..67594 -> catches Mr. I's +5c blue coin (c=76/76) -> 8-coin ring (84) -> 5-coin line (89) -> Volcano 3 coins (92) -> enters Volcano 22.2 (c=92, hp=0x880)!
3. Splices verbatim 7310M 579f Volcano (u=67595..68179, d=0.00u) -> 58* @ 6.3 and Frame-0 JP WASM verifies!"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads_p3 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_exact92_progress3.m64')
_, pads_u = C.load_m64(C.US_M64)

U_START = 67152
U_VOLC = 67594
prefix = list(pads_p3[:95605])
p577 = prefix[95577]
prefix[95577] = GamePad(p577.button ^ 0x8000, p577.stick_x, p577.stick_y)  # 1f A-toggle -> yaw=+1024, hits mri_act=2 verbatim @u0=67152!
assert prefix[:len(pads52)] == pads52

# Precompute US 7310M reference trajectory
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(U_START): gu.step_game(pads_u[i])
us_ref = {}
for u in range(U_START, 67605):
    us_ref[u] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u])

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in prefix: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)
print(f'JP @95600 (rel={len(prefix)-94371}, u={U_START}): c={sj.coins}/{us_ref[U_START][4]} d={math.dist(sj.pos, us_ref[U_START][0]):.1f} pos={[round(x) for x in sj.pos]}', flush=True)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da, full=False):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    rr = 127.0 if full else r
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(rr * math.sin(ang))), clamp(round(-rr * math.cos(ang))))

def mri_state():
    m = gj.read_memory(C.JP['gObjectPool'] + 28 * 0x260, 0x260)
    act = struct.unpack_from('<I', m, 0x14c)[0]
    fc = struct.unpack_from('<i', m, 0xfc)[0]
    yaw = struct.unpack_from('<i', m, 0xc8)[0]
    return act, fc, yaw

def get_mri_blue_coin():
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    for idx in range(240):
        off = idx * 0x260
        if not (struct.unpack_from('<H', mem, off + 0x74)[0] & 1): continue
        if struct.unpack_from('<I', mem, off + 0x130)[0] != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if 5600.0 <= x <= 7400.0 and -3800.0 <= z <= -2200.0:
            return (x, y, z)
    return None

# Stage 1: Keep Mario outside Mr. I's r=80 hitbox on fm=95577 (+yaw!) -> trigger mri_act=2 @ u=67178 -> mri_act=3 @ u=67215 -> exit WEST onto us_ref!
print('\n=== Stage 1: fm=95577 +yaw Mr. I spin-kill (u=67152..67222) ===', flush=True)
t0 = time.time()
beam = [(0.0, cur_ch, [])]
for k in range(70):
    u = U_START + k
    up = pads_u[u]
    up_full = rot_pad(up, 0, full=True)
    opts = [up, up_full] + [rot_pad(up, da) for da in (-4096, -2048, -1024, -512, 512, 1024, 2048, 4096)]
    opts += [rot_pad(up, da, full=True) for da in (-8192, -6144, -3072, 3072, 6144, 8192)]
    if any(pads_u[u + dk].button & 0x8000 for dk in (-2, -1, 0, 1, 2)):
        opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
    seen = set(); uopts = []
    for o in opts:
        kk = (o.button, o.stick_x, o.stick_y)
        if kk not in seen: seen.add(kk); uopts.append(o)
    upos, ufv, uyaw, uact, uc, _, _ = us_ref[u + 1]
    cands = []
    for _, ch, pl in beam:
        for o in uopts:
            C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
            gj.step_game(o)
            if sj.level != 22 or sj.area != 1 or gj.get_game_state().health < 0x680: continue
            if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
            ma, mfc, myaw = mri_state()
            d = math.dist(sj.pos, upos)
            dx = sj.pos[0] - 6673.0; dz = sj.pos[2] + 3060.0
            d_mri = math.hypot(dx, dz)
            if ma == 2:
                mri_rew = -3000.0 - mfc / 30.0
            elif ma == 3:
                mri_rew = -9000.0
            else:
                mri_rew = (130.0 - d_mri) * 8.0 if d_mri < 130.0 else 0.0
            c_def = max(0, uc - sj.coins) * 500.0
            # Once k>=46, strongly weight position + heading back onto WEST exit trajectory (us_ref)!
            dw = 2.4 if k >= 46 else 1.0
            yw = 0.6 if k >= 46 else 0.15
            sc = dw * d + 3.0 * abs(sj.fvel - ufv) + yw * (yaw_diff(sj.yaw, uyaw) / 100.0) + (0.0 if sj.action == uact else 50.0) + c_def + mri_rew
            bkey = (ma, sj.coins, int(mfc // 10000), int(sj.pos[0]//18), int(sj.pos[2]//18))
            cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, ma, mfc, d_mri))
    if not cands:
        print(f'  [WARN] Stage 1 empty at k={k} u={u}', flush=True); break
    cands.sort(key=lambda x: x[0])
    nxt = []; used = set()
    for c in cands:
        if c[1] in used: continue
        used.add(c[1]); nxt.append((c[0], c[2], c[3]))
        if len(nxt) >= 28: break
    beam = nxt
    if k in (8, 15, 22, 25, 35, 48, 55, 62, 65, 69):
        print(f'  k={k:2d} u={u+1}: d={cands[0][4]:5.1f} d_mri={cands[0][8]:5.1f} c={cands[0][5]}/{uc} mri=(act={cands[0][6]}, fc={cands[0][7]})', flush=True)

cur_ch = beam[0][1]
extra = list(beam[0][2])
cur_u = U_START + len(extra)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_mri3_67c.m64', hdr52, prefix + extra)

# Continue 35 frames verbatim (or micro-tracked if needed) through u=67215 and check mri_act == 3!
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
print(f'Post-Stage1 u={cur_u}: c={sj.coins}/{us_ref[cur_u][4]} d={math.dist(sj.pos, us_ref[cur_u][0]):.2f} mri={mri_state()}', flush=True)

# Test straight verbatim pads_u[67180..67594] first!!
test_pads = []
volc_direct = False
for u in range(cur_u, 67598):
    gj.step_game(pads_u[u]); test_pads.append(pads_u[u])
    if u in (67210, 67250, 67315, 67325, 67327, 67330, 67400, 67480, 67550, 67590, 67594):
        upos, _, _, _, uc, _, _ = us_ref[min(u+1, 67604)]
        print(f'  [verbatim test] u={u+1}: z={sj.level}.{sj.area} c={sj.coins}/{uc} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, upos):.2f} act=0x{sj.action:x} mri={mri_state()}', flush=True)
    if sj.level == 22 and sj.area == 2:
        print(f'  >>> DIRECT VERBATIM VOLCANO ENTRY @ u={u+1}!! c={sj.coins} hp=0x{gj.get_game_state().health:x} <<<', flush=True)
        if sj.coins == 92 and gj.get_game_state().health >= 0x380:
            extra.extend(test_pads)
            cur_ch = C.dump_mutable(jp_gen, gj)
            volc_direct = True
        break

def can_fast_step(ch, u_cur):
    if u_cur + 6 >= U_VOLC: return False
    if 67310 <= u_cur <= 67340: return False
    C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
    for k in range(6):
        gj.step_game(pads_u[u_cur + k])
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[u_cur + k + 1]
        if sj.level != ulv or sj.area != uar: return False
        if gj.get_game_state().health < 0x580: return False
        if sj.coins < uc: return False
        if sj.action != uact: return False
        if math.dist(sj.pos, upos) > 15.0: return False
    return True

def solve_window(start_ch, u0, horizon=20, B=18):
    beam = [(0.0, start_ch, u0, [])]
    for step in range(horizon):
        cands = []
        for _, ch, u_cur, pl in beam:
            up = pads_u[min(u_cur, len(pads_u)-1)]
            up_full = rot_pad(up, 0, full=True)
            opts = [up, up_full]
            for du in (-1, 1):
                if 0 <= u_cur + du < len(pads_u): opts.append(pads_u[u_cur + du])
            for da in (-6144, -3072, -1536, -512, 512, 1536, 3072, 6144):
                opts.append(rot_pad(up, da, full=True))
            opts.append(GamePad(up.button ^ 0x8000, up_full.stick_x, up_full.stick_y))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                hp = gj.get_game_state().health
                if hp < 0x480: continue
                if sj.level == 22 and sj.area == 2:
                    if sj.coins == 92:
                        print(f'  >>> VOLCANO 22.2 ENTERED @ u={u_cur}!! c={sj.coins} hp=0x{hp:x} <<<', flush=True)
                        return (C.dump_mutable(jp_gen, gj), u_cur + 1, pl + [o], True)
                    continue
                if sj.level != 22 or sj.area != 1 or sj.coins > 92: continue
                if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                bc = get_mri_blue_coin() if (67310 <= u_cur <= 67345 and sj.coins < 76) else None
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[nu]
                    if (ulv, uar) != (22, 1): continue
                    if ufv > 35.0 and sj.fvel < 15.0: continue
                    d = math.dist(sj.pos, upos)
                    c_def = max(0, uc - sj.coins) * 700.0
                    bc_p = (0.9 * math.dist(sj.pos, bc) - 0.5 * d) if bc is not None else 0.0
                    sc = d + 4.0 * abs(sj.fvel - ufv) + 0.3 * (yaw_diff(sj.yaw, uyaw)/200.0) + (0.0 if sj.action == uact else 60.0) + c_def + bc_p + (0.0 if nu == u_cur+1 else 6.0)
                    if sc < best_sc: best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (sj.coins, best_u, int(sj.pos[0]//10), int(sj.pos[1]//14), int(sj.pos[2]//10), sj.action == 0x20810446)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o]))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4]))
            if len(nxt) >= B: break
        beam = nxt
    if not beam or not beam[0][3]: return None
    return (beam[0][1], beam[0][2], beam[0][3], False)

entered_volc = volc_direct
if not entered_volc:
    print('\n=== Stage 2: Coin-strict tracker u=67180..67594 ===', flush=True)
    while cur_u < U_VOLC and len(extra) < 700:
        if can_fast_step(cur_ch, cur_u):
            C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
            p = pads_u[cur_u]; gj.step_game(p)
            cur_ch = C.dump_mutable(jp_gen, gj); extra.append(p); cur_u += 1
            continue
        res = solve_window(cur_ch, cur_u, horizon=20, B=18)
        if res is None:
            print(f'[STOP] beam empty at u={cur_u}', flush=True); break
        bch, bu, bpl, ok_v = res
        if ok_v:
            cur_ch = bch; extra.extend(bpl); entered_volc = True; break
        commit = min(len(bpl), 8)
        C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
        for p in bpl[:commit]: gj.step_game(p); extra.append(p)
        cur_ch = C.dump_mutable(jp_gen, gj)
        best_mu = cur_u + commit; best_md = 1e18
        for nu in range(max(U_START, cur_u+commit-4), min(U_VOLC, cur_u+commit+5)):
            upos, ufv, _, uact, _, ulv, uar = us_ref[nu]
            if (ulv, uar) != (22, 1): continue
            sc = math.dist(sj.pos, upos) + 3.0 * abs(sj.fvel - ufv)
            if sc < best_md: best_md = sc; best_mu = nu
        cur_u = best_mu
        upos, _, _, _, uc, _, _ = us_ref[cur_u]
        print(f'[{time.time()-t0:5.1f}s] u={cur_u} (rel={len(prefix)+len(extra)-94371:4d}) c={sj.coins}/{uc} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, upos):5.1f} pos={[round(x) for x in sj.pos]}', flush=True)

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
pre_volc = prefix + extra
print(f'\nPre-Volcano ({time.time()-t0:.1f}s): f={len(pre_volc)} (+{len(pre_volc)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x}', flush=True)

if entered_volc and sj.level == 22 and sj.area == 2 and sj.coins == 92:
    tail = []
    for k in range(600):
        p = pads_u[67595 + k]
        gj.step_game(p); tail.append(p)
        if sj.stars == 58 and sj.level == 6 and sj.area == 3:
            break
    full = pre_volc + tail
    dur = len(full) - 94371
    lll_mask = gj.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
    sf = struct.unpack_from('<I', gj.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
    rng = struct.unpack_from('<H', gj.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
    print(f'Spliced 7310M Volcano: len={len(full)} (dur={dur}f, delta={dur-2233:+d}f) z={sj.level}.{sj.area} st={sj.stars} lll=0x{lll_mask:02x} sf=0x{sf:x} pos={[round(x,1) for x in sj.pos]} rng=0x{rng:04x}')
    if sj.stars == 58 and sj.level == 6 and sj.area == 3 and lll_mask == 0x7f and sf == 0x1900012f:
        import shutil, os
        rngfree_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64'
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        exact_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_exact.m64'
        if os.path.exists(out_p) and not os.path.exists(rngfree_p):
            shutil.copy2(out_p, rngfree_p)
        C.save_m64(exact_p, hdr52, full)
        C.save_m64(out_p, hdr52, full)
        # Full continuous Frame-0 JP WASM verification!
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        act2 = sj2.action
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT #2!! len={len(full)} dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) act=0x{act2:x} pos={[round(x,1) for x in sj2.pos]} rng=0x{rng2:04x} ***')
