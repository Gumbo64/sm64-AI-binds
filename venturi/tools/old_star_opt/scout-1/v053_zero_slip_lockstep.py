#!/usr/bin/env python3
"""STRICT 0-SLIP (dt=0) Micro-Steer Exact Reconvergence for V053 LLL:100c+S5!!
Starts from v053_seed_74c_fast.m64[:94371+550] (rel=550, u=66497, d=0.00u EXACT, ON SHELL!).
Locks JP to US 7310M u=66497..67594 with STRICT dt=0 (no time slip!), pulling any 1u drift
right back to <1u via micro-rotations (+-128..+-4096) so JP catches ALL 92 coins (including
rel=742, rel=926, Mr. I #1, Mr. I #2!) -> enters Volcano 22.2 at +0f (c=92, hp=0x880!) ->
splices verbatim 579f 7310M Volcano (d=0.00u) -> 58* @ 6.3 at +0f!!"""
import sys, math, time, struct, shutil, os
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads74 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_seed_74c_fast.m64')
_, pads_u = C.load_m64(C.US_M64)

START_REL = 730
U_BASE = 65947
U_START = U_BASE + START_REL   # 66677
U_VOLC = 67594                 # US enters 22.2 at u=67594

# Precompute US 7310M reference trajectory u=66497..67600
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(U_START): gu.step_game(pads_u[i])
us_ref = {}
for u in range(U_START, 67602):
    us_ref[u] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u])

# Replay JP prefix up to START_REL (d = 0.00u!)
prefix = list(pads74[:94371 + START_REL])
assert prefix[:len(pads52)] == pads52
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in prefix: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)
print(f'JP @rel={START_REL} (u={U_START}): d={math.dist(sj.pos, us_ref[U_START][0]):.3f} c={sj.coins}/{us_ref[U_START][4]} fv={sj.fvel:.2f} act=0x{sj.action:x}', flush=True)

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

def can_verbatim(ch, u_cur):
    """Fast path: verbatim pads_u[u_cur..u_cur+5] keeps d<2.5, c>=uc, same act, full hp."""
    if u_cur + 6 >= U_VOLC: return False
    C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
    for k in range(6):
        gj.step_game(pads_u[u_cur + k])
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[u_cur + k + 1]
        if (sj.level, sj.area) != (ulv, uar): return False
        if gj.get_game_state().health < 0x680: return False
        if sj.coins < uc: return False
        if sj.action != uact: return False
        if math.dist(sj.pos, upos) > 4.0: return False
    return True

def solve_zero_slip(start_ch, u0, horizon=16, B=18):
    """STRICT dt=0 micro-steer beam keeping JP locked at <2u from US 7310M!"""
    beam = [(0.0, start_ch, [])]
    for step in range(horizon):
        u = u0 + step
        if u >= 67598: break
        up = pads_u[u]
        up_full = rot_pad(up, 0, full=True)
        opts = [up, up_full]
        for da in (-2048, -1024, -512, -256, -128, 128, 256, 512, 1024, 2048):
            opts.append(rot_pad(up, da))
        for da in (-4096, 4096):
            opts.append(rot_pad(up, da, full=True))
        if any(pads_u[min(len(pads_u)-1, max(0, u + dk))].button & 0x8000 for dk in (-2, -1, 0, 1, 2)):
            opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
            opts.append(GamePad(up.button ^ 0x8000, up_full.stick_x, up_full.stick_y))
        seen = set(); uopts = []
        for o in opts:
            k = (o.button, o.stick_x, o.stick_y)
            if k not in seen: seen.add(k); uopts.append(o)

        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[u + 1]
        cands = []
        for _, ch, pl in beam:
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                hp = gj.get_game_state().health
                if hp < 0x480: continue
                if sj.level == 22 and sj.area == 2:
                    if sj.coins == 92:
                        print(f'  >>> VOLCANO 22.2 ENTERED @ u={u+1} (dt=0!!) c={sj.coins} hp=0x{hp:x} <<<', flush=True)
                        return (C.dump_mutable(jp_gen, gj), pl + [o], True)
                    continue
                if sj.level != 22 or sj.area != 1 or sj.coins > 92: continue
                if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                if ufv > 35.0 and sj.fvel < 15.0: continue
                d = math.dist(sj.pos, upos)
                dfv = abs(sj.fvel - ufv)
                dy = yaw_diff(sj.yaw, uyaw) / 100.0
                ap = 0.0 if sj.action == uact else 120.0
                cp = max(0, uc - sj.coins) * 600.0
                # Extra boost for Mr. I #2 spin-kill during u=67170..67215!
                mri_b = 0.0
                if 67170 <= u <= 67215:
                    ma, mfc, _ = mri_state()
                    mri_b = (-300.0 if ma == 2 else (-1000.0 if ma == 3 else 0.0)) - mfc / 500.0
                sc = d + 4.0 * dfv + 0.25 * dy + ap + cp + mri_b
                bkey = (sj.coins, int(sj.pos[0]//3), int(sj.pos[1]//5), int(sj.pos[2]//3), sj.action == 0x20810446)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.fvel))
        if not cands:
            break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
    if not beam or not beam[0][2]:
        return None
    return (beam[0][1], beam[0][2], False)

t0 = time.time()
cur_u = U_START
extra = []
entered_volc = False
fast_n = 0; beam_n = 0

while cur_u < 67598:
    if can_verbatim(cur_ch, cur_u):
        C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
        p = pads_u[cur_u]; gj.step_game(p)
        cur_ch = C.dump_mutable(jp_gen, gj); extra.append(p)
        cur_u += 1; fast_n += 1
        continue
    beam_n += 1
    res = solve_zero_slip(cur_ch, cur_u, horizon=16, B=18)
    if res is None:
        print(f'[STOP] beam empty at u={cur_u}', flush=True); break
    bch, bpl, ok_v = res
    if ok_v:
        cur_ch = bch; extra.extend(bpl); entered_volc = True; break
    commit = min(len(bpl), 6)
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    for p in bpl[:commit]:
        gj.step_game(p); extra.append(p)
    cur_ch = C.dump_mutable(jp_gen, gj)
    cur_u += commit
    upos, _, _, _, uc, _, _ = us_ref[min(cur_u, 67601)]
    if beam_n % 4 == 1 or cur_u >= 67150 or sj.coins < uc or math.dist(sj.pos, upos) > 15.0:
        mri_s = f' mri={mri_state()[:2]}' if 67150 <= cur_u <= 67335 else ''
        print(f'[{time.time()-t0:5.1f}s] u={cur_u} (rel={START_REL+len(extra):4d}) c={sj.coins}/{uc} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, upos):5.2f} fv={sj.fvel:4.1f}{mri_s} (fast={fast_n}, beam={beam_n})', flush=True)

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
pre_volc = prefix + extra
print(f'\nZero-slip end ({time.time()-t0:.1f}s): f={len(pre_volc)} (+{len(pre_volc)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x}', flush=True)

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
        rngfree_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64'
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        exact_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt_exact_p0.m64'
        if os.path.exists(out_p) and not os.path.exists(rngfree_p):
            shutil.copy2(out_p, rngfree_p)
        C.save_m64(exact_p, hdr52, full)
        C.save_m64(out_p, hdr52, full)
        # Continuous Frame-0 JP WASM verification!
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT ZERO-SLIP!! len={len(full)} dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) act=0x{sj2.action:x} pos={[round(x,1) for x in sj2.pos]} rng=0x{rng2:04x} ***')
else:
    C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_zslip_progress.m64', hdr52, pre_volc)
    print('Saved -> runs/old_star_opt/scout-1/v053_zslip_progress.m64')
