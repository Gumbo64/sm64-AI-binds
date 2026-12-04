#!/usr/bin/env python3
"""Generate clean Frame-0 JP WASM-verified reach seeds for already-7/7-completed hub edges
(where `Painting::Enter` is skipped by `painting.rs:258`), then polish each with
`atlas_search --mode speedup` on 1T (`nice -n 10`) and update `runs/hub_matrix/scout-3/edges.json`."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/scouts/scout-3")
import jp_core
from sm64_binds.Sm64Game import GamePad
import solve_hub_matrix_scout3 as shms

BASE_DIR = shms.BASE_DIR
ATLAS_BIN = shms.ATLAS_BIN
JP_ROM = shms.JP_ROM
OUT_ROOT = shms.OUT_ROOT

BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_START = 0x1000


def steer_pad(sj: Any, tx: float, tz: float, btn: int = 0, mag: float = 80.0) -> GamePad:
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    sx = max(-127, min(127, sx))
    sy = max(-127, min(127, sy))
    return GamePad(btn, sx, sy)


def write_m64_from_seed(seed_m64: str, extra_pads: List[GamePad], out_m64: str) -> None:
    import struct
    with open(seed_m64, "rb") as f:
        raw = bytearray(f.read())
    hdr = bytearray(raw[:0x400])
    body = bytearray(raw[0x400:])
    for p in extra_pads:
        body += struct.pack(">Hbb", p.button & 0xFFFF, int(p.stick_x), int(p.stick_y))
    n = len(body) // 4
    struct.pack_into("<I", hdr, 0x18, n)
    struct.pack_into("<I", hdr, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", hdr, 0xE8, 0x004A)
    with open(out_m64, "wb") as f:
        f.write(hdr)
        f.write(body)


# Waypoint action specs: (tx, tz, tol, mode)
# mode: "walk" (run/long-jump toward point), "door" (walk straight through door, no jump),
#       "jump" (run & periodic A jump into painting/alcove), "pool" (run straight into floor pool)
WAYPOINT_PLANS: Dict[str, Dict[str, Any]] = {
    "2f_wdw_to_thi": {
        "dst_level": 13,
        "dst_area": 1,
        "max_frames": 1400,
        "waypoints": [
            (-1300.0, 935.0, 220.0, "walk"),    # leave WDW open alcove west!
            (-1955.0, 1478.0, 220.0, "walk"),   # open 2F walkway toward THI door
            (-2420.0, 1828.0, 100.0, "door"),   # align with THI room door (-2695,1203,1828)
            (-3050.0, 1828.0, 160.0, "door"),   # through THI room door
            (-4550.0, 1828.0, 260.0, "walk"),   # center of THI hallway
            (-4750.0, 0.0, 300.0, "walk"),      # head north toward THI Huge
            (-4800.0, -2400.0, 260.0, "walk"),  # approach THI Huge painting
            (-4800.0, -3450.0, 120.0, "jump"),  # jump into THI Huge painting (13.1)
        ],
    },
    "2f_sl_to_ttm": {
        "dst_level": 36,
        "dst_area": 1,
        "max_frames": 1200,
        "waypoints": [
            (2700.0, 1200.0, 220.0, "walk"),    # leave SL painting alcove
            (1950.0, 1828.0, 120.0, "door"),    # approach SL door
            (1300.0, 1828.0, 160.0, "door"),    # through SL door into 2F hall
            (-676.0, 3200.0, 200.0, "walk"),    # toward TTM wall
            (-676.0, 3900.0, 100.0, "jump"),    # jump into TTM painting (36.1)
        ],
    },
    "2f_sl_to_thi": {
        "dst_level": 13,
        "dst_area": 1,
        "max_frames": 1800,
        "waypoints": [
            (2700.0, 1200.0, 220.0, "walk"),
            (1950.0, 1828.0, 120.0, "door"),
            (1300.0, 1828.0, 160.0, "door"),
            (800.0, 3200.0, 240.0, "walk"),     # wide south path behind TTM (zero WDW / zero stairs!)
            (-1500.0, 3200.0, 240.0, "walk"),
            (-2200.0, 2200.0, 200.0, "door"),
            (-2420.0, 1828.0, 100.0, "door"),
            (-3050.0, 1828.0, 160.0, "door"),
            (-4550.0, 1828.0, 260.0, "walk"),
            (-4750.0, 0.0, 300.0, "walk"),
            (-4800.0, -2400.0, 260.0, "walk"),
            (-4800.0, -3450.0, 120.0, "jump"),
        ],
    },
    "2f_sl_to_3f_stairs": {
        # Reaches 3F clock room near RR climb corner (-1480, 2253, 7150); then explore enters RR (15.1)!
        "dst_level": 6,
        "dst_area": 2,
        "goal_y_min": 2200.0,
        "goal_z_min": 6800.0,
        "explore_after_reach": True,
        "max_frames": 1500,
        "waypoints": [
            (2700.0, 1200.0, 220.0, "walk"),
            (1950.0, 1828.0, 120.0, "door"),
            (1300.0, 1828.0, 160.0, "door"),
            (400.0, 1450.0, 180.0, "door"),
            (-204.0, 1700.0, 140.0, "door"),    # align with bottom of 2F->3F stairs (x=-204)
            (-204.0, 4200.0, 180.0, "door"),    # straight up stairs!
            (-204.0, 4550.0, 100.0, "door"),    # approach 50* Star Door (-204,2253,4762)
            (-204.0, 5150.0, 160.0, "door"),    # through 50* Star Door
            (-1025.0, 6900.0, 200.0, "door"),   # across 3F Clock Room toward RR climb corner!
            (-1480.0, 7150.0, 140.0, "door"),
        ],
    },
    "basement_ssl_to_hmc": {
        "dst_level": 7,
        "dst_area": 1,
        "max_frames": 1300,
        "waypoints": [
            (-2840.0, -2300.0, 200.0, "walk"),  # straight north out of SSL corridor!
            (-2550.0, -2950.0, 220.0, "walk"),  # around corner into main basement hall
            (-1000.0, -3400.0, 240.0, "walk"),  # stay north of recessed pit!
            (0.0, -3112.0, 200.0, "walk"),      # exact hmc_lll corridor!
            (565.0, -2803.0, 160.0, "jump"),    # jump up onto HMC y=-1074 terrace!
            (880.0, -2661.0, 100.0, "door"),    # align with HMC room door (1126,-1074,-2661)
            (1450.0, -2661.0, 160.0, "door"),   # through HMC door
            (2950.0, -2661.0, 200.0, "walk"),   # long-jump/walk across HMC terrace to east side
            (2496.0, -2337.0, 140.0, "walk"),   # plunge right into HMC pool (2496,-1689,-2337)!
        ],
    },
    "basement_hmc_de_pause_lobby": {
        "dst_level": 6,
        "dst_area": 1,
        "pause_exit_level": 7,
        "max_frames": 900,
        "waypoints": [
            (2483.0, -2350.0, 180.0, "walk"),   # from HMC exit (3359,-1279,-2662) toward pool
            (2483.0, -1894.0, 120.0, "pool"),   # jump straight into HMC pool
        ],
    },
    "1f_bob_to_wf": {
        "dst_level": 24,
        "dst_area": 1,
        "max_frames": 1300,
        "waypoints": [
            (-3360.0, -793.0, 90.0, "door"),    # align with BoB door (-3122,205,-793)
            (-2750.0, -793.0, 160.0, "door"),   # through BoB door into Lobby
            (-2200.0, 650.0, 220.0, "door"),    # south around central Lobby stairs!
            (0.0, 650.0, 200.0, "door"),
            (256.0, -400.0, 140.0, "door"),     # stay on y=0 Lobby floor (west of JRB ledge)!
            (256.0, -840.0, 80.0, "door"),      # align with WF 1* door (256,0,-1074)
            (256.0, -1400.0, 160.0, "door"),    # through WF 1* door
            (260.0, -3600.0, 200.0, "walk"),    # down WF stairs
            (260.0, -4550.0, 120.0, "jump"),    # jump into WF painting (24.1)
        ],
    },
    "1f_ccm_to_wf": {
        "dst_level": 24,
        "dst_area": 1,
        "max_frames": 1300,
        "waypoints": [
            (-2303.0, -2500.0, 180.0, "jump"),  # up CCM stairs
            (-2303.0, -1300.0, 80.0, "door"),   # align with CCM 3* door (-2303,0,-1074)
            (-2303.0, -750.0, 140.0, "door"),   # through CCM door into Lobby
            (-1900.0, 650.0, 220.0, "door"),    # south around central Lobby stairs!
            (0.0, 650.0, 200.0, "door"),
            (256.0, -400.0, 140.0, "door"),     # stay on y=0 Lobby floor!
            (256.0, -840.0, 80.0, "door"),      # align with WF 1* door (256,0,-1074)
            (256.0, -1400.0, 160.0, "door"),    # through WF 1* door
            (260.0, -3600.0, 200.0, "walk"),    # down WF stairs
            (260.0, -4550.0, 120.0, "jump"),    # jump into WF painting (24.1)
        ],
    },
    "1f_ccm_to_bob": {
        "dst_level": 9,
        "dst_area": 1,
        "max_frames": 1300,
        "waypoints": [
            (-2303.0, -2500.0, 180.0, "jump"),  # up CCM stairs
            (-2303.0, -1300.0, 80.0, "door"),   # align with CCM 3* door (-2303,0,-1074)
            (-2303.0, -750.0, 140.0, "door"),   # through CCM door into Lobby
            (-2500.0, 100.0, 180.0, "door"),    # south to BoB ramp/stairs!
            (-3000.0, -200.0, 180.0, "door"),   # up BoB stairs to y=205
            (-2920.0, -793.0, 80.0, "door"),    # align with BoB 0* door (-3122,205,-793)
            (-3450.0, -793.0, 160.0, "door"),   # through BoB door
            (-4500.0, -465.0, 220.0, "walk"),   # into BoB room
            (-5250.0, -465.0, 120.0, "jump"),   # jump into BoB painting (9.1)
        ],
    },
    "1f_wf_to_bbh": {
        # Reaches Courtyard L26A1 first; then atlas_search --mode explore handles Big Boo -> BBH Cage!
        "dst_level": 26,
        "dst_area": 1,
        "explore_after_reach": True,
        "max_frames": 1300,
        "waypoints": [
            (256.0, -2600.0, 160.0, "jump"),    # full-height jump up WF room step (-306 -> 0)!
            (256.0, -1300.0, 80.0, "door"),     # align with WF 1* door (256,0,-1074)
            (256.0, -750.0, 140.0, "door"),     # through WF door into Lobby
            (-160.0, -640.0, 90.0, "door"),     # align with right hallway door (-271,0,-824)
            (-420.0, -1100.0, 160.0, "door"),   # through hallway door into back corridor
            (-1023.0, -2800.0, 220.0, "walk"),  # down back corridor toward Courtyard
            (-1023.0, -4920.0, 90.0, "door"),   # align with Courtyard warp door (-1023,-101,-5170)
            (-1023.0, -5400.0, 140.0, "door"),  # through Courtyard warp door -> L26A1!
        ],
    },
    "1f_jrb_to_2f_ttm": {
        "dst_level": 36,
        "dst_area": 1,
        "max_frames": 2200,
        "waypoints": [
            (2800.0, -229.0, 200.0, "walk"),    # out of JRB room
            (1310.0, -229.0, 80.0, "door"),     # align with JRB 3* door (1075,205,-229)
            (720.0, -229.0, 140.0, "door"),     # through JRB door into Lobby
            (-1023.0, 850.0, 80.0, "door"),     # dead-center south of central Lobby stairs!
            (-1023.0, -840.0, 90.0, "door"),    # straight up stairs to Key 2 door (-1023,512,-1074)
            (-1023.0, -1350.0, 140.0, "door"),  # through Key 2 door -> L6A2!
        ],
        "waypoints_area2": [
            (-946.0, 1600.0, 140.0, "door"),    # north to base of 2F spiral stairs
            (-1410.0, 1600.0, 120.0, "door"),   # wrap WEST around spiral stairs
            (-1660.0, 2000.0, 140.0, "door"),   # continue CCW (y=973)
            (-1150.0, 2180.0, 160.0, "door"),   # south side of spiral (y=1101)
            (-800.0, 2000.0, 220.0, "door"),    # east side of spiral (y=1152 -> 1203!)
            (-997.0, 1350.0, 80.0, "door"),     # align with 2F stairwell wooden door (-997,1203,1178)!
            (-997.0, 850.0, 150.0, "door"),     # walk NORTH through 2F stairwell door into main 2F hall!
            (650.0, 1200.0, 220.0, "door"),     # around east side of 2F hall
            (650.0, 3200.0, 220.0, "door"),     # south to TTM hall
            (-676.0, 3200.0, 180.0, "walk"),    # running approach to TTM painting (same as 2f_sl_to_ttm!)
            (-676.0, 3920.0, 100.0, "jump"),    # running jump into TTM painting (36.1)!
        ],
    },
}


def generate_waypoint_seed(spec: Dict[str, Any], out_m64: str) -> Tuple[bool, int, str]:
    """Run deterministic JP WASM waypoint controller from exact end of seed_m64."""
    name = spec["name"]
    plan = WAYPOINT_PLANS[name]
    dst_lv = plan["dst_level"]
    dst_ar = plan["dst_area"]
    pause_lv = plan.get("pause_exit_level")

    _hs, seed_pads = jp_core.load_m64(spec["seed_m64"])
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in seed_pads:
        g.step_game(p)

    wps = plan["waypoints"]
    wps_a2 = plan.get("waypoints_area2")
    switched_a2 = False
    wp_idx = 0
    extra: List[GamePad] = []
    pause_phase = 0
    in_pause_course_f = 0

    for t in range(plan["max_frames"]):
        lv, ar = sj.level, sj.area
        if wps_a2 is not None and not switched_a2 and lv == 6 and ar == 2:
            wps = wps_a2
            wp_idx = 0
            switched_a2 = True
        # Check goal reached!
        goal_ok = (
            lv == dst_lv
            and ar == dst_ar
            and (pause_lv is None or pause_phase > 0)
            and sj.pos[1] >= plan.get("goal_y_min", -1e9)
            and sj.pos[2] >= plan.get("goal_z_min", -1e9)
        )
        if goal_ok:
            # Add 2 trailing frames
            for _ in range(2):
                p0 = GamePad(0, 0, 0)
                g.step_game(p0)
                extra.append(p0)
            write_m64_from_seed(spec["seed_m64"], extra, out_m64)
            return True, t, f"reached {dst_lv}.{dst_ar} in {t}f"

        # Handle Act Select screen (level == target or pause_lv, area == 2, never Castle L6!)
        target_course = pause_lv if pause_lv is not None else dst_lv
        if target_course != 6 and lv == target_course and ar == 2:
            # Mash A on even frames to pick Act 1 ASAP
            btn = BTN_A if (t % 2 == 0) else 0
            p = GamePad(btn, 0, 0)
            g.step_game(p)
            extra.append(p)
            continue

        # Auto-dismiss Save & Continue dialog (ACT_EXIT_LAND_SAVE_DIALOG = 0x00001327)!
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(BTN_A if (t % 2 == 0) else 0, 0, 0)
            g.step_game(p)
            extra.append(p)
            continue

        # Handle Pause -> Exit Course inside pause_lv!
        if pause_lv is not None and lv == pause_lv and ar == 1:
            in_pause_course_f += 1
            if pause_phase == 0:
                if in_pause_course_f >= 25 and (sj.action & 0x00800000 or sj.action in (0x0C400201, 0x0C400202, 0x0C400203, 0x04000440)):
                    pause_phase = 1
                    p = GamePad(BTN_START, 0, 0)
                else:
                    p = GamePad(0, 0, 0)
            elif pause_phase == 1:
                pause_phase = 2
                p = GamePad(0, 0, 0)
            elif pause_phase in (2, 3):
                pause_phase += 1
                p = GamePad(0, 0, -127)
            elif pause_phase == 4:
                pause_phase = 5
                p = GamePad(0, 0, 0)
            elif pause_phase == 5:
                pause_phase = 6
                p = GamePad(BTN_A, 0, 0)
            else:
                # Mash START/A in case pause menu opened 1f later
                pause_phase += 1
                if (pause_phase - 6) % 10 == 0:
                    p = GamePad(BTN_START, 0, 0)
                elif (pause_phase - 6) % 10 in (2, 3):
                    p = GamePad(0, 0, -127)
                elif (pause_phase - 6) % 10 == 5:
                    p = GamePad(BTN_A, 0, 0)
                else:
                    p = GamePad(0, 0, 0)
            g.step_game(p)
            extra.append(p)
            continue

        # Advance waypoint if within tolerance
        while wp_idx < len(wps) - 1:
            tx, tz, tol, _ = wps[wp_idx]
            d = math.hypot(sj.pos[0] - tx, sj.pos[2] - tz)
            if d <= tol:
                wp_idx += 1
            else:
                break

        tx, tz, tol, mode = wps[wp_idx]
        btn = 0
        if mode == "jump":
            # Full-height jump (hold A for 10f so Mario clears 205u ledges & enters paintings!)
            if t % 22 < 10:
                btn = BTN_A
        elif mode == "pool":
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < 350.0 and (t % 20 in (0, 1, 2)):
                btn = BTN_A
        elif mode == "walk":
            # Occasional long jump when moving fast on open floor
            if t % 35 == 10:
                btn = BTN_Z
            elif t % 35 == 11:
                btn = BTN_Z | BTN_A
        p = steer_pad(sj, tx, tz, btn=btn, mag=80.0)
        g.step_game(p)
        extra.append(p)

    return False, plan["max_frames"], f"stuck at wp={wp_idx}/{len(wps)} L{sj.level}A{sj.area} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})"


def polish_waypoint_edge(spec: Dict[str, Any], speedup_min: float) -> Dict[str, Any]:
    name = spec["name"]
    out_dir = os.path.join(OUT_ROOT, name)
    os.makedirs(out_dir, exist_ok=True)
    atlas_path = os.path.join(out_dir, "atlas.json")
    seed_reach_m64 = os.path.join(out_dir, "waypoint_seed.m64")
    speed_dir = os.path.join(out_dir, "speedup_run")
    best_m64 = os.path.join(out_dir, "best.m64")
    flat_m64 = os.path.join(OUT_ROOT, f"{name}.m64")

    t0 = time.time()
    ok, raw_dt, msg = generate_waypoint_seed(spec, seed_reach_m64)
    seed_sec = round(time.time() - t0, 1)
    print(f"  [waypoint] {name}: ok={ok} ({msg}, {seed_sec}s)", flush=True)
    if not ok:
        return {"edge_name": name, "batch": spec["batch"], "verified": False, "error": msg}

    dst_lv = spec["dst_level"]
    dst_ar = spec.get("dst_area", 1)
    req_via = spec.get("require_via_level")
    plan = WAYPOINT_PLANS[name]

    # Build atlas
    atlas = shms.make_hub_edge_atlas(spec)
    with open(atlas_path, "w") as f:
        json.dump(atlas, f, indent=2)

    if plan.get("explore_after_reach"):
        # Run focused --mode explore from the intermediate waypoint_seed!
        explore_dir = os.path.join(out_dir, "explore_run")
        if os.path.exists(explore_dir):
            shutil.rmtree(explore_dir)
        explore_m64 = os.path.join(out_dir, "explore.m64")
        if os.path.exists(explore_m64):
            os.remove(explore_m64)
        explore_atlas_path = os.path.join(out_dir, "explore_atlas.json")
        # For 2f_sl_to_3f_stairs, focus strictly on 3F Clock Room -> RR alcove (y >= 2200, z >= 4800)!
        if name == "2f_sl_to_3f_stairs":
            exp_atlas = {
                "name": f"explore_{name}",
                "version": "jp",
                "config": {
                    "tech": "all",
                    "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
                    "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait"],
                    "directive_weights": {
                        "Painting::Enter": 100.0,
                        "Tech::Climb3F": 85.0,
                        "WarpHole::Enter": 35.0,
                        "StarDoor::Enter": 0.0,
                        "Door::Enter": 0.0,
                        "TtcClock::EnterAt": 0.0,
                        "SecretEntrance::Enter": 0.0,
                        "BowserStage::Enter": 0.0,
                        "Star::Collect": 0.0,
                        "Npc::Talk": 0.0,
                    },
                },
                "atlas": {
                    "kind": "Root",
                    "name": "Root_3f_rr",
                    "params": {"grid_log2": 10},
                    "children": [
                        {
                            "kind": "Stage",
                            "name": "ClockRoom3F_To_RR",
                            "params": {
                                "level": 6,
                                "area": 2,
                                "min_stars": spec["seed_stars"],
                                "grid_log2": 7,
                                "y_grid_log2": 7,
                                "stage_bonus": 40,
                                "progress": {
                                    "kind": "thresholds",
                                    "steps": [
                                        {"min_y": 2150.0, "min_z": 4900.0, "bonus": 80},
                                        {"max_x": -1200.0, "min_y": 2200.0, "bonus": 115},
                                        {"max_x": -1700.0, "min_y": 2500.0, "bonus": 155},
                                        {"max_x": -2500.0, "min_y": 2700.0, "bonus": 195},
                                    ],
                                },
                            },
                            "children": [],
                        },
                        {
                            "kind": "Stage",
                            "name": "TargetActSelect_RR",
                            "params": {"level": 15, "area": 2, "min_stars": spec["seed_stars"], "grid_log2": 10, "y_grid_log2": 10, "stage_bonus": 200},
                            "children": [],
                        },
                        {
                            "kind": "Stage",
                            "name": "Target_RR",
                            "params": {"level": 15, "area": 1, "min_stars": spec["seed_stars"], "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 320},
                            "children": [],
                        },
                    ],
                },
            }
            with open(explore_atlas_path, "w") as f:
                json.dump(exp_atlas, f, indent=2)
        elif name == "1f_jrb_to_2f_ttm":
            exp_atlas = {
                "name": f"explore_{name}",
                "version": "jp",
                "config": {
                    "tech": "all",
                    "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
                    "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait"],
                    "directive_weights": {
                        "Painting::Enter": 100.0,
                        "Door::Enter": 0.0,
                        "KeyDoor::Enter": 0.0,
                        "StarDoor::Enter": 0.0,
                        "Star::Collect": 0.0,
                        "Npc::Talk": 0.0,
                    },
                },
                "atlas": {
                    "kind": "Root",
                    "name": "Root_2f_ttm",
                    "params": {"grid_log2": 10},
                    "children": [
                        {
                            "kind": "Stage",
                            "name": "Upstairs2F_To_TTM",
                            "params": {
                                "level": 6,
                                "area": 2,
                                "min_stars": spec["seed_stars"],
                                "grid_log2": 7,
                                "y_grid_log2": 7,
                                "stage_bonus": 60,
                                "progress": {
                                    "kind": "thresholds",
                                    "steps": [
                                        {"min_y": 750.0, "bonus": 30},
                                        {"min_y": 1150.0, "bonus": 70},
                                        {"min_y": 1180.0, "min_z": 3300.0, "bonus": 110},
                                    ],
                                },
                            },
                            "children": [],
                        },
                        {
                            "kind": "Stage",
                            "name": "TargetActSelect_TTM",
                            "params": {"level": 36, "area": 2, "min_stars": spec["seed_stars"], "grid_log2": 10, "y_grid_log2": 10, "stage_bonus": 200},
                            "children": [],
                        },
                        {
                            "kind": "Stage",
                            "name": "Target_TTM",
                            "params": {"level": 36, "area": 1, "min_stars": spec["seed_stars"], "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 320},
                            "children": [],
                        },
                    ],
                },
            }
            with open(explore_atlas_path, "w") as f:
                json.dump(exp_atlas, f, indent=2)
        else:
            explore_atlas_path = atlas_path

        _hs, orig_seed_pads = jp_core.load_m64(spec["seed_m64"])
        n_seed = len(orig_seed_pads)
        env_ex = os.environ.copy()
        env_ex["RAYON_NUM_THREADS"] = "1"
        env_ex["OSS_SAVE_BUDGET_MB"] = "256"
        env_ex["OSS_TRIAL_GOAL"] = f"zone:{dst_lv}.{dst_ar}"
        env_ex["OSS_TRIAL_FROM"] = str(n_seed)
        env_ex["OBRRT_PAINTING_FAST"] = "1"
        env_ex["OBRRT_FAST_MODAL"] = "1"
        t_ex = time.time()
        subprocess.run([
            "nice", "-n", "10", ATLAS_BIN,
            explore_atlas_path, "1.10", "42",
            "--mode", "explore",
            "--rom", JP_ROM,
            "--seed", seed_reach_m64,
            "--out", explore_dir,
            "--export-m64", explore_m64,
        ], env=env_ex, capture_output=True, text=True)
        seed_sec = round(seed_sec + (time.time() - t_ex), 1)
        if not os.path.exists(explore_m64):
            return {"edge_name": name, "batch": spec["batch"], "verified": False, "error": "explore_after_reach produced no m64"}
        shms.fix_jp_m64_header(explore_m64)
        seed_reach_m64 = explore_m64

    v_raw = shms.verify_edge_frame0(seed_reach_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)
    if not v_raw["reached"]:
        return {"edge_name": name, "batch": spec["batch"], "verified": False, "error": f"waypoint/explore verify failed: {v_raw}"}

    n_seed = v_raw["seed_frames"]
    hit_f = v_raw["dst_state"]["frame"]

    env_sp = os.environ.copy()
    env_sp["RAYON_NUM_THREADS"] = "1"
    env_sp["OSS_SAVE_BUDGET_MB"] = "256"
    env_sp["OSS_TRIAL_GOAL"] = f"zone:{dst_lv}.{dst_ar}"
    env_sp["OSS_TRIAL_FROM"] = str(n_seed)
    env_sp["OSS_SPEED_FROM"] = str(n_seed)
    env_sp["OSS_SPEED_TO"] = str(hit_f + 5)
    env_sp["OSS_CORRIDOR"] = "0"
    env_sp["OSS_SPEED_EXPLORE"] = "0.35"
    env_sp["OBRRT_PAINTING_FAST"] = "1"
    env_sp["OBRRT_FAST_MODAL"] = "1"

    t1 = time.time()
    cmd_sp = [
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(speedup_min), "101",
        "--mode", "speedup",
        "--rom", JP_ROM,
        "--load-m64", seed_reach_m64,
        "--out", speed_dir,
        "--export-m64", best_m64,
    ]
    subprocess.run(cmd_sp, env=env_sp, capture_output=True, text=True)
    sp_sec = round(time.time() - t1, 1)

    chosen_src = seed_reach_m64
    v_best = v_raw
    if os.path.exists(best_m64):
        shms.fix_jp_m64_header(best_m64)
        v_sp = shms.verify_edge_frame0(best_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)
        if v_sp["reached"] and v_sp["dst_state"]["frame"] < v_raw["dst_state"]["frame"]:
            chosen_src = best_m64
            v_best = v_sp

    final_frames = v_best["dst_state"]["frame"] + 2
    tmp_trim = os.path.join(out_dir, "_trimmed.m64")
    if not v_best["pref_ok"]:
        shms.trim_m64(chosen_src, tmp_trim, final_frames, exact_seed_path=spec["seed_m64"])
        v_ex = shms.verify_edge_frame0(tmp_trim, spec["seed_m64"], dst_lv, dst_ar, req_via)
        if v_ex["passed"]:
            shms.trim_m64(tmp_trim, best_m64, v_ex["dst_state"]["frame"] + 2)
            os.remove(tmp_trim)
        else:
            shms.trim_m64(seed_reach_m64, best_m64, v_raw["dst_state"]["frame"] + 2)
            os.remove(tmp_trim)
    else:
        shms.trim_m64(chosen_src, tmp_trim, final_frames)
        shutil.move(tmp_trim, best_m64)
    shutil.copy2(best_m64, flat_m64)

    v_final = shms.verify_edge_frame0(flat_m64, spec["seed_m64"], dst_lv, dst_ar, req_via)
    ds = v_final["dst_state"]
    meta = {
        "edge_name": name,
        "batch": spec["batch"],
        "from_checkpoint_m64": os.path.relpath(spec["seed_m64"], BASE_DIR),
        "best_m64": os.path.relpath(flat_m64, BASE_DIR),
        "best_m64_subdir": os.path.relpath(best_m64, BASE_DIR),
        "target_zone": f"{dst_lv}.{dst_ar}",
        "verified": v_final["passed"],
        "pref_ok": v_final["pref_ok"],
        "prefix_match": v_final["prefix_match"],
        "crc": v_final["crc"],
        "country": v_final["country"],
        "start_f": n_seed,
        "end_f": ds["frame"] if ds else None,
        "dur_f": ds["edge_frames_to_course"] if ds else None,
        "explore_frames_to_course": v_raw["dst_state"]["edge_frames_to_course"],
        "best_frames_to_course": ds["edge_frames_to_course"] if ds else None,
        "best_frames_to_act_select": ds["edge_frames_to_act_select"] if ds else None,
        "speedup_saved_f": (
            v_raw["dst_state"]["edge_frames_to_course"] - ds["edge_frames_to_course"]
            if ds else 0
        ),
        "start_stars": v_final["start_stars"],
        "start_pos": v_final["start_pos"],
        "end_pos": ds["pos"] if ds else None,
        "end_act": f"0x{ds['act']:x}" if ds else None,
        "rng": ds["rng"] if ds else None,
        "gt": ds["gt"] if ds else None,
        "ttc_speed": ds["ttc_speed"] if ds else None,
        "explore_sec": seed_sec,
        "speedup_sec": sp_sec,
        "method": "waypoint_seed+speedup",
    }
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edges", nargs="*", default=list(WAYPOINT_PLANS.keys()))
    ap.add_argument("--speedup-min", type=float, default=0.55)
    ap.add_argument("--seed-only", action="store_true")
    args = ap.parse_args()

    spec_by_name = {s["name"]: s for s in shms.ALL_SPECS}
    by_name = shms.load_existing_edges()
    for nm in args.edges:
        if nm not in WAYPOINT_PLANS:
            print(f"[SKIP] unknown waypoint edge {nm}")
            continue
        spec = spec_by_name[nm]
        if args.seed_only:
            out_dir = os.path.join(OUT_ROOT, nm)
            os.makedirs(out_dir, exist_ok=True)
            seed_m64 = os.path.join(out_dir, "waypoint_seed.m64")
            ok, dt, msg = generate_waypoint_seed(spec, seed_m64)
            print(f"[SEED-ONLY] {nm}: ok={ok} dt={dt} ({msg})", flush=True)
            continue
        print(f"=== Waypoint+Speedup {nm} ===", flush=True)
        res = polish_waypoint_edge(spec, args.speedup_min)
        prev = by_name.get(nm)
        if prev and prev.get("verified"):
            if not res.get("verified") or (res.get("dur_f") or 10**9) > (prev.get("dur_f") or 10**9):
                print(f"[KEEP PREV] {nm}: prev={prev.get('dur_f')}f vs new={res.get('dur_f')}f", flush=True)
                continue
        by_name[nm] = res
        shms.save_edges(by_name)
        print(
            f"[DONE] {nm}: verified={res.get('verified')} "
            f"raw={res.get('explore_frames_to_course')}f -> best={res.get('best_frames_to_course')}f "
            f"(act_sel={res.get('best_frames_to_act_select')}f, saved={res.get('speedup_saved_f')}f, "
            f"pref={res.get('prefix_match')}, rng={res.get('rng')})",
            flush=True,
        )


if __name__ == "__main__":
    main()
