#!/usr/bin/env python3
"""V038 Castle:MIPS1+Toad1 SUB-ZERO optimizer!
Starts from v038_post_mips1_693.m64 (rel=693, -9f ahead of US u=53010!),
grabs MIPS #41 via standing punch, converges onto US 7310M MIPS-clip trajectory
(u=53028..53153), executes JP shorter Toad1 dialog + Tech::ToadHmcKnockback -> L7A2!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    if not ptr: return 0
    return struct.unpack('<h', g.read_memory(ptr + 0x06, 2))[0]

def stick_for_yaw(target_yaw, cyaw, mag=127):
    # SM64: intendedYaw = atan2s(-stickY, stickX) + camYaw
    # wait: in SM64 update_mario_inputs: intendedYaw = atan2s(-controller->stickY, controller->stickX) + m->area->camera->yaw
    # Note atan2s(y, x) = atan2(x, y) in SM64! Let's compute directly:
    # dy = -stick_y, dx = stick_x -> angle = atan2(dx, dy) = atan2(stick_x, -stick_y)
    rel = ((target_yaw - cyaw + 32768) % 65536 - 32768) * math.pi / 32768.0
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-128, min(127, sx)), max(-128, min(127, sy))

def rotate_pad(p, dcam):
    if p.stick_x == 0 and p.stick_y == 0:
        return p
    # keep same world intendedYaw: rel_jp = rel_us + (cam_us - cam_jp)
    rad = dcam * math.pi / 32768.0
    # current angle a = atan2(sx, -sy), new angle = a + rad
    sx, sy = p.stick_x, p.stick_y
    mag = math.hypot(sx, sy)
    a = math.atan2(sx, -sy) + rad
    nx = int(round(mag * math.sin(a)))
    ny = int(round(-mag * math.cos(a)))
    return GamePad(p.button, max(-128, min(127, nx)), max(-128, min(127, ny)))

# 1. Record US 7310M reference states from u=53010..53595
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(53010): gu.step_game(pads_u[i])

us_ref = {}
for u in range(53010, 53596):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)
print(f"US ref recorded: u=53027 pos={us_ref[53027][0]}, u=53098 pos={us_ref[53098][0]}, u=53153 pos={us_ref[53153][0]}")

# 2. Load JP v038_post_mips1_693.m64
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr37, pads37 = C.load_m64(f'{BASE}/tools/jp_port/chain/v037.m64')
_, pads_jp = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v038_post_mips1_693.m64')
assert pads_jp[:len(pads37)] == pads37

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_jp: gj.step_game(p)
ch_693 = C.dump_mutable(jp_gen, gj)
cy0 = cam_yaw(gj, C.JP)
print(f"JP rel=693 pos={sj.pos} yaw={sj.yaw} cam={cy0}")

# 3. Step A: Grab MIPS #41 on punch from rel=693!
best_grab = None
for deg in range(-180, 180, 5):
    ty = int(deg * 32768 / 180)
    sx, sy = stick_for_yaw(ty, cy0, 127)
    C.restore_mutable(jp_gen, gj, ch_693)
    seq = []
    grabbed_k = None
    for k in range(18):
        b = 0x4000 if k < 12 else 0
        p = GamePad(b, sx, sy)
        gj.step_game(p); seq.append(p)
        if sj.action == 0x00000383 and grabbed_k is None:
            grabbed_k = k
        if sj.action == 0x08000207: # HOLD_IDLE!
            dist_us = math.hypot(sj.pos[0]-us_ref[53027][0][0], sj.pos[2]-us_ref[53027][0][2])
            cand = (k, dist_us, ty, sj.pos, list(seq), C.dump_mutable(jp_gen, gj))
            if best_grab is None or (k, dist_us) < (best_grab[0], best_grab[1]):
                best_grab = cand
            break

if not best_grab:
    print("FAIL: standing punch didn't grab MIPS; trying 1-2 walk frames + punch...")
    sys.exit(1)

k_hold, dist_us, ty, hpos, grab_seq, ch_hold = best_grab
print(f"GRABBED MIPS! HOLD_IDLE at +{k_hold+1}f (rel={693+k_hold+1}, vs US rel=719 -> {693+k_hold+1 - 719:+d}f!), ty={ty}, pos={[round(x,1) for x in hpos]}, dist_to_US={dist_us:.1f}u")

# 4. Test raw US replay from HOLD_IDLE (u=53028..53154) first to see how close it gets!
C.restore_mutable(jp_gen, gj, ch_hold)
for u in range(53028, 53155):
    p = pads_u[u]
    gj.step_game(p)
    if u in (53051, 53077, 53094, 53098, 53102, 53103, 53104, 53105, 53106, 53129, 53153):
        up = us_ref[u][0]
        dp = math.sqrt(sum((sj.pos[i]-up[i])**2 for i in range(3)))
        print(f"  RAW u={u} act={sj.action:#010x} (US {us_ref[u][5]:#010x}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp={dp:.1f}u fv={sj.fvel:.1f} yaw={sj.yaw}")
