#!/usr/bin/env python3
"""Probe V053 LLL:100c+S5 continuously from tools/jp_port/chain/v052.m64 on JP ROM.
1) Check how chain/v053.m64 spent its 6954f.
2) Test continuous v052.m64 -> LLL A5 -> shell wall-bonk bypass + closed-loop convergence on y=307 -> full replay!"""
import sys, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

# Part 1: Quick timeline of current chain/v053.m64 (frames 94371..101325)
hdr_j53, pads_j53 = C.load_m64(f'{BASE}/tools/jp_port/chain/v053.m64')
gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
for i in range(94371):
    gj.step_game(pads_j53[i])
v52_state = C.dump_mutable(jp_gen, gj)
print(f'=== Current chain/v053.m64 timeline (start 94371, dur={len(pads_j53)-94371}f) ===')
prev_lv = (sj.level, sj.area); prev_st = sj.stars
for i in range(94371, len(pads_j53)):
    gj.step_game(pads_j53[i])
    cur_lv = (sj.level, sj.area)
    if cur_lv != prev_lv or sj.stars != prev_st or (i - 94371) % 1000 == 0:
        p = sj.pos
        print(f'  +{i-94371:4d} z={sj.level}.{sj.area} c={sj.coins:3d} st={sj.stars} pos=({p[0]:7.1f},{p[1]:6.1f},{p[2]:7.1f}) act=0x{sj.action:x}')
    prev_lv, prev_st = cur_lv, sj.stars

# Part 2: Record US 7310M V053 trajectory from 65947..68180
hdr_u, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game()
su = C.FastState(gu, C.US)
for i in range(65947):
    gu.step_game(pads_u[i])
us_v52_chunks = C.dump_mutable(us_gen, gu)

us_traj = {}
spawn_u = None
for i in range(65947, 68185):
    gu.step_game(pads_u[i])
    if (su.level, su.area) == (22, 1) and spawn_u is None:
        spawn_u = i
    if spawn_u is not None:
        rel = i - spawn_u
        us_traj[rel] = (su.pos, su.fvel, su.yaw, su.lakitu_yaw, su.action, su.coins, su.level, su.area, su.stars, su.gt, su.rng)

# Part 3: Test Lockstep from REAL JP v052_state into LLL A5 up to rel=275!
def rotate_pad(pad, da):
    sx, sy = pad.stick_x, pad.stick_y
    if sx == 0 and sy == 0:
        return pad
    r = math.hypot(sx, sy)
    ang = math.atan2(sx, -sy) + da * (2.0 * math.pi / 65536.0)
    nsx = max(-127, min(127, int(round(r * math.sin(ang)))))
    nsy = max(-127, min(127, int(round(-r * math.cos(ang)))))
    return GamePad(pad.button, nsx, nsy)

def stick_toward(pos, tgt, lakitu_yaw, mag=127, btn=0):
    dx = tgt[0] - pos[0]
    dz = tgt[2] - pos[2]
    world_yaw = math.atan2(dx, dz) # SM64: +z is 0, +x is +pi/2
    cam = lakitu_yaw * (2.0 * math.pi / 65536.0)
    # In SM64, stick_y = +127 moves in direction (cam + pi)? Let's verify exact formula from jp_core!
    # Wait: SM64 intendedYaw = cam_yaw + atan2s(-stick_y, stick_x)
    # Wait: atan2s(y, x) = atan2(x, y): if stick_y = +127 (UP), -stick_y = -127, atan2(0, -127) = pi -> cam + pi!
    # So to move toward world_yaw, we want cam + atan2(sx, -sy) = world_yaw => atan2(sx, -sy) = world_yaw - cam!
    rel_ang = world_yaw - cam
    sx = max(-127, min(127, int(round(mag * math.sin(rel_ang)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(rel_ang)))))
    return GamePad(btn, sx, sy)

def run_v053_from_v52(hub_wait=0, steer_rel=278, steer_w=2, steer_da=-6144, bridge_end=336, verbose=False):
    C.restore_mutable(jp_gen, gj, v52_state); sj.refresh_base()
    C.restore_mutable(us_gen, gu, us_v52_chunks); su.refresh_base()
    # Wait hub_wait frames in Basement 6.3 BEFORE Lockstep (wait for ACT_IDLE or neutral)
    jp_pads = []
    for _ in range(hub_wait):
        gj.step_game(C.NEUTRAL_PAD)
        jp_pads.append(C.NEUTRAL_PAD)
    sess = C.LockstepSession(gu, 65947, gj, pads_u, jp_pads_out=jp_pads, jp_gen=jp_gen)
    # Run until LLL A1 spawn
    while sess.u_idx < 68180 and len(jp_pads) < 2600 + hub_wait:
        if (su.level, su.area) == (22, 1) and (sj.level, sj.area) == (22, 1):
            rel = sess.u_idx - spawn_u
            if steer_rel <= rel < steer_rel + steer_w:
                u_pad = pads_u[sess.u_idx]
                j_pad = rotate_pad(u_pad, steer_da)
                sess._step_us()
                sess._step_jp(j_pad)
                continue
            elif steer_rel + steer_w <= rel < bridge_end and bridge_end > 0:
                # Closed-loop steer on shell!
                # Target US position 1-2 frames ahead, or exact US pos at rel+1
                u_next = us_traj.get(rel + 1, us_traj[rel])
                u_pos, u_fv, u_yaw, u_lyaw, u_act, *_ = u_next
                if (sj.action & 0x00800000) == 0 and sj.pos[1] >= 290.0: # grounded on y=307 platform
                    # Lookahead target along US circle
                    tgt_rel = min(bridge_end, rel + 2)
                    tgt_pos = us_traj[tgt_rel][0]
                    j_pad = stick_toward(sj.pos, tgt_pos, sj.lakitu_yaw, mag=127, btn=0)
                    sess._step_us()
                    sess._step_jp(j_pad)
                    continue
            if verbose and rel in (0, 275, 281, 285, 290, 300, 320, 335, 340, 400, 500, 700, 1000, 1300, 1360, 1600, 1650, 1830, 1940):
                d = math.dist(su.pos, sj.pos)
                print(f'    rel={rel:4d} d={d:6.1f} u_c={su.coins:3d} j_c={sj.coins:3d} u_fv={su.fvel:5.1f} j_fv={sj.fvel:5.1f} j_pos=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) j_act=0x{sj.action:x} st={sj.stars}')
        sess.step_once()
        if sj.level == 6 and sj.area == 3 and sj.stars >= 58:
            break
    d_end = math.dist(su.pos, sj.pos) if su.level == sj.level else 99999.0
    return dict(stars=sj.stars, coins=sj.coins, lvl=(sj.level, sj.area), dur=len(jp_pads), d_end=d_end, lll_mask=sj.course_stars[6])

print('\n=== Part 3: Continuous V052->V053 Lockstep + Shell Bridge Diagnostic ===')
r0 = run_v053_from_v52(hub_wait=0, steer_rel=9999, bridge_end=0, verbose=True)
print('  Baseline (no steer):', r0)
r1 = run_v053_from_v52(hub_wait=0, steer_rel=278, steer_w=2, steer_da=-6144, bridge_end=335, verbose=True)
print('  With steer(-6144@278..280)+bridge(->335):', r1)
