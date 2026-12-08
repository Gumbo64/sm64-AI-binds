#!/usr/bin/env python3
"""Micro-steer rel=290..340 after the 1f da=-2048 rel=280 bypass so JP lands on y=152.0 at rel=367 with d<0.5u!
Then trace the entire rest of V053 continuously from real JP chain/v052.m64!"""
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
def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, max(-127, min(127, int(round(r * math.sin(ang))))),
                   max(-127, min(127, int(round(-r * math.cos(ang))))))

# Advance both to rel=281 (with da=-1800 at rel=280) and snapshot!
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

u_286_idx = sess.u_idx
jp_286 = C.dump_mutable(jp_gen, gj)
us_286 = C.dump_mutable(us_gen, gu)
print(f'At rel=286: d={math.dist(su.pos, sj.pos):.2f} u_fv={su.fvel:.2f} j_fv={sj.fvel:.2f}')

# Record US states 286..375
us_370 = {}
for k in range(90):
    gu.step_game(pads_u[u_286_idx + k])
    us_370[286 + k + 1] = (su.pos, su.fvel, su.yaw, su.action, su.coins)

# Sweep 1-frame micro-steers on rel=287..360 to land on y=152 at rel=367 with minimal d@370!
best = []
for t in range(287, 365):
    for da in (-4096, -2048, -1024, -512, 512, 1024, 2048, 4096):
        C.restore_mutable(jp_gen, gj, jp_286); sj.refresh_base()
        for k in range(84): # 287..370
            rel = 286 + k + 1
            up = pads_u[u_286_idx + k]
            p = rot_pad(up, da) if rel == t else up
            gj.step_game(p)
        if sj.action == 0x20810446 and abs(sj.pos[1] - 152.0) < 1.0:
            d370 = math.dist(sj.pos, us_370[370][0])
            best.append((d370, sj.fvel, t, da, sj.pos, sj.coins))

best.sort(key=lambda x: x[0])
print(f'Found {len(best)} clean y=152 landings at rel=370!')
for x in best[:12]:
    print(f'  d@370={x[0]:5.2f} fv={x[1]:4.1f} t={x[2]} da={x[3]:6d} c={x[5]} pos=({x[4][0]:.1f},{x[4][1]:.1f},{x[4][2]:.1f})')

# Now replay full V053 with top 5 fixes and see where (if anywhere) it diverges next!
print('\n=== Full V053 replay with top 5 rel=280+t micro-steers ===')
for x in best[:5]:
    _, _, t, da, _, _ = x
    C.restore_mutable(jp_gen, gj, jp_286); sj.refresh_base()
    C.restore_mutable(us_gen, gu, us_286); su.refresh_base()
    jp_tail = []
    sess2 = C.LockstepSession(gu, u_286_idx, gj, pads_u, jp_pads_out=jp_tail, jp_gen=jp_gen)
    max_c = 0
    first_d25 = None
    first_cd = None
    while sess2.u_idx < 68180 and len(jp_tail) < 2200:
        rel = sess2.u_idx - spawn_u
        if rel == t - 1 and (sj.level, sj.area) == (22, 1):
            sess2._step_us()
            sess2._step_jp(rot_pad(pads_u[sess2.u_idx - 1], da))
            continue
        if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
            d = math.dist(su.pos, sj.pos)
            if first_d25 is None and d > 25.0:
                first_d25 = (rel, d, su.coins, sj.coins, hex(su.action), hex(sj.action), su.pos, sj.pos)
            if first_cd is None and su.coins != sj.coins:
                first_cd = (rel, su.coins, sj.coins, d)
        if sj.level == 22 and sj.coins > max_c: max_c = sj.coins
        sess2.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58: break
    print(f'  t={t} da={da:6d}: st={sj.stars} max_c={max_c:3d} z={sj.level}.{sj.area} dur={len(jp_pre)+len(jp_tail)} first_d25={first_d25[:6] if first_d25 else None} first_cd={first_cd}')
