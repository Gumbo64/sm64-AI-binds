#!/usr/bin/env python3
"""V023 BBH:S1 Outer East Wall (x=1998) Fast Climb Optimizer!
Tests 3 fast paths from +1763 to x=1998 (or x=1588) Wall-Kick -> Direct Dive -> Star 27 -> L26A1:
  Path A: Air-brake -> Turn -> Direct Jump1 -> Double Jump -> x=1998 WK (no Jump-Kick!)
  Path B: Air-brake -> Turn -> Long Jump (+26000..+30000) -> Sideflip/Backflip/Jump -> x=1998 WK!
  Path C: Air-brake -> Jump+Kick -> Jump1 -> Double Jump -> x=1998 WK (generalizes +1868 winner!)
Saves runs/old_star_opt/scout-1/v023_opt_v2.m64 when verified faster than v023_opt.m64 (1,997f)!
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

def finish_wk_to_star(snap_wk, wk_rel, dive_frame, wk_steer, dive_steer_offset, gp_dist, rollout_delay=0, verbose=False):
    C.restore_mutable(gen, g, snap_wk)
    pads = []
    slide_k = 0
    for k in range(42):
        if s.stars >= 27:
            return wk_rel + k, pads
        x, y, z = s.pos
        act = s.action
        cy = cam_yaw(g)
        btn = 0
        ty_star = yaw_to(x, z, 1038.0, 263.0)
        if k == 0:
            sx, sy = stick_for_yaw(wk_steer if wk_steer is not None else ty_star, cy)
            btn = A_BTN
        elif act == 0x03000886:  # WK AIR
            ty = (ty_star + dive_steer_offset) & 0xFFFF
            sx, sy = stick_for_yaw((wk_steer if wk_steer is not None else ty_star) if k < dive_frame else ty, cy)
            btn = (A_BTN | B_BTN) if k == dive_frame else A_BTN
        elif act == 0x00880456:  # DIVE_SLIDE
            sx, sy = stick_for_yaw(ty_star, cy)
            btn = A_BTN if slide_k >= rollout_delay else 0
            slide_k += 1
        elif act in (0x0188088a, 0x0100088c):
            sx, sy = stick_for_yaw(ty_star, cy)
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
        pads.append(p)
        g.step_game(p)
        if verbose:
            print(f"  +{wk_rel+k:4d} pos=({x:6.1f},{y:5.1f},{z:6.1f}) fv={s.fvel:4.1f} vy={s.vel[1]:5.1f} act={act:08x} fy={s.yaw:6d} btn={btn:04x}")
    return None, pads

wk_candidates = []  # (wk_rel, -y, z, tag, wpos, pre_pads)

# --- Path A: Direct Air-brake -> Turn -> Jump1 -> Double Jump (or Triple Jump!) -> x=1998 (or x=1588) WK ---
print("Scanning Path A (Direct Jump1 -> DJ / TJ -> WK)...")
for bk in (6, 7, 8):
    for j1_k in range(14, 34, 2):
        for j1_ha in (0, 2, 4, 8):
            for yaw1 in (21000, 22500, 24000, 25500, 27000, 28500):
                C.restore_mutable(gen, g, snap0)
                pads = []
                j_count = 0
                air_f = 0
                for k in range(78):
                    x, y, z = s.pos; act = s.action; vy = s.vel[1]; cy = cam_yaw(g); btn = 0
                    if k < bk:
                        sx, sy = stick_for_yaw(6694, cy)
                    else:
                        sx, sy = stick_for_yaw(yaw1, cy)
                        if act == 0x000008a7 and y >= 430.0 and x >= 1500.0:
                            wk_candidates.append((START_REL + k, -y, z, ('A', bk, j1_k, j1_ha, yaw1), s.pos, list(pads)))
                            break
                        if j_count == 0:
                            if k >= j1_k and act in (0x04000440, 0x04000470, 0x04000471):
                                btn = A_BTN
                            elif act in (0x03000880, 0x03000881):
                                j_count = 1; air_f = 1
                                btn = A_BTN if air_f < j1_ha else 0
                        elif j_count == 1:
                            if act == 0x03000880:
                                air_f += 1
                                btn = A_BTN if air_f < j1_ha else 0
                            elif act in (0x04000470, 0x04000471, 0x04000440):
                                btn = A_BTN
                            elif act == 0x03000881:
                                j_count = 2
                                btn = A_BTN if vy > 0 else 0
                        elif j_count >= 2:
                            if act in (0x03000881, 0x01000882):
                                btn = A_BTN if vy > 0 else 0
                            elif act in (0x04000470, 0x04000471, 0x04000472, 0x04000440):
                                btn = A_BTN
                    p = GamePad(btn, sx, sy)
                    pads.append(p); g.step_game(p)

# --- Path B: Long Jump (+24000..+30000) -> Sideflip / Backflip / Jump1 -> x=1998 WK! ---
print("Scanning Path B (Long Jump -> Sideflip/Backflip/DJ -> x=1998 WK)...")
for bk in (7, 8):
    for lj_y in (23500, 24500, 25500, 26500, 27500, 28500):
        for lj_ha in (False, True):
            for mode in ('sf', 'bf', 'dj'):
                for wait_land in (0, 2, 4, 6):
                    C.restore_mutable(gen, g, snap0)
                    pads = []
                    st = 0; lk = None
                    for k in range(78):
                        x, y, z = s.pos; act = s.action; vy = s.vel[1]; fy = s.yaw; cy = cam_yaw(g); btn = 0
                        if k < bk:
                            sx, sy = stick_for_yaw(6694, cy)
                        elif st == 0:
                            sx, sy = stick_for_yaw(lj_y, cy)
                            if act == 0x04000440 and abs(yaw_diff(fy, lj_y)) < 2500 and s.fvel >= 11.5:
                                btn = Z_BTN
                            elif act == 0x04808459:
                                btn = Z_BTN | A_BTN
                            elif act == 0x03000888:
                                st = 1
                                btn = A_BTN if (lj_ha and vy > 0) else 0
                        elif st == 1:
                            sx, sy = stick_for_yaw(lj_y, cy)
                            if act == 0x03000888:
                                btn = A_BTN if (lj_ha and vy > 0) else 0
                            else:
                                st = 2; lk = k
                        if st >= 2:
                            if act == 0x000008a7 and y >= 430.0 and x >= 1500.0:
                                wk_candidates.append((START_REL + k, -y, z, ('B', bk, lj_y, lj_ha, mode, wait_land), s.pos, list(pads)))
                                break
                            if mode == 'sf':
                                # Turn opposite to lj_y to trigger ACT_TURNING_AROUND -> Sideflip toward +X (16384)!
                                if st == 2:
                                    if k < lk + wait_land:
                                        sx, sy = stick_for_yaw(lj_y, cy)
                                    else:
                                        opp = (lj_y + 32768) & 0xFFFF
                                        sx, sy = stick_for_yaw(opp, cy)
                                        if act in (0x04000443, 0x04000444):  # TURNING_AROUND
                                            btn = A_BTN; st = 3
                                        elif act == 0x01000887:
                                            st = 3; btn = A_BTN
                                else:
                                    sx, sy = stick_for_yaw(20000, cy)
                                    btn = A_BTN if vy > 0 else 0
                            elif mode == 'bf':
                                # Crouch + Backflip toward x=1998!
                                sx, sy = stick_for_yaw(20000, cy)
                                if k < lk + wait_land:
                                    btn = 0
                                elif act in (0x04000440, 0x00000479):
                                    btn = Z_BTN
                                elif act in (0x04808459, 0x0c008220):
                                    btn = Z_BTN | A_BTN
                                else:
                                    btn = A_BTN if vy > 0 else 0
                            else:  # 'dj': Jump1 (short) -> DJ toward x=1998
                                sx, sy = stick_for_yaw(22000, cy)
                                if k < lk + wait_land:
                                    btn = 0
                                elif act in (0x00000479, 0x04000440, 0x04000470, 0x04000471):
                                    btn = A_BTN
                                elif act == 0x03000880:
                                    btn = 0
                                elif act in (0x03000881, 0x01000882):
                                    btn = A_BTN if vy > 0 else 0
                        p = GamePad(btn, sx, sy)
                        pads.append(p); g.step_game(p)

# --- Path C: Generalized Jump+Kick -> Jump1 -> DJ -> x=1998 WK (already proved +1868!) ---
print("Scanning Path C (Jump+Kick -> J1 -> DJ -> x=1998 WK)...")
for bk in (7, 8):
    for dk in (16, 18, 20):
        for ry in (21603, 25000, 28000):
            for j1a in (0, 2, 4):
                for djy in (19500, 21500, 23500, 25500):
                    C.restore_mutable(gen, g, snap0)
                    pads = []
                    phase = 0; rlk = None
                    for k in range(78):
                        x, y, z = s.pos; act = s.action; vy = s.vel[1]; cy = cam_yaw(g); btn = 0
                        if phase == 0:
                            sx, sy = stick_for_yaw(6694, cy)
                            if k >= bk: phase = 1
                        if phase == 1:
                            sx, sy = stick_for_yaw(-31500, cy)
                            if k == dk: btn = A_BTN
                            elif k == dk + 1: btn = B_BTN; phase = 2
                            elif act == 0x0188088a: phase = 2
                        elif phase == 2:
                            sx, sy = stick_for_yaw(ry, cy)
                            if act in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x0c400201) and k > dk + 5:
                                rlk = k; phase = 3
                        if phase == 3:
                            sx, sy = stick_for_yaw(djy, cy)
                            if k >= rlk + j1a:
                                if act in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x0c400201): btn = A_BTN
                                elif act in (0x03000880, 0x03000881): phase = 4
                        if phase == 4:
                            sx, sy = stick_for_yaw(djy, cy)
                            if act == 0x000008a7 and y >= 430.0 and x >= 1500.0:
                                wk_candidates.append((START_REL + k, -y, z, ('C', bk, dk, ry, j1a, djy), s.pos, list(pads)))
                                break
                            if act == 0x03000880: btn = 0
                            elif act in (0x04000470, 0x04000471, 0x04000440): btn = A_BTN
                            elif act in (0x03000881, 0x01000882): btn = A_BTN if vy > 0 else 0
                        p = GamePad(btn, sx, sy)
                        pads.append(p); g.step_game(p)

# Sort WK candidates by (wk_rel + z_penalty), print top 15
wk_candidates.sort(key=lambda t: (t[0] + max(0.0, (t[2] - 850.0) / 40.0), t[1]))
print(f"Total WK hits: {len(wk_candidates)}! Top 15:")
for h in wk_candidates[:15]:
    print(f"  wk=+{h[0]} pos=({h[4][0]:6.1f},{h[4][1]:5.1f},{h[4][2]:6.1f}) tag={h[3]}")

# Stage 2: Optimize WK -> Star 27 across top 50 diverse WK hits!
best_star = (99999, None, None, None)
seen = set()
tested = 0
for h in wk_candidates:
    wr, _, z, tag, wpos, pre_pads = h
    key = (tag[0], wr, int(wpos[1]//15), int(wpos[2]//40))
    if key in seen: continue
    seen.add(key)
    if tested >= 60: break
    tested += 1
    C.restore_mutable(gen, g, snap0)
    for p in pre_pads: g.step_game(p)
    snap_wk = C.dump_mutable(gen, g)
    for df in (5, 6, 7, 8, 9, 10):
        for dso in (-2500, -1000, 0, 1000, 2500):
            for gpd in (0.0, 55.0, 80.0):
                sr, post_pads = finish_wk_to_star(snap_wk, wr, df, None, dso, gpd, 0)
                if sr is not None and sr < best_star[0]:
                    best_star = (sr, (tag, wr, wpos, df, dso, gpd), pre_pads, post_pads)
                    print(f"NEW BEST STAR! +{sr} (save {1880-sr:+d}f vs v023_opt!) wk=+{wr} pos=({wpos[0]:.0f},{wpos[1]:.0f},{wpos[2]:.0f}) df={df} dso={dso} gp={gpd} tag={tag}")

if best_star[0] < 1880:
    sr, meta, pre_pads, post_pads = best_star
    print(f"\n=== WINNER: STAR 27 at +{sr} (SAVED {1880-sr}f!) ===")
    C.restore_mutable(gen, g, snap0)
    for p in pre_pads: g.step_game(p)
    snap_wk = C.dump_mutable(gen, g)
    finish_wk_to_star(snap_wk, meta[1], meta[3], None, meta[4], meta[5], 0, verbose=True)

    # Append Save-Menu + L26A1 act=0x1926 exit!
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
