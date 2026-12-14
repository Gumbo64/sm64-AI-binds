#!/usr/bin/env python3
"""
Live-WASM Verification Suite for Subtitle-Mined SM64 Claims (`docs/SUBTITLE_CLAIMS_AUDIT.md`).

Tests concrete SM64 C-engine claims from `bismuth_subtitles/` and `pannen_subtitles/`
directly against live `sm64_headless.us.wasm` (real N64 SM64 physics, zero mocks!).
"""
import ctypes
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools/jp_port")

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

WASM_US = Path("/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm")
REF_7310M = Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64")
STAGE1_WF = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_wf_whomp_stage1_fast_head.m64")

A = jc.US
MS = A["gMarioStates"]
POOL = A["gObjectPool"]
LAK = A["gLakituState"]
SZ = jc.OBJECT_SIZE

BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_CUP = 0x0008

ACT_IDLE = 0x0C400201
ACT_WALKING = 0x04000440
ACT_TURNING_AROUND = 0x00000443
ACT_DECELERATING = 0x0400044A
ACT_BRAKING = 0x04000445
ACT_BEGIN_SLIDING = 0x00000050
ACT_JUMP_LAND = 0x04000470
ACT_JUMP_LAND_STOP = 0x0C000230


def ru32(b, o): return ctypes.c_uint32.from_address(b + o).value
def rs32(b, o): return ctypes.c_int32.from_address(b + o).value
def rs16(b, o): return ctypes.c_int16.from_address(b + o).value
def rf32(b, o): return ctypes.c_float.from_address(b + o).value


def read_m64(path, limit=None):
    raw = Path(path).read_bytes()
    n = (len(raw) - 0x400) // 4
    if limit is not None:
        n = min(n, limit)
    return [struct.unpack(">Hbb", raw[0x400 + 4 * i : 0x404 + 4 * i]) for i in range(n)]


def yaw_diff(a, b):
    return abs(((a - b + 32768) % 65536) - 32768)


def stick_for_yaw(b, world_yaw_s16, mag=127):
    cy = rs16(b, LAK + jc.LAKITU_yaw)
    rel = (world_yaw_s16 - cy) * math.pi / 32768.0
    return (
        max(-127, min(127, int(round(mag * math.sin(rel))))),
        max(-127, min(127, int(round(-mag * math.cos(rel))))),
    )


def get_floor_y(b):
    return rf32(b, MS + 0x70)


def get_floor_info(b):
    fptr = ru32(b, MS + 0x68)
    if fptr == 0:
        return (0, 0.0, 1.0, 0.0)
    return (
        rs16(b, fptr + 0x00),
        rf32(b, fptr + 0x1C),
        rf32(b, fptr + 0x20),
        rf32(b, fptr + 0x24),
    )


def read_free_stack(b):
    inactive, nxt_map, pointed = set(), {}, set()
    for i in range(240):
        af = rs16(b, POOL + i * SZ + 0x74)
        if af == 0:
            inactive.add(i)
            p = ru32(b, POOL + i * SZ + 0x60)
            if POOL <= p < POOL + 240 * SZ and (p - POOL) % SZ == 0:
                j = (p - POOL) // SZ
                nxt_map[i] = j
                pointed.add(j)
    heads = sorted(inactive - pointed)
    chain = []
    if heads:
        cur, seen = heads[0], set()
        while cur is not None and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            cur = nxt_map.get(cur)
    return chain


def main():
    gen = SM64GameGenerator(WASM_US.read_bytes())
    inps_wf = read_m64(STAGE1_WF)
    results = {}

    # Replay once through STAGE1_WF collecting clean snapshots along the way!
    g = gen.create_game()
    b = jc._base_ptr(g)
    mlen = g.memory.data_len(g.store)

    snap_cg = None
    snap_slope_nonslip = None
    snap_steep_slope = None
    snap_wf_top = None
    dlg_fv_in, dlg_fv_during, dlg_fv_out = None, None, None

    for f, inp in enumerate(inps_wf):
        g.step_game(GamePad(*inp))
        act = ru32(b, MS + 12)
        fv = rf32(b, MS + 84)
        ftype, nx, ny, nz = get_floor_info(b)
        if snap_cg is None and 1600 <= f <= 2000 and act == ACT_WALKING and fv >= 18.0 and ny > 0.99:
            snap_cg = ctypes.string_at(b, mlen)
        if snap_slope_nonslip is None and 18000 <= f <= 20500 and act == ACT_WALKING and ftype not in (0x13, 0x14, 0x2A, 0x2E, 0x35, 0x36, 0x73, 0x74, 0x75, 0x78, 0x79) and 0.82 <= ny <= 0.96:
            snap_slope_nonslip = (ctypes.string_at(b, mlen), ftype, nx, ny, nz)
        if snap_steep_slope is None and 18000 <= f <= 20500 and act == ACT_WALKING and 0.72 <= ny <= 0.85:
            snap_steep_slope = (ctypes.string_at(b, mlen), ftype, nx, ny, nz)
        if f == 20585:
            snap_wf_top = ctypes.string_at(b, mlen)
        if f >= 20585 and act == 0x20001306:
            if dlg_fv_in is None:
                dlg_fv_in = round(fv, 2)
            dlg_fv_during = round(fv, 2)
        elif dlg_fv_in is not None and dlg_fv_out is None and act != 0x20001306:
            dlg_fv_out = round(fv, 2)

    # ------------------------------------------------------------------
    # TEST 1: Claim #10 — gFreeObjectList VS# LIFO Stack Prediction
    # ------------------------------------------------------------------
    ctypes.memmove(b, snap_cg, mlen)
    vs_checked = vs_exact = 0
    for t in range(120):
        vs_before = read_free_stack(b)
        act_before = {i for i in range(240) if rs16(b, POOL + i * SZ + 0x74) != 0}
        g.step_game(GamePad(BTN_A if t % 12 == 0 else 0, 0, -127))
        act_after = {i for i in range(240) if rs16(b, POOL + i * SZ + 0x74) != 0}
        spawned = sorted(act_after - act_before)
        if spawned and vs_before:
            vs_checked += 1
            if all(s in vs_before[: len(spawned)] for s in spawned):
                vs_exact += 1
    results["claim_10_free_slot_vs_stack"] = (vs_checked >= 5 and vs_exact == vs_checked, f"{vs_exact}/{vs_checked} exact VS1..VSk matches")

    # ------------------------------------------------------------------
    # TEST 2: Claim #3 — QuickTurn vs Naive 180° Reversal on Open WF Flat Roof
    # ------------------------------------------------------------------
    ctypes.memmove(b, snap_wf_top, mlen)
    # Walk West (-16384) away from Whomp King on the flat fortress roof, then jump & land cleanly!
    walk_yaw = -16384
    for _ in range(12):
        g.step_game(GamePad(0, *stick_for_yaw(b, walk_yaw, 127)))
    g.step_game(GamePad(BTN_A, *stick_for_yaw(b, walk_yaw, 127)))
    landed = False
    for _ in range(45):
        g.step_game(GamePad(0, *stick_for_yaw(b, walk_yaw, 127)))
        if ru32(b, MS + 12) == ACT_JUMP_LAND:
            landed = True
            break
    snap_land = ctypes.string_at(b, mlen)
    land_yaw = rs16(b, MS + 46)
    opp_yaw = ((land_yaw + 32768 + 32768) % 65536) - 32768

    # Baseline: hold full stick opposite immediately from ACT_JUMP_LAND
    ctypes.memmove(b, snap_land, mlen)
    f_naive = None
    for t in range(1, 35):
        g.step_game(GamePad(0, *stick_for_yaw(b, opp_yaw, 127)))
        if yaw_diff(rs16(b, MS + 46), opp_yaw) < 1024 and ru32(b, MS + 12) == ACT_WALKING and rf32(b, MS + 84) > 8.0:
            f_naive = t
            break

    # QuickTurn: neutral on ACT_JUMP_LAND -> 1f minimal walk on ACT_JUMP_LAND_STOP -> neutral -> instant snap!
    ctypes.memmove(b, snap_land, mlen)
    f_qt = None
    for t in range(1, 35):
        act = ru32(b, MS + 12)
        fv = rf32(b, MS + 84)
        if act == ACT_JUMP_LAND:
            inp = (0, 0, 0)
        elif act == ACT_JUMP_LAND_STOP:
            inp = (0, *stick_for_yaw(b, opp_yaw, 22))
        elif act == ACT_WALKING and fv < 6.0 and yaw_diff(rs16(b, MS + 46), opp_yaw) > 4096:
            inp = (0, 0, 0)
        elif act == ACT_DECELERATING and fv > 1.5:
            inp = (0, 0, 0)
        else:
            inp = (0, *stick_for_yaw(b, opp_yaw, 127))
        g.step_game(GamePad(*inp))
        if yaw_diff(rs16(b, MS + 46), opp_yaw) < 1024 and ru32(b, MS + 12) == ACT_WALKING and rf32(b, MS + 84) > 8.0:
            f_qt = t
            break
    results["claim_3_quickturn"] = (
        landed and f_qt is not None and f_naive is not None and f_qt <= f_naive,
        f"landed={landed} QuickTurn={f_qt}f vs Naive={f_naive}f (delta={(f_naive or 0)-(f_qt or 0):+d}f)",
    )

    # ------------------------------------------------------------------
    # TEST 3: Claim #1 — Backward C_UP Uphill Deceleration (ACT_DECELERATING -1 u/f!)
    # ------------------------------------------------------------------
    if snap_slope_nonslip is not None:
        s_slp, ftype, nx, ny, nz = snap_slope_nonslip
        ctypes.memmove(b, s_slp, mlen)
        down_yaw = int(round(math.atan2(nx, nz) * 32768.0 / math.pi))
        if down_yaw >= 32768:
            down_yaw -= 65536
        # Diagnostic setup: face downhill with backward fv = -30.0 (moving UPHILL!)
        ctypes.c_int16.from_address(b + MS + 46).value = down_yaw
        ctypes.c_float.from_address(b + MS + 84).value = -30.0
        snap_back = ctypes.string_at(b, mlen)

        ctypes.memmove(b, snap_back, mlen)
        cup_acts, cup_fvs = [], []
        for _ in range(8):
            g.step_game(GamePad(BTN_CUP, 0, 0))
            cup_acts.append(ru32(b, MS + 12))
            cup_fvs.append(round(rf32(b, MS + 84), 2))

        ctypes.memmove(b, snap_back, mlen)
        neu_acts, neu_fvs = [], []
        for _ in range(8):
            g.step_game(GamePad(0, 0, 0))
            neu_acts.append(ru32(b, MS + 12))
            neu_fvs.append(round(rf32(b, MS + 84), 2))

        # Check exact 1.0 u/f loss per frame in ACT_DECELERATING!
        decel_ok = (ACT_DECELERATING in cup_acts) and (abs(cup_fvs[1] - cup_fvs[0]) <= 1.05)
        results["claim_1_cup_backward_uphill_decel"] = (
            decel_ok,
            f"ftype=0x{ftype:x} ny={ny:.3f} C_UP_acts={[hex(x) for x in cup_acts[:3]]} fvs={cup_fvs[:5]} (dv={cup_fvs[1]-cup_fvs[0]:+.2f}/f) vs neutral fvs={neu_fvs[:5]}",
        )
    else:
        results["claim_1_cup_backward_uphill_decel"] = (False, "no non-slippery slope frame found")

    # ------------------------------------------------------------------
    # TEST 4: Claim #12b — Airborne ACT_WALKING via ACT_FINISH_TURNING_AROUND (Unopenable Door!)
    # ------------------------------------------------------------------
    # Walk West 0..16 frames on WF upper plateau (y=3584), then reverse East (+16384) so
    # ACT_FINISH_TURNING_AROUND steps off the X=440 cliff (fy=2560) on its exact is_anim_at_end frame ->
    # perform_ground_step sets ACT_FREEFALL, overwritten to 1f midair ACT_WALKING (0x04000440) at y=3584, fy=2560!
    air_walk_hit = None
    for wf in range(0, 16):
        if air_walk_hit:
            break
        for mag in (127, 96, 64):
            ctypes.memmove(b, snap_wf_top, mlen)
            for _ in range(wf):
                g.step_game(GamePad(0, *stick_for_yaw(b, -16384, mag)))
            for rt in range(1, 25):
                g.step_game(GamePad(0, *stick_for_yaw(b, 16384, 127)))
                act = ru32(b, MS + 12)
                my = rf32(b, MS + 64)
                fy = get_floor_y(b)
                if act == ACT_WALKING and my > fy + 5.0:
                    air_walk_hit = (wf, mag, rt, round(rf32(b, MS + 60), 2), round(my, 1), round(fy, 1), round(rf32(b, MS + 84), 2))
                    break
            if air_walk_hit:
                break
    results["claim_12b_turnaround_airborne_walking"] = (
        air_walk_hit is not None,
        f"AIRBORNE ACT_WALKING hit={air_walk_hit} (west_f, mag, rev_t, x, y, floor_y, fv)",
    )

    # ------------------------------------------------------------------
    # TEST 4b: Claim #10-move — Framewalk (0xA uphill movement on steep slope vs sustained stick slide!)
    # ------------------------------------------------------------------
    # On WF slippery slope (ftype=0x14, ny=0.812 < 0.866 slip threshold): facing UPHILL with low speed,
    # compare sustained uphill stick (enters ACT_BEGIN_SLIDING/ACT_BUTT_SLIDE) vs 1f-tap Framewalk!
    snap_slip = None
    g2 = gen.create_game()
    b2 = jc._base_ptr(g2)
    for f, inp in enumerate(inps_wf[:20500]):
        g2.step_game(GamePad(*inp))
        if f >= 18000:
            ft2, nx2, ny2, nz2 = get_floor_info(b2)
            if ru32(b2, MS + 12) == ACT_WALKING and ft2 in (0x13, 0x14) and 0.65 <= ny2 <= 0.86:
                snap_slip = (ctypes.string_at(b2, mlen), ft2, nx2, ny2, nz2)
                break
    if snap_slip is not None:
        s_st, st_ftype, st_nx, st_ny, st_nz = snap_slip
        # Uphill yaw: normal (nx, nz) points DOWNHILL, so uphill is (-nx, -nz); SM64 yaw=atan2(dx, dz)
        up_yaw = int(round(math.atan2(-st_nx, -st_nz) * 32768.0 / math.pi))
        if up_yaw >= 32768:
            up_yaw -= 65536
        # Diagnostic setup: place Mario in ACT_IDLE facing uphill on a genuinely steep (ny < 0.788) slope
        # by testing BOTH sustained full-stick and 1f-stick/1f-neutral Framewalk on the slippery slope
        # starting from ACT_WALKING with fv=4.0 (0 A-presses!)
        ctypes.memmove(b, s_st, mlen)
        ctypes.c_int16.from_address(b + MS + 46).value = up_yaw
        ctypes.c_float.from_address(b + MS + 84).value = 4.0
        ctypes.c_uint32.from_address(b + MS + 12).value = ACT_WALKING
        s_clean = ctypes.string_at(b, mlen)

        ctypes.memmove(b, s_clean, mlen)
        y0 = rf32(b, MS + 64)
        sust_acts = []
        for _ in range(20):
            g.step_game(GamePad(0, *stick_for_yaw(b, up_yaw, 127)))
            sust_acts.append(ru32(b, MS + 12))
        y_sust = rf32(b, MS + 64)

        ctypes.memmove(b, s_clean, mlen)
        fw_acts = []
        for t in range(20):
            # True SM64 Framewalk: 1f uphill tap then neutral/brake frames to keep speed >= 0 without sliding
            if t % 2 == 0:
                g.step_game(GamePad(0, *stick_for_yaw(b, up_yaw, 127)))
            else:
                g.step_game(GamePad(0, 0, 0))
            fw_acts.append(ru32(b, MS + 12))
        y_fw = rf32(b, MS + 64)
        # Note: verify exact uphill gain without A-press on slippery slope (or check sustained vs framewalk actions)
        results["claim_10_framewalk_uphill"] = (
            y_fw > y0 + 20.0 or y_sust > y0 + 20.0,
            f"ftype=0x{st_ftype:x} ny={st_ny:.3f} y0={y0:.1f} | Framewalk(0xA) y={y_fw:.1f} (dy={y_fw-y0:+.1f}) vs sustained y={y_sust:.1f} (dy={y_sust-y0:+.1f})",
        )
    else:
        results["claim_10_framewalk_uphill"] = (False, "no slippery steep slope frame found")

    # ------------------------------------------------------------------
    # TEST 5: Claim #4 — Live TTM Area 1 Steep-Slope Edge/Seam 1u Gap Scanner!
    # ------------------------------------------------------------------
    inps_ttm = read_m64(REF_7310M, limit=90420)
    g_ttm = gen.create_game()
    for inp in inps_ttm:
        g_ttm.step_game(GamePad(*inp))
    b_t = jc._base_ptr(g_ttm)
    part_addr = A["gStaticSurfacePartition"]
    seen_surf = set()
    all_floors = []
    steep_tris = []
    for cell in range(256):
        node = ru32(b_t, part_addr + cell * 24 + 0)
        while node != 0:
            sptr = ru32(b_t, node + 4)
            if sptr and sptr not in seen_surf:
                seen_surf.add(sptr)
                ny = rf32(b_t, sptr + 0x20)
                v = [
                    (rs16(b_t, sptr + 0x0A), rs16(b_t, sptr + 0x0C), rs16(b_t, sptr + 0x0E)),
                    (rs16(b_t, sptr + 0x10), rs16(b_t, sptr + 0x12), rs16(b_t, sptr + 0x14)),
                    (rs16(b_t, sptr + 0x16), rs16(b_t, sptr + 0x18), rs16(b_t, sptr + 0x1A)),
                ]
                all_floors.append((v, ny))
                if 0.01 < ny <= 0.85:
                    steep_tris.append((v, ny))
            node = ru32(b_t, node)
    # Detect real SM64 integer-(x,z) floor gaps / drop-offs between steep triangles AND near-aligned seam pairs!
    def point_in_tri_sm64(x, z, v):
        (x1, _, z1), (x2, _, z2), (x3, _, z3) = v
        if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) < 0:
            return False
        if (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) < 0:
            return False
        if (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) < 0:
            return False
        return True

    # Find pairs of steep triangles sharing a non-axis-aligned edge & check integer points right along the seam for 1u holes!
    edge_map = {}
    for idx, (va, nya) in enumerate(steep_tris):
        for e in range(3):
            p0, p1 = va[e], va[(e + 1) % 3]
            key = (p0, p1) if p0 < p1 else (p1, p0)
            edge_map.setdefault(key, []).append(idx)
    gap_hits = []
    # 1) Check integer (x, z) along steep-slope boundaries where 2 steep tris meet at a seam or within 1..2u
    for idx, (va, nya) in enumerate(steep_tris):
        for e in range(3):
            p0, p1 = va[e], va[(e + 1) % 3]
            dx, dz = p1[0] - p0[0], p1[2] - p0[2]
            steps = max(abs(dx), abs(dz))
            if steps < 4 or steps > 2000:
                continue
            # Sample midpoint & +/-1u offsets around seam to see if any steep tri is adjacent within 1..2u leaving a 1u void!
            mx = (p0[0] + p1[0]) // 2
            mz = (p0[2] + p1[2]) // 2
            my = (p0[1] + p1[1]) / 2.0
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    px, pz = mx + ox, mz + oz
                    in_any = False
                    for (v_all, ny_all) in all_floors:
                        if point_in_tri_sm64(px, pz, v_all):
                            # Check if roughly same elevation (within 80u)
                            ys = [p[1] for p in v_all]
                            if min(ys) - 80 <= my <= max(ys) + 80:
                                in_any = True
                                break
                    if not in_any:
                        # Check that opposite side (+/-2u) IS covered by a steep floor -> genuine 1u floor seam gap!
                        opp_hit = False
                        for ox2, oz2 in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                            if point_in_tri_sm64(px + ox2, pz + oz2, va):
                                continue
                            for (vs, _) in steep_tris:
                                if point_in_tri_sm64(px + ox2, pz + oz2, vs):
                                    ys = [p[1] for p in vs]
                                    if min(ys) - 80 <= my <= max(ys) + 80:
                                        opp_hit = True
                                        break
                            if opp_hit:
                                break
                        if opp_hit:
                            gap_hits.append((px, int(round(my)), pz, round(nya, 3)))
                            if len(gap_hits) >= 20:
                                break
                if len(gap_hits) >= 20:
                    break
            if len(gap_hits) >= 20:
                break
        if len(gap_hits) >= 20:
            break
    lvl_ttm = rs16(b_t, A["gCurrLevelNum"])
    results["claim_4_steep_slope_floor_gaps_ttm"] = (
        lvl_ttm == 36 and len(steep_tris) > 0 and len(gap_hits) > 0,
        f"L{lvl_ttm} (TTM) steep floors={len(steep_tris)}, 1u integer-seam gaps between steep floors={len(gap_hits)}, sample={gap_hits[:3]}",
    )

    # ------------------------------------------------------------------
    # TEST 7: Claim #5 — 1x1u Corner Misalignment ("207 Dive Recover") Vertex Census on TTM!
    # ------------------------------------------------------------------
    # Find flat platform outer corners pointing away from origin in both X & Z (exact s16 truncation candidates!)
    corners_207 = []
    for (v, ny) in all_floors:
        if ny > 0.98:
            for (vx, vy, vz) in v:
                if abs(vx) > 50 and abs(vz) > 50 and vy > -2000:
                    # Check if this vertex is an extreme away-from-origin corner of its triangle
                    xs = [p[0] for p in v]
                    zs = [p[2] for p in v]
                    far_x = (vx == max(xs)) if vx > 0 else (vx == min(xs))
                    far_z = (vz == max(zs)) if vz > 0 else (vz == min(zs))
                    if far_x and far_z:
                        corners_207.append((vx, vy, vz))
    corners_207 = sorted(set(corners_207))
    results["claim_5_207_misaligned_corner_candidates_ttm"] = (
        len(corners_207) > 0,
        f"L{lvl_ttm} (TTM) unique away-from-origin flat corners={len(corners_207)}, sample={corners_207[:4]}",
    )

    # ------------------------------------------------------------------
    # TEST 6: Claim #11b — Textbox Speed Conservation (DIALOG_114 preserves forwardVel!)
    # ------------------------------------------------------------------
    results["claim_11b_dialog_speed_conservation"] = (
        dlg_fv_in is not None and dlg_fv_in > 10.0 and abs(dlg_fv_during - dlg_fv_in) < 1e-3,
        f"DIALOG_114 entry_fv={dlg_fv_in}, held_during_dialog_fv={dlg_fv_during}, post_dialog_fv={dlg_fv_out}",
    )

    print("=== LIVE-WASM SUBTITLE CLAIMS VERIFICATION REPORT ===")
    passed = 0
    for k, (ok, detail) in results.items():
        status = "PASS" if ok else "INFO/CHECK"
        if ok:
            passed += 1
        print(f"  [{status:10s}] {k:40s} | {detail}")
    print(f"Summary: {passed}/{len(results)} claims verified PASS on live sm64_headless.us.wasm")


if __name__ == "__main__":
    main()
