#!/usr/bin/env python3
"""Full V053 LLL:100c+S5 solver:
1. Coin-preserving time-slip tracker with exact path_hist from rel=451 (23/23c) -> rel=1080 (71/71c)
2. Live gObjectPool blue-coin magnet at rel=1080..1115 to grab Mr. I's +5c blue coin (76/76c!)
3. Time-slip tracker rel=1115 -> Volcano entry rel=1361 (92/92c!)
4. Exact 7310M 579-frame Volcano Lockstep (100c + S5 -> Castle Basement 6.3!)"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_seed = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_seed_rel452_23c.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_seed: gj.step_game(p)
jp_start = C.dump_mutable(jp_gen, gj)
print(f'Loaded 23c seed ({len(pads_seed)}f, +{len(pads_seed)-94371}f): z={sj.level}.{sj.area} c={sj.coins} fv={sj.fvel:.1f} act=0x{sj.action:x}')

spawn_u = 66234
u_start = spawn_u + 451
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(u_start): gu.step_game(pads_u[i])
us_ref = {}
u_volc_enter = None
for u_idx in range(u_start, 68190):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
    if u_volc_enter is None and su.level == 22 and su.area == 2:
        u_volc_enter = u_idx
    if u_idx < len(pads_u):
        gu.step_game(pads_u[u_idx])
print(f'US u_start={u_start} (rel=451, c={us_ref[u_start][4]}), u_volc_enter={u_volc_enter} (rel={u_volc_enter-spawn_u}, c={us_ref[u_volc_enter][4]})')

def find_mri_blue_coin():
    """Find active INTERACT_COIN near Mr. I platform (6600, 154..600, -3150)."""
    mem = gj.read_memory(C.JP['gObjectPool'], 240 * 0x260)
    best = None
    for idx in range(240):
        off = idx * 0x260
        af = struct.unpack_from('<H', mem, off + 0x74)[0]
        if not (af & 1): continue
        itype = struct.unpack_from('<I', mem, off + 0x130)[0]
        if itype != 0x10: continue
        x, y, z = struct.unpack_from('<fff', mem, off + 0xa0)
        if 5500.0 <= x <= 7500.0 and -4000.0 <= z <= -2200.0:
            best = (x, y, z, idx)
            break
    return best

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def solve_slip_window(start_ch, u0, steps=26, B=24, blue_magnet=False, target_c_min=0):
    # beam entry: (sc, ch, u_cur, pads_list, u_list)
    beam = [(0.0, start_ch, u0, [], [])]
    for step in range(steps):
        cands = []
        for _, ch, u_cur, pl, ul in beam:
            up = pads_u[min(u_cur, len(pads_u)-1)]
            opts = [up]
            for du in (-1, 1):
                if 0 <= u_cur + du < len(pads_u): opts.append(pads_u[u_cur + du])
            das = (-12288, -8192, -4096, -2048, 2048, 4096, 8192, 12288) if blue_magnet else (-8192, -4096, -2048, -1024, 1024, 2048, 4096, 8192)
            for da in das:
                opts.append(rot_pad(up, da))
            if blue_magnet or any(pads_u[min(len(pads_u)-1, max(0, u_cur+dk))].button & 0x8000 for dk in range(-3, 4)):
                opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
                opts.append(GamePad(0x8000, up.stick_x, up.stick_y))
                if blue_magnet:
                    opts.append(GamePad(0, up.stick_x, up.stick_y))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                bc = find_mri_blue_coin() if (blue_magnet and sj.coins < target_c_min) else None
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[nu]
                    if (sj.level, sj.area) != (ulv, uar): continue
                    d = math.dist(sj.pos, upos)
                    ap = 0.0 if sj.action == uact else (80.0 if blue_magnet else 220.0)
                    cp = max(0, uc - sj.coins) * 260.0
                    bp = 1500.0 if (ufv > 40.0 and sj.fvel < 25.0) else 0.0
                    if blue_magnet and bc is not None and sj.coins < target_c_min:
                        # Strongly attract Mario toward the bouncing blue coin!
                        dbc = math.dist(sj.pos, bc[:3])
                        sc = 2.5 * dbc + 0.35 * d + 2.0 * abs(sj.fvel - ufv) + cp + bp
                    else:
                        sc = d + 4.0*abs(sj.fvel - ufv) + 0.25*yaw_diff(sj.yaw, uyaw)/200.0 + ap + cp + bp + (0.0 if nu==u_cur+1 else 4.0)
                    if sc < best_sc:
                        best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (best_u, sj.coins, int(sj.pos[0]//24), int(sj.pos[1]//24), int(sj.pos[2]//24), sj.action)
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

cur_ch = jp_start; cur_u = u_start; extra = []
best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
rebeams = 0
last_coin_deficit = 0
did_blue_magnet = False
t0 = time.time()
hist = [(cur_u, cur_ch, 0)]

print('\n=== Tracking rel=451 (23c) -> Volcano (rel=1361, 92c) with Blue-Coin Magnet ===')
while cur_u < u_volc_enter and rebeams < 80:
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    div = False
    while cur_u < u_volc_enter:
        rel_now = cur_u - spawn_u
        # Trigger blue-coin magnet right when approaching Mr. I's platform at rel=1082!
        if not did_blue_magnet and rel_now >= 1082:
            did_blue_magnet = True
            bc = find_mri_blue_coin()
            print(f'  [BLUE MAGNET @ rel={rel_now}] c={sj.coins} blue_coin={bc}', flush=True)
            if bc is not None:
                sc, new_ch, new_u, new_pads, new_us = solve_slip_window(
                    cur_ch, cur_u, steps=36, B=32, blue_magnet=True, target_c_min=sj.coins + 5
                )
                C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
                for p, uu in zip(new_pads, new_us):
                    gj.step_game(p); extra.append(p)
                    hist.append((uu, C.dump_mutable(jp_gen, gj), len(extra)))
                    if len(hist) > 40: hist.pop(0)
                cur_ch = new_ch; cur_u = new_u
                C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
                upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
                d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
                last_coin_deficit = max(0, uc - sj.coins)
                print(f'  [POST BLUE MAGNET @ rel={cur_u-spawn_u}] c={sj.coins}/{uc} d={d_after:.1f} fv={sj.fvel:.1f}/{ufv:.1f} act={sj.action:x}/{uact:x}', flush=True)
                continue
        up = pads_u[cur_u]; gj.step_game(up); extra.append(up); cur_u += 1
        ch_now = C.dump_mutable(jp_gen, gj); hist.append((cur_u, ch_now, len(extra)))
        if len(hist) > 40: hist.pop(0)
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        cdef = max(0, uc - sj.coins)
        if sj.level == 22 and sj.coins >= best_saved[0] and d < 350:
            best_saved = (sj.coins, cur_u - spawn_u, ch_now, list(extra))
        new_coin_loss = (cdef > last_coin_deficit)
        if d > 28.0 or sj.action != uact or (ufv > 40 and sj.fvel < ufv - 10.0) or (sj.level, sj.area) != (ulv, uar) or new_coin_loss:
            div = True
            reason = 'COIN' if new_coin_loss else 'POS/ACT'
            print(f'  [DIV #{rebeams+1:2d} ({reason}) @ rel={cur_u-spawn_u:4d}] d={d:5.1f} fv={sj.fvel:4.1f}/{ufv:4.1f} c={sj.coins:3d}/{uc:3d} act={sj.action:x}/{uact:x} ({time.time()-t0:.1f}s)', flush=True)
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
    last_coin_deficit = max(0, uc - sj.coins)
    if sj.level == 22 and sj.coins >= best_saved[0] and d_after < 350:
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
    print(f'  [POST #{rebeams:2d} @ rel={cur_u-spawn_u:4d}] sc={sc:6.1f} d={d_after:5.1f} c={sj.coins:3d}/{uc:3d} fv={sj.fvel:4.1f}/{ufv:4.1f} z={sj.level}.{sj.area}', flush=True)
    if d_after > 350.0 or sj.level != 22:
        break

volc_pads = pads_seed + best_saved[3]
out_volc = f'{BASE}/runs/old_star_opt/scout-1/v053_magnet_volc_{best_saved[0]}c.m64'
C.save_m64(out_volc, hdr_j, volc_pads)
print(f'Saved {out_volc}: c={best_saved[0]} rel={best_saved[1]} total_f={len(volc_pads)} (+{len(volc_pads)-94371}f from v052!)')

# Test 7310M Volcano lockstep immediately!
C.restore_mutable(jp_gen, gj, best_saved[2]); sj.refresh_base()
pad_tail = []
for _ in range(15):
    if sj.level == 22 and sj.area == 2:
        break
    gj.step_game(GamePad(0,0,0)); pad_tail.append(GamePad(0,0,0))
if sj.level == 22 and sj.area == 2:
    print(f'\n=== Testing 7310M Volcano Lockstep from c={sj.coins} (total_f={len(volc_pads)+len(pad_tail)}) ===')
    for k in range(620):
        u_i = u_volc_enter + k
        if u_i >= len(pads_u): break
        p = pads_u[u_i]
        gj.step_game(p); pad_tail.append(p)
        if sj.stars >= 58 and sj.level == 6 and sj.area == 3:
            full_pads = volc_pads + pad_tail
            out_opt = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
            C.save_m64(out_opt, hdr_j, full_pads)
            dur = len(full_pads) - 94371
            print(f'*** JACKPOT!! V053 COMPLETE!! total_f={len(full_pads)} dur={dur}f (delta={dur-2233:+d}f vs US 2233f, SAVED {6954-dur}f!!) ***')
            print(f'Exit state: z={sj.level}.{sj.area} st={sj.stars} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})')
            break
    else:
        print(f'Volcano lockstep ended at z={sj.level}.{sj.area} st={sj.stars} c={sj.coins} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})')
