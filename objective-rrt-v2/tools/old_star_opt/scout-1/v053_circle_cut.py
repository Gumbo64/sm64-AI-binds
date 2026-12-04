#!/usr/bin/env python3
"""Cut the rel=288..337 flat-platform circle on y=307 slightly tighter so JP arrives at rel=338/367
at d < 0.1u (ZERO lag!) after the 1f da=-1700 rel=280 wall-bonk bypass, then replay ALL of V053!"""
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

# Advance to rel=286 with da=-1700 at rel=280 (verified d=0.02u!)
jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
while True:
    if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
        rel = sess.u_idx - spawn_u
        if rel == 280:
            sess._step_us()
            sess._step_jp(rot_pad(pads_u[sess.u_idx - 1], -1700))
            continue
        if rel == 286:
            break
    sess.step_once()

u_286 = sess.u_idx
jp_286 = C.dump_mutable(jp_gen, gj)
us_286 = C.dump_mutable(us_gen, gu)

# Record US states rel=286..475
us_ref = {}
for k in range(195):
    gu.step_game(pads_u[u_286 + k])
    us_ref[286 + k + 1] = (su.pos, su.fvel, su.yaw, su.action, su.coins)

# Test 2-pulse circle-cut tweaks on rel=290..336!
# Pulse 1: (t1, da1) turns slightly inward/outward; Pulse 2: (t2, da2) restores exact heading & pos at rel=338 -> lands on rel=367!
best = []
# First: quick 1-pulse scan on rel=287..337 evaluating directly at rel=370 & rel=380 (including rel=367 landing & rel=379 coin!)
for t1 in range(287, 366):
    for da1 in (-6144, -4096, -2048, -1024, -512, 512, 1024, 2048, 4096, 6144):
        C.restore_mutable(jp_gen, gj, jp_286); sj.refresh_base()
        for k in range(95): # rel 287..381
            rel = 286 + k + 1
            up = pads_u[u_286 + k]
            gj.step_game(rot_pad(up, da1) if rel == t1 else up)
        if abs(sj.pos[1] - 152.0) < 1.0 and sj.action == 0x20810446:
            d381 = math.dist(sj.pos, us_ref[381][0])
            dy = yaw_diff(sj.yaw, us_ref[381][2])
            if d381 < 40.0:
                best.append((d381 + (0 if sj.coins >= us_ref[381][4] else 50) + dy/500.0, d381, dy, t1, da1, sj.fvel, sj.coins))

best.sort()
print(f'1-pulse hits y=152 d<40: {len(best)}')
for x in best[:12]:
    print(f'  d@381={x[1]:5.2f} c={x[6]}/{us_ref[381][4]} dy={x[2]:4d} t1={x[3]} da1={x[4]:6d} fv={x[5]:.2f}')

# Refine top 4 with a 2nd pulse (t2, da2) on rel=287..365 to crush d@381 -> <0.2u AND test full V053!
best2 = []
for x0 in best[:4]:
    t1, da1 = x0[3], x0[4]
    for t2 in range(287, 366, 2):
        if t2 == t1: continue
        for da2 in (-4096, -2048, -1024, -512, 512, 1024, 2048, 4096):
            C.restore_mutable(jp_gen, gj, jp_286); sj.refresh_base()
            for k in range(95):
                rel = 286 + k + 1
                up = pads_u[u_286 + k]
                if rel == t1: p = rot_pad(up, da1)
                elif rel == t2: p = rot_pad(up, da2)
                else: p = up
                gj.step_game(p)
            if abs(sj.pos[1] - 152.0) < 1.0 and sj.action == 0x20810446:
                d381 = math.dist(sj.pos, us_ref[381][0])
                dy = yaw_diff(sj.yaw, us_ref[381][2])
                if d381 < 15.0:
                    best2.append((d381 + (0 if sj.coins >= us_ref[381][4] else 50) + dy/500.0, d381, dy, t1, da1, t2, da2, sj.coins))

best2.sort()
print(f'\n2-pulse refined hits: {len(best2)}')
for x in best2[:10]:
    print(f'  d@381={x[1]:5.2f} c={x[7]}/{us_ref[381][4]} dy={x[2]:4d} (t1={x[3]},da1={x[4]}) (t2={x[5]},da2={x[6]})')

# Replay FULL V053 from top 10 2-pulse solutions!!
print('\n=== FULL V053 REPLAY FROM TOP 10 2-PULSE CIRCLE-CUTS ===')
for x in best2[:10]:
    _, d381, dy, t1, da1, t2, da2, _ = x
    C.restore_mutable(jp_gen, gj, jp_286); sj.refresh_base()
    C.restore_mutable(us_gen, gu, us_286); su.refresh_base()
    jp_tail = []
    sess2 = C.LockstepSession(gu, u_286, gj, pads_u, jp_pads_out=jp_tail, jp_gen=jp_gen)
    max_c = 0
    first_d25 = None
    first_cd = None
    volc = None
    while sess2.u_idx < 68185 and len(jp_tail) < 2100:
        rel = sess2.u_idx - spawn_u
        if (sj.level, sj.area) == (22, 1) and rel in (t1 - 1, t2 - 1):
            da = da1 if rel == t1 - 1 else da2
            sess2._step_us()
            sess2._step_jp(rot_pad(pads_u[sess2.u_idx - 1], da))
            continue
        if (su.level, su.area) == (sj.level, sj.area):
            d = math.dist(su.pos, sj.pos)
            if first_d25 is None and d > 25.0:
                first_d25 = (rel, round(d,1), su.coins, sj.coins, hex(su.action), hex(sj.action))
            if first_cd is None and su.coins != sj.coins:
                first_cd = (rel, su.coins, sj.coins, round(d,1))
        if sj.level == 22 and sj.coins > max_c: max_c = sj.coins
        if sj.level == 22 and sj.area == 2 and volc is None:
            volc = (rel, sj.coins, su.coins, sj.stars)
        sess2.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58: break
    print(f'  d381={d381:4.2f} ({t1}:{da1},{t2}:{da2}): st={sj.stars} max_c={max_c:3d} dur={len(jp_pre)+len(jp_tail)} z={sj.level}.{sj.area} volc={volc} d25={first_d25} cd={first_cd}')
