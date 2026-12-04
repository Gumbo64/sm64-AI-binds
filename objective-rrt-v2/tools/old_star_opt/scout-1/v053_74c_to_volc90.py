#!/usr/bin/env python3
"""Steer v053_blue90_volc_74c.m64 (95,792f, +1421f, 74c on shell!) straight onto the 8-coin ring
(US rel=1157 at [6766, 307, 1410]) -> track US rel=1157..1361 -> enter Volcano (22.2) with 90c!
Also list every remaining active coin near the route AND inside Volcano (22.2)."""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_74 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_blue90_volc_74c.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

spawn_u = 66234
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(spawn_u + 1100): gu.step_game(pads_u[i])
us_ref = {}
u_volc_enter = None
for u_idx in range(spawn_u + 1100, 68190):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
    if u_volc_enter is None and su.level == 22 and su.area == 2:
        u_volc_enter = u_idx
    if u_idx < len(pads_u):
        gu.step_game(pads_u[u_idx])

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_74: gj.step_game(p)
jp_start = C.dump_mutable(jp_gen, gj)
print(f'Loaded 74c seed ({len(pads_74)}f, +{len(pads_74)-94371}f): c={sj.coins} pos={[round(x) for x in sj.pos]} fv={sj.fvel:.1f} act=0x{sj.action:x}', flush=True)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def steer_to_target(start_ch, target_pos, max_steps=75, B=24):
    """Guide shell Mario smoothly to target_pos (US rel=1153 entry into 8-coin ring)."""
    beam = [(math.dist(sj.pos, target_pos), start_ch, [])]
    # 8 cardinal stick directions + A jump options
    dirs = [(0, 127), (90, 90), (127, 0), (90, -90), (0, -127), (-90, -90), (-127, 0), (-90, 90)]
    base_opts = [GamePad(0, sx, sy) for sx, sy in dirs] + [GamePad(0x8000, sx, sy) for sx, sy in dirs]
    for step in range(max_steps):
        cands = []
        for _, ch, pl in beam:
            for o in base_opts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if sj.level != 22 or sj.area != 1 or sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                d = math.dist(sj.pos, target_pos)
                sc = d - 0.5 * sj.fvel - 150.0 * (sj.coins - 74)
                bkey = (sj.coins, int(sj.pos[0]//64), int(sj.pos[1]//64), int(sj.pos[2]//64), sj.action)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], d, sj.coins, sj.pos, sj.fvel))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if cands[0][4] < 90.0:
            print(f'  Reached target in {step+1}f: d={cands[0][4]:.1f} c={cands[0][5]} pos={[round(x) for x in cands[0][6]]} fv={cands[0][7]:.1f}', flush=True)
            return beam[0]
    C.restore_mutable(jp_gen, gj, beam[0][1]); sj.refresh_base()
    print(f'  Steer end ({max_steps}f): d={math.dist(sj.pos, target_pos):.1f} c={sj.coins} pos={[round(x) for x in sj.pos]} fv={sj.fvel:.1f}', flush=True)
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
                    cp = -40.0 * sj.coins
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

# Target US rel=1155 position (right at start of 8-coin ring!)
t_u = spawn_u + 1155
t_pos = us_ref[t_u][0]
print(f'Steering from 74c seed to US rel=1155 {tuple(round(x) for x in t_pos)}...', flush=True)
_, cur_ch, steer_pads = steer_to_target(jp_start, t_pos, max_steps=80, B=24)
cur_u = t_u
extra = list(steer_pads)
hist = [(cur_u, cur_ch, len(extra))]

# Track US rel=1155 -> Volcano (rel=1361)!
t0 = time.time()
rebeams = 0
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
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
        if d > 35.0 or sj.action != uact or (ufv > 40 and sj.fvel < ufv - 10.0) or (sj.level, sj.area) != (ulv, uar):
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

volc_pads = pads_74 + best_saved[3]
out_volc = f'{BASE}/runs/old_star_opt/scout-1/v053_volc_{best_saved[0]}c.m64'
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
