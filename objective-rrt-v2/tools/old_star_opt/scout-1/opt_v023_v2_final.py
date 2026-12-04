#!/usr/bin/env python3
"""V023 BBH:S1 Final Post-Cutscene Optimizer -> runs/old_star_opt/scout-1/v023_opt_v2.m64!
Sweeps:
  1) Route 1: Direct Jump1 -> DJ -> x=1998 WK (x>=1900, z>=865, y>=440) -> Direct Dive -> Star 27
  2) Route 2: Jump1(short) -> Dive/Rollout north -> Stair-DJ -> x=1588 WK -> 19f Dive -> Star 27
Stops cleanly at exact L26A1 act=0x0000192b (matching v023_opt.m64 boundary) and saves v023_opt_v2.m64!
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

def finish_wk_to_star(snap_wk, wk_rel, dive_frame, dso, gp_dist, dive_steer_mode=0):
    C.restore_mutable(gen, g, snap_wk)
    pads = []
    for k in range(38):
        if s.stars >= 27:
            return wk_rel + k, pads
        x, y, z = s.pos; act = s.action; cy = cam_yaw(g); btn = 0
        ty_star = yaw_to(x, z, 1038.0, 263.0)
        if k == 0:
            sx, sy = stick_for_yaw((ty_star + dso) & 0xFFFF, cy)
            btn = A_BTN
        elif act == 0x03000886:
            ty = (ty_star + dso) & 0xFFFF
            sx, sy = stick_for_yaw(ty, cy)
            btn = (A_BTN | B_BTN) if k == dive_frame else A_BTN
        elif act == 0x00880456:
            sx, sy = stick_for_yaw(ty_star, cy)
            btn = A_BTN
        elif act in (0x0188088a, 0x0100088c):
            ty = ty_star if dive_steer_mode == 0 else ((ty_star + dso // 2) & 0xFFFF)
            sx, sy = stick_for_yaw(ty, cy)
            dxz = math.hypot(x - 1038.0, z - 263.0)
            if gp_dist > 0 and dxz < gp_dist and y > 875.0:
                btn = Z_BTN
        elif act == 0x008008a9:
            sx, sy = 0, 0
        else:
            sx, sy = stick_for_yaw(ty_star, cy)
            if act in (0x04000440, 0x04000470, 0x04000471) and y > 750:
                btn = A_BTN
        p = GamePad(btn, sx, sy)
        pads.append(p); g.step_game(p)
    return None, pads

wk_list = []

# Route 1: Direct Jump1 -> DJ -> x=1998 WK (filter x >= 1950 so Mario kicks WEST, not SOUTH off z=869!)
# Also allow changing yaw between J1 and DJ (yaw1 vs yaw2)!
for bk in (7, 8, 9):
    for j1_k in (16, 18, 20, 22, 24, 26, 28):
        for j1_ha in (0, 2, 4, 6, 8, 12):
            for yaw1 in (22500, 23500, 24500, 25500, 26500):
                for yaw2_off in (-1500, 0, 1500):
                    C.restore_mutable(gen, g, snap0)
                    pads = []
                    jc = 0; af = 0
                    yaw2 = (yaw1 + yaw2_off) & 0xFFFF
                    for k in range(74):
                        x, y, z = s.pos; act = s.action; vy = s.vel[1]; cy = cam_yaw(g); btn = 0
                        if k < bk:
                            sx, sy = stick_for_yaw(6694, cy)
                        else:
                            sx, sy = stick_for_yaw(yaw1 if jc < 2 else yaw2, cy)
                            # Valid WEST-facing wall kick: x >= 1980 (outer east wall) OR (x <= 1600 and z < 850, inner east wall!)
                            if act == 0x000008a7 and y >= 430.0 and (x >= 1980.0 or (1550.0 <= x <= 1605.0 and z < 850.0)):
                                wk_list.append((START_REL + k, x, y, z, ('R1', bk, j1_k, j1_ha, yaw1, yaw2_off), list(pads)))
                                break
                            if jc == 0:
                                if k >= j1_k and act in (0x04000440, 0x04000470, 0x04000471):
                                    btn = A_BTN
                                elif act in (0x03000880, 0x03000881):
                                    jc = 1; af = 1; btn = A_BTN if af < j1_ha else 0
                            elif jc == 1:
                                if act == 0x03000880:
                                    af += 1; btn = A_BTN if af < j1_ha else 0
                                elif act in (0x04000470, 0x04000471, 0x04000440):
                                    btn = A_BTN
                                elif act == 0x03000881:
                                    jc = 2; btn = A_BTN if vy > 0 else 0
                            else:
                                if act in (0x03000881, 0x01000882):
                                    btn = A_BTN if vy > 0 else 0
                                elif act in (0x04000470, 0x04000471, 0x04000472, 0x04000440):
                                    btn = A_BTN
                        p = GamePad(btn, sx, sy)
                        pads.append(p); g.step_game(p)

# Route 2: Fast north sprint (air-brake -> turn north -> run/LJ to (777, 0, 876) -> Stair DJ -> x=1588 WK!)
# Even simpler: what if Mario jumps onto the stairs directly after air-brake -> turn -> run north at fv=32 (no 15f negative-fv slowdown)?
for bk in (7, 8):
    for turn_z in (920.0, 960.0, 1000.0, 1050.0):
        for n_yaw in (-31500, -30500, -29500):
            for dj_yaw in (20500, 21603, 22500):
                C.restore_mutable(gen, g, snap0)
                pads = []
                st = 0  # 0: brake, 1: run north, 2: turn NE + J1 onto stairs, 3: DJ -> x=1588 WK
                for k in range(96):
                    x, y, z = s.pos; act = s.action; vy = s.vel[1]; cy = cam_yaw(g); btn = 0
                    if k < bk:
                        sx, sy = stick_for_yaw(6694, cy)
                    elif st == 0:
                        st = 1
                    if st == 1:
                        sx, sy = stick_for_yaw(n_yaw, cy)
                        if z <= turn_z:
                            st = 2
                    if st == 2:
                        sx, sy = stick_for_yaw(dj_yaw, cy)
                        if act == 0x04000440 and abs(yaw_diff(s.yaw, dj_yaw)) < 2500:
                            btn = A_BTN
                        elif act == 0x03000880:
                            st = 3; btn = 0
                    elif st == 3:
                        sx, sy = stick_for_yaw(dj_yaw, cy)
                        if act == 0x000008a7 and y >= 430.0 and (x >= 1980.0 or (1550.0 <= x <= 1605.0 and z < 850.0)):
                            wk_list.append((START_REL + k, x, y, z, ('R2', bk, turn_z, n_yaw, dj_yaw), list(pads)))
                            break
                        if act == 0x03000880: btn = 0
                        elif act in (0x04000470, 0x04000471, 0x04000440): btn = A_BTN
                        elif act == 0x03000881: btn = A_BTN if vy > 0 else 0
                    p = GamePad(btn, sx, sy)
                    pads.append(p); g.step_game(p)

# Sort by estimated Star frame: wk_rel + (19 if x<1700 else 33)
wk_list.sort(key=lambda t: (t[0] + (19 if t[1] < 1700 else 33), t[3]))
print(f"Found {len(wk_list)} true WEST-facing WK hits! Top 15:")
for h in wk_list[:15]:
    print(f"  wk=+{h[0]} pos=({h[1]:6.1f},{h[2]:5.1f},{h[3]:6.1f}) est_star=+{h[0]+(19 if h[1]<1700 else 33)} tag={h[4]}")

# Optimize WK -> Star 27 for top 50 unique candidates!
best = (99999, None, None, None)
seen = set(); tested = 0
for h in wk_list:
    wr, wx, wy, wz, tag, pre_pads = h
    key = (tag[0], wr, int(wx//100), int(wy//15), int(wz//25))
    if key in seen: continue
    seen.add(key)
    if tested >= 55: break
    tested += 1
    C.restore_mutable(gen, g, snap0)
    for p in pre_pads: g.step_game(p)
    snap_wk = C.dump_mutable(gen, g)
    for df in (4, 5, 6, 7, 8):
        for dso in (-3500, -2500, -1500, -500, 500, 1500):
            for gpd in (0.0, 55.0, 75.0, 95.0):
                sr, post_pads = finish_wk_to_star(snap_wk, wr, df, dso, gpd, 0)
                if sr is not None and sr < best[0]:
                    best = (sr, (tag, wr, (wx, wy, wz), df, dso, gpd), pre_pads, post_pads)
                    print(f"NEW BEST STAR! +{sr} (save {1880-sr:+d}f vs v023_opt!) wk=+{wr} pos=({wx:.0f},{wy:.0f},{wz:.0f}) df={df} dso={dso} gp={gpd} tag={tag}")

if best[0] < 1880:
    sr, meta, pre_pads, post_pads = best
    print(f"\n=== WINNER: STAR 27 at +{sr} (SAVED {1880-sr}f!) ===")
    C.restore_mutable(gen, g, snap0)
    tail = list(pre_pads) + list(post_pads)
    for p in tail: g.step_game(p)
    for k in range(160):
        if s.level == 26 and s.area == 1 and s.action == 0x0000192b:
            break
        p = GamePad(0, 0, 0)
        tail.append(p); g.step_game(p)
    full = list(v23[:P0 + START_REL]) + tail
    dur = len(full) - P0
    print(f"EXIT: L{s.level}A{s.area} st={s.stars} act={s.action:08x} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x}")
    print(f"TOTAL len={len(full)} dur={dur}f (v023_opt=1997f -> SAVED {1997-dur}f! vs US 1842f: {dur-1842:+d}f)")
    if s.level == 26 and s.area == 1 and s.stars == 27 and s.action == 0x0000192b and dur < 1997:
        out_path = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
        C.save_m64(out_path, hdr22, full)
        print(f"SAVED {out_path}!")
