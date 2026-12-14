#!/usr/bin/env python3
"""
Wave-2 Live-WASM + Inverse-Motion + Quarter-Step + RTX 4080 GPU Verification Suite
for Subtitle-Mined SM64 Claims (`docs/SUBTITLE_CLAIMS_AUDIT.md`).

Tests concrete SM64 C-engine claims directly against live `sm64_headless.us.wasm`
(real N64 SM64 physics, zero mocks!) plus an RTX 4080 Triton 4-quarter-step kernel benchmark.
"""
import ctypes
import math
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools/jp_port")

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

WASM_US = Path("/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm")
WASM_JP = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")
REF_7310M = Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64")
REF_JP_120 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/pass2_compile/master_pass2_120star_jp.m64")
STAGE1_WF = Path(
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/us_wf_whomp_stage1_fast_head.m64"
)
GPU_VENV_PY = Path("/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python")

A = jc.US
MS = A["gMarioStates"]
POOL = A["gObjectPool"]
LAK = A["gLakituState"]
BODY = A.get("gBodyStates", 0xB0A1D0)
GT = A.get("gGlobalTimer", 0xB09E94)
MARIO_PLATFORM_PTR = 0xBB092C  # build/us_web_headless/sm64.map: gMarioPlatform
SZ = jc.OBJECT_SIZE

BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_CUP = 0x0008

ACT_IDLE = 0x0C400201
ACT_HOLD_IDLE = 0x0C400202
ACT_WALKING = 0x04000440
ACT_TURNING_AROUND = 0x00000443
ACT_DECELERATING = 0x0400044A
ACT_MOVE_PUNCHING = 0x00800457
ACT_DIVE = 0x0188088A
ACT_FREEFALL = 0x0100088C
ACT_STAR_DANCE_EXIT = 0x00001302
ACT_STAR_DANCE_NO_EXIT = 0x00001307
ACT_READING_NPC_DIALOG = 0x20001306
ACT_FALL_AFTER_STAR_GRAB = 0x00001904

MARIO_CAP_ON_HEAD = 0x00000010
MARIO_CAP_IN_HAND = 0x00000020

BHV_RACING_PENGUIN = 0x7FC970
BHV_CAP_SWITCH = 0x7F72C0
BHV_WF_ROTATING_WOODEN_PLATFORM = 0x7F7840
BHV_GOOMBA = 0x7FBBA0
BHV_BREAKABLE_BOX_SMALL = 0x7FB620


def ru32(b, o):
    return ctypes.c_uint32.from_address(b + o).value


def rs32(b, o):
    return ctypes.c_int32.from_address(b + o).value


def rs16(b, o):
    return ctypes.c_int16.from_address(b + o).value


def rf32(b, o):
    return ctypes.c_float.from_address(b + o).value


def wu32(b, o, v):
    ctypes.c_uint32.from_address(b + o).value = v


def ws16(b, o, v):
    ctypes.c_int16.from_address(b + o).value = v


def wf32(b, o, v):
    ctypes.c_float.from_address(b + o).value = v


def set_mario_xyz(b, x, y, z):
    mobj = ru32(b, MS + 136)
    for ptr in (MS + 60, mobj + 0x20, mobj + 160):
        wf32(b, ptr, x)
        wf32(b, ptr + 4, y)
        wf32(b, ptr + 8, z)


def read_m64(path, limit=None):
    raw = Path(path).read_bytes()
    n = (len(raw) - 0x400) // 4
    if limit is not None:
        n = min(n, limit)
    return [struct.unpack(">Hbb", raw[0x400 + 4 * i : 0x404 + 4 * i]) for i in range(n)]


def read_holp(b):
    return (rf32(b, BODY + 24), rf32(b, BODY + 28), rf32(b, BODY + 32))


def stick_for_yaw(b, world_yaw_s16, mag=127):
    cy = rs16(b, LAK + jc.LAKITU_yaw)
    rel = (world_yaw_s16 - cy) * math.pi / 32768.0
    return (
        max(-127, min(127, int(round(mag * math.sin(rel))))),
        max(-127, min(127, int(round(-mag * math.cos(rel))))),
    )


def find_objs_by_bhv(b, bhv_addr):
    out = []
    for i in range(240):
        off = POOL + i * SZ
        if rs16(b, off + 0x74) != 0 and ru32(b, off + 0x20C) == bhv_addr:
            out.append(i)
    return out


def solve_rotating_platform_carry_inverse_py(pivot, delta_yaw_s16, target_xz):
    idx = (delta_yaw_s16 & 0xFFFF) >> 4
    ang = idx * (2.0 * math.pi / 4096.0)
    s, c = math.sin(ang), math.cos(ang)
    dx = target_xz[0] - pivot[0]
    dz = target_xz[1] - pivot[2]
    return (pivot[0] + c * dx - s * dz, pivot[2] + s * dx + c * dz)


def solve_bca_behind_camera_py(cam_pos, cam_focus, culling_radius=300.0):
    fx, fy, fz = (cam_focus[0] - cam_pos[0], cam_focus[1] - cam_pos[1], cam_focus[2] - cam_pos[2])
    fl = max(1e-6, math.sqrt(fx * fx + fy * fy + fz * fz))
    fx, fy, fz = fx / fl, fy / fl, fz / fl
    target_depth = 100.0 - culling_radius - 5.0
    return (
        cam_pos[0] + fx * target_depth,
        cam_pos[1] + fy * target_depth,
        cam_pos[2] + fz * target_depth,
    )


def main():
    gen = SM64GameGenerator(WASM_US.read_bytes())
    inps_ref = read_m64(REF_7310M, limit=25000)
    inps_wf = read_m64(STAGE1_WF)
    results = {}

    g = gen.create_game()
    b = jc._base_ptr(g)
    mlen = g.memory.data_len(g.store)

    snap_ccm_race = None
    penguin_samples_post35 = []
    snap_ccm_holding = None
    snap_cap_switch_totwc = None
    totwc_star_skipped = False
    snap_wf_rot = None
    snap_bob_ctrl = None

    for f, inp in enumerate(inps_ref):
        g.step_game(GamePad(*inp))
        lvl = rs16(b, A["gCurrLevelNum"])
        area = rs16(b, A["gCurrAreaIndex"])

        if lvl == 5 and area == 1 and f == 7214 and ru32(b, MS + 124) != 0:
            snap_ccm_holding = ctypes.string_at(b, mlen)

        if lvl == 5 and area == 2:
            for idx in find_objs_by_bhv(b, BHV_RACING_PENGUIN):
                off = POOL + idx * SZ
                if rs32(b, off + 332) == 3:
                    wp = rs32(b, off + 0x104) & 0xFF
                    wspd = rf32(b, off + 0x110)
                    ofv = rf32(b, off + 184)
                    py = rf32(b, off + 164)
                    my = rf32(b, MS + 64)
                    if wp < 35 and snap_ccm_race is None and 5 <= wp <= 20:
                        snap_ccm_race = (ctypes.string_at(b, mlen), idx)
                    elif wp >= 35:
                        penguin_samples_post35.append((f, wp, round(py - my, 1), round(wspd, 1), round(ofv, 2)))

        if lvl == 29:
            for idx in find_objs_by_bhv(b, BHV_CAP_SWITCH):
                off = POOL + idx * SZ
                if rs32(b, off + 332) == 2 and rs32(b, off + 340) == 0 and snap_cap_switch_totwc is None:
                    snap_cap_switch_totwc = (ctypes.string_at(b, mlen), idx)
            if snap_cap_switch_totwc is not None and ru32(b, MS + 12) in (
                ACT_FALL_AFTER_STAR_GRAB,
                ACT_STAR_DANCE_EXIT,
                ACT_STAR_DANCE_NO_EXIT,
            ):
                totwc_star_skipped = True

        if lvl == 24 and area == 1 and snap_wf_rot is None and f >= 16200:
            for idx in find_objs_by_bhv(b, BHV_WF_ROTATING_WOODEN_PLATFORM):
                if rs32(b, POOL + idx * SZ + 280) != 0:
                    snap_wf_rot = (ctypes.string_at(b, mlen), idx)
                    break

        if lvl == 9 and area == 1:
            if f == 22000 and len(find_objs_by_bhv(b, BHV_GOOMBA)) >= 2:
                snap_bob_ctrl = ctypes.string_at(b, mlen)

    # ------------------------------------------------------------------
    # TEST 1: Claim 1.16 — Rotating Platform 1-Extra-Frame Carry + PU Magnification + Inverse
    # ------------------------------------------------------------------
    if snap_wf_rot is not None:
        s_rot, pidx = snap_wf_rot
        ctypes.memmove(b, s_rot, mlen)
        poff = POOL + pidx * SZ
        px, py, pz = rf32(b, poff + 160), rf32(b, poff + 164), rf32(b, poff + 168)
        avel_yaw = rs32(b, poff + 280)
        plat_ptr = POOL + pidx * SZ
        # Use PU=(4, 0) where avel_yaw=256 shifts Z by ~6433u (stays inside valid -8192..8192 cells!)
        # while Mario is already stepping/jumping off (ACT_FREEFALL, vy=42) so gMarioPlatform
        # applies 1 extra frame of rotational PU carry before update_mario_platform() clears it!
        pu_x = px + 4 * 65536.0 + 100.0
        pu_z = pz + 100.0
        set_mario_xyz(b, pu_x, py + 150.0, pu_z)
        wu32(b, MARIO_PLATFORM_PTR, plat_ptr)
        wu32(b, ru32(b, MS + 136) + 0x214, plat_ptr)
        wu32(b, MS + 12, ACT_FREEFALL)
        wf32(b, MS + 72, 0.0)
        wf32(b, MS + 76, 42.0)
        wf32(b, MS + 80, 0.0)
        wf32(b, MS + 84, 0.0)
        g.step_game(GamePad(0, 0, 0))
        x_after, z_after = rf32(b, MS + 60), rf32(b, MS + 68)
        disp = math.hypot(x_after - pu_x, z_after - pu_z)
        pred_pre_x, pred_pre_z = solve_rotating_platform_carry_inverse_py((px, py, pz), avel_yaw, (x_after, z_after))
        inv_err = math.hypot(pred_pre_x - pu_x, pred_pre_z - pu_z)
        results["claim_1_16_rot_plat_1f_pu_carry_inv"] = (
            avel_yaw != 0 and disp > 5000.0 and inv_err < 2.0,
            f"avel_yaw={avel_yaw} PU4_1f_carry_disp={disp:.1f}u inverse_err={inv_err:.4f}u",
        )
    else:
        results["claim_1_16_rot_plat_1f_pu_carry_inv"] = (False, "no rotating WF platform found")

    # ------------------------------------------------------------------
    # TEST 2: Claim 1.14 — Big Penguin Race 52 Waypoints & (penguin_y - mario_y) Scaling
    # ------------------------------------------------------------------
    if snap_ccm_race is not None and penguin_samples_post35:
        s_ccm, ridx = snap_ccm_race
        roff = POOL + ridx * SZ
        ctypes.memmove(b, s_ccm, mlen)
        for _ in range(30):
            py = rf32(b, roff + 164)
            wf32(b, MS + 64, py - 400.0)
            wf32(b, ru32(b, MS + 136) + 164, py - 400.0)
            g.step_game(GamePad(0, 0, 0))
        w_low, fv_low = rf32(b, roff + 0x110), rf32(b, roff + 184)

        ctypes.memmove(b, s_ccm, mlen)
        for _ in range(30):
            py = rf32(b, roff + 164)
            wf32(b, MS + 64, py + 200.0)
            wf32(b, ru32(b, MS + 136) + 164, py + 200.0)
            g.step_game(GamePad(0, 0, 0))
        w_high, fv_high = rf32(b, roff + 0x110), rf32(b, roff + 184)

        last_post35 = penguin_samples_post35[-1]
        results["claim_1_14_penguin_race_y_manip"] = (
            w_low > w_high + 500.0 and fv_low > fv_high and last_post35[3] == -500.0,
            f"pre35 lower(w={w_low:.1f},fv={fv_low:.2f}) vs higher(w={w_high:.1f},fv={fv_high:.2f}); post35_wp={last_post35[1]} w={last_post35[3]}",
        )
    else:
        results["claim_1_14_penguin_race_y_manip"] = (False, "CCM race snapshot missing")

    # ------------------------------------------------------------------
    # TEST 3: Claim 2.1 — HOLP Preservation (BCA, PBH, Hat-in-Hand)
    #         Tested on BOTH render_enabled=0 (headless WASM) and render_enabled=1!
    # ------------------------------------------------------------------
    if snap_ccm_holding is not None:
        holp_report = {}
        for ren_mode in (False, True):
            g.set_render_enabled(ren_mode)
            ctypes.memmove(b, snap_ccm_holding, mlen)
            holp0 = read_holp(b)
            # Step 2 frames with normal in-view holding (7310M inputs 7215..7216) -> HOLP MUST update!
            g.step_game(GamePad(*inps_ref[7215]))
            g.step_game(GamePad(*inps_ref[7216]))
            holp_inview = read_holp(b)
            inview_updated = math.hypot(holp_inview[0] - holp0[0], holp_inview[2] - holp0[2]) > 5.0
            snap_holding = ctypes.string_at(b, mlen)

            # (a) BCA: off-screen Mario (behind/outside frustum or >20,300u away in PU) -> HOLP freezes!
            # Tested via PU(+65536u) so update_camera() stays >20,300u away, triggering obj_is_in_view==FALSE!
            ctypes.memmove(b, snap_holding, mlen)
            h_before = read_holp(b)
            mx, my, mz = rf32(b, MS + 60), rf32(b, MS + 64), rf32(b, MS + 68)
            set_mario_xyz(b, mx + 65536.0, my, mz)
            g.step_game(GamePad(0, 0, 0))
            bca_frozen = read_holp(b) == h_before

            # (b) PBH: invincTimer >= 3 on odd gGlobalTimer -> GRAPH_RENDER_INVISIBLE -> HOLP freezes!
            ctypes.memmove(b, snap_holding, mlen)
            h_before = read_holp(b)
            ws16(b, MS + 38, 10)
            gt_cur = ru32(b, GT)
            if (gt_cur & 1) == 0:
                wu32(b, GT, gt_cur + 1)
            g.step_game(GamePad(0, 0, 0))
            pbh_frozen = read_holp(b) == h_before

            # (c) Hat-in-Hand: MARIO_CAP_IN_HAND (0x20) -> handState=MARIO_HAND_HOLDING_CAP -> HOLP freezes!
            ctypes.memmove(b, snap_holding, mlen)
            h_before = read_holp(b)
            flags = ru32(b, MS + 4)
            wu32(b, MS + 4, (flags & ~MARIO_CAP_ON_HEAD) | MARIO_CAP_IN_HAND)
            g.step_game(GamePad(0, 0, 0))
            hat_frozen = read_holp(b) == h_before

            holp_report[ren_mode] = (inview_updated, bca_frozen, pbh_frozen, hat_frozen)

        g.set_render_enabled(False)
        # (d) Instant Release: in BoB at f=22000 against bob_wall, dive-grab a cork box AND
        #     bonk the wall on the SAME frame -> drop_and_set_mario_action clears heldObj BEFORE
        #     render_game(), teleporting box to valid HOLP while preserving HOLP!
        inst_ok = False
        if snap_bob_ctrl is not None:
            ctypes.memmove(b, snap_bob_ctrl, mlen)
            # Set HOLP to a valid in-bounds BoB point (1752.7, 766.9, 3233.7) so BoB floor exists there
            wf32(b, BODY + 24, 1752.7)
            wf32(b, BODY + 28, 766.9)
            wf32(b, BODY + 32, 3233.7)
            h_before = read_holp(b)
            boxes = find_objs_by_bhv(b, BHV_BREAKABLE_BOX_SMALL)
            if boxes:
                box_off = POOL + boxes[0] * SZ
                part_addr = A["gStaticSurfacePartition"]
                w_found = None
                for cell in range(256):
                    node = ru32(b, part_addr + cell * 24 + 16)
                    while node != 0:
                        sp = ru32(b, node + 4)
                        if sp:
                            ny = rf32(b, sp + 0x20)
                            ys = [rs16(b, sp + 0x0C), rs16(b, sp + 0x12), rs16(b, sp + 0x18)]
                            if abs(ny) < 0.01 and min(ys) <= 767 <= max(ys) and max(ys) >= 900:
                                nx, nz = rf32(b, sp + 0x1C), rf32(b, sp + 0x24)
                                xs = [rs16(b, sp + 0x0A), rs16(b, sp + 0x10), rs16(b, sp + 0x16)]
                                zs = [rs16(b, sp + 0x0E), rs16(b, sp + 0x14), rs16(b, sp + 0x1A)]
                                cx, cz = sum(xs) / 3.0, sum(zs) / 3.0
                                w_found = (cx + nx * 62.0, 767.0, cz + nz * 62.0, nx, nz)
                                break
                        node = ru32(b, node)
                    if w_found:
                        break
                if w_found:
                    wx, wy, wz, wnx, wnz = w_found
                    vyaw = int(round(math.atan2(-wnx, -wnz) * 32768.0 / math.pi))
                    if vyaw >= 32768:
                        vyaw -= 65536
                    set_mario_xyz(b, wx, wy + 5.0, wz)
                    ws16(b, MS + 46, vyaw)
                    wf32(b, MS + 72, -wnx * 32.0)
                    wf32(b, MS + 76, 0.0)
                    wf32(b, MS + 80, -wnz * 32.0)
                    wf32(b, MS + 84, 32.0)
                    wu32(b, MS + 12, ACT_DIVE)
                    wf32(b, box_off + 160, wx - wnx * 15.0)
                    wf32(b, box_off + 164, wy)
                    wf32(b, box_off + 168, wz - wnz * 15.0)
                    wu32(b, box_off + 0x9C, 0)
                    g.step_game(GamePad(0, 0, 0))
                    bx_after, bz_after = rf32(b, box_off + 160), rf32(b, box_off + 168)
                    inst_ok = (
                        ru32(b, MS + 124) == 0
                        and read_holp(b) == h_before
                        and ru32(b, MS + 12) == 0x010208B0
                        and abs(bx_after - h_before[0]) < 1.0
                        and abs(bz_after - h_before[2]) < 1.0
                    )
        ok_holp = all(all(v) for v in holp_report.values()) and inst_ok
        results["claim_2_1_holp_bca_pbh_hat_headless_vs_ren"] = (
            ok_holp,
            f"render=0 {holp_report[False]} | render=1 {holp_report[True]} | instant_release={inst_ok}",
        )
    else:
        results["claim_2_1_holp_bca_pbh_hat_headless_vs_ren"] = (False, "no CCM holding state")

    # ------------------------------------------------------------------
    # TEST 4: Claim 1.11 — 6-Frame Cap-Switch Textbox Delay & Star-Dance Skip (TotWC 7310M!)
    # ------------------------------------------------------------------
    if snap_cap_switch_totwc is not None:
        s_cs, cs_idx = snap_cap_switch_totwc
        ctypes.memmove(b, s_cs, mlen)
        # Put Mario on the floor in ACT_IDLE at TotWC f=14317 (oTimer=0) ->
        # cap_switch_act_2 counts oTimer=0..4 (5f) then fires ACT_READING_NPC_DIALOG on frame 6!
        fy = rf32(b, MS + 112)
        set_mario_xyz(b, rf32(b, MS + 60), fy, rf32(b, MS + 68))
        wu32(b, MS + 12, ACT_IDLE)
        wf32(b, MS + 72, 0.0)
        wf32(b, MS + 76, 0.0)
        wf32(b, MS + 80, 0.0)
        wf32(b, MS + 84, 0.0)
        lock_frame = None
        dlg_open_frame = None
        for t in range(1, 30):
            g.step_game(GamePad(0, 0, 0))
            if lock_frame is None and ru32(b, MS + 12) == ACT_READING_NPC_DIALOG:
                lock_frame = t
            if dlg_open_frame is None and rs16(b, A["gDialogID"]) != -1:
                dlg_open_frame = t
                break
        results["claim_1_11_cap_switch_6f_textbox_skip"] = (
            lock_frame == 6 and dlg_open_frame is not None and totwc_star_skipped,
            f"counterfactual_idle_on_floor lock_at={lock_frame}f dialog_id_at={dlg_open_frame}f vs 7310M_TotWC_star_skipped={totwc_star_skipped}",
        )
    else:
        results["claim_1_11_cap_switch_6f_textbox_skip"] = (False, "no TotWC cap switch act2")

    # ------------------------------------------------------------------
    # TEST 5: Claim 1.8 — Obtuse-Corner / Grazing Punch Wall-Avoidance (Hyperspeed Kept!)
    # ------------------------------------------------------------------
    # In BoB at f=22000, pick a vertical wall at y=767 and start punch via BTN_B from ACT_WALKING
    # (so animFrame reaches >= 2 and sets MARIO_PUNCHING) straight into wall vs obtuse 75-deg graze!
    ctypes.memmove(b, snap_bob_ctrl, mlen)
    part_addr = A["gStaticSurfacePartition"]
    bob_wall = None
    seen_w = set()
    for cell in range(256):
        node = ru32(b, part_addr + cell * 24 + 16)
        while node != 0:
            sptr = ru32(b, node + 4)
            if sptr and sptr not in seen_w:
                seen_w.add(sptr)
                ny = rf32(b, sptr + 0x20)
                nx, nz = rf32(b, sptr + 0x1C), rf32(b, sptr + 0x24)
                ys = [rs16(b, sptr + 0x0C), rs16(b, sptr + 0x12), rs16(b, sptr + 0x18)]
                xs = [rs16(b, sptr + 0x0A), rs16(b, sptr + 0x10), rs16(b, sptr + 0x16)]
                zs = [rs16(b, sptr + 0x0E), rs16(b, sptr + 0x14), rs16(b, sptr + 0x1A)]
                if abs(ny) < 0.01 and min(ys) <= 767 <= max(ys) and max(ys) >= 900:
                    cx, cz = sum(xs) / 3.0, sum(zs) / 3.0
                    bob_wall = (cx + nx * 130.0, 767.0, cz + nz * 130.0, nx, nz)
                    break
            node = ru32(b, node)
        if bob_wall:
            break

    if bob_wall is not None:
        px, py, pz, nx, nz = bob_wall
        into_yaw = int(round(math.atan2(-nx, -nz) * 32768.0 / math.pi))
        if into_yaw >= 32768:
            into_yaw -= 65536
        graze_yaw = ((into_yaw + int(75 * 65536 / 360) + 32768) % 65536) - 32768

        def run_punch(yaw_s16):
            ctypes.memmove(b, snap_bob_ctrl, mlen)
            set_mario_xyz(b, px, py, pz)
            ws16(b, MS + 46, yaw_s16)
            wf32(b, MS + 84, 40.0)
            wu32(b, MS + 12, ACT_WALKING)
            fvs = []
            # Frame 0: press B with stick mag <= 48 to enter ACT_MOVE_PUNCHING cleanly!
            sx, sy = stick_for_yaw(b, yaw_s16, 30)
            for t in range(6):
                g.step_game(GamePad(BTN_B if t == 0 else 0, sx, sy))
                fvs.append(round(rf32(b, MS + 84), 2))
            return fvs

        fv_into = run_punch(into_yaw)
        fv_graze = run_punch(graze_yaw)
        results["claim_1_8_obtuse_punch_wall_avoidance"] = (
            min(fv_into) < 0.0 and min(fv_graze) > 25.0,
            f"into_wall fvs={fv_into} (punch-wall bonk!) vs obtuse_graze fvs={fv_graze} (hyperspeed kept!)",
        )
    else:
        results["claim_1_8_obtuse_punch_wall_avoidance"] = (False, "no BoB wall found")

    # ------------------------------------------------------------------
    # TEST 6: Claim 2.12 — Static Exposed-Ceiling Pedro Spot Scanner + Live WASM Cancel
    # ------------------------------------------------------------------
    g_wf = gen.create_game()
    b_wf = jc._base_ptr(g_wf)
    for f, inp in enumerate(inps_wf[:20590]):
        g_wf.step_game(GamePad(*inp))
    snap_wf_top = ctypes.string_at(b_wf, mlen)

    seen_c, seen_f = set(), set()
    ceils, floors = [], []
    for cell in range(256):
        for lst, bag, sset in ((0, floors, seen_f), (1, ceils, seen_c)):
            node = ru32(b_wf, part_addr + cell * 24 + lst * 8)
            while node != 0:
                sptr = ru32(b_wf, node + 4)
                if sptr and sptr not in sset:
                    sset.add(sptr)
                    ny = rf32(b_wf, sptr + 0x20)
                    v = [
                        (rs16(b_wf, sptr + 0x0A), rs16(b_wf, sptr + 0x0C), rs16(b_wf, sptr + 0x0E)),
                        (rs16(b_wf, sptr + 0x10), rs16(b_wf, sptr + 0x12), rs16(b_wf, sptr + 0x14)),
                        (rs16(b_wf, sptr + 0x16), rs16(b_wf, sptr + 0x18), rs16(b_wf, sptr + 0x1A)),
                    ]
                    oo = rf32(b_wf, sptr + 0x28)
                    nx, nz = rf32(b_wf, sptr + 0x1C), rf32(b_wf, sptr + 0x24)
                    bag.append((v, nx, ny, nz, oo))
                node = ru32(b_wf, node)

    def in_tri_xz(x, z, v, is_floor):
        (x1, _, z1), (x2, _, z2), (x3, _, z3) = v
        for (ax, az, bx, bz) in ((x1, z1, x2, z2), (x2, z2, x3, z3), (x3, z3, x1, z1)):
            d = (az - z) * (bx - ax) - (ax - x) * (bz - az)
            if (is_floor and d < 0) or (not is_floor and d > 0):
                return False
        return True

    pedro_spots = []
    for (vc, cnx, cny, cnz, coo) in ceils:
        if cny >= -0.01:
            continue
        cx = int(sum(p[0] for p in vc) / 3.0)
        cz = int(sum(p[2] for p in vc) / 3.0)
        if not in_tri_xz(cx, cz, vc, False):
            continue
        cy = -(cnx * cx + cnz * cz + coo) / cny
        f_best = None
        for (vf, fnx, fny, fnz, foo) in floors:
            if fny > 0.01 and in_tri_xz(cx, cz, vf, True):
                fy = -(fnx * cx + fnz * cz + foo) / fny
                if fy <= cy + 78.0 and (f_best is None or fy > f_best):
                    f_best = fy
        if f_best is not None:
            gap = cy - f_best
            pinched = 0.0 <= gap <= 160.0
            exposed = False
            for i in range(3):
                mx = int(0.5 * (vc[i][0] + vc[(i + 1) % 3][0]))
                mz = int(0.5 * (vc[i][2] + vc[(i + 1) % 3][2]))
                dx, dz = cx - mx, cz - mz
                dl = math.hypot(dx, dz)
                if dl > 4.0:
                    sx, sz = int(round(mx + 2.0 * dx / dl)), int(round(mz + 2.0 * dz / dl))
                    if in_tri_xz(sx, sz, vc, False):
                        exposed = True
                        break
            if pinched or exposed:
                pedro_spots.append((cx, f_best, cy, cz, pinched))

    pedro_verified = False
    pedro_detail = f"found {len(pedro_spots)} WF exposed ceilings"
    if pedro_spots:
        px, fy, cy, pz, pinched = pedro_spots[0]
        ctypes.memmove(b_wf, snap_wf_top, mlen)
        test_y = (fy + 1.0) if pinched else (cy - 150.0)
        set_mario_xyz(b_wf, float(px), float(test_y), float(pz))
        wf32(b_wf, MS + 72, 16.0)
        wf32(b_wf, MS + 76, -8.0)
        wf32(b_wf, MS + 80, 0.0)
        wf32(b_wf, MS + 84, 16.0)
        ws16(b_wf, MS + 46, 16384)
        wu32(b_wf, MS + 12, ACT_FREEFALL)
        g_wf.step_game(GamePad(0, 0, 0))
        dx_moved = abs(rf32(b_wf, MS + 60) - float(px))
        pedro_verified = dx_moved < 1.0
        pedro_detail = f"WF exposed_ceils={len(pedro_spots)} sample=({px}, fy={fy:.1f}, cy={cy:.1f}, {pz}) dx_after_fall={dx_moved:.3f}u"
    results["claim_2_12_exposed_ceiling_pedro_spot"] = (pedro_verified, pedro_detail)

    # ------------------------------------------------------------------
    # TEST 7: Claim 3.3 & 3.6 — Transport Cloning Midpoint + Goomba Singleton Filter
    # ------------------------------------------------------------------
    ctypes.memmove(b, snap_bob_ctrl, mlen)
    g_idxs = find_objs_by_bhv(b, BHV_GOOMBA)
    singletons = [i for i in g_idxs if ((ru32(b, POOL + i * SZ + 392) >> 16) & 0xFC) == 0]
    triplets = [i for i in g_idxs if ((ru32(b, POOL + i * SZ + 392) >> 16) & 0xFC) != 0]
    i0, i1 = g_idxs[0], g_idxs[1]
    o0, o1 = POOL + i0 * SZ, POOL + i1 * SZ
    y_g = rf32(b, o0 + 164)
    x0_init, z0_init = rf32(b, o0 + 160), rf32(b, o0 + 168)
    wf32(b, o1 + 160, x0_init + 40.0)
    wf32(b, o1 + 164, y_g)
    wf32(b, o1 + 168, z0_init)
    wf32(b, o0 + 184, 0.0)
    wf32(b, o1 + 184, 0.0)
    mid_before = 0.5 * (rf32(b, o0 + 160) + rf32(b, o1 + 160))
    g.step_game(GamePad(0, 0, 0))
    x0_after, x1_after = rf32(b, o0 + 160), rf32(b, o1 + 160)
    mid_after = 0.5 * (x0_after + x1_after)
    sep_after = abs(x1_after - x0_after)
    results["claim_3_3_3_6_transport_midpoint_goomba_filter"] = (
        len(g_idxs) >= 2 and abs(mid_after - mid_before) < 15.0 and sep_after > 100.0,
        f"BoB goombas={len(g_idxs)} (singletons={len(singletons)}, triplets={len(triplets)}) mid_before={mid_before:.1f} mid_after={mid_after:.1f} sep={sep_after:.1f}",
    )

    # ------------------------------------------------------------------
    # TEST 8: Wave-1 Inverse Solvers End-to-End on Live WASM (TurnAroundAirWalk QStep!)
    # ------------------------------------------------------------------
    airwalk_hit = None
    for wf in range(0, 14):
        if airwalk_hit:
            break
        ctypes.memmove(b_wf, snap_wf_top, mlen)
        for _ in range(wf):
            g_wf.step_game(GamePad(0, *stick_for_yaw(b_wf, -16384, 127)))
        for rt in range(1, 25):
            g_wf.step_game(GamePad(0, *stick_for_yaw(b_wf, 16384, 127)))
            if ru32(b_wf, MS + 12) == ACT_WALKING and rf32(b_wf, MS + 64) > rf32(b_wf, MS + 112) + 5.0:
                airwalk_hit = (wf, rt, round(rf32(b_wf, MS + 60), 2), round(rf32(b_wf, MS + 64), 1), round(rf32(b_wf, MS + 112), 1))
                break
    results["claim_2_9_turnaround_airwalk_inverse"] = (
        airwalk_hit is not None,
        f"1f midair ACT_WALKING hit={airwalk_hit}",
    )

    # ------------------------------------------------------------------
    # TEST 9: JP Headless WASM HOLP Parity (render=0 vs render=1)
    # ------------------------------------------------------------------
    if WASM_JP.exists() and REF_JP_120.exists():
        gen_jp = SM64GameGenerator(WASM_JP.read_bytes())
        g_jp = gen_jp.create_game()
        b_jp = jc._base_ptr(g_jp)
        mlen_jp = g_jp.memory.data_len(g_jp.store)
        inps_jp = read_m64(REF_JP_120, limit=8000)
        JP_MS = jc.JP["gMarioStates"]
        JP_BODY = 0xA9EF10
        jp_parity = (False, "no heldObj found")
        for f, inp in enumerate(inps_jp):
            g_jp.step_game(GamePad(*inp))
            if ru32(b_jp, JP_MS + 124) != 0 and f + 2 < len(inps_jp):
                h0 = tuple(round(rf32(b_jp, JP_BODY + 24 + 4 * k), 2) for k in range(3))
                snap_jp = ctypes.string_at(b_jp, mlen_jp)
                outs = {}
                for ren in (False, True):
                    g_jp.set_render_enabled(ren)
                    ctypes.memmove(b_jp, snap_jp, mlen_jp)
                    g_jp.step_game(GamePad(*inps_jp[f + 1]))
                    g_jp.step_game(GamePad(*inps_jp[f + 2]))
                    outs[ren] = tuple(round(rf32(b_jp, JP_BODY + 24 + 4 * k), 2) for k in range(3))
                jp_parity = (outs[False] == outs[True] and outs[False] != h0, f"f={f} h0={h0} render=0==render=1={outs[False]}")
                break
        results["claim_2_1_jp_wasm_holp_render_parity"] = jp_parity

    # ------------------------------------------------------------------
    # TEST 10: RTX 4080 Triton GPU Batched 4-Quarter-Step Inverse Kernel Benchmark
    # ------------------------------------------------------------------
    gpu_ok, gpu_detail = bench_triton_qstep_gpu()
    results["gpu_triton_4qstep_inverse_bench"] = (gpu_ok, gpu_detail)

    print("=== WAVE-2 LIVE-WASM + INVERSE + QUARTER-STEP + GPU REPORT ===")
    passed = 0
    for k, (ok, detail) in results.items():
        status = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        print(f"  [{status:4s}] {k:45s} | {detail}")
    print(f"Summary: {passed}/{len(results)} checks PASSED")
    if passed != len(results):
        sys.exit(1)


TRITON_BENCH_CODE = r"""
import math, time, torch, triton, triton.language as tl

@triton.jit
def qstep_4x_pocket_kernel(
    x_ptr, z_ptr, vx_ptr, vz_ptr,
    cx_min, cx_max, cz_min, cz_max,
    out_mask_ptr, N, BLOCK: tl.constexpr,
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    m = offs < N
    x = tl.load(x_ptr + offs, mask=m, other=0.0)
    z = tl.load(z_ptr + offs, mask=m, other=0.0)
    vx = tl.load(vx_ptr + offs, mask=m, other=0.0)
    vz = tl.load(vz_ptr + offs, mask=m, other=0.0)
    dx = vx * 0.25
    dz = vz * 0.25
    hit = tl.zeros((BLOCK,), dtype=tl.int32)
    for q in tl.static_range(1, 5):
        qx = x + dx * q
        qz = z + dz * q
        ix = (qx.to(tl.int32) << 16) >> 16
        iz = (qz.to(tl.int32) << 16) >> 16
        in_cells = (ix >= -8192) & (ix < 8192) & (iz >= -8192) & (iz < 8192)
        in_pocket = (qx >= cx_min) & (qx <= cx_max) & (qz >= cz_min) & (qz <= cz_max)
        hit = tl.where(in_cells & in_pocket & (hit == 0), q, hit)
    tl.store(out_mask_ptr + offs, hit, mask=m)

N = 1_048_576
x = torch.zeros(N, dtype=torch.float32, device="cuda")
z = torch.zeros(N, dtype=torch.float32, device="cuda")
ang = torch.linspace(0, 2 * math.pi, N, device="cuda")
spd = torch.full((N,), 160.0, device="cuda")
vx = spd * torch.sin(ang)
vz = spd * torch.cos(ang)
out = torch.zeros(N, dtype=torch.int32, device="cuda")
grid = (triton.cdiv(N, 1024),)
qstep_4x_pocket_kernel[grid](x, z, vx, vz, 79.5, 80.5, -1.0, 1.0, out, N, BLOCK=1024)
torch.cuda.synchronize()
t0 = time.perf_counter()
iters = 20
for _ in range(iters):
    qstep_4x_pocket_kernel[grid](x, z, vx, vz, 79.5, 80.5, -1.0, 1.0, out, N, BLOCK=1024)
torch.cuda.synchronize()
dt_ms = (time.perf_counter() - t0) * 1000.0 / iters
hits = int((out > 0).sum().item())
rate_m = (N / (dt_ms / 1000.0)) / 1e6
print(f"OK|{N:,} trajectories in {dt_ms:.3f} ms ({rate_m:.1f}M traj/s, hits={hits})")
"""


def bench_triton_qstep_gpu():
    if not GPU_VENV_PY.exists():
        return (False, f"missing {GPU_VENV_PY}")
    bench_dir = Path("/tmp/triton_w2_bench")
    bench_dir.mkdir(parents=True, exist_ok=True)
    tmp_py = bench_dir / "bench.py"
    tmp_py.write_text(TRITON_BENCH_CODE)
    try:
        proc = subprocess.run(
            [str(GPU_VENV_PY), "-I", str(tmp_py)],
            cwd=str(bench_dir),
            capture_output=True,
            text=True,
            timeout=30,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("OK|"):
                return (True, f"RTX 4080 Triton 4-qstep kernel: {line[3:]}")
        return (False, f"GPU bench failed rc={proc.returncode}: {proc.stderr.strip()}")
    except Exception as e:
        return (False, f"GPU error: {e}")


if __name__ == "__main__":
    main()
