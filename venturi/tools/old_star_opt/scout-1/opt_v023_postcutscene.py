#!/usr/bin/env python3
"""V023 BBH:S1 Post-Cutscene Climb Optimizer (+1763..STAR27..L26A1).
Replaces v023_opt.m64's 67-frame slow walk (+1763..+1830) with fast movement
(Dive-Rollout / Long-Jump / Jump-chain -> Stair DJ or Triple Jump -> East WK -> Dive -> Star 27).
"""
import sys, math, struct, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return (max(-128, min(127, int(round(mag * math.sin(rel))))),
            max(-128, min(127, int(round(-mag * math.cos(rel))))))
def yaw_to(x, z, tx, tz):
    return int(round(math.atan2(tx - x, tz - z) * 32768.0 / math.pi)) & 0xFFFF

hdr22, c22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, v23 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')
P0 = len(c22)  # 42375
START_REL = 1763

gen = SM64GameGenerator.from_file(C.JP_ROM)
g = gen.create_game()
s = C.FastState(g, C.JP)
for i in range(P0 + START_REL):
    g.step_game(v23[i])
snap0 = C.dump_mutable(gen, g)
print(f"Snap +{START_REL}: pos={tuple(round(v,1) for v in s.pos)} act={s.action:08x} fv={s.fvel:.1f} fy={s.yaw} st={s.stars}")

# Helper: steer from East Wall-Kick (or just before) straight into the Star at (1038, 910, 263)
def finish_from_wallkick(g, s, pads_out, max_frames=35):
    """Once Mario hits wall (000008a7) or is climbing toward East Wall x=1588, complete WK -> Dive -> GP -> Star."""
    waked = False
    dived = False
    for k in range(max_frames):
        if s.stars >= 27:
            return True
        x, y, z = s.pos
        act = s.action
        cy = cam_yaw(g)
        btn = 0
        # Target star at (1038, 905, 263)
        ty = yaw_to(x, z, 1038.0, 263.0)
        sx, sy = stick_for_yaw(ty, cy)
        if act == 0x000008a7:  # ACT_AIR_HIT_WALL
            btn = A_BTN
            waked = True
        elif act == 0x03000886:  # ACT_WALL_KICK_AIR
            # Hold A until high enough, then dive when y >= 840 (or 850)
            if y >= 845 and not dived:
                btn = A_BTN | B_BTN
                dived = True
            else:
                btn = A_BTN
        elif act in (0x0188088a, 0x00880456, 0x0100088c):  # DIVE / DIVE_SLIDE / DIVE_ROLLOUT
            # Rollout immediately on dive_slide, GP when over star
            dist_xz = math.hypot(x - 1038.0, z - 263.0)
            if act == 0x00880456:
                btn = A_BTN
            elif dist_xz < 75.0 and y > 880.0:
                btn = Z_BTN
            elif dist_xz < 130.0 and y < 880.0:
                btn = A_BTN
        elif act == 0x008008a9:  # GROUND_POUND
            btn = 0
        else:
            # In air before wall-kick? Aim for (1588, 500, 470)
            if not waked:
                ty2 = yaw_to(x, z, 1600.0, 465.0)
                sx, sy = stick_for_yaw(ty2, cy)
                if s.vel[1] > 0:
                    btn = A_BTN
        p = GamePad(btn, sx, sy)
        pads_out.append(p)
        g.step_game(p)
    return s.stars >= 27

# First test: what actions are legal at +1771..+1775?
def test_opener(name, fn):
    C.restore_mutable(gen, g, snap0)
    pads = []
    fn(g, s, pads)
    print(f"[{name:24s}] end +{START_REL+len(pads)}: pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:5.1f} vy={s.vel[1]:5.1f} act={s.action:08x} fy={s.yaw:6d} st={s.stars}")
    return pads

# 1. What happens if we hold stick north-northwest during air (+1763..+1771), then press A on landing (+1771..+1775)?
def op_land_jump(g, s, pads):
    for k in range(30):
        cy = cam_yaw(g)
        ty = yaw_to(s.pos[0], s.pos[2], 780.0, 880.0)
        sx, sy = stick_for_yaw(ty, cy)
        btn = A_BTN if k in (8, 9, 10, 11, 12, 13) else 0
        p = GamePad(btn, sx, sy)
        pads.append(p); g.step_game(p)
        if k in (8, 9, 10, 11, 12, 13, 14, 15, 20, 29):
            print(f"  k={k:2d} pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:5.1f} act={s.action:08x} fy={s.yaw:6d}")

def op_land_turn_lj(g, s, pads):
    """Land, aim directly north so Mario triggers ACT_TURNING_AROUND or turns, then Z+A Long Jump."""
    for k in range(45):
        cy = cam_yaw(g)
        ty = yaw_to(s.pos[0], s.pos[2], 820.0, 860.0)
        sx, sy = stick_for_yaw(ty, cy)
        btn = 0
        if s.action == 0x04000440 and s.fvel > 10.5:
            btn = Z_BTN | A_BTN
        elif s.action == 0x04000443: # ACT_TURNING_AROUND
            btn = 0
        p = GamePad(btn, sx, sy)
        pads.append(p); g.step_game(p)
        if k in (8, 12, 16, 20, 24, 28, 32, 36, 40, 44):
            print(f"  k={k:2d} pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:5.1f} act={s.action:08x} fy={s.yaw:6d}")

def op_land_dive(g, s, pads):
    """Land, reverse stick / press B or A+B to Dive north!"""
    for k in range(45):
        cy = cam_yaw(g)
        ty = yaw_to(s.pos[0], s.pos[2], 820.0, 860.0)
        sx, sy = stick_for_yaw(ty, cy)
        btn = 0
        if k == 12: btn = A_BTN  # jump
        elif k == 14: btn = B_BTN # dive?
        elif s.action == 0x00880456: btn = A_BTN # rollout
        p = GamePad(btn, sx, sy)
        pads.append(p); g.step_game(p)
        if k in (8, 12, 14, 18, 22, 26, 30, 35, 40, 44):
            print(f"  k={k:2d} pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:5.1f} act={s.action:08x} fy={s.yaw:6d}")

def op_land_backflip_or_sideflip(g, s, pads):
    """During air, wait for landing. Notice at +1771 Mario has fv=-14.3, fy=+6694 (facing SSW, moving NNE/NNW!).
    What if we hold stick OPPOSITE to fy (-26074 = NNW) -> immediately press A on +1771? Or hold stick +6694 (SSW) to trigger ACT_DECELERATING/BRAKING?"""
    for k in range(35):
        cy = cam_yaw(g)
        if k < 8:
            ty = -26074
        elif k < 12:
            ty = -26074
        else:
            ty = yaw_to(s.pos[0], s.pos[2], 980.0, 770.0)
        sx, sy = stick_for_yaw(ty, cy)
        btn = 0
        if k == 12: btn = Z_BTN # crouch?
        elif k == 13: btn = Z_BTN | A_BTN
        p = GamePad(btn, sx, sy)
        pads.append(p); g.step_game(p)
        if k in (8, 11, 12, 13, 14, 16, 20, 25, 30, 34):
            print(f"  k={k:2d} pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:5.1f} act={s.action:08x} fy={s.yaw:6d}")

test_opener("land_jump", op_land_jump)
test_opener("land_turn_lj", op_land_turn_lj)
test_opener("land_dive", op_land_dive)
test_opener("land_crouch_bf", op_land_backflip_or_sideflip)
