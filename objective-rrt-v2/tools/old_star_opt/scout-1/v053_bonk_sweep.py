#!/usr/bin/env python3
"""1) Inspect exact US/JP frames rel=270..295 around the LLL shell-jump wall-bonk.
   2) Find exact minimal steer/jump tweak to land on y=307.0 with full fv >= 61.5.
   3) Solve exact 45f closed-loop shell bridge to match US at rel=335, then trace how far Lockstep runs!"""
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

# Lockstep to LLL A1 rel=268 (bit-exact!)
jp_pre = []
sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pre, jp_gen=jp_gen)
spawn_u = None
while True:
    if (su.level, su.area) == (22, 1) and spawn_u is None:
        spawn_u = sess.u_idx
    if spawn_u is not None and sess.u_idx - spawn_u == 268:
        break
    sess.step_once()

print(f'Synced to rel=268: u_idx={sess.u_idx} jp_len={len(jp_pre)} d={math.dist(su.pos, sj.pos):.3f} u_gt={su.gt} j_gt={sj.gt} (diff={(sj.gt-su.gt)%1200})')
jp_268 = C.dump_mutable(jp_gen, gj)
us_268 = C.dump_mutable(us_gen, gu)
u_268_idx = sess.u_idx

# Print rel=268..295 US vs JP baseline
print('\n=== rel=268..295 US vs JP ===')
us_states = {}
for k in range(75):
    u_pad = pads_u[u_268_idx + k]
    gu.step_game(u_pad)
    gj.step_game(u_pad)
    rel = 268 + k + 1
    us_states[rel] = (su.pos, su.vel, su.fvel, su.yaw, su.lakitu_yaw, su.action, su.coins, su.gt, su.rng)
    if rel <= 295 or rel in (330, 335, 338, 340):
        d = math.dist(su.pos, sj.pos)
        print(f'  rel={rel:3d} pad=({u_pad.button:04x},{u_pad.stick_x:4d},{u_pad.stick_y:4d}) d={d:5.1f} u_pos=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) fv={su.fvel:4.1f}/{sj.fvel:4.1f} act={su.action:x}/{sj.action:x}')

# Sweep steering tweaks on rel=272..283 to avoid wall-bonk and land cleanly on y=307!
print('\n=== Sweep wall-bonk avoidance (land y==307, fv>=60, min dist to US at rel=292) ===')
def make_pad(btn, sx, sy):
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))

def rot_stick(sx, sy, da):
    r = math.hypot(sx, sy)
    if r < 1: return sx, sy
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    return int(round(r * math.sin(ang))), int(round(-r * math.cos(ang)))

best = []
for start_rel in range(272, 281):
    for width in (1, 2, 3, 4, 5):
        for da in (-12288, -10240, -8192, -6144, -4096, -2048, 2048, 4096, 6144, 8192, 10240):
            for jump_shift in (0, -1, -2, 1):
                C.restore_mutable(jp_gen, gj, jp_268); sj.refresh_base()
                for k in range(25): # rel 269..293
                    rel = 268 + k + 1
                    up = pads_u[u_268_idx + k]
                    btn, sx, sy = up.button, up.stick_x, up.stick_y
                    if jump_shift != 0:
                        # check if A is pressed around 278..281
                        up_s = pads_u[u_268_idx + k - jump_shift]
                        btn = (btn & ~0x8000) | (up_s.button & 0x8000)
                    if start_rel <= rel < start_rel + width:
                        if sx == 0 and sy == 0:
                            # steer left/right relative to facing
                            pass
                        else:
                            sx, sy = rot_stick(sx, sy, da)
                    gj.step_game(make_pad(btn, sx, sy))
                if sj.pos[1] >= 306.0 and sj.fvel >= 58.0 and sj.action == 0x20810446:
                    d293 = math.dist(sj.pos, us_states[293][0])
                    best.append((d293, sj.fvel, start_rel, width, da, jump_shift, sj.pos, sj.yaw))

best.sort(key=lambda x: x[0])
print(f'Found {len(best)} clean y=307 landings with fv>=58!')
for x in best[:12]:
    print(f'  d@293={x[0]:5.1f} fv={x[1]:4.1f} start={x[2]} w={x[3]} da={x[4]:6d} jsh={x[5]:+d} pos=({x[6][0]:.1f},{x[6][1]:.1f},{x[6][2]:.1f}) yaw={x[7]}')
