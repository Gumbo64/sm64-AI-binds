#!/usr/bin/env python3
"""Coin-strict fast-path + time-slip rolling tracker for V053 LLL:100c+S5!
Starts from v053_seed_74c_fast.m64[:94371+725] (rel=725, u=66672, c=19, d<10u, hp=0x880, ON SHELL!),
tracks US 7310M u=66672..67594 -> Volcano 22.2 with STRICT coin matching (c == 92, hp >= 0x480),
then splices verbatim 7310M 579f Volcano (u=67595..68179, d=0.00u) -> 58* @ 6.3 and Frame-0 verifies!"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads_seed = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_exact92_progress2.m64')
_, pads_u = C.load_m64(C.US_M64)

U_BASE = 65947
# Build exact prefix: [:95399] (rel=1028, u=66959, c=44/44) + proven 20f jump (j_delay=5, a_hold=6) -> rel=1048, u=66978, c=46/46 ON y=307!
jump20 = [GamePad(0x8000 if (5 <= k < 11) else 0, pads_u[66959 + k].stick_x, pads_u[66959 + k].stick_y) for k in range(20)]
prefix = pads_seed[:95399] + jump20
assert prefix[:len(pads52)] == pads52
U_START = 66978               # US u=66978: pos=[-768, 307, -4467], c=46
U_VOLC = 67594                # US enters 22.2 at u=67594

# Precompute US 7310M reference trajectory
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(U_START): gu.step_game(pads_u[i])
us_ref = {}
for u in range(U_START, 67605):
    us_ref[u] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u])
print(f'US @U_START({U_START}): c={us_ref[U_START][4]} act=0x{us_ref[U_START][3]:x} pos={[round(x) for x in us_ref[U_START][0]]}', flush=True)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in prefix: gj.step_game(p)
cur_ch = C.dump_mutable(jp_gen, gj)
print(f'JP @START({len(prefix)-94371}): f={len(prefix)} c={sj.coins} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, us_ref[U_START][0]):.1f} act=0x{sj.action:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]}', flush=True)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da, full=False):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    rr = 127.0 if full else r
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(rr * math.sin(ang))), clamp(round(-rr * math.cos(ang))))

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
    """Check if verbatim pads_u[u_cur..u_cur+6] stays tight (d<18, coins>=uc, same act, full HP, no upcoming coin dip)."""
    if u_cur + 8 >= U_VOLC: return False
    if 67290 <= u_cur <= 67355: return False  # Mr. I blue coin zone: always use beam!
    C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
    for k in range(8):
        gj.step_game(pads_u[u_cur + k])
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[u_cur + k + 1]
        if sj.level != ulv or sj.area != uar: return False
        if gj.get_game_state().health < 0x580: return False
        if sj.coins < uc: return False
        if sj.action != uact: return False
        if math.dist(sj.pos, upos) > 20.0: return False
    return True

def solve_window(start_ch, u0, horizon=22, B=16, wide=False):
    """Coin-strict time-slip beam for `horizon` frames."""
    beam = [(0.0, start_ch, u0, [], [])]
    for step in range(horizon):
        cands = []
        for _, ch, u_cur, pl, ul in beam:
            up = pads_u[min(u_cur, len(pads_u) - 1)]
            up_full = rot_pad(up, 0, full=True)
            opts = [up, up_full]
            for du in (-1, 1):
                if 0 <= u_cur + du < len(pads_u):
                    opts.append(pads_u[u_cur + du])
            angles = (-8192, -4096, -2048, -1024, 1024, 2048, 4096, 8192)
            for da in angles:
                opts.append(rot_pad(up, da, full=True))
            # Always include A-toggle on full-mag stick so Mario clears ledges & reaches 64.0 speed!
            opts.append(GamePad(up.button ^ 0x8000, up_full.stick_x, up_full.stick_y))
            opts.append(GamePad(0x8000, up_full.stick_x, up_full.stick_y))
            opts.append(GamePad(0x0000, up_full.stick_x, up_full.stick_y))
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
                if sj.level != 22 or sj.area != 1: continue
                if sj.coins > 92: continue
                on_shell = sj.action in (0x20810446, 0x281089a, 0x81089b)
                if not on_shell: continue

                mri_zone = (67300 <= u_cur <= 67355)
                blue_pos = get_mri_blue_coin() if (mri_zone and sj.coins < 76) else None

                best_sc = 1e18; best_u = u_cur + 1; best_d = 99999.0
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[nu]
                    if (ulv, uar) != (22, 1): continue
                    if ufv > 35.0 and sj.fvel < 15.0: continue  # hard reject wall bonks!
                    d = math.dist(sj.pos, upos)
                    dfv = abs(sj.fvel - ufv)
                    dy = yaw_diff(sj.yaw, uyaw) / 200.0
                    ap = 0.0 if sj.action == uact else 50.0
                    y_short = max(0.0, upos[1] - sj.pos[1]) * 0.6
                    # Penalize missing coins, NEVER reward grabbing early off-line!
                    c_def = max(0, uc - sj.coins)
                    cp = c_def * 500.0
                    blue_pen = 0.0
                    if blue_pos is not None:
                        blue_pen = 0.85 * math.dist(sj.pos, blue_pos) - 0.6 * d
                    bp = 1800.0 if (ufv > 40.0 and sj.fvel < 32.0) else 0.0
                    slip_pen = 0.0 if nu == u_cur + 1 else 6.0
                    sc = d + y_short + 5.0 * dfv + 0.35 * dy + ap + cp + blue_pen + bp + slip_pen
                    if sc < best_sc:
                        best_sc = sc; best_u = nu; best_d = d
                if best_sc >= 1e17: continue
                bkey = (sj.coins, best_u, int(sj.pos[0]//12), int(sj.pos[1]//16), int(sj.pos[2]//12), sj.action == 0x20810446)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], ul + [best_u], best_d, sj.coins, sj.fvel))
        if not cands:
            break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4], c[5]))
            if len(nxt) >= B: break
        beam = nxt
    if not beam or not beam[0][3]:
        return None
    _, best_ch, best_u, best_pl, best_ul = beam[0]
    return (best_ch, best_u, best_pl, False)

t0 = time.time()
cur_u = U_START
extra = []
entered_volc = False
fast_steps = 0
beam_wins = 0

while cur_u < U_VOLC and len(extra) < 1200:
    if can_fast_step(cur_ch, cur_u):
        C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
        p = pads_u[cur_u]
        gj.step_game(p)
        cur_ch = C.dump_mutable(jp_gen, gj)
        extra.append(p)
        cur_u += 1
        fast_steps += 1
        continue

    beam_wins += 1
    wide = (67300 <= cur_u <= 67360) or (cur_u >= 67540)
    horizon = 24 if wide else 22
    B = 18 if wide else 16
    res = solve_window(cur_ch, cur_u, horizon=horizon, B=B, wide=wide)
    if res is None:
        print(f'[STOP] beam empty at u={cur_u} (+{len(extra)}f)', flush=True)
        break
    best_ch, best_u, best_pl, ok_v = res
    if ok_v:
        cur_ch = best_ch
        extra.extend(best_pl)
        entered_volc = True
        break
    commit = min(len(best_pl), 10)
    if commit == 0:
        print(f'[STOP] zero commit at u={cur_u}', flush=True)
        break
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    for p in best_pl[:commit]:
        gj.step_game(p)
        extra.append(p)
    cur_ch = C.dump_mutable(jp_gen, gj)
    # Re-match cur_u purely on pos+fvel+act (never jump u backward/forward just for coins)
    best_mu = cur_u + commit; best_md = 1e18
    for nu in range(max(U_START, cur_u + commit - 5), min(U_VOLC, cur_u + commit + 6)):
        upos, ufv, uyaw, uact, uc, ulv, uar = us_ref[nu]
        if (ulv, uar) != (22, 1): continue
        sc = math.dist(sj.pos, upos) + 4.0 * abs(sj.fvel - ufv) + (0.0 if sj.action == uact else 180.0)
        if sc < best_md: best_md = sc; best_mu = nu
    cur_u = best_mu
    upos, _, _, _, uc, _, _ = us_ref[cur_u]
    print(f'[{time.time()-t0:5.1f}s] u={cur_u} (rel={len(prefix)+len(extra)-94371:4d}) c={sj.coins}/{uc} hp=0x{gj.get_game_state().health:x} d={math.dist(sj.pos, upos):5.1f} fv={sj.fvel:4.1f} pos={[round(x) for x in sj.pos]} (fast={fast_steps}, beam={beam_wins})', flush=True)

C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
pre_volc = prefix + extra
print(f'\nTracker end ({time.time()-t0:.1f}s): f={len(pre_volc)} (+{len(pre_volc)-94371}f) z={sj.level}.{sj.area} c={sj.coins} hp=0x{gj.get_game_state().health:x} pos={[round(x) for x in sj.pos]}', flush=True)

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
        out_p = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        C.save_m64(out_p, hdr52, full)
        # Continuous Frame-0 JP WASM verification!
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in full: gj2.step_game(p)
        lll2 = gj2.read_memory(C.JP['gSaveBuffer'] + 0x0c + 6, 1)[0]
        sf2 = struct.unpack_from('<I', gj2.read_memory(C.JP['gSaveBuffer'] + 0x08, 4), 0)[0]
        rng2 = struct.unpack_from('<H', gj2.read_memory(C.JP['gRandomSeed16'], 2), 0)[0]
        assert full[:len(pads52)] == pads52 and sj2.stars == 58 and sj2.level == 6 and sj2.area == 3 and lll2 == 0x7f and sf2 == 0x1900012f
        print(f'\n*** 100% FRAME-0 VERIFIED V053_OPT #2!! len={len(full)} dur={dur}f (delta={dur-2233:+d}f, SAVED {6954-dur}f!!) rng=0x{rng2:04x} ***')
else:
    C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_exact92_progress3.m64', hdr52, pre_volc)
    print(f'Saved progress checkpoint -> runs/old_star_opt/scout-1/v053_exact92_progress3.m64')
