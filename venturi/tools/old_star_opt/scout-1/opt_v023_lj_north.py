#!/usr/bin/env python3
"""V023 BBH:S1 Post-Cutscene North Long-Jump -> Stair DJ -> East WK -> Star 27 -> L26A1!
Fixes the bug where Z was pressed while Mario was still facing SE (fy=13243).
Now snaps fy North (either via air-brake+idle snap or aligned check), Long-Jumps North at 48 u/f
straight to the stairs (777..976, 0..106, 775..890), then executes the exact 49f Stair-DJ->EastWK->Dive->Star!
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

def run_north_lj(brake_k, stop_k, lj_yaw, lj_trig_fv, lj_hold_a, j1_z_thresh, dj_yaw, dive_y, gp_dist, verbose=False):
    """
    Phase 0 (k < brake_k): air-brake by holding +6694 (SSW) so fv -> ~0 on landing.
    Phase 0b (brake_k <= k < brake_k + stop_k): neutral stick (0,0) to snap fv -> 0 cleanly!
    Phase 1: run toward lj_yaw; once aligned (|yd| < 2500) AND fv >= lj_trig_fv -> Z (crouch slide) -> Z+A (Long Jump at 48 u/f!)
    Phase 2: Long Jump flight north toward stairs; upon landing (or if z <= j1_z_thresh) -> Phase 3.
    Phase 3: Turn toward dj_yaw (NE ~21603) and Jump1 onto stairs (short hop) -> Phase 4.
    Phase 4: Land on stairs -> immediately Double Jump (hold A) toward East Wall (x=1588, y>=410)!
    Phase 5: East Wall-Kick (A on 000008a7) -> Dive (A+B at y >= dive_y) -> Rollout -> GP -> Star 27!
    """
    C.restore_mutable(gen, g, snap0)
    pads = []
    phase = 0
    dived = False
    star_rel = None
    wk_rel = None
    best_wk_y = 0.0
    min_d = 9999.0
    lj_launched = False

    for k in range(118):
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
        sx, sy = 0, 0
        d_star = math.sqrt((x - 1038.0)**2 + (y - 898.0)**2 + (z - 263.0)**2)
        if d_star < min_d:
            min_d = d_star

        if phase == 0:
            if k < brake_k:
                sx, sy = stick_for_yaw(6694, cy)
            elif k < brake_k + stop_k:
                sx, sy = 0, 0
            else:
                phase = 1
        if phase == 1:
            sx, sy = stick_for_yaw(lj_yaw, cy)
            aligned = abs(yaw_diff(fy, lj_yaw)) < 2500
            if act == 0x04000440 and aligned and fv >= lj_trig_fv:
                btn = Z_BTN
            elif act == 0x04808459:  # CROUCH_SLIDE
                btn = Z_BTN | A_BTN
            elif act == 0x03000888:  # LONG_JUMP!
                lj_launched = True
                phase = 2
        if phase == 2:
            if act == 0x03000888:
                # Aim slightly toward dj_yaw near end? Keep lj_yaw for max north speed
                sx, sy = stick_for_yaw(lj_yaw, cy)
                btn = A_BTN if (lj_hold_a and vy > 0) else 0
            else:
                # Landed from LJ!
                phase = 3
        if phase == 3:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if z > j1_z_thresh and act == 0x04000440:
                # Keep running north-east until close enough to stairs
                sx, sy = stick_for_yaw(lj_yaw if z > j1_z_thresh + 100 else dj_yaw, cy)
            else:
                # Jump1 onto stairs once turned enough toward dj_yaw
                if act in (0x00000479, 0x04000440, 0x04000470, 0x04000471, 0x0c400201):
                    if abs(yaw_diff(fy, dj_yaw)) < 5000:
                        btn = A_BTN
                elif act in (0x03000880, 0x03000881):
                    phase = 4
        if phase == 4:
            sx, sy = stick_for_yaw(dj_yaw, cy)
            if act == 0x03000880:
                # Short hop onto stairs (release A so we land quickly on y=106!)
                btn = 0
            elif act in (0x04000470, 0x04000471, 0x04000440):
                # Landed on stairs -> Double Jump!
                btn = A_BTN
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
            elif act == 0x03000886:  # WK AIR
                if y >= dive_y and not dived:
                    btn = A_BTN | B_BTN
                    dived = True
                else:
                    btn = A_BTN
            elif act == 0x00880456:  # DIVE_SLIDE -> rollout!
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
        if verbose and (k % 2 == 0 or act in (0x04808459, 0x03000888, 0x00000479, 0x000008a7, 0x03000886) or phase >= 4):
            print(f"  +{START_REL+k:4d} p={phase} pos=({x:6.1f},{y:5.1f},{z:6.1f}) fv={fv:5.1f} vy={vy:5.1f} act={act:08x} fy={fy:6d} btn={btn:04x}")
    return star_rel, wk_rel, best_wk_y, min_d, lj_launched, pads

# Quick diagnostic!
sr, wr, wy, md, ljl, _ = run_north_lj(8, 2, -31000, 12.5, False, 920.0, 21603, 845, 70.0, verbose=True)
print(f"Diag: star={sr} lj={ljl} wk={wr} wk_y={wy:.1f} min_d={md:.1f}")

# Grid sweep!
best = (99999, None, None)
for bk, sk in ((7, 0), (8, 0), (8, 2), (8, 4), (9, 0), (9, 2), (0, 0)):
    for lj_y in (-32000, -30500, -29000, 32000, 30500):
        for trig in (11.5, 13.0, 15.0):
            for lj_ha in (False, True):
                for j1z in (850.0, 950.0, 1100.0):
                    for djy in (19500, 21000, 22000, 23200):
                        sr, wr, wy, md, ljl, pads = run_north_lj(bk, sk, lj_y, trig, lj_ha, j1z, djy, 845, 70.0)
                        if sr is not None or (wy >= 420 and wr is not None and wr < 1860):
                            for dy in (820, 840, 855, 875):
                                for gpd in (55.0, 75.0, 100.0):
                                    sr2, wr2, wy2, md2, ljl2, pads2 = run_north_lj(bk, sk, lj_y, trig, lj_ha, j1z, djy, dy, gpd)
                                    sc = sr2 if sr2 is not None else (90000 + md2)
                                    if sc < best[0]:
                                        best = (sc, (bk, sk, lj_y, trig, lj_ha, j1z, djy, dy, gpd, sr2, wr2, wy2, md2), pads2)
                                        if sr2 is not None:
                                            print(f"STAR! +{sr2} (save {1880-sr2:+d}f) wk=+{wr2} y={wy2:.1f} cfg=({bk},{sk},{lj_y},{trig},{lj_ha},{j1z},{djy},{dy},{gpd})")
                        else:
                            sc = 90000 + md
                            if sc < best[0]:
                                best = (sc, (bk, sk, lj_y, trig, lj_ha, j1z, djy, 845, 70.0, sr, wr, wy, md), pads)

print("FINAL BEST:", best[1])
if best[1] and best[1][9] is not None and best[1][9] < 1880:
    print(f"NEW RECORD STAR AT +{best[1][9]} (SAVED {1880 - best[1][9]} FRAMES)!")
    # Finish exit to L26A1 act=0x1926!
    C.restore_mutable(gen, g, snap0)
    tail = list(best[2])
    for p in tail:
        g.step_game(p)
    # Alternate A to clear Save Menu and exit to L26A1 act=0x1926!
    for k in range(200):
        if s.level == 26 and s.area == 1 and s.action == 0x1926:
            break
        p = GamePad(A_BTN if (k % 2 == 0) else 0, 0, 0)
        tail.append(p)
        g.step_game(p)
    print(f"EXIT: L{s.level}A{s.area} st={s.stars} act={s.action:08x} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x}")
    full = list(v23[:P0 + START_REL]) + tail
    dur = len(full) - P0
    print(f"TOTAL len={len(full)} dur={dur}f (v023_opt was 1997f -> saved {1997 - dur}f!)")
    if s.level == 26 and s.area == 1 and s.stars == 27 and dur < 1997:
        out_path = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
        C.save_m64(out_path, hdr22, full)
        print(f"SAVED {out_path}!")
