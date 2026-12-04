#!/usr/bin/env python3
"""Pure ON-SHELL full-HP (0x880) 92c Volcano solver from f=95,764 (c=74, fv=54.2, right after Mr. I blue coin):
1. Merge onto US rel=1120..1184 (8-coin ring [6766..6981, 307, 1152..1796]) -> 82c ON SHELL (hp=0x880)!
2. Sweep the 5-coin line at [5676, 235, 1210] -> [5546, 382, 1045] (+5c -> 87c ON SHELL!)
3. Sweep the 5-coin line at [3357, 36, 548] -> [2727, 30, 410] (+5c -> 92c ON SHELL!)
4. Jump straight into Volcano (0, 102, 0) with c=92, hp=0x880!
5. Append verbatim 7310M 579f Volcano Lockstep (u=67595..68179, d=0.00u) -> 58* @ 6.3 (~+100f delta, ~4600f saved!)"""
import sys, math, time, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr52, pads52 = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
_, pads_74 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_blue90_volc_74c.m64')
_, pads_u = C.load_m64(C.US_M64)

spawn_u = 66234
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(spawn_u + 1090): gu.step_game(pads_u[i])
us_ref = {}
for u_idx in range(spawn_u + 1090, 67600):
    us_ref[u_idx] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area)
    gu.step_game(pads_u[u_idx])

# Print US rel=1094..1160 every 5f so we know exact ramp/jump onto 8-coin ring!
for rel in range(1095, 1165, 10):
    p, fv, yaw, act, c, _, _ = us_ref[spawn_u + rel]
    print(f'  US rel={rel}: pos=({p[0]:6.0f},{p[1]:4.0f},{p[2]:6.0f}) fv={fv:4.1f} c={c} act=0x{act:x}', flush=True)

# Start at f=95764 (right after grabbing +5 blue coin: c=74, fv=54.2, hp=0x880!)
pads_start = pads_74[:95764]
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_start: gj.step_game(p)
ch_start = C.dump_mutable(jp_gen, gj)
print(f'Start f=95764 (+1393f): c={sj.coins} hp=0x{gj.get_game_state().health:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]} act=0x{sj.action:x}', flush=True)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

def beam_track_us(start_ch, u0, target_u, B=32):
    """Track US shell line from u0 -> target_u staying ON SHELL (hp=0x880)!"""
    beam = [(0.0, start_ch, u0, [])]
    max_steps = (target_u - u0) + 25
    for step in range(max_steps):
        cands = []
        done_best = None
        for _, ch, u_cur, pl in beam:
            if u_cur >= target_u:
                if done_best is None or len(pl) < len(done_best[3]):
                    done_best = (_, ch, u_cur, pl)
                continue
            up = pads_u[min(u_cur, len(pads_u)-1)]
            opts = [up]
            for du in (-1, 1):
                opts.append(pads_u[min(len(pads_u)-1, max(0, u_cur + du))])
            for da in (-12288, -8192, -4096, -2048, 2048, 4096, 8192, 12288):
                opts.append(rot_pad(up, da))
            if any(pads_u[min(len(pads_u)-1, max(0, u_cur+dk))].button & 0x8000 for dk in range(-4, 5)):
                opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))
                opts.append(GamePad(0x8000, up.stick_x, up.stick_y))
                opts.append(GamePad(0, up.stick_x, up.stick_y))
            seen = set(); uopts = []
            for o in opts:
                k = (o.button, o.stick_x, o.stick_y)
                if k not in seen: seen.add(k); uopts.append(o)
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if sj.level != 22 or sj.area != 1: continue
                if sj.action not in (0x20810446, 0x281089a, 0x81089b): continue
                if sj.fvel < 30.0: continue
                best_sc = 1e18; best_u = u_cur + 1
                for nu in (u_cur + 1, u_cur, u_cur + 2):
                    if nu not in us_ref: continue
                    upos, ufv, uyaw, uact, uc, _, _ = us_ref[nu]
                    d = math.dist(sj.pos, upos)
                    ap = 0.0 if sj.action == uact else 150.0
                    sc = d + 5.0 * abs(sj.fvel - ufv) - 200.0 * (sj.coins - 74) + ap + (0.0 if nu == u_cur + 1 else 6.0)
                    if sc < best_sc:
                        best_sc = sc; best_u = nu
                if best_sc >= 1e17: continue
                bkey = (best_u, sj.coins, int(sj.pos[0]//32), int(sj.pos[1]//32), int(sj.pos[2]//32), sj.action)
                cands.append((best_sc, bkey, C.dump_mutable(jp_gen, gj), best_u, pl + [o], sj.coins, sj.pos, sj.fvel))
        if done_best is not None:
            return done_best
        if not cands: break
        cands.sort(key=lambda x: x[0])
        nxt = []; used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1]); nxt.append((c[0], c[2], c[3], c[4]))
            if len(nxt) >= B: break
        beam = nxt
        if step % 20 == 19:
            print(f'  step {step+1:3d}: rel={beam[0][2]-spawn_u} c={cands[0][5]} fv={cands[0][7]:.1f} pos={[round(x) for x in cands[0][6]]} sc={beam[0][0]:.1f}', flush=True)
    return beam[0]

print('\n=== Phase 1: Re-sync onto US rel=1094 -> 1185 (8-coin ring, ON SHELL!) ===', flush=True)
t0 = time.time()
sc, ch1, u1, p1 = beam_track_us(ch_start, spawn_u + 1094, spawn_u + 1185, B=32)
C.restore_mutable(jp_gen, gj, ch1); sj.refresh_base()
print(f'Phase 1 done ({time.time()-t0:.1f}s): +{len(p1)}f -> f={95764+len(p1)} (+{95764+len(p1)-94371}f) c={sj.coins} hp=0x{gj.get_game_state().health:x} fv={sj.fvel:.1f} pos={[round(x) for x in sj.pos]} act=0x{sj.action:x}', flush=True)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_shell_82c.m64', hdr52, pads_start + p1)
