#!/usr/bin/env python3
"""Inspect V053 rel=370..465 + test MATCH_GT / MATCH_RNG / hub_wait to see what causes rel=379 & rel=452!"""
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

# First check if a tiny 1-2f steer on rel=281..366 gets d@370 < 0.2u AND check what happens at rel=379 & 452!
def run_trace(steers, show_rels=None, force_gt=False, force_rng=False):
    C.restore_mutable(jp_gen, gj, v52_jp); sj.refresh_base()
    C.restore_mutable(us_gen, gu, v52_us); su.refresh_base()
    jp_pads = []
    sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pads, jp_gen=jp_gen)
    injected = False
    max_c = 0
    first_cd = None
    first_d25 = None
    while sess.u_idx < 68180 and len(jp_pads) < 2500:
        if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
            rel = sess.u_idx - spawn_u
            if rel == 0 and not injected:
                injected = True
                if force_gt:
                    C.write_bytes(gj, C.JP['gGlobalTimer'], su.gt.to_bytes(4, 'little'))
                if force_rng:
                    C.write_bytes(gj, C.JP['gRandomSeed16'], su.rng.to_bytes(2, 'little'))
            if rel in steers:
                u_pad = pads_u[sess.u_idx]
                sess._step_us()
                sess._step_jp(rot_pad(u_pad, steers[rel]))
                continue
            d = math.dist(su.pos, sj.pos)
            if rel > 290 and first_d25 is None and d > 25.0:
                first_d25 = (rel, d, su.coins, sj.coins, hex(su.action), hex(sj.action), su.pos, sj.pos)
            if rel > 290 and first_cd is None and su.coins != sj.coins:
                first_cd = (rel, su.coins, sj.coins, d, su.pos, sj.pos)
            if show_rels and rel in show_rels:
                print(f'  rel={rel:4d} d={d:5.2f} c={sj.coins:3d}/{su.coins:3d} fv={sj.fvel:4.1f}/{su.fvel:4.1f} act={sj.action:x}/{su.action:x} u=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) j=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f})')
        if sj.level == 22 and sj.coins > max_c: max_c = sj.coins
        sess.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58: break
    return dict(stars=sj.stars, max_c=max_c, dur=len(jp_pads), z=(sj.level, sj.area), first_d25=first_d25, first_cd=first_cd)

print('=== Diagnostic (a): real GT/RNG, rel=375..385 & 445..460 ===')
r = run_trace({280: -1700, 361: -2048}, show_rels=set(range(374, 384)) | set(range(445, 458)))
print('  ->', {k: v for k, v in r.items() if k not in ('first_d25', 'first_cd')})

print('\n=== Diagnostic (b): what if GT and/or RNG matched at LLL spawn (pure diagnostic!) ===')
for fgt in (False, True):
    for frng in (False, True):
        r = run_trace({280: -1700, 361: -2048}, force_gt=fgt, force_rng=frng)
        fd = r['first_d25'][:4] if r['first_d25'] else None
        fc = r['first_cd'][:4] if r['first_cd'] else None
        print(f'  force_gt={str(fgt):5s} force_rng={str(frng):5s}: st={r["stars"]} max_c={r["max_c"]:3d} z={r["z"]} dur={r["dur"]} d25={fd} cd={fc}')
