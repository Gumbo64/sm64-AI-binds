#!/usr/bin/env python3
"""Test V053 full continuous replay from tools/jp_port/chain/v052.m64 with the 1-frame rel=280 steer!
Check exact divergence point (if any) and scan hub_wait for LLL gGlobalTimer/platform phase!"""
import sys, math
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
v52_jp = C.dump_mutable(jp_gen, gj)

gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(65947): gu.step_game(pads_u[i])
v52_us = C.dump_mutable(us_gen, gu)

# Find US LLL A1 spawn frame
spawn_u = 66234  # verified from inspect_v053.py

def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, max(-127, min(127, int(round(r * math.sin(ang))))),
                   max(-127, min(127, int(round(-r * math.cos(ang))))))

def test_one(hub_wait=0, da=-2048, steer_rel=280, steer_w=1, verbose=False):
    C.restore_mutable(jp_gen, gj, v52_jp); sj.refresh_base()
    C.restore_mutable(us_gen, gu, v52_us); su.refresh_base()
    jp_pads = []
    # Wait hub_wait frames AFTER landing/idle in 6.3, or before starting Lockstep
    # Note: at end of v052, Mario is in 0x1926 (ACT_EXIT_AIRBORNE)! Let's step Lockstep until ACT_IDLE (or wait at start)
    # Wait: neutral pad during 0x1926 just runs exit animation; waiting extra frames once controllable shifts gt!
    sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pads, jp_gen=jp_gen)
    waited = 0
    first_diff = None
    max_coins = 0
    volc_coins = -1
    while sess.u_idx < 68180 and len(jp_pads) < 2500 + hub_wait:
        if waited < hub_wait and sj.level == 6 and sj.area == 3 and (sj.action in (0x0c400201, 0x0c400202, 0x0c400203, 0x04000440)):
            sess._step_jp(C.NEUTRAL_PAD)
            waited += 1
            continue
        if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
            rel = sess.u_idx - spawn_u
            if steer_rel <= rel < steer_rel + steer_w:
                u_pad = pads_u[sess.u_idx]
                j_pad = rot_pad(u_pad, da)
                sess._step_us()
                sess._step_jp(j_pad)
                continue
            d = math.dist(su.pos, sj.pos)
            if rel > 290 and first_diff is None and (d > 25.0 or su.coins != sj.coins):
                first_diff = (rel, d, su.coins, sj.coins, su.pos, sj.pos, su.action, sj.action, su.gt, sj.gt)
            if verbose and (rel in (280, 281, 293, 335, 345, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1360) or (first_diff and rel == first_diff[0])):
                print(f'    rel={rel:4d} d={d:6.1f} c={sj.coins:3d}/{su.coins:3d} fv={sj.fvel:4.1f}/{su.fvel:4.1f} act={sj.action:x}/{su.action:x} pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f})')
        if sj.level == 22 and sj.coins > max_coins:
            max_coins = sj.coins
        if sj.level == 22 and sj.area == 2 and volc_coins < 0:
            volc_coins = sj.coins
            if verbose:
                print(f'    [VOLCANO] rel={sess.u_idx-spawn_u} j_c={sj.coins}/{su.coins} st={sj.stars} gt_j={sj.gt} gt_u={su.gt}')
        sess.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58:
            break
    ok = (sj.stars >= 58 and sj.level == 6 and sj.area == 3 and (sj.course_stars[6] & 0x50) == 0x50)
    return dict(ok=ok, dur=len(jp_pads), stars=sj.stars, max_coins=max_coins, volc_coins=volc_coins,
                lvl=(sj.level, sj.area), lll_mask=hex(sj.course_stars[6]), first_diff=first_diff)

print('=== Test hub_wait=0, da=-2048 @rel=280 ===')
r = test_one(hub_wait=0, da=-2048, steer_rel=280, steer_w=1, verbose=True)
print('RESULT:', {k: v for k, v in r.items() if k != 'first_diff'})
if r['first_diff']:
    print('  first_diff:', r['first_diff'][:4], 'u/j act:', hex(r['first_diff'][6]), hex(r['first_diff'][7]), 'gt u/j:', r['first_diff'][8], r['first_diff'][9])

print('\n=== Sweep hub_wait=0..180 (step 1) to check LLL platform gGlobalTimer phase! ===')
# Wait: first check what da values work best at hub_wait=0, AND check if gt_diff matters!
best_runs = []
for w in range(0, 120, 2):
    r = test_one(hub_wait=w, da=-2048, steer_rel=280, steer_w=1, verbose=False)
    fd_rel = r['first_diff'][0] if r['first_diff'] else 9999
    if r['ok'] or r['max_coins'] >= 30 or fd_rel >= 500:
        print(f'  wait={w:3d}: ok={r["ok"]} dur={r["dur"]} st={r["stars"]} max_c={r["max_coins"]:3d} volc_c={r["volc_coins"]} fd_rel={fd_rel}')
    best_runs.append((r['ok'], r['stars'], r['max_coins'], fd_rel, w, r['dur']))
best_runs.sort(reverse=True)
print('Top 10 waits:', best_runs[:10])
