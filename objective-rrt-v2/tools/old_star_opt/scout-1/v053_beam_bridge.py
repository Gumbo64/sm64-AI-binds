#!/usr/bin/env python3
"""Exact beam/greedy micro-steer tracker on rel=279..338 of V053 LLL:100c+S5
from real JP tools/jp_port/chain/v052.m64!
Drives (x, z, fv, yaw) error to < 0.05u at rel=338, then replays the ENTIRE V053 visit!"""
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

# Advance Lockstep to rel=278 (bit-exact d=0.000!)
jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
while True:
    if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
        if sess.u_idx - spawn_u == 278:
            break
    sess.step_once()

u_278 = sess.u_idx
jp_278 = C.dump_mutable(jp_gen, gj)
us_278 = C.dump_mutable(us_gen, gu)
print(f'Synced at rel=278: d={math.dist(su.pos, sj.pos):.4f} jp_pre={len(jp_pre)} u_idx={u_278}')

# Record US states rel=278..375
us_ref = {}
for k in range(100):
    gu.step_game(pads_u[u_278 + k])
    us_ref[278 + k + 1] = (su.pos, su.vel, su.fvel, su.yaw, su.action, su.coins)

def clamp(v): return max(-127, min(127, int(v)))
def yaw_diff(a, b):
    d = (a - b + 32768) % 65536 - 32768
    return abs(d)

def rot_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    r = math.hypot(sx, sy)
    if r < 1: return pad
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return GamePad(pad.button, clamp(round(r * math.sin(ang))), clamp(round(-r * math.cos(ang))))

# Step 1: Beam search from rel=279..286 to avoid wall bonk and land on y=307 with min (pos, fv, yaw) error
def score_state(sj, rel):
    up, uv, ufv, uyaw, uact, uc = us_ref[rel]
    dp = math.dist(sj.pos, up)
    dfv = abs(sj.fvel - ufv)
    dyaw = yaw_diff(sj.yaw, uyaw) / 100.0
    act_pen = 0.0 if sj.action == uact else 500.0
    return dp + 8.0 * dfv + 0.5 * dyaw + act_pen

# First check exact frame where bonk occurs (rel=280..283)
# In v053_bonk_sweep: u_268_idx was 66503, k=11 -> u_idx=66514 -> rel=280 had pad=(8001,50,59), and bonk was on k=12 -> u_idx=66515 (rel=281)!
# Here u_278 = 66512 -> k=0 steps u_idx=66512 (rel=279), k=1 steps 66513 (rel=280), k=2 steps 66514 (rel=281, jump!), k=3 steps 66515 (rel=282, bonk!).
p281_base = rot_pad(pads_u[u_278 + 2], -1700)
print(f'US pad@u_278+2 ({u_278+2})=({pads_u[u_278+2].button:x},{pads_u[u_278+2].stick_x},{pads_u[u_278+2].stick_y}), rot(-1700)=({p281_base.stick_x},{p281_base.stick_y})')

# Beam search across rel=279..370!
B = 8
beam = [(0.0, jp_278, [])] # (score, state_chunks, pads_list)

for k in range(92): # k=0..91 -> steps pads_u[u_278+k]
    rel = 278 + k + 1
    up = pads_u[u_278 + k]
    cands = []
    if k == 2: # exact jump frame pads_u[66514]!
        pad_opts = []
        for da in range(-2800, -1400, 100):
            pad_opts.append(rot_pad(up, da))
        for dsx in (-6, -3, 0, 3, 6):
            for dsy in (-6, -3, 0, 3, 6):
                pad_opts.append(GamePad(up.button, clamp(p281_base.stick_x + dsx), clamp(p281_base.stick_y + dsy)))
    elif 8 <= k <= 60 or 70 <= k <= 86:
        pad_opts = [up]
        for da in (-2048, -1024, -512, -256, -128, 128, 256, 512, 1024, 2048):
            pad_opts.append(rot_pad(up, da))
        for dsx, dsy in [(-12,0),(12,0),(0,-12),(0,12),(-4,0),(4,0),(0,-4),(0,4),(-1,0),(1,0),(0,-1),(0,1)]:
            pad_opts.append(GamePad(up.button, clamp(up.stick_x+dsx), clamp(up.stick_y+dsy)))
    else:
        pad_opts = [up]

    seen_p = set()
    uniq_opts = []
    for po in pad_opts:
        key = (po.button, po.stick_x, po.stick_y)
        if key not in seen_p:
            seen_p.add(key); uniq_opts.append(po)

    for sc_prev, chunks, plist in beam:
        for po in uniq_opts:
            C.restore_mutable(jp_gen, gj, chunks); sj.refresh_base()
            gj.step_game(po)
            if k in (2, 3, 4) and sj.fvel < 55.0:
                continue # bonked!
            sc = score_state(sj, rel)
            cands.append((sc, C.dump_mutable(jp_gen, gj), plist + [po], sj.pos, sj.fvel, sj.yaw, sj.action, sj.coins))
    cands.sort(key=lambda x: x[0])
    # Keep top B (at k==2 keep ALL non-bonk candidates in top 16 so k==3 filters bonks!)
    keep = 24 if k == 2 else B
    beam = [(x[0], x[1], x[2]) for x in cands[:keep]]
    if rel in (280, 281, 286, 293, 310, 335, 338, 345, 367, 370):
        top = cands[0]
        up_p = us_ref[rel][0]; ufv = us_ref[rel][2]; uyaw = us_ref[rel][3]
        print(f'  rel={rel:3d}: best sc={top[0]:6.3f} d={math.dist(top[3], up_p):5.3f} fv={top[4]:5.2f}/{ufv:5.2f} dyaw={yaw_diff(top[5], uyaw):4d} c={top[7]}/{us_ref[rel][5]}')

# Now replay FULL V053 from top 3 beam solutions at rel=370!!
print('\n=== FULL V053 REPLAY FROM BEAM SOLUTIONS AT rel=370 ===')
for idx in range(min(3, len(beam))):
    sc, ch370, plist = beam[idx]
    C.restore_mutable(jp_gen, gj, ch370); sj.refresh_base()
    # Advance US to rel=370
    C.restore_mutable(us_gen, gu, us_278); su.refresh_base()
    for k in range(92): gu.step_game(pads_u[u_278 + k])
    jp_tail = []
    sess2 = C.LockstepSession(gu, u_278 + 92, gj, pads_u, jp_pads_out=jp_tail, jp_gen=jp_gen)
    max_c = 0
    first_d10 = None
    first_cd = None
    volc_info = None
    while sess2.u_idx < 68180 and len(jp_tail) < 2000:
        rel = sess2.u_idx - spawn_u
        if (su.level, su.area) == (sj.level, sj.area):
            d = math.dist(su.pos, sj.pos)
            if first_d10 is None and d > 10.0:
                first_d10 = (rel, d, su.coins, sj.coins, hex(su.action), hex(sj.action), su.pos, sj.pos)
            if first_cd is None and su.coins != sj.coins:
                first_cd = (rel, su.coins, sj.coins, d, su.pos, sj.pos)
        if sj.level == 22 and sj.coins > max_c: max_c = sj.coins
        if sj.level == 22 and sj.area == 2 and volc_info is None:
            volc_info = (rel, sj.coins, su.coins, sj.stars)
        sess2.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58:
            break
    print(f'  Beam#{idx}: st={sj.stars} max_c={max_c:3d} lll_mask=0x{sj.course_stars[6]:02x} z={sj.level}.{sj.area} dur={len(jp_pre)+len(plist)+len(jp_tail)} volc={volc_info}')
    print(f'    first_d10={first_d10[:6] if first_d10 else None}')
    print(f'    first_cd={first_cd[:4] if first_cd else None}')
