#!/usr/bin/env python3
"""Rolling-horizon micro-beam tracker for V053 LLL:100c+S5 continuously from chain/v052.m64!
When JP tracks US within d < 0.3u & same action & same coins, steps exact US pad (0 cost).
Whenever a wall-bonk / edge / coin / drift occurs, backs up 5 frames and runs a short
beam search (B=12) to stay locked onto US (pos, fv, yaw, action, coins)!"""
import sys, math, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_j = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_j: gj.step_game(p)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(65947): gu.step_game(pads_u[i])

spawn_u = 66234
def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b): return abs((a - b + 32768) % 65536 - 32768)
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

# 1. Record full US V053 reference from 66234 (spawn_u) to 68185!
# First advance both via Lockstep to rel=275 (d=0.000 exact)
jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
while True:
    if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
        if sess.u_idx - spawn_u == 275:
            break
    sess.step_once()

u_start = sess.u_idx # rel = 275
jp_start = C.dump_mutable(jp_gen, gj)
us_start = C.dump_mutable(us_gen, gu)
print(f'Start at rel=275: u_idx={u_start} jp_pre={len(jp_pre)} d={math.dist(su.pos, sj.pos):.4f}')

# Record US ref for k = 0..1700 (rel 275..1975)
us_ref = {}
us_ref[0] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
for k in range(1, 1700):
    if u_start + k - 1 >= len(pads_u): break
    gu.step_game(pads_u[u_start + k - 1])
    us_ref[k] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)

# First test: fix rel=280..380 with beam that explicitly looks ahead past rel=367 & rel=379!
# Why did rel=367 miss in task-271? Because at rel=345..366 it was +0.5u east.
# If we score beam at rel=366..370 using the ACTUAL landing at 367 + coin at 379, let's solve 275..460 cleanly!
def solve_window(start_chunks, k0, k1, B=12, force_coin_weight=150.0):
    """Beam search from step k0 to k1 (steps pads_u[u_start + k] for k in k0..k1-1)."""
    beam = [(0.0, start_chunks, [])]
    for k in range(k0, k1):
        up = pads_u[u_start + k]
        rel = 275 + k + 1
        tgt = us_ref[k + 1]
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = tgt

        # Candidate pads
        opts = [up]
        if up.stick_x != 0 or up.stick_y != 0:
            for da in (-4096, -2400, -1800, -1200, -600, -256, 256, 600, 1200, 2400, 4096):
                opts.append(rot_pad(up, da))
            for dsx, dsy in [(-15,0),(15,0),(0,-15),(0,15),(-5,0),(5,0),(0,-5),(0,5)]:
                opts.append(GamePad(up.button, clamp(up.stick_x+dsx), clamp(up.stick_y+dsy)))
        else:
            for sx, sy in [(0,127),(0,-127),(127,0),(-127,0),(90,90),(-90,90),(90,-90),(-90,-90)]:
                opts.append(GamePad(up.button, sx, sy))
        # Also allow A-toggle if near an action mismatch or jump
        if (up.button & 0x8000) or (k + 1 < k1 and (pads_u[u_start + k + 1].button & 0x8000)):
            opts.append(GamePad(up.button ^ 0x8000, up.stick_x, up.stick_y))

        seen_p = set()
        uopts = []
        for o in opts:
            pk = (o.button, o.stick_x, o.stick_y)
            if pk not in seen_p: seen_p.add(pk); uopts.append(o)

        cands = []
        for _, ch, pl in beam:
            for o in uopts:
                C.restore_mutable(jp_gen, gj, ch); sj.refresh_base()
                gj.step_game(o)
                if (sj.level, sj.area) != (ulv, uar):
                    sc = 50000.0
                else:
                    dp = math.dist(sj.pos, upos)
                    dfv = abs(sj.fvel - ufv)
                    dy = yaw_diff(sj.yaw, uyaw) / 200.0
                    ap = 0.0 if sj.action == uact else 300.0
                    cp = max(0, uc - sj.coins) * force_coin_weight
                    # Penalty for wall bonk (fv drop > 25)
                    bp = 2000.0 if (ufv > 40.0 and sj.fvel < 30.0) else 0.0
                    sc = dp + 6.0 * dfv + 0.3 * dy + ap + cp + bp
                # Bin position slightly to preserve spatial diversity in beam!
                bkey = (int(sj.pos[0]//2), int(sj.pos[1]//4), int(sj.pos[2]//2), sj.coins, sj.action)
                cands.append((sc, bkey, C.dump_mutable(jp_gen, gj), pl + [o], sj.pos, sj.fvel, sj.coins, sj.action))
        cands.sort(key=lambda x: x[0])
        nxt = []
        used = set()
        for c in cands:
            if c[1] in used: continue
            used.add(c[1])
            nxt.append((c[0], c[2], c[3]))
            if len(nxt) >= B: break
        beam = nxt
        if (k + 1 - k0) % 25 == 0 or rel in (281, 286, 338, 367, 370, 379, 451, 452, 500):
            top = cands[0]
            print(f'    rel={rel:4d}: sc={top[0]:6.2f} d={math.dist(top[4], upos):5.2f} fv={top[5]:4.1f}/{ufv:4.1f} c={top[6]:3d}/{uc:3d} act={top[7]:x}/{uact:x}')
    return beam[0]

# Run rolling-horizon tracker from rel=275 ALL THE WAY to Volcano entry (rel=1360)!!
t0 = time.time()
cur_ch = jp_start
cur_k = 0
all_pads = list(jp_pre)
target_end_k = 1360 - 275 # 1085 frames to Volcano entry!

print('=== Rolling-horizon tracker rel=275..1360 (LLL Area 1 -> Volcano 92c!) ===')
while cur_k < target_end_k:
    # Fast-forward exact US pads while d < 1.5, same action, same coins, fv close!
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    hist = [(cur_k, cur_ch)]
    diverged_k = None
    while cur_k < target_end_k:
        up = pads_u[u_start + cur_k]
        gj.step_game(up)
        cur_k += 1
        all_pads.append(up)
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_k]
        ch_now = C.dump_mutable(jp_gen, gj)
        hist.append((cur_k, ch_now))
        if len(hist) > 15: hist.pop(0)
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        bad = (d > 2.5) or (sj.action != uact) or (sj.coins < uc) or (ufv > 40 and sj.fvel < ufv - 5.0)
        if bad:
            diverged_k = cur_k
            rel = 275 + cur_k
            print(f'  [DIVERGE @ rel={rel}] d={d:.2f} fv={sj.fvel:.1f}/{ufv:.1f} c={sj.coins}/{uc} act={sj.action:x}/{uact:x} -> solving micro-beam!')
            break
        cur_ch = ch_now
    if diverged_k is None:
        print(f'  [REACHED TARGET rel={275+cur_k}!] c={sj.coins}/{us_ref[cur_k][4]} z={sj.level}.{sj.area}')
        break
    # Back up 8 frames (or to start of hist) and beam-search 24 frames forward!
    bk_idx = max(0, len(hist) - 10)
    bk_k, bk_ch = hist[bk_idx]
    trim = cur_k - bk_k
    del all_pads[-trim:]
    end_k = min(target_end_k, diverged_k + 16)
    sc, new_ch, new_pads = solve_window(bk_ch, bk_k, end_k, B=14)
    all_pads.extend(new_pads)
    cur_ch = new_ch
    cur_k = end_k
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_k]
    d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
    print(f'  [POST-BEAM @ rel={275+cur_k}] sc={sc:.2f} d={d_after:.2f} c={sj.coins}/{uc} fv={sj.fvel:.1f}/{ufv:.1f} z={sj.level}.{sj.area}')
    if d_after > 150.0 or sj.level != ulv:
        print('  [ABORT] lost track >150u')
        break

print(f'\nElapsed: {time.time()-t0:.1f}s, total_pads={len(all_pads)}')
# If we reached Volcano (22.2), continue Lockstep to finish 100c + S5 + exit 6.3!
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
if sj.level == 22 and sj.area == 2:
    print(f'=== ENTERED VOLCANO! Continuing Lockstep to 100c + S5 + 6.3 exit! (c={sj.coins}) ===')
    C.restore_mutable(us_gen, gu, us_start); su.refresh_base()
    for k in range(cur_k): gu.step_game(pads_u[u_start + k])
    tail = []
    sess3 = C.LockstepSession(gu, u_start + cur_k, gj, pads_u, jp_pads_out=tail, jp_gen=jp_gen)
    while sess3.u_idx < 68185 and len(tail) < 900:
        sess3.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58:
            break
    all_pads.extend(tail)
    print(f'FINAL: stars={sj.stars} coins={sj.coins} lll_mask=0x{sj.course_stars[6]:02x} z={sj.level}.{sj.area} visit_dur={len(all_pads)} (US=2233, old_JP=6954, delta={len(all_pads)-2233:+d}f!)')
    if sj.stars >= 58 and sj.level == 6 and sj.area == 3 and (sj.course_stars[6] & 0x50) == 0x50:
        out_m64 = f'{BASE}/runs/old_star_opt/scout-1/v053_candidate.m64'
        C.save_m64(out_m64, hdr_j, pads_j + all_pads)
        print('SAVED CANDIDATE:', out_m64)
