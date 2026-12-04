#!/usr/bin/env python3
"""V023 BBH:S1 Post-Cutscene Fast Climb Optimizer (+1763..STAR27..L26A1).
Saves v023_opt_v2.m64 when verified faster than v023_opt.m64 (1,997f)!
"""
import sys, math, struct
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

def run_climb(air_brake_frames, lj_yaw, lj_trig_fv, lj_hold_a, j1_delay, j1_hold_a, dj_yaw, dive_y, gp_dist, verbose=False):
    C.restore_mutable(gen, g, snap0)
    pads = []
    phase = 0
    j1_wait = 0
    dived = False
    star_rel = None
    wk_rel = None
    best_wk_y = 0.0
    min_d = 9999.0

    for k in range(116):
        if s.stars >= 27:
            star_rel = START_REL + k
            break
        x, y, z = s.pos
        act = s.action
        fv = s.fvel
        vy = s.vel[1]
        cy = cam_yaw(g)
        btn = 0
        d_star = math.sqrt((x - 1038.0)**2 + (y - 898.0)**2 + (z - 263.0)**2)
        if d_star < min_d:
            min_d = d_star

        if phase == 0:
            sx, sy = stick_for_yaw(6694, cy)
            if k >= air_brake_frames and (k >= 8 or act != 0x018008ac):
                phase = 1
        if phase == 1:
            sx, sy = stick_for_yaw(lj_yaw, cy)
            if act == 0x04000440 and fv >= lj_trig_fv:
                btn = Z_BTN
            elif act == 0x04808459:
                btn = Z_BTN | A_BTN
                phase = 2
            elif act == 0x03000888:
                phase = 2
        elif phase == 2:
            sx, sy = stick_for_yaw(lj_yaw, cy)
            if act == 0x04808459:
                btn = Z_BTN | A_BTN
            elif act == 0x03000888:
                btn = A_BTN if (lj_hold_a and vy > 0) else 0
            elif act in (0x00000479, 0x04000440, 0x0c400201, 0x04000470, 0x04000471):
                phase = 3
                j1_wait = 0
        if phase == 3:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if j1_wait >= j1_delay:
                btn = A_BTN
                if act in (0x03000880, 0x03000881):
                    phase = 4
            j1_wait += 1
        elif phase == 4:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if act in (0x03000880,):
                btn = A_BTN if (j1_hold_a and vy > 0) else 0
            elif act in (0x04000470, 0x04000471, 0x04000440, 0x00000479):
                btn = A_BTN
                phase = 5
            elif act == 0x000008a7:
                phase = 6
        if phase == 5:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if act == 0x000008a7:
                best_wk_y = y
                wk_rel = START_REL + k
                btn = A_BTN
                phase = 6
            elif act in (0x03000881, 0x03000882, 0x03000880):
                btn = A_BTN if vy > 0 else 0
            elif act in (0x04000470, 0x04000471, 0x04000472, 0x04000440):
                btn = A_BTN
        if phase == 6:
            ty = yaw_to(x, z, 1038.0, 263.0)
            sx, sy = stick_for_yaw(ty, cy)
            if act == 0x000008a7:
                best_wk_y = max(best_wk_y, y)
                if wk_rel is None: wk_rel = START_REL + k
                btn = A_BTN
            elif act == 0x03000886:  # WK AIR
                if y >= dive_y and not dived:
                    btn = A_BTN | B_BTN
                    dived = True
                else:
                    btn = A_BTN
            elif act == 0x00880456:  # DIVE_SLIDE -> rollout
                btn = A_BTN
            elif act in (0x0188088a, 0x0100088c):
                dxz = math.hypot(x - 1038.0, z - 263.0)
                if dxz < gp_dist and y > 875.0:
                    btn = Z_BTN
            elif act == 0x008008a9:
                btn = 0

        p = GamePad(btn, sx, sy)
        pads.append(p)
        g.step_game(p)
        if verbose:
            print(f"  +{START_REL+k:4d} p={phase} pos=({x:6.1f},{y:5.1f},{z:6.1f}) fv={fv:5.1f} vy={vy:5.1f} act={act:08x} fy={s.yaw:6d} btn={btn:04x}")
    return star_rel, wk_rel, best_wk_y, min_d, pads

# First inspect why (0, -29000, 10.2, 4, 23000) hit wk_y=564!
sr, wr, wy, md, _ = run_climb(0, -29000, 10.2, False, 4, False, 23000, 845, 65.0, verbose=True)
print(f"Prev best: star={sr} wk_rel={wr} wk_y={wy:.1f} min_d={md:.1f}")

# Now test real Long Jumps (trig >= 13.0) AND fast jump chains!
best = (99999, None, None)
for ab in (0, 7, 8, 9):
    for lj_y in (-31500, -30000, -29000, -27500, 32000, 30000, 28000):
        for trig in (12.5, 14.0, 16.0):
            for lj_ha in (False, True):
                for j1d in (0, 2, 4, 6):
                    for djy in (19500, 21000, 22000, 23500):
                        sr, wr, wy, md, pads = run_climb(ab, lj_y, trig, lj_ha, j1d, False, djy, 845, 65.0)
                        if sr is not None or (wy >= 430 and wr is not None and wr < 1850):
                            # Fine-tune dive_y & gp_dist on promising WK hits!
                            for dy in (810, 830, 845, 860, 880):
                                for gpd in (50.0, 70.0, 95.0, 120.0):
                                    sr2, wr2, wy2, md2, pads2 = run_climb(ab, lj_y, trig, lj_ha, j1d, False, djy, dy, gpd)
                                    sc = sr2 if sr2 is not None else (90000 + md2)
                                    if sc < best[0]:
                                        best = (sc, (ab, lj_y, trig, lj_ha, j1d, djy, dy, gpd, sr2, wr2, wy2, md2), pads2)
                                        if sr2 is not None:
                                            print(f"STAR! +{sr2} (save {1880-sr2:+d}f) wk=+{wr2} y={wy2:.1f} cfg=({ab},{lj_y},{trig},{lj_ha},{j1d},{djy},{dy},{gpd})")
                        else:
                            sc = 90000 + md
                            if sc < best[0]:
                                best = (sc, (ab, lj_y, trig, lj_ha, j1d, djy, 845, 65.0, sr, wr, wy, md), pads)
print("FINAL BEST:", best[1])
