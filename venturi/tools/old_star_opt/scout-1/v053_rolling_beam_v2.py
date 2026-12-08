#!/usr/bin/env python3
"""Upgraded rolling-horizon micro-beam tracker for V053 LLL:100c+S5 continuously from chain/v052.m64!
Improvements over v1:
1) Solve rel=278..370 as one clean grounded-to-landing bridge (B=20) so d@370 < 0.5u & exact coins!
2) Rolling tracker for rel=370..1360 (Volcano entry) with:
   - wider stick options (+-8192..+-128) + A-button toggle within +-3f of any US jump
   - 16-frame backup (reaches back before jump takeoffs!)
   - trigger threshold d > 6.0 or action mismatch or coin loss or bonk
3) Auto-continue Lockstep + micro-beam inside Volcano (22.2) through 100c + S5 + 6.3 exit!"""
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

# Advance Lockstep to rel=278 (bit-exact d=0.000!)
jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
while True:
    if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
        if sess.u_idx - spawn_u == 278:
            break
    sess.step_once()

u_start = sess.u_idx # rel=278
jp_start = C.dump_mutable(jp_gen, gj)
us_start = C.dump_mutable(us_gen, gu)
print(f'Synced at rel=278: u_idx={u_start} jp_pre={len(jp_pre)} d={math.dist(su.pos, sj.pos):.4f}')

# Record full US ref rel=278..1960
us_ref = {}
us_ref[0] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)
for k in range(1, 1700):
    if u_start + k - 1 >= len(pads_u): break
    gu.step_game(pads_u[u_start + k - 1])
    us_ref[k] = (su.pos, su.fvel, su.yaw, su.action, su.coins, su.level, su.area, su.stars)

def near_jump(k):
    for dk in range(-3, 4):
        idx = u_start + k + dk
        if 0 <= idx < len(pads_u) and (pads_u[idx].button & 0x8000):
            return True
    return False

def solve_window(start_chunks, k0, k1, B=18, coin_w=200.0):
    beam = [(0.0, start_chunks, [])]
    for k in range(k0, k1):
        up = pads_u[u_start + k]
        rel = 278 + k + 1
        upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[k + 1]

        opts = [up]
        if up.stick_x != 0 or up.stick_y != 0:
            for da in (-8192, -4096, -2400, -1700, -1024, -512, -256, -128, 128, 256, 512, 1024, 2048, 4096, 8192):
                opts.append(rot_pad(up, da))
            for dsx, dsy in [(-20,0),(20,0),(0,-20),(0,20),(-6,0),(6,0),(0,-6),(0,6)]:
                opts.append(GamePad(up.button, clamp(up.stick_x+dsx), clamp(up.stick_y+dsy)))
        else:
            for sx, sy in [(0,127),(0,-127),(127,0),(-127,0),(90,90),(-90,90),(90,-90),(-90,-90)]:
                opts.append(GamePad(up.button, sx, sy))
        if near_jump(k):
            # Also try toggling A on original + a few steered pads
            base_extra = [up, rot_pad(up, -1700), rot_pad(up, 1700)]
            for bo in base_extra:
                opts.append(GamePad(bo.button ^ 0x8000, bo.stick_x, bo.stick_y))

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
                    dy = yaw_diff(sj.yaw, uyaw) / 150.0
                    ap = 0.0 if sj.action == uact else 350.0
                    cp = max(0, uc - sj.coins) * coin_w
                    bp = 2500.0 if (ufv > 40.0 and sj.fvel < 30.0) else 0.0
                    sc = dp + 8.0 * dfv + 0.4 * dy + ap + cp + bp
                bkey = (int(sj.pos[0]//3), int(sj.pos[1]//5), int(sj.pos[2]//3), sj.coins, sj.action)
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
        if rel in (282, 286, 338, 367, 370, 379, 451, 462, 465, 500, 700, 1000, 1300, 1360):
            top = cands[0]
            print(f'    rel={rel:4d}: sc={top[0]:6.2f} d={math.dist(top[4], upos):5.2f} fv={top[5]:4.1f}/{ufv:4.1f} c={top[6]:3d}/{uc:3d} act={top[7]:x}/{uact:x}')
    return beam[0]

t0 = time.time()
all_pads = list(jp_pre)
target_end_k = 1360 - 278 # Volcano entry!

# Phase 1: Solve rel=278..382 cleanly in one pass (only 104 frames, bridges BOTH rel=282 bonk AND rel=367 edge AND rel=379 coin!)
print('=== Phase 1: Solve rel=278..382 (bonk + puzzle edge + red coin) ===')
# Actually step exact until k=2, beam k=2..9 (rel=280..287), then beam k=9..60 (grounded y=307) with B=12, then k=60..104!
sc, cur_ch, p1_pads = solve_window(jp_start, 0, 104, B=16)
all_pads.extend(p1_pads)
cur_k = 104
C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
print(f'[END PHASE 1 @ rel={278+cur_k}] sc={sc:.2f} d={math.dist(sj.pos, us_ref[cur_k][0]):.2f} c={sj.coins}/{us_ref[cur_k][4]} fv={sj.fvel:.1f}/{us_ref[cur_k][1]:.1f}')

# Phase 2: Rolling-horizon tracker from rel=382..1360!
print('\n=== Phase 2: Rolling-horizon tracker rel=382..1360 ===')
rebeams = 0
while cur_k < target_end_k and rebeams < 40:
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
        if len(hist) > 22: hist.pop(0)
        d = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
        bad = (d > 6.0) or (sj.action != uact) or (sj.coins < uc) or (ufv > 40 and sj.fvel < ufv - 5.0)
        if bad:
            diverged_k = cur_k
            rel = 278 + cur_k
            print(f'  [DIVERGE #{rebeams+1} @ rel={rel}] d={d:.2f} fv={sj.fvel:.1f}/{ufv:.1f} c={sj.coins}/{uc} act={sj.action:x}/{uact:x}')
            break
        cur_ch = ch_now
    if diverged_k is None:
        print(f'  [REACHED VOLCANO TARGET rel={278+cur_k}!] c={sj.coins}/{us_ref[cur_k][4]} z={sj.level}.{sj.area}')
        break
    rebeams += 1
    bk_idx = max(0, len(hist) - 18)
    bk_k, bk_ch = hist[bk_idx]
    trim = cur_k - bk_k
    del all_pads[-trim:]
    end_k = min(target_end_k, diverged_k + 14)
    sc, new_ch, new_pads = solve_window(bk_ch, bk_k, end_k, B=16)
    all_pads.extend(new_pads)
    cur_ch = new_ch
    cur_k = end_k
    C.restore_mutable(jp_gen, gj, cur_ch); sj.refresh_base()
    upos, ufv, uyaw, uact, uc, ulv, uar, ust = us_ref[cur_k]
    d_after = math.dist(sj.pos, upos) if (sj.level, sj.area) == (ulv, uar) else 99999.0
    print(f'  [POST-BEAM #{rebeams} @ rel={278+cur_k}] sc={sc:.2f} d={d_after:.2f} c={sj.coins}/{uc} fv={sj.fvel:.1f}/{ufv:.1f} z={sj.level}.{sj.area}')
    if d_after > 200.0 or sj.level != ulv:
        print('  [ABORT] lost track >200u')
        break

print(f'\nElapsed: {time.time()-t0:.1f}s, cur_rel={278+cur_k}, c={sj.coins}, z={sj.level}.{sj.area}, visit_pads={len(all_pads)}')
# Save best prefix reached so far too!
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v053_prefix_best.m64', hdr_j, pads_j + all_pads)

# If we entered Volcano (22.2), finish with Lockstep!
if sj.level == 22 and sj.area == 2:
    print(f'=== ENTERED VOLCANO (c={sj.coins})! Running Lockstep to 100c + S5 + 6.3 ===')
    C.restore_mutable(us_gen, gu, us_start); su.refresh_base()
    for k in range(cur_k): gu.step_game(pads_u[u_start + k])
    tail = []
    sess3 = C.LockstepSession(gu, u_start + cur_k, gj, pads_u, jp_pads_out=tail, jp_gen=jp_gen)
    while sess3.u_idx < 68185 and len(tail) < 900:
        sess3.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58:
            break
    all_pads.extend(tail)
    print(f'FINAL: stars={sj.stars} coins={sj.coins} lll_mask=0x{sj.course_stars[6]:02x} z={sj.level}.{sj.area} visit_dur={len(all_pads)} (US=2233, old_JP=6954, new_delta={len(all_pads)-2233:+d}f, saved={6954-len(all_pads):+d}f!)')
    if sj.stars >= 58 and sj.level == 6 and sj.area == 3 and (sj.course_stars[6] & 0x50) == 0x50:
        out_m64 = f'{BASE}/runs/old_star_opt/scout-1/v053_opt.m64'
        C.save_m64(out_m64, hdr_j, pads_j + all_pads)
        print('*** SAVED VERIFIED V053 CANDIDATE:', out_m64)
