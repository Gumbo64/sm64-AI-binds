#!/usr/bin/env python3
"""Time-slip exact reconvergence from v053_zslip_progress.m64[:94371+874] (+0f, u=66821, c=32/32, d=22.6u)!
Tracks US 7310M u=66821..67594 -> Mr. I #2 (+5c) -> Volcano 22.2 (c=92, hp=0x880) -> verbatim 579f Volcano!"""
import sys, math, time, struct, shutil, os
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads_z = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_zslip_progress.m64')
_, pads_u = C.load_m64(C.US_M64)

START_REL = 874
U_START = 66821
U_VOLC = 67594

gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(U_START): gu.step_game(pads_u[i])
us_ref = {}
for u in range(U_START, 67605):
    us_ref[u] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u])

prefix = list(pads_z[:94371 + START_REL])
assert prefix[:len(pads52)] == pads52
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in prefix: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)
print(f'JP @rel={START_REL} (u={U_START}, +0f!): c={sj.coins}/{us_ref[U_START][4]} d={math.dist(sj.pos, us_ref[U_START][0]):.1f} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]}', flush=True)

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
    return struct.unpack_from('<I', m, 0x14c)[0], struct.unpack_from('<i', m, 0xfc)[0], struct.unpack_from('<i', m, 0xc8)[0]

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

def can_fast_step(ch, u_cur):
    if u_cur + 6 >= U_VOLC: return False
    if 67145 <= u_cur <= 67220 or 67305 <= u_cur <= 67350: return False
    C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
    for k in range(6):
        gj.step_game(pads_u[u_cur + k])
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[u_cur + k + 1]
        if (sj.level, sj.area) != (ulv, uar): return False
        if gj.get_game_state().health < 0x580: return False
        if sj.coins < uc: return False
        if sj.action != uact: return False
        if math.dist(sj.pos, upos) > 15.0: return False
    return True

def solve_window(start_ch, u0, horizon=22, B=18):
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
            opts.append(GamePad(0x8000, up_full.stick_x, up_full.stick_y))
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
                bc = get_mri_blue_coin() if (67305 <= u_cur <= 67350 and sj.coins < 76) else None
                mri_b = 0.0
                if 67150 <= u_cur <= 67220:
                    ma, mfc, myaw = mri_state()
                    mri_b = (-400.0 if ma == 2 else (-1800.0 if ma == 3 else 0.0)) - mfc / 300.0
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[nu]
                    if (ulv, uar) != (22, 1): continue
                    if ufv > 35.0 and sj.fvel < 15.0: continue
                    d = math.dist(sj.pos, upos)
                    c_def = max(0, uc - sj.coins) * 600.0
                    bc_p = (0.9 * math.dist(sj.pos, bc) - 0.5 * d) if bc is not None else 0.0
                    sc = d + 4.0 * abs(sj.fvel - ufv) + 0.3 * (yaw_diff(sj.yaw, uyaw)/200.0) + (0.0 if sj.action == uact else 55.0) + c_def + bc_p + mri_b + (0.0 if nu == u_cur+1 else 7.0)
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

t0 = time.time()
cur_u = U_START
extra = []
entered_volc = False
saved_59 = False
fast_n = 0; beam_n = 0

while cur_u < U_VOLC and len(extra) < 900:
    if can_fast_step(cur_ch, cur_u):
        C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
        p = pads_u[cur_u]; gj.step_game(p)
        cur_ch = C.dump_mutable(jp_gen, gj); extra.append(p)
        cur_u += 1; fast_n += 1
        continue
    beam_n += 1
    res = solve_window(cur_ch, cur_u, horizon=22, B=18)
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
        sc = math.dist(sj.pos, upos) + 3.5 * abs(sj.fvel - ufv) + (0.0 if sj.action == uact else 100.0)
        if sc < best_md: best_md = sc; best_mu = nu
    cur_u = best_mu
    if not saved_59 and cur_u >= 67145:
        C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_zslip_59c.m64', hdr52, prefix + extra)
        saved_59 = True
    upos, _, _, _, uc, _, _ = us_ref[cur_u]
    mri_s = f' mri={mri_state()}' if 67145 <= cur_u <= 67340 else ''
    print(f'[{time.time()-t0:5.1f}s] u={cur_u} (rel={START_REL+len(extra):4d}, slip={START_REL+len(extra)-(cur_u-65947):+d}f) c={sj.coins}/{uc} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, upos):5.1f} fv={sj.fvel:4.1f}{mri_s} (fast={fast_n})', flush=True)

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
pre_volc = prefix + extra
print(f'\nEnd ({time.time()-t0:.1f}s): f={len(pre_volc)} (+{len(pre_volc)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x}', flush=True)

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
else:
    C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_zslip874_progress.m64', hdr52, pre_volc)
