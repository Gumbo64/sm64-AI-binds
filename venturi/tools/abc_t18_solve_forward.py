#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop controller from Ascent17 (f7925) through Ascent18 (Y=6588) and beyond."""

from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import abc_t18_probe_boxes as pb
import abc_trials_export_verify as ev
import abc_trials_parity as par
import abc_trials_verify as ver
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

OUT_T18_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t18_0xa.m64")
ROM_PATH = ins.SCRATCH / "abc_trials.z64"


def norm_angle_diff(target: int, cur: int) -> int:
    d = (target - cur) & 0xFFFF
    return d - 65536 if d >= 32768 else d


def skim_and_cross_pad_safe_z(m: dict, state: dict) -> GamePad:
    """Closed-loop hands-free edge skim + grounded cliff exit + GP with extra +Z margin for landing."""
    x, y, z = m["pos"]
    btn = 0
    if m["act"] == 0x0188088a:
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.85, 1.0, 127)
        return GamePad(0, sx, sy)

    if x > 2544.0:
        if m["act"] == 0x00000385:
            dz = 0.16 if z < 6002.0 else -0.10
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        elif x <= 2980.0:
            if m["floor_h"] == 6359.0:
                if x <= 2620.0:
                    # Final grounded frame before cliff: Neutral preserves vz=+9.4 into cliff exit!
                    return GamePad(0, 0, 0)
                dz = -0.10 if z > 6003.0 else 0.35
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
            else:
                dz = 3.8
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        elif m["floor_h"] == 6359.0:
            dz = -0.35 if z > 6002.5 else (-0.05 if z > 6001.6 else 0.16)
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        else:
            dz = 0.85 if (y <= 6347.0 or z < 5999.2) else (0.45 if z < 6000.0 else 0.16)
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        return GamePad(0, sx, sy)
    else:
        state["cliff_frames"] = state.get("cliff_frames", 0) + 1
        # Pull strongly +Z (4.2) while Z < 6095 so landing clears poison 1-Up slot 149 at (1266, 6359, 6001) by >75u!
        dz = 4.2 if z < 6095.0 else 0.15
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        if not state.get("gp_pressed", False) and (y <= 6248.0 or state["cliff_frames"] >= 9):
            btn = jc.Z_TRIG
            state["gp_pressed"] = True
        return GamePad(btn, sx, sy)


def solve_18a_bobomb_gap(gen: SM64GameGenerator, prefix_pads: list[tuple[int, int, int]],
                         target_x_drop: float = 4140.0, target_z_drop: float = 6016.4,
                         verbose: bool = True) -> tuple[bool, list[tuple[int, int, int]], dict]:
    g = gen.create_game()
    for fields in prefix_pads:
        g.step_game(GamePad(*fields))

    new_pads: list[tuple[int, int, int]] = []
    b131_base = jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "LURE_B131_SOUTH"
    drop_s = -1
    skim_state: dict = {}
    f_start = len(prefix_pads)

    for t in range(650):
        f = f_start + t
        o = ins.read_obj(g, 131)
        fuse = bs.read_i32(g, b131_base + 0xFC) if o else -1
        hit_r = bs.read_f32(g, b131_base + 0x1F8) if o else 0.0

        if phase == "LURE_B131_SOUTH":
            assert o is not None
            bx, by, bz = o["pos"]
            # Actively step into b131's facing cone (in front of oMoveAngleYaw) so it aggros immediately,
            # then let it sprint south at 20 u/f to Z <= 6380 (fuse ~ 50) before grabbing!
            if bz <= 6380.0 or fuse >= 52:
                if verbose:
                    print(f"  [18A] f{f} Lured b131 to ({bx:.1f},{bz:.1f}) fuse={fuse}! Grabbing...")
                phase = "APPROACH_B131"
                continue
            if o["act"] != 2:
                ang = o["myaw"] * (2.0 * math.pi / 65536.0)
                tx = bx + 220.0 * math.sin(ang)
                tz = bz + 220.0 * math.cos(ang)
            else:
                tx, tz = min(target_x_drop - 220.0, bx + 40.0), 6180.0
            dx, dz = tx - m["pos"][0], tz - m["pos"][2]
            if math.hypot(dx, dz) < 35.0:
                pad = GamePad(0, 0, 0)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                pad = GamePad(0, sx, sy)
            m = step(pad)
            continue

        if phase == "APPROACH_B131":
            if m["held_slot"] == 131:
                if verbose:
                    print(f"  [18A] f{f} PICKED UP b131! M=({m['pos'][0]:.1f},{m['pos'][2]:.1f}) fuse={fuse}")
                phase = "CARRY_TO_DROP"
            else:
                if o is None:
                    return False, new_pads, {"reason": "b131_gone_approach"}
                dx = o["pos"][0] - m["pos"][0]
                dz = o["pos"][2] - m["pos"][2]
                dist = math.hypot(dx, dz)
                if dist > 450.0:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                    pad = GamePad(0, sx, sy)
                elif dist > 135.0:
                    if m["fvel"] > 14.0:
                        pad = GamePad(0, 0, 0)
                    else:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 80)
                        pad = GamePad(0, sx, sy)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 60)
                    if m["act"] in (0x0C400201, 0x04000440, 0x04000445, 0x0400044A, 0x0C00023D) and m["fvel"] < 24.0:
                        pad = GamePad(jc.B_BTN, sx, sy)
                    else:
                        pad = GamePad(0, 0, 0)
                m = step(pad)
                continue

        if phase == "CARRY_TO_DROP":
            if m["act"] == 0x00000383:
                m = step(GamePad(0, 0, 0))
                continue
            if o and o["act"] == 3:
                if verbose:
                    print(f"  [18A] f{f} FUSE=151 DROP TRIGGER! M=({m['pos'][0]:.2f},{m['pos'][2]:.2f}) yaw={m['yaw']} act={hex(m['act'])} fv={m['fvel']:.2f}")
                phase = "DROP_REGRAB"
                drop_s = 0
            else:
                x, y, z = m["pos"]
                dx = target_x_drop - x
                dz = target_z_drop - z
                # Smooth 3-stage hold-walk:
                # 1) First bring Z down to ~6070 (safe 70u above Z=6001!)
                # 2) Turn +X while gently gliding Z from 6070 -> target_z_drop (6016.5) over ~300u of +X travel!
                # 3) Once Z is within 0.4u of target_z_drop and yaw=16384, walk straight +X to target_x_drop and brake to fv=0!
                # Exact cardinal positioning (zero overshoot!):
                # 1) Stop safely at Z ~ 6025 (never cross target_z_drop while moving fast!)
                # 2) Creep Z down to target_z_drop +/- 0.4 via discrete 1-frame taps (fv==0 between taps!)
                # 3) Walk PURE +X (dz=0 -> ZERO Z drift!) to target_x_drop, brake to fv==0 -> exact (target_x_drop, 6016.5, yaw=16384)!
                if not skim_state.get("z_locked", False):
                    stop_z = abs(m["vel"][2]) * (abs(m["vel"][2]) + 1.0) * 0.5
                    rem_z = z - target_z_drop
                    if rem_z > 10.0:
                        if stop_z + 18.0 >= rem_z:
                            pad = GamePad(0, 0, 0)
                        else:
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127 if rem_z > 55.0 else 65)
                            pad = GamePad(0, sx, sy)
                    elif abs(rem_z) > 0.6:
                        if stop_z + 1.2 >= abs(rem_z) and m["fvel"] > 0.05:
                            pad = GamePad(0, 0, 0)
                        else:
                            sgn = -1.0 if rem_z > 0 else 1.0
                            mag = 40 if abs(rem_z) > 4.0 else (28 if abs(rem_z) > 1.5 else 18)
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, sgn, mag)
                            pad = GamePad(0, sx, sy)
                    else:
                        if m["fvel"] > 0.05:
                            pad = GamePad(0, 0, 0)
                        else:
                            skim_state["z_locked"] = True
                            pad = GamePad(0, 0, 0)
                else:
                    yaw_err = norm_angle_diff(16384, m["yaw"])
                    if abs(yaw_err) > 100 and m["fvel"] < 0.5:
                        # Turn toward +X cleanly
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 24)
                        pad = GamePad(0, sx, sy)
                    elif dx > 10.0 and abs(yaw_err) <= 100:
                        stop_x = m["fvel"] * (m["fvel"] + 1.0) * 0.5
                        if stop_x + 1.5 >= dx:
                            pad = GamePad(0, 0, 0)
                        else:
                            mag = 127 if dx > 85.0 else (60 if dx > 25.0 else 24)
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, mag)
                            pad = GamePad(0, sx, sy)
                    else:
                        pad = GamePad(0, 0, 0)
                m = step(pad)
                continue

        if phase == "DROP_REGRAB":
            if drop_s >= 2 and m["held_slot"] == 131:
                if verbose:
                    print(f"  [18A] f{f} REGRABBED b131! M=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f}) act={hex(m['act'])} yaw={m['yaw']} r={hit_r:.1f}")
                if hit_r < 116.0:
                    return False, new_pads, {"reason": "early_grab", "r": hit_r}
                phase = "SKIM_CROSS"
            else:
                if o is None:
                    return False, new_pads, {"reason": "exploded", "drop_s": drop_s}
                if drop_s <= 1:
                    pad = GamePad(0, 0, 0)
                elif drop_s < 5:
                    # walk_dz=0.064 gives sy=-8 (exact smallest non-deadzone stick!) -> yaw=16211 (-0.83u/f Z push, +9u higher Z at drop!)
                    walk_dz = -0.15 if (drop_s == 2 and m["pos"][2] > 6002.2) else 0.064
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, walk_dz, 127)
                    pad = GamePad(0, sx, sy)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.85, 1.0, 127)
                    pad = GamePad(jc.B_BTN if drop_s == 6 else 0, sx, sy)
                drop_s += 1
                m = step(pad)
                continue

        if phase == "SKIM_CROSS":
            x, y, z = m["pos"]
            if x <= 1266.0 and y >= 6359.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6359.0:
                if verbose:
                    print(f"  [18A] f{f} LANDED ACROSS 1,278u GAP!! M=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])} yaw={m['yaw']}")
                phase = "FINISH_DROP"
            elif y < 6050.0 or m["held_slot"] != 131:
                if verbose:
                    print(f"  [18A] FAIL during skim/cross at f{f}: M=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])} h={m['held_slot']} fv={m['fvel']:.2f}")
                return False, new_pads, {"reason": "skim_fail", "pos": m["pos"], "act": hex(m["act"])}
            else:
                pad = skim_and_cross_pad_safe_z(m, skim_state)
                m = step(pad)
                continue

        if phase == "FINISH_DROP":
            x, y, z = m["pos"]
            if y < 6300.0:
                return False, new_pads, {"reason": "fell_after_land", "pos": m["pos"], "act": hex(m["act"])}
            # Note: after b131 explodes, slot 131 can be reused by yellow coin/respawner (bhv != 0x7fa410)!
            b131_alive = (o is not None and o["bhv"] == "0x7fa410")
            if m["held_slot"] is None:
                if not b131_alive:
                    skim_state["post_boom"] = skim_state.get("post_boom", 0) + 1
                if not b131_alive and skim_state.get("post_boom", 0) >= 10 and z >= 6140.0 and m["floor_h"] == 6359.0:
                    p149 = ins.read_obj(g, 149)
                    if p149 is None or p149["bhv"] != "0x7fb430":
                        if verbose:
                            print(f"  [18A] FAIL touched poison 1-Up slot 149 at (1266, 6359, 6001)!")
                        return False, new_pads, {"reason": "touched_poison_1up_149"}
                    if verbose:
                        print(f"  [18A] f{f} SAFE & CLEAN ON DECK 17B! M=({x:.1f},{y:.1f},{z:.1f}) hp={m['health']} act={hex(m['act'])} (poison149 untouched!)")
                    return True, new_pads, {"end_frame": f, "pos": m["pos"], "hp": m["health"]}
                if b131_alive or skim_state.get("post_boom", 0) < 8:
                    # Sprint STRAIGHT WEST (-1.0, 0.05) away from b131 and its 3-frame bhvExplosion hitbox!
                    if m["floor_h"] < 6359.0:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.3, 1.0, 127)
                        pad = GamePad(0, sx, sy)
                    elif m["act"] in (0x04000440, 0x0400044A) and m["fvel"] > 0.05 and abs(norm_angle_diff(49152, m["yaw"])) > 12000:
                        pad = GamePad(0, 0, 0)
                    else:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.05, 127)
                        pad = GamePad(0, sx, sy)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.3, 1.0, 127)
                    pad = GamePad(0, sx, sy)
                m = step(pad)
            else:
                if m["act"] in (0x0C00023E, 0x08000207, 0x0C400201):
                    # Tiny +Z tap (matching Jongyon f6055) to exit GP_LAND_STOP & drop b131 behind Mario!
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, 1.0, 12)
                    m = step(GamePad(0, sx, sy))
                else:
                    m = step(GamePad(0, 0, 0))

    return False, new_pads, {"reason": "timeout"}


def solve_18b_goomba_bulldoze_to_ascent18(
    gen: SM64GameGenerator,
    prefix_pads: list[tuple[int, int, int]],
    bulldoze_target_x: float = -1965.0,
    dive_dist: float = 1150.0,
    pre_wait_frames: int = 80,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    """From Deck 17B (X=[-2334, 1266], Y=6359):
    0) Wait pre_wait_frames safely so b119's patrol phase puts it on the east edge (X ~ -700) right when g120 reaches X ~ -420
    1) Lure Goomba 120 west past X=-420
    2) Pick up Bob-omb 119 cleanly (while g120 keeps chasing west!)
    3) Swing east of Goomba 120, align yaw=49152 (-X) at Z=g120.z BEFORE contact, and bulldoze straight -X
    4) Clear Bob-omb 119 safely (avoid explosion), build runway east of Goomba 120, dive + rollout bounce -> ASCENT18 (Y=6588, X<=-2334)!
    """
    g = gen.create_game()
    for fields in prefix_pads:
        g.step_game(GamePad(*fields))

    new_pads: list[tuple[int, int, int]] = []
    b119_base = jc.US["gObjectPool"] + 119 * jc.OBJECT_SIZE
    f_start = len(prefix_pads)

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "PRE_WAIT"
    rolled_out = False
    bounced = False
    b119_cleared_frames = 0
    boost_s = 0

    for t in range(1400):
        f = f_start + t
        x, y, z = m["pos"]
        if y < 6300.0:
            if verbose:
                print(f"  [18B] FAIL fell off deck at f{f} phase={phase} M=({x:.1f},{y:.1f},{z:.1f})")
            return False, new_pads, {"reason": "fell", "phase": phase, "f": f}

        # Success check: grounded on Ascent18 (Y=6588, X<=-2334)
        if x <= -2334.0 and y >= 6588.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6588.0:
            if verbose:
                print(f"  [18B] f{f} *** LANDED GROUNDED ON ASCENT18 (Y=6588)!! *** M=({x:.1f},{y:.1f},{z:.1f}) hp={m['health']} act={hex(m['act'])}")
            return True, new_pads, {"end_frame": f, "pos": m["pos"], "hp": m["health"], "act": hex(m["act"])}

        g120 = ins.read_obj(g, 120)
        b119 = ins.read_obj(g, 119)
        b119_alive = (b119 is not None and b119["bhv"] == "0x7fa410")
        if g120 is None and not bounced:
            return False, new_pads, {"reason": "g120_gone", "phase": phase, "f": f}

        if phase == "PRE_WAIT":
            if t >= pre_wait_frames:
                phase = "LURE_G120"
                continue
            m = step(GamePad(0, 0, 0))
            continue

        if phase == "LURE_G120":
            gx, gy, gz = g120["pos"]
            bx, by, bz = b119["pos"] if b119_alive else (-834.0, 6359.0, 6801.0)
            if gx <= -455.0:
                if verbose:
                    print(f"  [18B] f{f} Lured g120 to ({gx:.1f},{gz:.1f}) b119=({bx:.1f},{bz:.1f}) -> Grabbing b119!")
                phase = "GRAB_B119"
                continue
            tx = gx - 210.0
            tz = max(6500.0, min(7050.0, gz))
            if x > gx - 120.0 and abs(z - gz) < 160.0:
                tz = gz - 240.0 if z <= gz else gz + 240.0
            dx, dz = tx - x, tz - z
            dist = math.hypot(dx, dz)
            mag = 127 if dist > 120.0 else max(35, int(dist))
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, mag)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "GRAB_B119":
            if m["held_slot"] == 119:
                if verbose:
                    print(f"  [18B] f{f} PICKED UP b119! M=({x:.1f},{z:.1f}) g120=({g120['pos'][0]:.1f},{g120['pos'][2]:.1f}) fuse={bs.read_i32(g, b119_base+0xFC)}")
                phase = "SWING_EAST"
                continue
            if not b119_alive:
                return False, new_pads, {"reason": "b119_gone", "f": f}
            bx, by, bz = b119["pos"]
            dx, dz = bx - x, bz - z
            dist = math.hypot(dx, dz)
            if dist > 260.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                pad = GamePad(0, sx, sy)
            elif dist > 125.0:
                if m["fvel"] > 16.0:
                    pad = GamePad(0, 0, 0)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 95)
                    pad = GamePad(0, sx, sy)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 60)
                if m["act"] in (0x0C400201, 0x04000440, 0x04000445, 0x0400044A, 0x0C00023D) and m["fvel"] < 24.0:
                    pad = GamePad(jc.B_BTN, sx, sy)
                else:
                    pad = GamePad(0, 0, 0)
            m = step(pad)
            continue

        if phase == "SWING_EAST":
            if m["act"] == 0x00000383:
                m = step(GamePad(0, 0, 0))
                continue
            if m["held_slot"] != 119:
                if verbose:
                    print(f"  [18B] f{f} Lost b119 in SWING_EAST! g120.x={g120['pos'][0]:.1f}")
                return False, new_pads, {"reason": "lost_b119_swing", "f": f}
            gx, gy, gz = g120["pos"]
            if x >= gx + 125.0:
                phase = "ALIGN_WEST"
                continue
            side_sgn = 1.0 if z >= gz else -1.0
            if gz < 6350.0:
                side_sgn = 1.0
            elif gz > 7250.0:
                side_sgn = -1.0
            tx = gx + 185.0
            tz = gz + side_sgn * 140.0 if x < gx + 45.0 else gz
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "ALIGN_WEST":
            if m["held_slot"] != 119:
                if verbose:
                    print(f"  [18B] f{f} Lost b119 in ALIGN_WEST! g120.x={g120['pos'][0]:.1f}")
                return False, new_pads, {"reason": "lost_b119_align", "f": f}
            gx, gy, gz = g120["pos"]
            if x < gx + 15.0:
                phase = "SWING_EAST"
                continue
            if abs(z - gz) <= 24.0 and abs(norm_angle_diff(49152, m["yaw"])) <= 3500:
                if verbose:
                    print(f"  [18B] f{f} Aligned behind g120 for BULLDOZE! M=({x:.1f},{z:.1f}) yaw={m['yaw']} g120=({gx:.1f},{gz:.1f}) fuse={bs.read_i32(g, b119_base+0xFC)}")
                phase = "BULLDOZE"
                continue
            dz_cmd = max(-1.6, min(1.6, (gz - z) / 80.0))
            dx_cmd = -0.45 if abs(z - gz) > 50.0 else -1.0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_cmd, dz_cmd, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "BULLDOZE":
            gx, gy, gz = g120["pos"]
            fuse = bs.read_i32(g, b119_base + 0xFC) if b119_alive else 999
            if (b119_alive and b119["act"] == 3 and m["held_slot"] == 119) or m["held_slot"] != 119:
                if verbose:
                    print(f"  [18B] f{f} BULLDOZE DONE! g120=({gx:.1f},{gz:.1f}) M=({x:.1f},{z:.1f}) hold={m['held_slot']} fuse={fuse}")
                if b119_alive and m["held_slot"] == 119 and b119["act"] == 3:
                    phase = "PUNCH_REGRAB_BOOST"
                    boost_s = 0
                else:
                    phase = "CLEAR_B119"
                continue
            if gx <= bulldoze_target_x:
                if verbose:
                    print(f"  [18B] f{f} BULLDOZE TARGET REACHED! g120=({gx:.1f},{gz:.1f}) M=({x:.1f},{z:.1f}) fuse={fuse}")
                phase = "CLEAR_B119"
                continue
            if gx > x - 10.0:
                phase = "SWING_EAST"
                continue
            z_err = gz - z
            dz_cmd = max(-0.22, min(0.22, z_err * 0.012))
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz_cmd, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "PUNCH_REGRAB_BOOST":
            # Exact 1.8x punch-regrab boost EAST (+49 u/f for 11 frames -> +539u instant runway, 0 damage!):
            # Wait until b119 drops (held=None), enters act=3, and at tmr==1 press B + -X -> ACT_MOVE_PUNCHING -> grabs 1.8x b119!
            if boost_s > 6 and m["held_slot"] is None and not (m["act"] in (0x00800457, 0x00000383)):
                if verbose:
                    print(f"  [18B] f{f} BOOST COMPLETE! M=({x:.1f},{z:.1f}) g120=({g120['pos'][0]:.1f},{g120['pos'][2]:.1f}) hp={m['health']}")
                phase = "CLEAR_B119"
                continue
            if m["act"] == 0x08000207:  # ACT_HOLD_IDLE -> snap +X to drop b119 and sprint east!
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)
                pad = GamePad(0, sx, sy)
            elif m["act"] == 0x00000383:  # ACT_PICKING_UP -> riding +49 u/f east!
                pad = GamePad(0, 0, 0)
            elif m["held_slot"] is None and b119_alive and b119["act"] == 3 and b119["timer"] == 0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                pad = GamePad(jc.B_BTN, sx, sy)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                pad = GamePad(0, sx, sy)
            boost_s += 1
            m = step(pad)
            if boost_s > 40:
                phase = "CLEAR_B119"
            continue

        if phase == "CLEAR_B119":
            gx, gy, gz = g120["pos"]
            if m["held_slot"] == 119:
                # Turn away from g120 (+X) and throw b119!
                if abs(norm_angle_diff(16384, m["yaw"])) > 5000:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.4, 127)
                    m = step(GamePad(0, sx, sy))
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)
                    m = step(GamePad(jc.B_BTN, sx, sy))
                continue
            # Sprint east away from b119 explosion (remember Mario has hp=640 so explosion is fatal!)
            if b119_alive:
                bx, _, bz = b119["pos"]
                b119_cleared_frames = 0
                # Escape straight east (+X) and offset Z away from b119
                z_off = 1.0 if z >= bz else -1.0
                dist_b = math.hypot(x - bx, z - bz)
                dz_esc = z_off * 0.6 if dist_b < 280.0 else (gz - z) * 0.004
                if m["act"] in (0x04000440, 0x0400044A) and m["fvel"] > 0.05 and abs(norm_angle_diff(16384, m["yaw"])) > 12000:
                    pad = GamePad(0, 0, 0)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, dz_esc, 127)
                    pad = GamePad(0, sx, sy)
                m = step(pad)
                continue
            b119_cleared_frames += 1
            if b119_cleared_frames < 5:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)
                m = step(GamePad(0, sx, sy))
                continue
            phase = "BUILD_RUNWAY"
            continue

        if phase == "BUILD_RUNWAY":
            gx, gy, gz = g120["pos"]
            # Remember: smooth no-brake U-turn adds ~120u east during the 8-frame turn, then accelerates west to fv>=29.1!
            runway_x = gx + dive_dist + 40.0
            if x < runway_x:
                # Offset slightly +Z (+160u) while sprinting east so the smooth south-west U-turn lands directly on Z=gz!
                tz = gz + 165.0
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, (tz - z) * 0.005, 127)
                m = step(GamePad(0, sx, sy))
            else:
                if verbose:
                    print(f"  [18B] f{f} Runway reached! M=({x:.1f},{z:.1f}) g120=({gx:.1f},{gz:.1f}) dist={x-gx:.1f} hp={m['health']}")
                phase = "SPRINT_DIVE"
            continue

        if phase == "SPRINT_DIVE":
            gx, gy, gz = g120["pos"]
            dx_to_g = x - gx
            aim_dx = gx - x
            aim_dz = gz - z
            if m["act"] == 0x0188088a:  # ACT_DIVE (airborne)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_dx, aim_dz, 127)
                m = step(GamePad(0, sx, sy))
                phase = "DIVE_ROLLOUT"
                continue
            # Smooth no-brake U-turn (+X -> -Z -> -X, max 2048/f yaw step, NEVER triggers ACT_TURNING_AROUND skid!):
            # Target yaw is toward g120 (near 49152). If |yaw_err| > 6000, steer 12000 u16 CW (+yaw) ahead of current yaw!
            target_yaw = (int(math.atan2(aim_dx, aim_dz) * 32768.0 / math.pi)) & 0xFFFF
            yerr = norm_angle_diff(target_yaw, m["yaw"])
            if abs(yerr) > 10000:
                # Steer 10000 units ahead in the clockwise (+yaw: +X -> -Z -> -X) direction so Mario accelerates through the turn!
                cmd_yaw = (m["yaw"] + 10000) & 0xFFFF
                cmd_rad = cmd_yaw * (math.pi / 32768.0)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], math.sin(cmd_rad), math.cos(cmd_rad), 127)
                m = step(GamePad(0, sx, sy))
                continue
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_dx, aim_dz, 127)
            btn = 0
            if (
                m["act"] == 0x04000440
                and m["fvel"] >= 29.1
                and abs(norm_angle_diff(49152, m["yaw"])) < 3500
                and dx_to_g <= dive_dist
            ):
                if verbose:
                    print(f"  [18B] f{f} DIVE! M=({x:.1f},{z:.1f}) fv={m['fvel']:.2f} g120=({gx:.1f},{gz:.1f}) dx={dx_to_g:.1f}")
                btn = jc.B_BTN
            m = step(GamePad(btn, sx, sy))
            continue

        if phase == "DIVE_ROLLOUT":
            if g120 and g120["act"] == 102:
                bounced = True
            if not bounced and g120:
                aim_dx = g120["pos"][0] - x
                aim_dz = g120["pos"][2] - z
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], min(-200.0, aim_dx), aim_dz * 1.4, 127)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
            btn = 0
            if not rolled_out and m["act"] == 0x00880456:  # ACT_DIVE_SLIDE
                btn = jc.B_BTN
                rolled_out = True
                if verbose:
                    print(f"  [18B] f{f} ROLLOUT! M=({x:.1f},{z:.1f}) fv={m['fvel']:.2f} g120=({g120['pos'][0]:.1f},{g120['pos'][2]:.1f})")
            elif rolled_out and not bounced and m["act"] == 0x010008A6:
                btn = jc.B_BTN
            m = step(GamePad(btn, sx, sy))
            if rolled_out and m["act"] in (0x0C000232, 0x04000440) and m["floor_h"] == 6359.0:
                if verbose:
                    print(f"  [18B] f{f} Missed Y=6588 landing: M=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f}) bounced={bounced} g120={g120['pos'] if g120 else None}")
                return False, new_pads, {"reason": "missed_ascent18", "bounced": bounced, "pos": m["pos"]}
            continue

    return False, new_pads, {"reason": "timeout", "phase": phase}


def settle_on_deck(gen: SM64GameGenerator, pads: list[tuple[int, int, int]], min_x_margin: float = -2480.0, max_frames: int = 35) -> list[tuple[int, int, int]]:
    """Step Mario cleanly onto the deck and brake to ACT_IDLE grounded."""
    g = gen.create_game()
    for fields in pads:
        g.step_game(GamePad(*fields))
    extra: list[tuple[int, int, int]] = []
    for _ in range(max_frames):
        m = ins.read_mario_ext(g)
        x, y, z = m["pos"]
        if x <= min_x_margin and m["act"] == 0x0C400201 and abs(y - m["floor_h"]) < 0.1:
            break
        if x > min_x_margin:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 90)
            pad = GamePad(0, sx, sy)
        else:
            pad = GamePad(0, 0, 0)
        assert (pad.button & jc.A_BTN) == 0
        g.step_game(pad)
        extra.append((pad.button, pad.stick_x, pad.stick_y))
    return extra


def export_and_dual_verify(
    gen: SM64GameGenerator,
    pads: list[tuple[int, int, int]],
    out_m64: Path,
    prefix_raw: bytes,
) -> dict:
    raw_inputs = b"".join(struct.pack(">Hbb", b, sx, sy) for (b, sx, sy) in pads)
    assert raw_inputs[: len(prefix_raw)] == prefix_raw, "Prefix mismatch vs astra_continuous_t17_0xa.m64!"
    a_cnt, _ = ev.count_a_presses(raw_inputs)
    assert a_cnt == 0, f"Found {a_cnt} A-presses!"

    movie_bytes = ev.build_abc_m64(raw_inputs, strict_0xa=True)
    out_m64.parent.mkdir(parents=True, exist_ok=True)
    out_m64.write_bytes(movie_bytes)
    sha256 = hashlib.sha256(movie_bytes).hexdigest()

    steps, _ = ev.load_atlas_milestones()
    wasm_eval = ev.eval_wasm_lineage(gen, jc, raw_inputs, steps)

    # Real N64 libmupen64plus verification (fresh blank EEPROM, 0 RAM edits)
    n64_rows = ver.replay(out_m64, ROM_PATH, None, ev.DEFAULT_RSP)
    n64_summary = ver.summarize(n64_rows, steps)
    p_res, _ = par.compare(ins.WASM, out_m64, n64_rows)
    exact_match = (
        p_res["first_differences"] == {}
        and p_res["exact_xyz_action"] == p_res["inputs"]
        and n64_summary["trial_reached"] == wasm_eval["milestone_reached"]
        and n64_summary["a_presses"] == 0
    )

    print("\n================ DUAL VERIFICATION REPORT ================")
    print(f"File:        {out_m64}")
    print(f"SHA-256:     {sha256}")
    print(f"Inputs:      {wasm_eval['inputs']} (prefix match: {len(prefix_raw)//4}/{len(prefix_raw)//4} exact)")
    print(f"0xA check:   a_presses={wasm_eval['a_presses']} (N64={n64_summary['a_presses']})")
    print(f"Milestone:   Ascent{wasm_eval['milestone_reached']:02d} (N64=Ascent{n64_summary['trial_reached']:02d})")
    print(f"Max Y:       {wasm_eval['max_y']:.3f} @ f{wasm_eval['max_y_frame']}")
    es = wasm_eval["end_state"]
    print(f"End state:   pos=({es['pos'][0]:.3f}, {es['pos'][1]:.3f}, {es['pos'][2]:.3f}) act={es['action']} fv={es['fv']:.2f} grounded={wasm_eval['end_grounded']} rng={es['rng']:#06x} gt={es['gt']}")
    print(f"N64 parity:  {'PASS' if exact_match else 'FAIL'} ({p_res['exact_xyz_action']}/{p_res['inputs']} exact float32 XYZ+act+RNG+GT+yaw+lvl+stars+hold; diffs={p_res['first_differences']})")
    print("==========================================================\n")
    assert exact_match, f"Parity mismatch: {p_res}"
    return {
        "out_m64": str(out_m64),
        "sha256": sha256,
        "wasm": wasm_eval,
        "n64_summary": n64_summary,
        "parity": p_res,
        "exact_match": exact_match,
    }


def main():
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    raw = ins.T17_M64.read_bytes()[1024:]
    prefix = list(struct.iter_unpack(">Hbb", raw))
    print(f"Loaded Ascent17 prefix: {len(prefix)} inputs")

    ok18a = False
    for xd in (4000.0, 4020.0, 4040.0, 4060.0, 4080.0, 4100.0, 4120.0):
        ok18a, pads_18a, info18a = solve_18a_bobomb_gap(gen, prefix, target_x_drop=xd, target_z_drop=6016.6, verbose=True)
        print(f"[18A RESULT xd={xd}] ok={ok18a} len={len(pads_18a)} info={info18a}")
        if ok18a:
            break
    if not ok18a:
        return

    full_18a = prefix + pads_18a
    ok18b = False
    for pw in (160, 162, 158, 165, 155, 170, 150, 145):
        for dd in (1100.0, 1080.0, 1120.0, 1150.0, 1050.0):
            ok18b, pads_18b, info18b = solve_18b_goomba_bulldoze_to_ascent18(
                gen, full_18a, bulldoze_target_x=-2020.0, dive_dist=dd, pre_wait_frames=pw, verbose=(dd == 1100.0)
            )
            if ok18b:
                print(f"[18B RESULT pw={pw} dd={dd}] ok={ok18b} len={len(pads_18b)} info={info18b}")
                break
        if ok18b:
            break
    if not ok18b:
        print("18B failed across sweep")
        return

    full_18b = full_18a + pads_18b
    settle_pads = settle_on_deck(gen, full_18b, min_x_margin=-2480.0)
    full_t18 = full_18b + settle_pads
    print(f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT18 (Y=6588) SETTLED IN {len(full_t18)} INPUTS!! ***")
    export_and_dual_verify(gen, full_t18, OUT_T18_M64, raw)


if __name__ == "__main__":
    main()
