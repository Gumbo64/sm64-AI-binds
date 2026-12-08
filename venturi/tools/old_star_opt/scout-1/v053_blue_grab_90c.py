#!/usr/bin/env python3
"""Start at f=95,745 of verified v053_slip_best_85c.m64 (15f before Mr. I's platform, c=69),
scoop up Object #140 (+5c blue coin!) via Blue-Coin Magnet -> c=74 -> rejoin 7310M shell line ->
enter Volcano (22.2) with 90c! And dump all active coins in Volcano (22.2)."""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_85 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_slip_best_85c.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

spawn_u = 66234
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(spawn_u + 1050): gu.step_game(pads_u[i])
us_ref = {}
u_volc_enter = None
for u_idx in range(spawn_u + 1050, 68190):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
    if u_volc_enter is None and su.level == 22 and su.area == 2:
        u_volc_enter = u_idx
    if u_idx < len(pads_u):
        gu.step_game(pads_u[u_idx])

# Load v053_slip_best_85c up to f=95748 (right when approaching Mr. I platform!)
cut = 95748
pads_seed = pads_85[:cut]
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_seed: gj.step_game(p)
jp_start = C.dump_mutable(jp_gen, gj)

def find_mri_blue_coin():
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    for idx in range(240):
        off = idx * 0x260
        af = struct.unpack_from('<H', mem, off + 0x74)[0]
        if not (af & 1): continue
        itype = struct.unpack_from('<I', mem, off + 0x130)[0]
        if itype != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if 5500.0 <= x <= 7500.0 and -4000.0 <= z <= -2200.0:
            return (x, y, z, idx)
    return None

best_m = min(((math.dist(sj.pos, v[0]), u) for u, v in us_ref.items() if spawn_u+1070 <= u <= spawn_u+1100), key=lambda x: x[0])
u_start = best_m[1]
print(f'At f={cut}: pos={[round(x) for x in sj.pos]} c={sj.coins} fv={sj.fvel:.1f} act=0x{sj.action:x} match_rel={u_start-spawn_u} d={best_m[0]:.1f} bc={find_mri_blue_coin()}', flush=True)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def solve_blue_grab(start_ch, u0, steps=40, B=48):
    """Grab Object #140 (+5c blue coin) then merge right back onto US rel=1095..1125 shell trajectory!"""
    target_c = 74
    beam = [(0.0, start_ch, u0, [], [])]
    for step in range(steps):
        cands = []
        for _, ch, u_cur, pl, ul in beam:
            up = pads_u[min(u_cur, len(pads_u)-1)]
            opts = [up, GamePad(0, 0, 127), GamePad(0x8000, 0, 127), GamePad(0, 127, 0), GamePad(0x8000, 127, 0)]
            for da in (-16384, -12288, -8192, -4096, -2048, 2048, 4096, 8192, 12288, 16384):
                opts.append(rot_pad(up, da))
                opts.append(rot_pad(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y), da))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if sj.level != 22 or sj.area != 1 or sj.fvel < 20.0: continue
                got = (sj.coins >= target_c)
                bc = None if got else find_mri_blue_coin()
                best_sc = 1e18; best_u = u_cur + 1
                # After grabbing blue coin, allow wider u window to re-sync onto US shell trajectory!
                u_range = range(max(u_start, u_cur - 2), min(u_volc_enter, u_cur + 4)) if got else (u_cur + 1, u_cur)
                for nu in u_range:
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[nu]
                    d = math.dist(sj.pos, upos)
                    if not got:
                        dbc = math.dist(sj.pos, bc[:3]) if bc else 1000.0
                        sc = 4000.0 + 3.0 * dbc + 0.1 * d
                    else:
                        ap = 0.0 if sj.action == uact else 120.0
                        sc = d + 4.0 * abs(sj.fvel - ufv) + 0.25 * yaw_diff(sj.yaw, uyaw)/200.0 + ap
                    if sc < best_sc:
                        best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (got, best_u, int(sj.pos[0]//32), int(sj.pos[1]//32), int(sj.pos[2]//32), sj.action)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], ul + [best_u]))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4], c[5]))
            if len(nxt) >= B: break
        beam = nxt
        if step % 10 == 9 or step == steps - 1:
            C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
            print(f'  blue step {step+1:2d}: sc={beam[0][0]:6.1f} c={sj.coins} rel={beam[0][2]-spawn_u} pos={[round(x) for x in sj.pos]} fv={sj.fvel:.1f} act=0x{sj.action:x}', flush=True)
    return beam[0]

def solve_slip_window(start_ch, u0, steps=26, B=24):
    beam = [(0.0, start_ch, u0, [], [])]
    for step in range(steps):
        cands = []
        for _, ch, u_cur, pl, ul in beam:
            up = pads_u[min(u_cur, len(pads_u)-1)]
            opts = [up]
            for du in (-1, 1):
                if 0 <= u_cur + du < len(pads_u): opts.append(pads_u[u_cur + du])
            for da in (-8192, -4096, -2048, -1024, 1024, 2048, 4096, 8192):
                opts.append(rot_pad(up, da))
            if any(pads_u[min(len(pads_u)-1, max(0, u_cur+dk))].button & 0x8000 for dk in range(-3, 4)):
                opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
                opts.append(GamePad(0x8000, up.stick_x, up.stick_y))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[nu]
                    if (sj.level, sj.area) != (ulv, uar): continue
                    d = math.dist(sj.pos, upos)
                    ap = 0.0 if sj.action == uact else 220.0
                    # Reward coins directly (NEVER penalize advancing u!)
                    cp = -25.0 * sj.coins
                    bp = 1500.0 if (ufv > 40.0 and sj.fvel < 25.0) else 0.0
                    sc = d + 4.0*abs(sj.fvel - ufv) + 0.25*yaw_diff(sj.yaw, uyaw)/200.0 + ap + cp + bp + (0.0 if nu==u_cur+1 else 4.0)
                    if sc < best_sc:
                        best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (best_u, sj.coins, int(sj.pos[0]//20), int(sj.pos[1]//20), int(sj.pos[2]//20), sj.action)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], ul + [best_u]))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4], c[5]))
            if len(nxt) >= B: break
        beam = nxt
    return beam[0]

t0 = time.time()
print('\n=== Step 1: Grab Object #140 (+5c Blue Coin!) ===', flush=True)
sc, cur_ch, cur_u, blue_pads, blue_us = solve_blue_grab(jp_start, u_start, steps=44, B=48)
extra = list(blue_pads)
hist = [(cur_u, cur_ch, len(extra))]

print('\n=== Step 2: Track rel=%d -> Volcano (rel=1361, target 90c!) ===' % (cur_u - spawn_u), flush=True)
rebeams = 0
best_saved = (74, cur_u - spawn_u, cur_ch, list(extra))
while cur_u < u_volc_enter and rebeams < 30:
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    div = False
    while cur_u < u_volc_enter:
        up = pads_u[cur_u]; gj.step_game(up); extra.append(up); cur_u += 1
        ch_now = C.dump_mutable(jp_gen, gj); hist.append((cur_u, ch_now, len(extra)))
        if len(hist) > 40: hist.pop(0)
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        if sj.level == 22 and sj.coins >= best_saved[0] and d < 350:
            best_saved = (sj.coins, cur_u - spawn_u, ch_now, list(extra))
        if d > 28.0 or sj.action != uact or (ufv > 40 and sj.fvel < ufv - 10.0) or (sj.level, sj.area) != (ulv, uar):
            div = True
            print(f'  [DIV #{rebeams+1:2d} @ rel={cur_u-spawn_u:4d}] d={d:5.1f} fv={sj.fvel:4.1f}/{ufv:4.1f} c={sj.coins:3d}/{uc:3d} act={sj.action:x}/{uact:x} ({time.time()-t0:.1f}s)', flush=True)
            break
        cur_ch = ch_now
    if not div:
        print(f'  [VOLCANO REACHED rel={cur_u-spawn_u}!] c={sj.coins} z={sj.level}.{sj.area} ({time.time()-t0:.1f}s)', flush=True)
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
        break
    rebeams += 1
    bk_idx = max(0, len(hist) - 12)
    bk_u, bk_ch, bk_elen = hist[bk_idx]
    del extra[bk_elen:]
    del hist[bk_idx + 1:]
    sc, new_ch, new_u, new_pads, new_us = solve_slip_window(bk_ch, bk_u, steps=26, B=24)
    C.restore_mutable(jp_gen, gj, bk_ch); sj.refresh_base()
    for p, uu in zip(new_pads, new_us):
        gj.step_game(p); extra.append(p)
        hist.append((uu, C.dump_mutable(jp_gen, gj), len(extra)))
        if len(hist) > 40: hist.pop(0)
    cur_ch = new_ch; cur_u = new_u
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
    d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
    if sj.level == 22 and sj.coins >= best_saved[0] and d_after < 350:
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
    print(f'  [POST #{rebeams:2d} @ rel={cur_u-spawn_u:4d}] d={d_after:5.1f} c={sj.coins:3d}/{uc:3d} fv={sj.fvel:4.1f}/{ufv:4.1f} z={sj.level}.{sj.area}', flush=True)
    if d_after > 350.0 or sj.level != 22:
        break

volc_pads = pads_seed + best_saved[3]
out_volc = f'{BASE}/runs/old_star_opt/scout-1/v053_blue90_volc_{best_saved[0]}c.m64'
C.save_m64(out_volc, hdr_j, volc_pads)
print(f'Saved {out_volc}: c={best_saved[0]} rel={best_saved[1]} total_f={len(volc_pads)} (+{len(volc_pads)-94371}f from v052!)')

# Dump active coins inside Volcano (22.2)!
C.restore_mutable(jp_gen, gj, best_saved[2]); sj.refresh_base()
for _ in range(45):
    gj.step_game(GamePad(0,0,0))
    if sj.level == 22 and sj.area == 2 and sj.action == 0xc400201:
        break
print(f'Inside 22.2: z={sj.level}.{sj.area} c={sj.coins} pos={[round(x) for x in sj.pos]} act=0x{sj.action:x}')
if sj.level == 22 and sj.area == 2:
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    coins = []
    for idx in range(240):
        off = idx * 0x260
        af = struct.unpack_from('<H', mem, off + 0x74)[0]
        if not (af & 1): continue
        itype = struct.unpack_from('<I', mem, off + 0x130)[0]
        if itype != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        coins.append((math.dist((x,y,z), sj.pos), [round(x), round(y), round(z)], idx))
    coins.sort()
    print(f'Active coins in 22.2 ({len(coins)}):')
    for r in coins[:20]: print(' ', r)
