#!/usr/bin/env python3
"""V023 BBH:S1 Surgical Nail for v023_opt_v2.m64!
Targets wk <= +1830 and 18..20f WK->Star Dive -> Star 27 <= +1849 (-31f+ -> dur <= 1,966f!).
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

def run_to_wk(brake_k, turn_yaw, dive_k, roll_yaw, j1_after_roll, dj_yaw, max_k=95):
    """Run up to East Wall-Kick (000008a7 at x>=1500, y>=420) and return (wk_rel, wk_pos, wk_fv, pads)."""
    C.restore_mutable(gen, g, snap0)
    pads = []
    phase = 0
    roll_land_k = None
    for k in range(max_k):
        x, y, z = s.pos
        act = s.action
        vy = s.vel[1]
        cy = cam_yaw(g)
        btn = 0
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
            if act == 0x00880456:
                btn = A_BTN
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
                btn = 0
            elif act in (0x04000470, 0x04000471, 0x04000440):
                btn = A_BTN
            elif act in (0x03000881, 0x01000882):
                btn = A_BTN if vy > 0 else 0
            elif act == 0x000008a7 and x >= 1500.0 and y >= 420.0:
                return START_REL + k, s.pos, s.fvel, pads
        p = GamePad(btn, sx, sy)
        pads.append(p)
        g.step_game(p)
    return None, None, 0.0, pads

def finish_wk_to_star(snap_wk, wk_rel, dive_frame, wk_steer_yaw, dive_steer_yaw, gp_mode, verbose=False):
    """From exact ACT_AIR_HIT_WALL (000008a7), press A -> WK -> Dive at dive_frame -> Star 27!"""
    C.restore_mutable(gen, g, snap_wk)
    pads = []
    dived = False
    for k in range(36):
        if s.stars >= 27:
            return wk_rel + k, pads
        x, y, z = s.pos
        act = s.action
        cy = cam_yaw(g)
        btn = 0
        if k == 0:
            sx, sy = stick_for_yaw(wk_steer_yaw, cy)
            btn = A_BTN
        elif act == 0x03000886:  # WK AIR
            ty = yaw_to(x, z, 1038.0, 263.0) if dive_steer_yaw is None else dive_steer_yaw
            sx, sy = stick_for_yaw(wk_steer_yaw if k < dive_frame else ty, cy)
            if k == dive_frame:
                btn = A_BTN | B_BTN
                dived = True
            else:
                btn = A_BTN
        elif act == 0x00880456:  # DIVE_SLIDE -> immediate rollout!
            ty = yaw_to(x, z, 1038.0, 263.0)
            sx, sy = stick_for_yaw(ty, cy)
            btn = A_BTN
        elif act in (0x0188088a, 0x0100088c, 0x03000880, 0x0100088c):
            ty = yaw_to(x, z, 1038.0, 263.0)
            sx, sy = stick_for_yaw(ty, cy)
            dxz = math.hypot(x - 1038.0, z - 263.0)
            if gp_mode == 1 and dxz < 65.0 and y > 875.0:
                btn = Z_BTN
            elif gp_mode == 2 and dxz < 90.0 and y > 875.0:
                btn = Z_BTN
            elif gp_mode == 3 and dxz < 45.0 and y > 875.0:
                btn = Z_BTN
        elif act == 0x008008a9:
            sx, sy = 0, 0
            btn = 0
        else:
            ty = yaw_to(x, z, 1038.0, 263.0)
            sx, sy = stick_for_yaw(ty, cy)
            if act in (0x04000440, 0x04000470, 0x04000471) and y > 750:
                btn = A_BTN
        p = GamePad(btn, sx, sy)
        pads.append(p)
        g.step_game(p)
        if verbose:
            print(f"  +{wk_rel+k:4d} pos=({x:6.1f},{y:5.1f},{z:6.1f}) fv={s.fvel:4.1f} vy={s.vel[1]:5.1f} act={act:08x} fy={s.yaw:6d} btn={btn:04x}")
    return None, pads

# Stage 1: Find the EARLIEST East Wall-Kick (x=1588, y>=440, z in 350..650)!
print("--- Stage 1: Finding earliest East WK (y>=440, z in 350..700) ---")
wk_hits = []
for bk in (6, 7, 8, 9):
    for ty in (-32000, -30500, -29000, 32000, 30500):
        for dk in (14, 15, 16, 17, 18, 19, 20, 22):
            for ry in (21603, 25000, 29000):
                for j1a in (0, 1, 2, 3, 4, 6):
                    for djy in (18500, 19500, 20500, 21603, 22500):
                        wr, wpos, wfv, pads = run_to_wk(bk, ty, dk, ry, j1a, djy, max_k=75)
                        if wr is not None and wpos[1] >= 440.0 and 280.0 <= wpos[2] <= 750.0:
                            wk_hits.append((wr, -wpos[1], abs(wpos[2]-470.0), (bk, ty, dk, ry, j1a, djy), wpos, wfv, pads))

wk_hits.sort(key=lambda t: (t[0], t[2]))
print(f"Found {len(wk_hits)} valid East WK hits! Top 12:")
for h in wk_hits[:12]:
    print(f"  wk=+{h[0]} pos=({h[4][0]:.1f},{h[4][1]:.1f},{h[4][2]:.1f}) fv={h[5]:.1f} cfg={h[3]}")

# Stage 2: Optimize WK -> Star 27 for the top 25 earliest WK hits!
best_star = (99999, None, None, None)
seen_wk = set()
tested = 0
for h in wk_hits:
    wr, _, _, cfg, wpos, wfv, pre_pads = h
    key = (wr, round(wpos[1], 0), round(wpos[2], 0))
    if key in seen_wk: continue
    seen_wk.add(key)
    if tested >= 35: break
    tested += 1
    # Replay to exact WK frame and snapshot
    C.restore_mutable(gen, g, snap0)
    for p in pre_pads: g.step_game(p)
    snap_wk = C.dump_mutable(gen, g)
    for df in (5, 6, 7, 8, 9, 10):
        for wsy in (-16384, -19000, -21603, -24000, -26000):
            for gpm in (0, 1, 2, 3):
                sr, post_pads = finish_wk_to_star(snap_wk, wr, df, wsy, None, gpm)
                if sr is not None and sr < best_star[0]:
                    best_star = (sr, (cfg, wr, wpos, df, wsy, gpm), pre_pads, post_pads)
                    print(f"NEW BEST STAR! +{sr} (save {1880-sr:+d}f vs v023_opt!) wk=+{wr} y={wpos[1]:.1f} z={wpos[2]:.1f} df={df} wsy={wsy} gp={gpm} cfg={cfg}")

if best_star[0] < 1880:
    sr, meta, pre_pads, post_pads = best_star
    print(f"\n=== WINNER: STAR 27 at +{sr} (saved {1880-sr}f!) ===")
    # Trace the winning WK->Star
    C.restore_mutable(gen, g, snap0)
    for p in pre_pads: g.step_game(p)
    snap_wk = C.dump_mutable(gen, g)
    finish_wk_to_star(snap_wk, meta[1], meta[3], meta[4], None, meta[5], verbose=True)

    # Now append Save-Menu + L26A1 act=0x1926 exit!
    C.restore_mutable(gen, g, snap0)
    tail = list(pre_pads) + list(post_pads)
    for p in tail: g.step_game(p)
    for k in range(200):
        if s.level == 26 and s.area == 1 and s.action == 0x1926:
            break
        p = GamePad(A_BTN if (k % 2 == 0) else 0, 0, 0)
        tail.append(p); g.step_game(p)
    full = list(v23[:P0 + START_REL]) + tail
    dur = len(full) - P0
    print(f"EXIT: L{s.level}A{s.area} st={s.stars} act={s.action:08x} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x}")
    print(f"TOTAL len={len(full)} dur={dur}f (v023_opt=1997f -> SAVED {1997-dur}f! vs US 1842f: {dur-1842:+d}f)")
    if s.level == 26 and s.area == 1 and s.stars == 27 and dur < 1997:
        out_path = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
        C.save_m64(out_path, hdr22, full)
        print(f"SAVED {out_path}!")
else:
    print("No star < 1880 found; check WK hits above.")
