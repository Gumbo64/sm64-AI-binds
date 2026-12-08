#!/usr/bin/env python3
"""Diagnose exact cause of rel=367 diff in V053 + test fine-tuned rel=280..335 + PD tracking!"""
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

spawn_u = 66234

def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, max(-127, min(127, int(round(r * math.sin(ang))))),
                   max(-127, min(127, int(round(-r * math.cos(ang))))))

def run_diag(da=-2048, pd_gain=None, show_range=(355, 385), extra_steers=None):
    C.restore_mutable(jp_gen, gj, v52_jp); sj.refresh_base()
    C.restore_mutable(us_gen, gu, v52_us); su.refresh_base()
    jp_pads = []
    sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pads, jp_gen=jp_gen, pd_gain=pd_gain)
    max_c = 0
    first_c_diff = None
    first_pos25 = None
    while sess.u_idx < 68180 and len(jp_pads) < 2500:
        if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
            rel = sess.u_idx - spawn_u
            if rel == 280:
                sess._step_us()
                sess._step_jp(rot_pad(pads_u[sess.u_idx - 1], da))
                continue
            if extra_steers and rel in extra_steers:
                sess._step_us()
                sess._step_jp(rot_pad(pads_u[sess.u_idx - 1], extra_steers[rel]))
                continue
            d = math.dist(su.pos, sj.pos)
            if rel > 290 and first_pos25 is None and d > 25.0:
                first_pos25 = (rel, d, su.pos, sj.pos, hex(su.action), hex(sj.action))
            if rel > 290 and first_c_diff is None and su.coins != sj.coins:
                first_c_diff = (rel, su.coins, sj.coins, d, su.pos, sj.pos)
            if show_range and show_range[0] <= rel <= show_range[1]:
                print(f'  rel={rel:4d} d={d:5.1f} u=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) j=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f}) fv={su.fvel:4.1f}/{sj.fvel:4.1f} act={su.action:x}/{sj.action:x} c={su.coins}/{sj.coins}')
        if sj.level == 22 and sj.coins > max_c: max_c = sj.coins
        sess.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58: break
    print(f'SUMMARY da={da} pd={pd_gain}: st={sj.stars} max_c={max_c} dur={len(jp_pads)} z={sj.level}.{sj.area} first_pos25={first_pos25[:2] if first_pos25 else None} first_c_diff={first_c_diff[:4] if first_c_diff else None}')

print('=== 1. Frame-by-frame rel=358..380 with da=-2048 ===')
run_diag(da=-2048, pd_gain=None, show_range=(358, 380))

print('\n=== 2. Fine da sweep around -2048 + PD gain ===')
for da in (-2800, -2400, -2200, -2048, -1900, -1700, -1500, -1300):
    run_diag(da=da, pd_gain=None, show_range=None)

print('\n=== 3. With LockstepSession PD tracking! ===')
for pd in [(0.4, 0.2, 40), (0.6, 0.3, 60), (0.8, 0.3, 80), (1.0, 0.4, 120), (1.2, 0.5, 200)]:
    run_diag(da=-2048, pd_gain=pd, show_range=None)
