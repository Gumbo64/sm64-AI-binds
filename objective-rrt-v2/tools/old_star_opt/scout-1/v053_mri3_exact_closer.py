#!/usr/bin/env python3
"""Exact Closer for V053 LLL:100c+S5 (~+25..+45f vs US 7310M, saving ~4,680f!!):
1. Stage 1 (proven task-1045 params on fm=95577, u0=67152): kills Mr. I #2 (mri_act=3!) with c=67, hp=0x880.
2. Stage 2a (fast heading-guided shell beam): sweeps the 4 west-lava coins (67->71) + Mr. I #2's live +5c blue coin (71->76!).
3. Stage 2b: steers into 8-coin ring [6766,307,1410] (u=67391) -> tracks US 7310M u=67391..67594 -> Volcano 22.2 (c=92, hp=0x880)!
4. Splices verbatim 579f 7310M Volcano (u=67595..68179, d=0.00u) -> 58* @ L6A3 -> continuous Frame-0 JP WASM verify!"""
import sys, math, time, struct, shutil, os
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
prefix[95577] = GamePad(p577.button ^ 0x8000, p577.stick_x, p577.stick_y)
assert prefix[:len(pads52)] == pads52

gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(U_START): gu.step_game(pads_u[i])
us_ref = {}
for u in range(U_START, 67605):
    us_ref[u] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u])

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in prefix: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)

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
    return struct.unpack_from('<I', m, 0x14c)[0], struct.unpack_from('<i', m, 0xfc)[0], struct.unpack_from('<I', m, 0x154)[0]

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

def active_lava_coins():
    """Return active coins in the west-lava loop x in [2900, 4800], z in [-4200, -2200]."""
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    out = []
    for idx in range(240):
        off = idx * 0x260
        if not (struct.unpack_from('<H', mem, off + 0x74)[0] & 1): continue
        if struct.unpack_from('<I', mem, off + 0x130)[0] != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if 2800.0 <= x <= 4800.0 and -4200.0 <= z <= -2200.0:
            out.append((x, y, z))
    return out

# === STAGE 1: Proven task-1045 parameters -> Mr. I #2 act=3, c=67, hp=0x880! ===
print('=== Stage 1: Kill Mr. I #2 (act=3, c=67, hp=0x880) ===', flush=True)
t0 = time.time()
beam = [(0.0, cur_ch, [])]
for k in range(66):
    u = U_START + k
    up = pads_u[u]
    up_full = rot_pad(up, 0, full=True)
    opts = [up, up_full] + [rot_pad(up, da) for da in (-4096, -2048, -1024, -512, 512, 1024, 2048, 4096)]
    opts += [rot_pad(up, da, full=True) for da in (-6144, -3072, 3072, 6144)]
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
            ma, mfc, mtmr = mri_state()
            d = math.dist(sj.pos, upos)
            d_mri = math.hypot(sj.pos[0] - 6673.0, sj.pos[2] + 3060.0)
            if ma == 2:
                mri_rew = -3000.0 - mfc / 40.0
            elif ma == 3:
                mri_rew = -9000.0
            else:
                mri_rew = (130.0 - d_mri) * 8.0 if d_mri < 130.0 else 0.0
            c_def = max(0, uc - sj.coins) * 450.0
            dw = 2.0 if ma == 3 else 1.0
            sc = dw * d + 3.0 * abs(sj.fvel - ufv) + 0.15 * (yaw_diff(sj.yaw, uyaw) / 100.0) + (0.0 if sj.action == uact else 50.0) + c_def + mri_rew
            bkey = (ma, sj.coins, int(mfc // 8192), int(sj.pos[0]//12), int(sj.pos[2]//12))
            cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, ma, mfc, mtmr))
    cands.sort(key=lambda x: x[0])
    nxt = []; used = set()
    for c in cands:
        if c[1] in used: continue
        used.add(c[1]); nxt.append((c[0], c[2], c[3]))
        if len(nxt) >= 24: break
    beam = nxt
    if k in (25, 48, 55, 62, 65):
        print(f'  k={k:2d} u={u+1}: d={cands[0][4]:5.1f} c={cands[0][5]}/{uc} mri=(act={cands[0][6]}, fc={cands[0][7]}, tmr={cands[0][8]})', flush=True)

cur_ch = beam[0][1]
extra = list(beam[0][2])
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
print(f'Post-Stage1 ({time.time()-t0:.1f}s): rel={len(prefix)+len(extra)-94371} c={sj.coins} hp=0x{gj.get_game_state().health:x} mri={mri_state()} pos={[round(x) for x in sj.pos]} lava_coins={active_lava_coins()}', flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_mri3_67c.m64', hdr52, prefix + extra)

# === STAGE 2a: Fast heading-guided shell legs to grab ALL 4 lava coins (67->71) + Mr. I +5c blue coin (71->76) + reach 8-coin ring [6766,307,1410]! ===
DIRS = [(0,127),(90,90),(127,0),(90,-90),(0,-127),(-90,-90),(-127,0),(-90,90)]
SOPTS = [GamePad(0, sx, sy) for sx, sy in DIRS] + [GamePad(0x8000, sx, sy) for sx, sy in DIRS]

def shell_leg(start_ch, target_xyz, target_coins, max_steps=90, B=24, stop_dist=250.0, stop_on_coins=False, track_blue=False, grid=140):
    C.restore_mutable(jp_gen, gj, start_ch); sj.refresh_base()
    c0 = sj.coins
    beam = [(0.0, start_ch, [])]
    for step in range(max_steps):
        cands = []
        for _, ch, pl in beam:
            for o in SOPTS:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if sj.level != 22 or sj.area != 1 or gj.get_game_state().health < 0x580: continue
                if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                tgt = target_xyz
                if track_blue and sj.coins < target_coins:
                    bp = get_mri_blue_coin()
                    if bp is not None: tgt = bp
                d = math.dist(sj.pos, tgt)
                tyaw = int(math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2]) * 32768.0 / math.pi)
                herr = (yaw_diff(sj.yaw, tyaw) / 32768.0) * 900.0
                sc = d + herr - 1600.0 * (sj.coins - c0) - 2.5 * sj.fvel + max(0.0, 40.0 - sj.fvel) * 15.0
                bkey = (sj.coins, int(sj.pos[0]//grid), int(sj.pos[1]//grid), int(sj.pos[2]//grid), sj.action == 0x20810446)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.pos, sj.fvel))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if cands[0][5] >= target_coins and (stop_on_coins or cands[0][4] <= stop_dist):
            print(f'  Leg DONE in {step+1}f: c={cands[0][5]}/{target_coins} d={cands[0][4]:.0f} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]}', flush=True)
            return beam[0][1], beam[0][2], True
    C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
    print(f'  Leg END ({max_steps}f): c={sj.coins}/{target_coins} d={math.dist(sj.pos, target_xyz):.0f} pos={[round(x) for x in sj.pos]}', flush=True)
    return beam[0][1], beam[0][2], False

print('\n=== Stage 2a: 4 lava coins (67->71) + Mr. I +5c blue coin (71->76) ===', flush=True)
# 1) Coin #68 at [4340, 50, -2692]
cur_ch, seg, _ = shell_leg(cur_ch, (4340, 50, -2692), 68, max_steps=75, B=24, stop_on_coins=True, grid=140); extra.extend(seg)
# 2) Coin #69 at [3373, 34, -2823]
cur_ch, seg, _ = shell_leg(cur_ch, (3373, 34, -2823), 69, max_steps=50, B=24, stop_on_coins=True, grid=120); extra.extend(seg)
# 3) Coin #70 at [3488, 31, -3654]
cur_ch, seg, _ = shell_leg(cur_ch, (3488, 31, -3654), 70, max_steps=50, B=24, stop_on_coins=True, grid=120); extra.extend(seg)
# 4) Coin #71 at [4340, 50, -3700]
cur_ch, seg, _ = shell_leg(cur_ch, (4340, 50, -3700), 71, max_steps=50, B=24, stop_on_coins=True, grid=120); extra.extend(seg)
# 5) Mr. I's +5c blue coin (~[6580, 350, -3000], live-tracked!) -> c=76!
cur_ch, seg, ok76 = shell_leg(cur_ch, (6620, 200, -3020), 76, max_steps=110, B=28, stop_on_coins=True, track_blue=True, grid=120); extra.extend(seg)
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
print(f'Post-BlueCoin ({time.time()-t0:.1f}s): rel={len(prefix)+len(extra)-94371} c={sj.coins} hp=0x{gj.get_game_state().health:x} pos={[round(x) for x in sj.pos]} blue={get_mri_blue_coin()}', flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_mri3_76c.m64', hdr52, prefix + extra)

# 6) Steer straight onto 8-coin ring entry [6650, 307, 1100] (approaching u=67391 [6766, 307, 1410]!)
print('\n=== Stage 2b: Re-latch to 7310M 8-coin ring (u=67387..67594 -> Volcano 92c!) ===', flush=True)
cur_ch, seg, _ = shell_leg(cur_ch, (6720, 307, 1200), sj.coins, max_steps=90, B=24, stop_dist=250.0, grid=140); extra.extend(seg)

# Now track US 7310M u=67387..67594 into Volcano 22.2 (c=92, hp=0x880)!
cur_u = 67387
entered_volc = False
def solve_tail(start_ch, u0, horizon=20, B=20):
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
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[nu]
                    if (ulv, uar) != (22, 1): continue
                    if ufv > 35.0 and sj.fvel < 15.0: continue
                    d = math.dist(sj.pos, upos)
                    c_def = max(0, uc - sj.coins) * 700.0
                    sc = d + 4.0 * abs(sj.fvel - ufv) + 0.3 * (yaw_diff(sj.yaw, uyaw)/200.0) + (0.0 if sj.action == uact else 55.0) + c_def + (0.0 if nu == u_cur+1 else 7.0)
                    if sc < best_sc: best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (sj.coins, best_u, int(sj.pos[0]//12), int(sj.pos[1]//16), int(sj.pos[2]//12), sj.action == 0x20810446)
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

while cur_u < U_VOLC and len(extra) < 700:
    res = solve_tail(cur_ch, cur_u, horizon=20, B=20)
    if res is None:
        print(f'[STOP] tail empty at u={cur_u}', flush=True); break
    bch, bu, bpl, ok_v = res
    if ok_v:
        cur_ch = bch; extra.extend(bpl); entered_volc = True; break
    commit = min(len(bpl), 8)
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    for p in bpl[:commit]: gj.step_game(p); extra.append(p)
    cur_ch = C.dump_mutable(jp_gen, gj)
    best_mu = cur_u + commit; best_md = 1e18
    for nu in range(max(67385, cur_u+commit-4), min(U_VOLC, cur_u+commit+5)):
        upos, ufv, _, _, _, ulv, uar = us_ref[nu]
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
        if sj.stars == 58 and sj.level == 6 and sj.area == 3: break
    full = pre_volc + tail
    dur = len(full) - 94371
    lll_mask = gj.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
    sf = struct.unpack_from('<I', gj.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
    rng = struct.unpack_from('<H', gj.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
    print(f'Spliced 7310M Volcano: len={len(full)} (dur={dur}f, delta={dur-2233:+d}f) z={sj.level}.{sj.area} st={sj.stars} lll=0x{lll_mask:02x} sf=0x{sf:x} pos={[round(x,1) for x in sj.pos]} rng=0x{rng:04x}')
    if sj.stars == 58 and sj.level == 6 and sj.area == 3 and lll_mask == 0x7f and sf == 0x1900012f:
        rngfree_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64'
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        exact_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_exact.m64'
        if os.path.exists(out_p) and not os.path.exists(rngfree_p):
            shutil.copy2(out_p, rngfree_p)
        C.save_m64(exact_p, hdr52, full)
        C.save_m64(out_p, hdr52, full)
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT EXACT!! len={len(full)} dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) act=0x{sj2.action:x} pos={[round(x,1) for x in sj2.pos]} rng=0x{rng2:04x} ***')
