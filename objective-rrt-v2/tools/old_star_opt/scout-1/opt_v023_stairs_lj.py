#!/usr/bin/env python3
"""V023 BBH:S1 Fast Climb:
Sweeps:
  (A) Long Jump directly onto the BBH foyer stairs (lj_yaw in +24000..+32767 & -32767..-26000)
      -> prints landing (x, y, z, rel) so we see exact stair landings!
  (B) Jump+Dive -> Rollout -> Stair-DJ -> East WK -> Dive -> Star 27!
  (C) Fast-turn walk (no 15f negative-fv deceleration!) -> Jump1 -> Stair-DJ -> East WK -> Dive -> Star 27!
Saves v023_opt_v2.m64 immediately when verified faster than v023_opt.m64 (1,997f)!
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

# Strategy 1: Air-brake -> Turn North -> Jump+Air-Dive -> Rollout -> Aim East-NE onto stairs -> DJ -> East WK -> Dive -> Star!
def run_dive_climb(brake_k, turn_yaw, dive_k, roll_yaw, j1_after_roll, dj_yaw, dive_y, gp_dist, verbose=False):
    C.restore_mutable(gen, g, snap0)
    pads = []
    phase = 0
    # 0: brake, 1: turn & jump+dive, 2: dive air -> slide -> rollout, 3: run to j1, 4: j1->stairs->DJ, 5: EastWK->Star
    roll_land_k = None
    dived_wk = False
    star_rel = None
    wk_rel = None
    best_wk_y = 0.0
    min_d = 9999.0

    for k in range(117):
        if s.stars >= 27:
            star_rel = START_REL + k
            break
        x, y, z = s.pos
        act = s.action
        fv = s.fvel
        vy = s.vel[1]
        fy = s.yaw
        cy = cam_yaw(g)
        btn = 0
        d_star = math.sqrt((x - 1038.0)**2 + (y - 898.0)**2 + (z - 263.0)**2)
        if d_star < min_d: min_d = d_star

        if phase == 0:
            sx, sy = stick_for_yaw(6694, cy)
            if k >= brake_k:
                phase = 1
        if phase == 1:
            sx, sy = stick_for_yaw(turn_yaw, cy)
            if k == dive_k:
                btn = A_BTN
            elif k == dive_k + 1:
                btn = B_BTN
                phase = 2
            elif act == 0x0188088a:
                phase = 2
        elif phase == 2:
            sx, sy = stick_for_yaw(roll_yaw, cy)
            if act == 0x00880456:  # DIVE_SLIDE -> rollout!
                btn = A_BTN
            elif act in (0x0188088a, 0x0100088c):
                btn = 0
            elif act in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x0c400201) and k > dive_k + 5:
                roll_land_k = k
                phase = 3
        if phase == 3:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if k >= roll_land_k + j1_after_roll:
                if act in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x0c400201):
                    btn = A_BTN
                elif act in (0x03000880, 0x03000881):
                    phase = 4
        if phase == 4:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if act == 0x03000880:
                btn = 0  # short hop onto stairs!
            elif act in (0x04000470, 0x04000471, 0x04000440):
                btn = A_BTN  # Double jump!
            elif act in (0x03000881, 0x01000882):
                btn = A_BTN if vy > 0 else 0
            elif act == 0x000008a7:
                best_wk_y = y
                wk_rel = START_REL + k
                btn = A_BTN
                phase = 5
        if phase == 5:
            ty = yaw_to(x, z, 1038.0, 263.0)
            sx, sy = stick_for_yaw(ty, cy)
            if act == 0x000008a7:
                best_wk_y = max(best_wk_y, y)
                if wk_rel is None: wk_rel = START_REL + k
                btn = A_BTN
            elif act == 0x03000886:
                if y >= dive_y and not dived_wk:
                    btn = A_BTN | B_BTN
                    dived_wk = True
                else:
                    btn = A_BTN
            elif act == 0x00880456:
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
        if verbose and (k % 2 == 0 or phase >= 4):
            print(f"  +{START_REL+k:4d} p={phase} pos=({x:6.1f},{y:5.1f},{z:6.1f}) fv={fv:5.1f} vy={vy:5.1f} act={act:08x} fy={fy:6d} btn={btn:04x}")
    return star_rel, wk_rel, best_wk_y, min_d, pads

# Strategy 2: Fast-turn Long Jump DIRECTLY ONTO STAIRS (check where each lj_yaw lands!)
print("--- Checking LJ landing coords across yaw ---")
for lj_y in (-32000, -30000, -28000, 32000, 30000, 28000, 26000, 24000):
    C.restore_mutable(gen, g, snap0)
    lj_k = None
    for k in range(60):
        cy = cam_yaw(g)
        if k < 8:
            sx, sy = stick_for_yaw(6694, cy); btn = 0
        else:
            sx, sy = stick_for_yaw(lj_y, cy); btn = 0
            if lj_k is None and s.action == 0x04000440 and abs(yaw_diff(s.yaw, lj_y)) < 2500 and s.fvel >= 11.5:
                btn = Z_BTN
            elif s.action == 0x04808459:
                btn = Z_BTN | A_BTN; lj_k = k
            elif lj_k is not None and s.action != 0x03000888 and k > lj_k + 2:
                print(f"  lj_y={lj_y:6d}: launch=+{START_REL+lj_k} land=+{START_REL+k} pos=({s.pos[0]:6.1f},{s.pos[1]:5.1f},{s.pos[2]:6.1f}) fv={s.fvel:4.1f} act={s.action:08x}")
                break
        g.step_game(GamePad(btn, sx, sy))

# Strategy 1 sweep: Jump+Dive -> Rollout -> Stair-DJ -> East WK -> Star 27!
print("\n--- Sweeping Strategy 1: Jump+AirDive -> Rollout -> Stair-DJ -> East WK ---")
best = (99999, None, None)
for bk in (7, 8):
    for ty in (-31500, -30000, -28500, 32000, 30000):
        for dk in (20, 22, 24, 26):
            for ry in (21603, 25000, 29000, -31000):
                for j1a in (0, 2, 4, 6, 8, 10, 12):
                    for djy in (19500, 21000, 21603, 22800):
                        sr, wr, wy, md, pads = run_dive_climb(bk, ty, dk, ry, j1a, djy, 845, 70.0)
                        if sr is not None or (wy >= 420 and wr is not None and wr < 1860):
                            for dy in (825, 845, 865):
                                for gpd in (55.0, 75.0, 100.0):
                                    sr2, wr2, wy2, md2, pads2 = run_dive_climb(bk, ty, dk, ry, j1a, djy, dy, gpd)
                                    sc = sr2 if sr2 is not None else (90000 + md2)
                                    if sc < best[0]:
                                        best = (sc, (bk, ty, dk, ry, j1a, djy, dy, gpd, sr2, wr2, wy2, md2), pads2)
                                        if sr2 is not None:
                                            print(f"DIVE STAR! +{sr2} (save {1880-sr2:+d}f) wk=+{wr2} y={wy2:.1f} cfg=({bk},{ty},{dk},{ry},{j1a},{djy},{dy},{gpd})")
                        else:
                            sc = 90000 + md
                            if sc < best[0]:
                                best = (sc, (bk, ty, dk, ry, j1a, djy, 845, 70.0, sr, wr, wy, md), pads)

print("DIVE BEST:", best[1])
if best[1] and best[1][8] is not None and best[1][8] < 1880:
    print(f"NEW RECORD STAR AT +{best[1][8]} (SAVED {1880 - best[1][8]} FRAMES)!")
    C.restore_mutable(gen, g, snap0)
    tail = list(best[2])
    for p in tail: g.step_game(p)
    for k in range(200):
        if s.level == 26 and s.area == 1 and s.action == 0x1926:
            break
        p = GamePad(A_BTN if (k % 2 == 0) else 0, 0, 0)
        tail.append(p); g.step_game(p)
    full = list(v23[:P0 + START_REL]) + tail
    dur = len(full) - P0
    print(f"EXIT: L{s.level}A{s.area} st={s.stars} act={s.action:08x} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x} dur={dur}f (save {1997-dur}f)")
    if s.level == 26 and s.area == 1 and s.stars == 27 and dur < 1997:
        out_path = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
        C.save_m64(out_path, hdr22, full)
        print(f"SAVED {out_path}!")
