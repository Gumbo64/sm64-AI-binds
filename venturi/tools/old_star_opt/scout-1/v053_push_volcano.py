#!/usr/bin/env python3
"""Push v053_slip_best_68c.m64 (rel=1045, +1342f, 68c) past rel=1083 -> rel=1360 (Volcano!)
with wider stick + larger beam B=24, and also trace what happens inside Volcano!"""
import sys, math, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_seed = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_slip_best_68c.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_seed: gj.step_game(p)
jp_1045 = C.dump_mutable(jp_gen, gj)
print(f'Loaded 68c seed ({len(pads_seed)}f, +{len(pads_seed)-94371}f): z={sj.level}.{sj.area} c={sj.coins} fv={sj.fvel:.1f} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})')

spawn_u = 66234
u_1045 = spawn_u + 1045
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(u_1045): gu.step_game(pads_u[i])
us_ref = {}
for u_idx in range(u_1045, 68185):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
    if u_idx < len(pads_u):
        gu.step_game(pads_u[u_idx])

# Print US rel=1075..1105 to see what happens at 1083..1094!
for u in range(spawn_u + 1075, spawn_u + 1105):
    p, fv, yaw, act, c, lv, ar, st = us_ref[u]
    up = pads_u[u]
    print(f'  US rel={u-spawn_u:4d} pad=({up.button:04x},{up.stick_x:4d},{up.stick_y:4d}) pos=({p[0]:6.0f},{p[1]:4.0f},{p[2]:6.0f}) fv={fv:4.1f} c={c:2d} act=0x{act:x}')

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def solve_slip_window(start_ch, u0, steps=26, B=24):
    beam = [(0.0, start_ch, u0, [])]
    for step in range(steps):
        cands = []
        for _, ch, u_cur, pl in beam:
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
                best_sc = 1e18; best_u = u_cur + 1; best_d = 99999.0
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[nu]
                    if (sj.level, sj.area) != (ulv, uar): continue
                    d = math.dist(sj.pos, upos)
                    ap = 0.0 if sj.action == uact else 220.0
                    cp = max(0, uc - sj.coins) * 20.0
                    bp = 1500.0 if (ufv > 40.0 and sj.fvel < 25.0) else 0.0
                    sc = d + 4.0*abs(sj.fvel - ufv) + 0.25*yaw_diff(sj.yaw, uyaw)/200.0 + ap + cp + bp + (0.0 if nu==u_cur+1 else 5.0)
                    if sc < best_sc:
                        best_sc = sc; best_u = nu; best_d = d
                if best_sc >= 1e17: continue
                bkey = (best_u, int(sj.pos[0]//16), int(sj.pos[1]//16), int(sj.pos[2]//16), sj.action)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], best_d, sj.coins, sj.fvel, sj.action))
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4]))
            if len(nxt) >= B: break
        beam = nxt
    return beam[0]

cur_ch = jp_1045; cur_u = u_1045; extra = []
best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
rebeams = 0
print('\n=== Pushing rel=1045 -> Volcano (rel=1360) ===')
while cur_u < 67594 and rebeams < 30:
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    hist = [(cur_u, cur_ch)]; div = False
    while cur_u < 67594:
        up = pads_u[cur_u]; gj.step_game(up); extra.append(up); cur_u += 1
        ch_now = C.dump_mutable(jp_gen, gj); hist.append((cur_u, ch_now))
        if len(hist) > 20: hist.pop(0)
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        if sj.level == 22 and sj.coins >= best_saved[0] and d < 300:
            best_saved = (sj.coins, cur_u - spawn_u, ch_now, list(extra))
        if d > 25.0 or sj.action != uact or (ufv > 40 and sj.fvel < ufv - 10.0) or (sj.level, sj.area) != (ulv, uar):
            div = True
            print(f'  [DIV #{rebeams+1} @ rel={cur_u-spawn_u:4d}] d={d:5.1f} fv={sj.fvel:4.1f}/{ufv:4.1f} c={sj.coins:3d}/{uc:3d} act={sj.action:x}/{uact:x}')
            break
        cur_ch = ch_now
    if not div:
        print(f'  [VOLCANO REACHED rel={cur_u-spawn_u}!] c={sj.coins} z={sj.level}.{sj.area}')
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
        break
    rebeams += 1
    bk_idx = max(0, len(hist) - 12)
    bk_u, bk_ch = hist[bk_idx]
    trim = len(hist) - 1 - bk_idx
    if trim > 0: del extra[-trim:]
    sc, new_ch, new_u, new_pads = solve_slip_window(bk_ch, bk_u, steps=26, B=24)
    extra.extend(new_pads); cur_ch = new_ch; cur_u = new_u
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
    d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
    if sj.level == 22 and sj.coins >= best_saved[0] and d_after < 300:
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra))
    print(f'  [POST #{rebeams:2d} @ rel={cur_u-spawn_u:4d}] sc={sc:6.1f} d={d_after:5.1f} c={sj.coins:3d}/{uc:3d} fv={sj.fvel:4.1f}/{ufv:4.1f} z={sj.level}.{sj.area}')
    if d_after > 350.0 or sj.level != 22:
        break

tot = len(pads_seed) + len(best_saved[3])
out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_slip_best_{best_saved[0]}c.m64'
C.save_m64(out_p, hdr_j, pads_seed + best_saved[3])
print(f'Saved {out_p}: c={best_saved[0]} rel={best_saved[1]} total_f={tot} (+{tot-94371}f from v052!)')
