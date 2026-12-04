#!/usr/bin/env python3
"""Time-slip (dt in {-1, 0, +1}) + micro-steer rolling tracker for V053 LLL:100c+S5
starting from our verified continuous v053_seed_rel452_23c.m64 (+739f, 23c, fv=64 on shell)!
When JP lands 1f late on a 1-frame jump edge (like rel=462!), allows 1-frame JP step (dt=+1)
so JP catches the jump pad cleanly and resumes tracking US 7310M at +1f offset!"""
import sys, math, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

# Load our continuous v053_seed_rel452_23c.m64 (94371 + 739 = 95110f, rel=452, 23c!)
hdr_j, pads_seed = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_seed_rel452_23c.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_seed: gj.step_game(p)
jp_452 = C.dump_mutable(jp_gen, gj)
print(f'Loaded seed @95110 (+739f): z={sj.level}.{sj.area} c={sj.coins} rc={sj.red_coins} fv={sj.fvel:.1f} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})')

# Record full US 7310M ref from rel=452 (u=66234+452=66686) to 68185!
spawn_u = 66234
u_452 = spawn_u + 452
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(u_452): gu.step_game(pads_u[i])
print(f'US @u_452 ({u_452}): z={su.level}.{su.area} c={su.coins} rc={su.red_coins} fv={su.fvel:.1f} act=0x{su.action:x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f})')

us_ref = {}
for u_idx in range(u_452, 68185):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
    if u_idx < len(pads_u):
        gu.step_game(pads_u[u_idx])

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def best_u_match(sj, u_center, win=4):
    """Find best matching US frame within [u_center-win, u_center+win] (allows +-1..4f time-slip!)."""
    best = (1e18, u_center, 99999.0)
    for u in range(max(u_452, u_center - win), min(68180, u_center + win + 1)):
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[u]
        if (sj.level, sj.area) != (ulv, uar): continue
        d = math.dist(sj.pos, upos)
        sc = d + 4.0*abs(sj.fvel - ufv) + (0.0 if sj.action == uact else 200.0) + 1.5*abs(u - u_center)
        if sc < best[0]:
            best = (sc, u, d)
    return best

def solve_slip_window(start_ch, u0, steps=24, B=16):
    """Beam search for `steps` JP frames starting near US frame `u0`.
    Each beam state tracks its OWN matched `u_cur` (allowing 0, +1, or +2 US advance per JP frame when slipping!)."""
    beam = [(0.0, start_ch, u0, [])]
    for step in range(steps):
        cands = []
        for _, ch, u_cur, pl in beam:
            up = pads_u[min(u_cur, len(pads_u)-1)]
            # Candidate pads: US pad at u_cur, u_cur-1, u_cur+1 + rotated sticks + A-toggles
            opts = [up]
            for du in (-1, 1):
                if 0 <= u_cur + du < len(pads_u):
                    opts.append(pads_u[u_cur + du])
            for da in (-4096, -2048, -1024, -512, 512, 1024, 2048, 4096):
                opts.append(rot_pad(up, da))
            # A toggle if jump nearby
            if any(pads_u[min(len(pads_u)-1, max(0, u_cur+dk))].button & 0x8000 for dk in range(-2, 3)):
                opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
                opts.append(GamePad(0x8000, up.stick_x, up.stick_y))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)

            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                # Match against u_cur+1 (normal), u_cur (JP took +1f slip!), or u_cur+2 (JP saved -1f!)
                best_sc = 1e18; best_u = u_cur + 1; best_d = 99999.0
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[nu]
                    if (sj.level, sj.area) != (ulv, uar): continue
                    d = math.dist(sj.pos, upos)
                    dfv = abs(sj.fvel - ufv)
                    dy = yaw_diff(sj.yaw, uyaw) / 200.0
                    ap = 0.0 if sj.action == uact else 280.0
                    cp = max(0, uc - sj.coins) * 40.0 # gentle coin preference (don't sacrifice survival for 1 coin!)
                    bp = 2000.0 if (ufv > 40.0 and sj.fvel < 30.0) else 0.0
                    slip_pen = 0.0 if nu == u_cur + 1 else 6.0
                    sc = d + 5.0 * dfv + 0.3 * dy + ap + cp + bp + slip_pen
                    if sc < best_sc:
                        best_sc = sc; best_u = nu; best_d = d
                if best_sc >= 1e17: continue
                bkey = (best_u, int(sj.pos[0]//10), int(sj.pos[1]//12), int(sj.pos[2]//10), sj.action)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], best_d, sj.coins, sj.fvel, sj.action))
        if not cands:
            break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4]))
            if len(nxt) >= B: break
        beam = nxt
    return beam[0]

# Run time-slip rolling tracker from rel=452 -> Volcano entry (u=67594, rel=1360)!!
t0 = time.time()
cur_ch = jp_452
cur_u = u_452
extra_pads = []
best_saved = (23, 0, cur_ch, list(extra_pads), cur_u) # (coins, rel, ch, pads, u)

print('=== Time-Slip Rolling Tracker rel=452 -> Volcano (rel=1360) ===')
rebeams = 0
while cur_u < 67594 and rebeams < 60:
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    hist = [(cur_u, cur_ch)]
    diverged = False
    while cur_u < 67594:
        up = pads_u[cur_u]
        gj.step_game(up)
        extra_pads.append(up)
        cur_u += 1
        ch_now = C.dump_mutable(jp_gen, gj)
        hist.append((cur_u, ch_now))
        if len(hist) > 18: hist.pop(0)
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        if sj.level == 22 and sj.coins > best_saved[0] and d < 200:
            best_saved = (sj.coins, cur_u - spawn_u, ch_now, list(extra_pads), cur_u)
        if d > 18.0 or sj.action != uact or (ufv > 40 and sj.fvel < ufv - 8.0) or (sj.level, sj.area) != (ulv, uar):
            diverged = True
            print(f'  [DIVERGE #{rebeams+1} @ rel={cur_u-spawn_u:4d} (j+{len(extra_pads)})] d={d:6.1f} fv={sj.fvel:4.1f}/{ufv:4.1f} c={sj.coins:3d}/{uc:3d} act={sj.action:x}/{uact:x}')
            break
        cur_ch = ch_now
    if not diverged:
        print(f'  [REACHED VOLCANO rel={cur_u-spawn_u}!] c={sj.coins} z={sj.level}.{sj.area}')
        break
    rebeams += 1
    bk_idx = max(0, len(hist) - 10)
    bk_u, bk_ch = hist[bk_idx]
    trim = len(hist) - 1 - bk_idx
    if trim > 0: del extra_pads[-trim:]
    sc, new_ch, new_u, new_pads = solve_slip_window(bk_ch, bk_u, steps=22, B=16)
    extra_pads.extend(new_pads)
    cur_ch = new_ch
    cur_u = new_u
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_u]
    d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
    if sj.level == 22 and sj.coins > best_saved[0] and d_after < 200:
        best_saved = (sj.coins, cur_u - spawn_u, cur_ch, list(extra_pads), cur_u)
    print(f'  [POST-SLIP #{rebeams:2d} @ rel={cur_u-spawn_u:4d} (j+{len(extra_pads):4d})] sc={sc:6.1f} d={d_after:5.1f} c={sj.coins:3d}/{uc:3d} fv={sj.fvel:4.1f}/{ufv:4.1f} z={sj.level}.{sj.area}')
    if d_after > 250.0 or sj.level != 22:
        print('  [ABORT] lost track >250u')
        break

print(f'\nElapsed={time.time()-t0:.1f}s | Best reached: c={best_saved[0]} at rel={best_saved[1]} (total visit dur=+{739+len(best_saved[3])}f!)')
out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_slip_best_{best_saved[0]}c.m64'
C.save_m64(out_p, hdr_j, pads_seed + best_saved[3])
print('Saved:', out_p)
