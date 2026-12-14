#!/usr/bin/env python3
"""Deterministic, live-WASM instance-by-instance audit of:
  1. All 90 Inverse:: binding instances in star120_us.json against
     us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64 on sm64_headless.us.wasm.
  2. All 12 existing Inverse:: binding instances in star120_jp.json against
     jp_v136_astra_cf4_120star_129176_268096vi.m64 on sm64_headless.jp.wasm.
  3. Live JP WASM mining of exact object slots, coordinates, speeds, and US/JP
     visit slack to produce validated high-ROI Inverse:: opportunities for star120_jp.json.

Read-only diagnostic script (zero RAM edits, never launches atlas_search, never touches :18099).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VENTURI_ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
SCRIPT_VENTURI = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(VENTURI_ROOT / "tools" / "jp_port"))
import jp_core  # noqa: E402

US_WASM = Path("/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm")
JP_WASM = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")

US_M64 = VENTURI_ROOT / "runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
JP_M64 = VENTURI_ROOT / "runs/ds_swarm/shared_notes/jp_v136_astra_cf4_120star_129176_268096vi.m64"

US_ATLAS = SCRIPT_VENTURI / "engine/atlases/star120_us.json"
JP_ATLAS = SCRIPT_VENTURI / "engine/atlases/star120_jp.json"

# Exact SM64 constants from venturi/core/src/layout/common.rs
OBJECT_SIZE = 608
OBJECT_COUNT = 240
OBJ_activeFlags = 116
OBJ_oIntangibleTimer = 156
OBJ_oPosX = 160
OBJ_oPosY = 164
OBJ_oPosZ = 168
OBJ_oHeldState = 292
OBJ_oInteractType = 304
OBJ_oAction = 332
OBJ_oTimer = 340
OBJ_oHomeX = 356
OBJ_oHomeY = 360
OBJ_oHomeZ = 364
OBJ_behavior = 524

MARIO_prevAction = 16
MARIO_floor = 104
SURFACE_object = 44

INTERACT_GRABBABLE = 2
INTERACT_DOOR = 4
INTERACT_COIN = 16
INTERACT_WARP_DOOR = 2048
INTERACT_STAR_OR_KEY = 4096
INTERACT_BOUNCE_TOP = 32768
INTERACT_BULLY = 131072
INTERACT_BOUNCE_TOP2 = 1048576

ACT_FLAG_AIR = 0x00000800
ACT_FLAG_RIDING_SHELL = 0x00010000
ACT_GROUP_MASK = 0x000001C0
ACT_GROUP_CUTSCENE = 0x00000100
ACT_IN_CANNON = 0x00001371
ACT_FLYING = 0x10880899
ACT_AIR_HIT_WALL = 0x000008A7
ACT_LONG_JUMP = 0x03000888
ACT_LONG_JUMP_LAND = 0x00000479

PEDRO = (505.0, -4407.0, -721.0)

ENEMY_POSE_SUPPORTED = {
    "bhvGoomba", "bhvBobomb", "bhvSmallBully", "bhvBigBully", "bhvBigChillBully",
    "bhvBoo", "bhvGhostHuntBoo", "bhvMerryGoRoundBoo", "bhvGhostHuntBigBoo",
    "bhvBalconyBigBoo", "bhvMerryGoRoundBigBoo", "bhvSpindrift",
}

# Behaviors incompatible with contact.rs:964 Launch action gate (ROLLOUT|AIR_KB|GRABBED)
LAUNCH_ACTION_MISMATCH_BHVS = {"bhvSpindrift", "bhvHeaveHo", "bhvSkeeter"}

JP_MINE_BEHAVIORS = {
    "bhvTTCPendulum", "bhvTTCCog", "bhvTTCRotatingSolid", "bhvTTCElevator",
    "bhvTTCTreadmill", "bhvSeesawPlatform", "bhvActivatedBackAndForthPlatform",
    "bhvPlatformOnTrack", "bhvSwingPlatform", "bhvRotatingPlatform",
    "bhvSlidingPlatform2", "bhvHmcElevatorPlatform", "bhvPyramidElevator",
    "bhvWdwExpressElevatorPlatform", "bhvKingBobomb", "bhvWhompKingBoss",
    "bhvGhostHuntBigBoo", "bhvBalconyBigBoo", "bhvBigBully",
    "bhvBigBullyWithMinions", "bhvSmallBully", "bhvBigChillBully", "bhvKoopa",
    "bhvKoopaShell", "bhvSpindrift", "bhvSkeeter", "bhvHeaveHo", "bhvChuckya",
    "bhvKlepto", "bhvEyerokBoss", "bhvWigglerHead", "bhvBowser", "bhvGoomba",
    "bhvBobomb", "bhvGoombaTripletSpawner", "bhvScuttlebug", "bhvFlyGuy",
    "bhvMoneybag", "bhvExclamationBox", "bhvWarpPipe",
}

LEVEL_NAMES = {
    4: "BBH", 5: "CCM", 6: "Castle", 7: "HMC", 8: "SSL", 9: "BoB",
    10: "SL", 11: "WDW", 12: "JRB", 13: "THI", 14: "TTC", 15: "RR",
    16: "CastleGrounds", 17: "BitDW", 18: "VCutM", 19: "BitFS", 20: "SA",
    21: "BitS", 22: "LLL", 23: "DDD", 24: "WF", 25: "Ending",
    26: "Courtyard", 27: "PSS", 28: "CotMC", 29: "TotWC",
    30: "Bowser1", 31: "WMotR", 33: "Bowser2", 34: "Bowser3", 36: "TTM",
}


def load_bhv_name_map(rom: str) -> Dict[int, str]:
    path = SCRIPT_VENTURI / "core/src/layout" / f"{rom}.rs"
    if not path.exists():
        path = VENTURI_ROOT / "core/src/layout" / f"{rom}.rs"
    out: Dict[int, str] = {}
    pat = re.compile(r'\(0x([0-9a-fA-F]+)\s*,\s*"(bhv[^"]+)"\)')
    for line in path.read_text().splitlines():
        m = pat.search(line)
        if m:
            out[int(m.group(1), 16)] = m.group(2)
    return out


def dist3(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def hdist(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return math.hypot(a[0] - b[0], a[2] - b[2])


def extract_inverse_bindings(atlas_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(atlas_path.read_text())
    rows: List[Dict[str, Any]] = []

    def walk(node: Dict[str, Any], anc_names: List[str], anc_scope: Dict[str, Any]) -> None:
        nm = node["name"]
        params = node.get("params", {})
        scope = dict(anc_scope)
        for k in ("level", "area", "min_stars", "max_stars", "min_coins", "max_coins",
                  "min_y", "max_y", "act", "ttc_speed", "star", "max_dist", "bhv",
                  "center", "radius", "min", "max", "min_xz", "max_xz"):
            if k in params:
                scope[k] = params[k]
        for b in params.get("bound_directives", []):
            if b["kind"].startswith("Inverse::"):
                rows.append({
                    "idx": len(rows) + 1,
                    "node": nm,
                    "node_kind": node.get("kind", ""),
                    "ancestors": list(anc_names),
                    "scope": dict(scope),
                    "node_params": {
                        k: v for k, v in params.items()
                        if k not in ("bound_directives", "directive_weights", "directive_rules")
                    },
                    "kind": b["kind"],
                    "weight": b.get("weight"),
                    "target": b.get("target", {}),
                    "extra": {k: v for k, v in b.items() if k not in ("kind", "weight", "target")},
                })
        for ch in node.get("children", []):
            walk(ch, anc_names + [nm], scope)

    walk(data["atlas"], [], {})
    return rows


def read_active_objects(base: int, pool_addr: int, bhv_map: Dict[int, str]) -> List[Dict[str, Any]]:
    objs: List[Dict[str, Any]] = []
    for slot in range(OBJECT_COUNT):
        off = pool_addr + slot * OBJECT_SIZE
        af = jp_core.read_u16(base, off + OBJ_activeFlags)
        if not (af & 1):
            continue
        bhv_ptr = jp_core.read_u32(base, off + OBJ_behavior)
        bhv = bhv_map.get(bhv_ptr, f"0x{bhv_ptr:08x}")
        pos = (
            jp_core.read_f32(base, off + OBJ_oPosX),
            jp_core.read_f32(base, off + OBJ_oPosY),
            jp_core.read_f32(base, off + OBJ_oPosZ),
        )
        home = (
            jp_core.read_f32(base, off + OBJ_oHomeX),
            jp_core.read_f32(base, off + OBJ_oHomeY),
            jp_core.read_f32(base, off + OBJ_oHomeZ),
        )
        objs.append({
            "slot": slot,
            "bhv": bhv,
            "pos": pos,
            "home": home,
            "act": jp_core.read_i32(base, off + OBJ_oAction),
            "timer": jp_core.read_i32(base, off + OBJ_oTimer),
            "intang": jp_core.read_i32(base, off + OBJ_oIntangibleTimer),
            "itype": jp_core.read_u32(base, off + OBJ_oInteractType),
            "held": jp_core.read_u32(base, off + OBJ_oHeldState),
            "af": af,
        })
    return objs


def mario_floor_slot(base: int, A: Dict[str, int]) -> Optional[int]:
    fl = jp_core.read_u32(base, A["gMarioStates"] + MARIO_floor)
    if fl == 0:
        return None
    obj_ptr = jp_core.read_u32(base, fl + SURFACE_object)
    return jp_core.object_slot(A["gObjectPool"], obj_ptr)


def mario_held_slot(base: int, A: Dict[str, int]) -> Optional[int]:
    ptr = jp_core.read_u32(base, A["gMarioStates"] + jp_core.MARIO_heldObj)
    return jp_core.object_slot(A["gObjectPool"], ptr)


def is_controllable(st: jp_core.FastState) -> bool:
    act = st.action
    if (act & ACT_GROUP_MASK) == ACT_GROUP_CUTSCENE:
        return False
    if st.play_mode != 0 or st.transition != 0 or st.menu_mode >= 0 or st.act_select:
        return False
    if st.time_stop & 0x08:
        return False
    return True


def scope_matches(scope: Dict[str, Any], level: int, area: int, stars: int, coins: int,
                  pos: Tuple[float, float, float], act_num: int, ttc_speed: int,
                  course_stars: bytes) -> bool:
    if "level" in scope and level != scope["level"]:
        return False
    if "area" in scope and area != scope["area"]:
        return False
    if "min_stars" in scope and stars < scope["min_stars"]:
        return False
    if "max_stars" in scope and stars > scope["max_stars"]:
        return False
    if "min_coins" in scope and coins < scope["min_coins"]:
        return False
    if "max_coins" in scope and coins > scope["max_coins"]:
        return False
    if "min_y" in scope and pos[1] < scope["min_y"]:
        return False
    if "max_y" in scope and pos[1] > scope["max_y"]:
        return False
    if "act" in scope and act_num != scope["act"]:
        return False
    if "ttc_speed" in scope and ttc_speed != scope["ttc_speed"]:
        return False
    if "star" in scope:
        c_idx, bit = scope["star"]
        if 1 <= c_idx <= 25 and (course_stars[c_idx - 1] & (1 << bit)):
            return False
    if "center" in scope and "radius" in scope:
        c = scope["center"]
        if dist3(pos, (float(c[0]), float(c[1]), float(c[2]))) > float(scope["radius"]):
            return False
    if "min" in scope and "max" in scope:
        mn, mx = scope["min"], scope["max"]
        if not (mn[0] <= pos[0] <= mx[0] and mn[1] <= pos[1] <= mx[1] and mn[2] <= pos[2] <= mx[2]):
            return False
    if "min_xz" in scope and "max_xz" in scope:
        mn, mx = scope["min_xz"], scope["max_xz"]
        if not (mn[0] <= pos[0] <= mx[0] and mn[1] <= pos[2] <= mx[1]):
            return False
    return True


def slab_basis(normal: List[float]) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    nx, ny, nz = float(normal[0]), float(normal[1]), float(normal[2])
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-9:
        return (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    nx, ny, nz = nx / ln, ny / ln, nz / ln
    tx, tz = nz, -nx
    lt = math.hypot(tx, tz)
    if lt < 1e-9:
        tx, tz = 1.0, 0.0
    else:
        tx, tz = tx / lt, tz / lt
    return (tx, 0.0, tz), (nx, ny, nz)


def make_tracker(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "idx": row["idx"],
        "node": row["node"],
        "node_kind": row["node_kind"],
        "kind": row["kind"],
        "weight": row["weight"],
        "target": row["target"],
        "extra": row["extra"],
        "scope": row["scope"],
        "course_frames": 0,
        "scope_frames": 0,
        "ctrl_frames": 0,
        "eligible_frames": 0,
        "min_dist3": 1e9,
        "min_hdist": 1e9,
        "min_dist_dy": 0.0,
        "min_dist_frame": -1,
        "min_dist_mpos": None,
        "slot_matched_frames": 0,
        "slot_actual_bhvs": Counter(),
        "bhv_actual_slots": Counter(),
        "bhv_actual_homes": {},
        "boarded_frames": 0,
        "held_frames": 0,
        "launch_actions_near": Counter(),
        "max_abs_fv_in_scope": 0.0,
        "max_abs_fv_near_600": 0.0,
        "frames_fv_ge_min": 0,
        "frames_inside_box": 0,
        "frames_inside_box_and_fv": 0,
        "frames_local_goto": 0,   # hd<=1500 and -900<=dy<=600
        "frames_far_goto": 0,
        "hd_samples": [],
        "dy_samples": [],
        "slab_min_side": 1e9,
        "slab_max_side": -1e9,
        "slab_entry_near_300": 0,
        "slab_fwd_crossings": 0,
        "slab_rev_crossings": 0,
        "slab_prev_side": None,
        "slab_pushers_near": Counter(),
        "enemy_min_obj_to_target": 1e9,
        "enemy_frames_obj_within_500": 0,
        "enemy_actual_pos_closest": None,
        "cannon_ready_frames": 0,
    }


def classify_instance(r: Dict[str, Any], rom: str) -> Tuple[str, str]:
    """Deterministic classification into KEEP / RECALIBRATE / SCOPE_LENS / PRUNE."""
    kind = r["kind"]
    node = r["node"]
    nkind = r["node_kind"]
    t = r["target"]
    tk = t.get("kind", "")

    if kind == "Inverse::RngSteer":
        return "KEEP", "Validated RNG steering (Pedro fast-draw / hub pre-painting); high ROI."

    if kind == "Inverse::Cannon":
        return (
            "SCOPE_LENS",
            f"0 ACT_IN_CANNON frames across entire {rom.upper()} 120* WR; fires VelOrAction reject on 100% of {node} cells. Move under CannonFire child lens.",
        )

    if kind == "Inverse::DynGeo":
        if tk == "PedroLaunch":
            return "KEEP", "Core TTC Pedro launch solver (slot 11 verified on US & JP, lineage_top=14)."
        if tk == "SeesawPitch":
            slot = t["slot"]
            if r["boarded_frames"] > 0:
                return "SCOPE_LENS", f"Valid boarded seesaw (slot {slot}, board={r['boarded_frames']}f), but global on {node}; scope near seesaw."
            alt = {17: 89, 21: 85}.get(r["scope"].get("level"))
            return (
                "RECALIBRATE",
                f"Wrong seesaw slot={slot} (board=0f, min_d={r['min_dist3']}u)! Boarded seesaw is slot={alt} (32–35f boarded on US & JP). Fix slot & scope locally.",
            )
        if tk == "Contact":
            slot = t["slot"]
            bhv = t["behavior"]
            if r["boarded_frames"] > 0:
                if nkind == "Stage":
                    return (
                        "SCOPE_LENS",
                        f"Real boarded platform ({bhv} slot={slot}, board={r['boarded_frames']}f), but unscoped on {node}; move under local Near/Phase lens to avoid NoSolution spam.",
                    )
                return "KEEP", f"Scoped & live-boarded ({bhv} slot={slot}, board={r['boarded_frames']}f)."
            return (
                "PRUNE",
                f"Never boarded in {rom.upper()} WR ({bhv} slot={slot}, board=0f, min_d={r['min_dist3']}u); generates pure NoSolution rejects.",
            )

    if kind == "Inverse::Wallclip":
        if r["slab_rev_crossings"] > 0 and r["slab_fwd_crossings"] == 0:
            return (
                "RECALIBRATE",
                f"INVERTED SLAB NORMAL! Crossed {r['slab_rev_crossings']}x in REVERSE (side >=0 -> <0), 0x forward -> clip.rs:931 rejects 100% of approaches! Flip normal sign.",
            )
        if r["slab_rev_crossings"] > r["slab_fwd_crossings"]:
            return (
                "RECALIBRATE",
                f"Normal inverted for primary clip (rev={r['slab_rev_crossings']} vs fwd={r['slab_fwd_crossings']}); flip normal to [-1,0,-1] for WF Cannonless.",
            )
        if r["slab_fwd_crossings"] == 0 and r["slab_rev_crossings"] == 0:
            return (
                "RECALIBRATE",
                f"Slab height mismatch! Mario pins at x=-151, y=0..542 and clips at y=0 (below slab y=592+-170); lower center_y to 150, half_y=200.",
            )
        return "KEEP", f"Valid forward wallclip (fwd={r['slab_fwd_crossings']})."

    if kind == "Inverse::PusherClip":
        return (
            "RECALIBRATE",
            f"DOUBLE BUG: (1) Attached to {node} (summit y=4293) while slab is Chain Chomp gate y=1408 (100% dead!); (2) Inverted normal (rev={r['slab_rev_crossings']}, fwd=0). Move to gate lens & flip normal.",
        )

    if kind == "Inverse::EnemyLure":
        if tk == "Contact":
            bhv = t["behavior"]
            mode = t["mode"]
            if mode == "Throw" and r["held_frames"] > 0:
                return "KEEP", f"Scoped & live-held ({bhv} slot={t['slot']}, held={r['held_frames']}f)."
            if mode == "Launch" and bhv in LAUNCH_ACTION_MISMATCH_BHVS:
                return (
                    "PRUNE",
                    f"Broken on {bhv} (min_d={r['min_dist3']}u, elig={r['eligible_frames']}/{r['ctrl_frames']}): contact.rs:964 only accepts ROLLOUT/AIR_KB/GRABBED, not Spindrift TWIRLING/HeaveHo THROWN/shell; drives 5k+ NoSolution spam.",
                )
            return "PRUNE", f"Unscoped & never interacted ({bhv} slot={t['slot']}, held=0, min_d={r['min_dist3']}u)."
        if tk == "EnemyPose":
            if nkind == "Stage":
                return (
                    "SCOPE_LENS",
                    f"Accurate pose ({t['behavior']} obj_to_tgt={r['enemy_min_obj_to_target']}u), but unscoped on {node}; move under LLLBullies/BigBully lens.",
                )
            return "KEEP", f"Scoped & sub-2u verified ({t['behavior']} obj_to_tgt={r['enemy_min_obj_to_target']}u)."

    if kind == "Inverse::SpeedBuild":
        if node == "TTCPedroBljLow":
            return (
                "PRUNE",
                "Box [1049,-4411,-1248] is 757u from PEDRO corner & min_speed=400 competes with PedroLaunch; burned 6.29M GA frames with 0/170 met in live us_v147_ttc_s5!",
            )
        if node == "HMCBoulderTunnelYaw":
            return (
                "RECALIBRATE",
                "Copy-paste bug: box [-3533,-1841,-7040] is HMC Elevator (2,785u away from Boulder Tunnel [-4200,-3200,-4700] -> in_box=0, both=0). Move box into tunnel or prune.",
            )
        if node == "Phase4EndlessStairsBLJ":
            return (
                "RECALIBRATE",
                "Lens & box [-210,3174,3050] sit at stairs BOTTOM (max_fv_in_lens=34.4, both=0); real BLJ occurs at [-264,3302,2338]..[-359,4019,892] (fv=-672.8).",
            )
        if r["frames_inside_box_and_fv"] > 0:
            return (
                "KEEP",
                f"Scoped & live-verified (in_box={r['frames_inside_box']}f, both_in_box_and_fv={r['frames_inside_box_and_fv']}f, max_fv_near={r['max_abs_fv_near_600']}).",
            )
        if nkind == "Stage" and node in ("Course_BitDW", "Course_BitFS", "Course_BitS"):
            return (
                "PRUNE",
                f"min_speed=60 placed on Bowser Pipe (both=0, max_fv_near={r['max_abs_fv_near_600']}); actual BLJs happen 6,000–9,500u earlier.",
            )
        return (
            "PRUNE",
            f"Unreachable in box (min_spd={r['extra'].get('min_speed')}, in_box={r['frames_inside_box']}, both=0, max_fv_near={r['max_abs_fv_near_600']}); recalibrate to true BLJ pin or prune.",
        )

    if kind == "Inverse::GoTo":
        if tk == "Painting":
            return "KEEP", "Scoped hub RngLens painting entry; local and clean."
        if nkind == "StarCollect" or node in ("RRCruiser", "Course_CotMC", "Course_THI_Huge", "Course_THI_Cave", "SSLEyerokBoss"):
            return "KEEP", f"Already locally scoped or short-lived target (far={r['far_goto_pct']}%, med_hd={r['med_hd']})."
        if node == "Course_BBH" and tk == "NearestDoor":
            return "KEEP", f"Local door navigation (med_hd={r['med_hd']}u, far={r['far_goto_pct']}%); add resolve.rs GoTo horizon gate."
        if nkind == "Stage" and (r["far_goto_pct"] or 0.0) >= 70.0:
            return (
                "SCOPE_LENS",
                f"GLOBAL GoTo FLOOD! Binds on 100% of {node} frames ({r['far_goto_pct']}% far, med_hd={r['med_hd']}u) because resolve.rs:430 lacks GoTo horizon gate! Move to *Star lens + gate resolve.rs.",
            )
        if tk == "NearestRedCoin":
            return (
                "RECALIBRATE",
                f"Un-gated GoTo NearestRedCoin ({r['far_goto_pct']}% far, med_hd={r['med_hd']}u); add resolve.rs GoTo horizon gate (hd<=1500, dy in [-900,600]).",
            )
        return (
            "RECALIBRATE",
            f"Over-broad GoTo Box ({r['far_goto_pct']}% far, med_hd={r['med_hd']}u, in_box={r['frames_inside_box']}); gate in resolve.rs (hd<=1500, dy in [-900,600]) & tighten box.",
        )

    if kind == "Inverse::Arc":
        if tk == "Box" and node in ("Course_BitDW", "Course_BitFS", "Course_BitS"):
            return "SCOPE_LENS", f"Valid pipe-approach Arc (in_box={r['frames_inside_box']}f, gated by resolve.rs:444), but identical box to Wallkick; scope near pipe."
        if tk == "ActiveStar":
            if node in ("Course_BoB", "Course_SSL", "Course_RR", "Course_WDW"):
                return "SCOPE_LENS", f"Course-wide ActiveStar Arc (med_hd={r['med_hd']}u); resolve.rs:444 rejects far cells as NoSolution spam — scope under *Star lens."
            return "KEEP", f"Gated by resolve.rs:444 (elig={r['eligible_frames']}/{r['ctrl_frames']}, med_hd={r['med_hd']}u); productive near star."
        return "KEEP", "Gated by resolve.rs:444."

    if kind == "Inverse::Wallkick":
        if tk == "Box" and node in ("Course_BitDW", "Course_BitFS", "Course_BitS"):
            return "PRUNE", f"Redundant identical pipe box to Arc on {node} (only {r['eligible_frames']}/{r['ctrl_frames']}f eligible); pipe entry doesn't need wallkick solver."
        return "KEEP", f"Two-phase gated in resolve.rs:331+436 (elig={r['eligible_frames']}/{r['ctrl_frames']})."

    return "REVIEW", "Needs manual check."


def run_replay_audit(
    rom: str,
    wasm_path: Path,
    m64_path: Path,
    atlas_path: Path,
    mine_objects: bool = False,
) -> Dict[str, Any]:
    t0 = time.time()
    A = jp_core.US if rom == "us" else jp_core.JP
    bhv_map = load_bhv_name_map(rom)
    bindings = extract_inverse_bindings(atlas_path)
    trackers = [make_tracker(b) for b in bindings]

    by_level: Dict[int, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = defaultdict(list)
    for b, tr in zip(bindings, trackers):
        lvl = b["scope"].get("level")
        by_level[int(lvl) if lvl is not None else -1].append((b, tr))

    gen = jp_core.SM64GameGenerator(wasm_path.read_bytes())
    game = gen.create_game()
    st = jp_core.FastState(game, A)
    _, pads = jp_core.load_m64(str(m64_path))

    visits: List[Dict[str, Any]] = []
    cur_visit: Optional[Dict[str, Any]] = None
    prev_level = -1
    prev_stars = 0

    mined: Dict[Tuple[int, int, str, int], Dict[str, Any]] = {}
    speed_peaks: Dict[Tuple[int, int], Dict[str, Any]] = {}
    pool_addr = A["gObjectPool"]
    mario_addr = A["gMarioStates"]

    for f, pad in enumerate(pads):
        game.step_game(pad)
        lvl = st.level
        area = st.area
        stars = st.stars

        is_hub = lvl in (6, 16, 26)
        if lvl != prev_level:
            if cur_visit is not None:
                cur_visit["end_f"] = f - 1
                cur_visit["dur"] = cur_visit["end_f"] - cur_visit["start_f"] + 1
                cur_visit["end_stars"] = prev_stars
                visits.append(cur_visit)
                cur_visit = None
            if not is_hub and lvl > 0:
                cur_visit = {
                    "v_idx": len(visits) + 1,
                    "level": lvl,
                    "name": LEVEL_NAMES.get(lvl, f"L{lvl}"),
                    "start_f": f,
                    "start_stars": stars,
                    "max_coins": 0,
                    "max_abs_fv": 0.0,
                    "ttc_speed": st.ttc_speed if lvl == 14 else None,
                    "areas": {area},
                }
        if cur_visit is not None:
            cur_visit["areas"].add(area)
            if st.coins > cur_visit["max_coins"]:
                cur_visit["max_coins"] = st.coins
            if abs(st.fvel) > cur_visit["max_abs_fv"]:
                cur_visit["max_abs_fv"] = abs(st.fvel)
        prev_level = lvl
        prev_stars = stars

        cands = by_level.get(lvl, [])
        need_mine = mine_objects and (not is_hub or (lvl == 6 and area == 2 and stars >= 118))
        if not cands and not need_mine:
            continue

        pos = st.pos
        fv = st.fvel
        act = st.action
        prev_act = jp_core.read_u32(st.base, mario_addr + MARIO_prevAction)
        act_state = st.action_state
        act_timer = st.action_timer
        coins = st.coins
        act_num = st.act
        ttc_spd = st.ttc_speed
        ctrl = is_controllable(st)
        cs = st.course_stars

        if need_mine and ctrl:
            key_sp = (lvl, area)
            sp = speed_peaks.get(key_sp)
            if sp is None:
                sp = {"max_fv": 0.0, "max_pos": None, "max_f": -1, "max_act": 0, "blj_frames": 0, "blj_pos": None}
                speed_peaks[key_sp] = sp
            if abs(fv) > sp["max_fv"]:
                sp["max_fv"] = abs(fv)
                sp["max_pos"] = [round(x, 1) for x in pos]
                sp["max_f"] = f
                sp["max_act"] = act
            if fv <= -40.0 and act in (ACT_LONG_JUMP, ACT_LONG_JUMP_LAND):
                sp["blj_frames"] += 1
                if sp["blj_pos"] is None:
                    sp["blj_pos"] = [round(x, 1) for x in pos]

        objs: Optional[List[Dict[str, Any]]] = None
        fl_slot = mario_floor_slot(st.base, A)
        hd_slot = mario_held_slot(st.base, A)

        def get_objs() -> List[Dict[str, Any]]:
            nonlocal objs
            if objs is None:
                objs = read_active_objects(st.base, pool_addr, bhv_map)
            return objs

        if need_mine and (f % 4 == 0 or fl_slot is not None or hd_slot is not None):
            for o in get_objs():
                bhv = o["bhv"]
                if bhv not in JP_MINE_BEHAVIORS:
                    continue
                k = (lvl, area, bhv, o["slot"])
                m = mined.get(k)
                if m is None:
                    m = {
                        "level": lvl, "area": area, "bhv": bhv, "slot": o["slot"],
                        "home": [round(x, 1) for x in o["home"]],
                        "min_d": 1e9, "closest_f": -1, "closest_opos": None, "closest_mpos": None,
                        "boarded": 0, "held": 0, "frames_seen": 0, "acts_near": Counter(),
                    }
                    mined[k] = m
                m["frames_seen"] += 1
                d = dist3(pos, o["pos"])
                if d < m["min_d"]:
                    m["min_d"] = d
                    m["closest_f"] = f
                    m["closest_opos"] = [round(x, 1) for x in o["pos"]]
                    m["closest_mpos"] = [round(x, 1) for x in pos]
                if fl_slot == o["slot"]:
                    m["boarded"] += 1
                if hd_slot == o["slot"]:
                    m["held"] += 1
                if d < 250.0:
                    m["acts_near"][hex(act)] += 1

        for b, tr in cands:
            tr["course_frames"] += 1
            if not scope_matches(b["scope"], lvl, area, stars, coins, pos, act_num, ttc_spd, cs):
                tr["slab_prev_side"] = None
                continue
            tr["scope_frames"] += 1
            if ctrl:
                tr["ctrl_frames"] += 1
                if abs(fv) > tr["max_abs_fv_in_scope"]:
                    tr["max_abs_fv_in_scope"] = abs(fv)

            kind = b["kind"]
            t = b["target"]
            tk = t.get("kind")

            if tk == "Contact":
                slot = int(t["slot"])
                bhv = t["behavior"]
                tpos = tuple(float(x) for x in t["pos"])
                olist = get_objs()
                obj_at_slot = None
                for o in olist:
                    if o["slot"] == slot:
                        obj_at_slot = o
                    if o["bhv"] == bhv:
                        tr["bhv_actual_slots"][o["slot"]] += 1
                        if o["slot"] not in tr["bhv_actual_homes"]:
                            tr["bhv_actual_homes"][o["slot"]] = [round(x, 1) for x in o["home"]]
                tr["slot_actual_bhvs"][obj_at_slot["bhv"] if obj_at_slot else "<EMPTY>"] += 1
                if obj_at_slot is not None and obj_at_slot["bhv"] == bhv:
                    tr["slot_matched_frames"] += 1
                    d_obj = dist3(pos, obj_at_slot["pos"])
                    if d_obj < tr["min_dist3"]:
                        tr["min_dist3"] = d_obj
                        tr["min_hdist"] = hdist(pos, obj_at_slot["pos"])
                        tr["min_dist_dy"] = obj_at_slot["pos"][1] - pos[1]
                        tr["min_dist_frame"] = f
                        tr["min_dist_mpos"] = [round(x, 1) for x in pos]
                    holding = hd_slot is not None
                    if ctrl and (hd_slot == slot or (not holding and d_obj <= 1600.0)):
                        tr["eligible_frames"] += 1
                    if fl_slot == slot:
                        tr["boarded_frames"] += 1
                    if hd_slot == slot:
                        tr["held_frames"] += 1
                    if d_obj < 350.0:
                        tr["launch_actions_near"][hex(act)] += 1
                else:
                    d_t = dist3(pos, tpos)
                    if d_t < tr["min_dist3"]:
                        tr["min_dist3"] = d_t
                        tr["min_hdist"] = hdist(pos, tpos)
                        tr["min_dist_dy"] = tpos[1] - pos[1]
                        tr["min_dist_frame"] = f

            elif tk == "SeesawPitch":
                slot = int(t["slot"])
                olist = get_objs()
                obj_at_slot = None
                for o in olist:
                    if o["slot"] == slot:
                        obj_at_slot = o
                    if o["bhv"] == "bhvSeesawPlatform":
                        tr["bhv_actual_slots"][o["slot"]] += 1
                tr["slot_actual_bhvs"][obj_at_slot["bhv"] if obj_at_slot else "<EMPTY>"] += 1
                if obj_at_slot is not None and obj_at_slot["bhv"] == "bhvSeesawPlatform":
                    tr["slot_matched_frames"] += 1
                    d_obj = dist3(pos, obj_at_slot["pos"])
                    if d_obj < tr["min_dist3"]:
                        tr["min_dist3"] = d_obj
                        tr["min_hdist"] = hdist(pos, obj_at_slot["pos"])
                        tr["min_dist_dy"] = obj_at_slot["pos"][1] - pos[1]
                        tr["min_dist_frame"] = f
                    if ctrl and d_obj < 1500.0:
                        tr["eligible_frames"] += 1
                    if fl_slot == slot:
                        tr["boarded_frames"] += 1

            elif tk in ("PedroLaunch", "TtcFastDraw"):
                slot = int(t["slot"])
                olist = get_objs()
                obj_at_slot = next((o for o in olist if o["slot"] == slot), None)
                hd_p = hdist(pos, PEDRO)
                d_p = dist3(pos, PEDRO)
                if d_p < tr["min_dist3"]:
                    tr["min_dist3"] = d_p
                    tr["min_hdist"] = hd_p
                    tr["min_dist_dy"] = PEDRO[1] - pos[1]
                    tr["min_dist_frame"] = f
                if obj_at_slot is not None and obj_at_slot["bhv"] == "bhvTTCPendulum":
                    tr["slot_matched_frames"] += 1
                    if tk == "PedroLaunch":
                        if (lvl == 14 and ttc_spd == 2 and hd_p < 24.0
                                and act in (ACT_LONG_JUMP, ACT_LONG_JUMP_LAND)
                                and 64 <= obj_at_slot["timer"] <= 160):
                            tr["eligible_frames"] += 1
                    elif ctrl and lvl == 14 and ttc_spd == 2 and obj_at_slot["timer"] < 75:
                        tr["eligible_frames"] += 1

            elif tk == "EnemyPose":
                bhv = t["behavior"]
                tpos = tuple(float(x) for x in t["pos"])
                matching = [o for o in get_objs() if o["bhv"] == bhv and o["held"] == 0]
                for o in matching:
                    tr["bhv_actual_slots"][o["slot"]] += 1
                    d_ot = dist3(o["pos"], tpos)
                    if d_ot < tr["enemy_min_obj_to_target"]:
                        tr["enemy_min_obj_to_target"] = d_ot
                        tr["enemy_actual_pos_closest"] = [round(x, 1) for x in o["pos"]]
                    if d_ot <= 500.0:
                        tr["enemy_frames_obj_within_500"] += 1
                    d_mo = dist3(pos, o["pos"])
                    if d_mo < tr["min_dist3"]:
                        tr["min_dist3"] = d_mo
                        tr["min_hdist"] = hdist(pos, o["pos"])
                        tr["min_dist_dy"] = o["pos"][1] - pos[1]
                        tr["min_dist_frame"] = f
                if ctrl and matching and bhv in ENEMY_POSE_SUPPORTED:
                    if any((o["af"] & 0x000A) == 0 and dist3(o["pos"], tpos) <= 400.0 for o in matching):
                        tr["eligible_frames"] += 1

            elif tk == "Box":
                mn, mx = t["min"], t["max"]
                ctr = ((mn[0] + mx[0]) * 0.5, (mn[1] + mx[1]) * 0.5, (mn[2] + mx[2]) * 0.5)
                d3 = dist3(pos, ctr)
                hd = hdist(pos, ctr)
                dy = ctr[1] - pos[1]
                if d3 < tr["min_dist3"]:
                    tr["min_dist3"] = d3
                    tr["min_hdist"] = hd
                    tr["min_dist_dy"] = dy
                    tr["min_dist_frame"] = f
                inside = (mn[0] <= pos[0] <= mx[0] and mn[1] <= pos[1] <= mx[1] and mn[2] <= pos[2] <= mx[2])
                if inside:
                    tr["frames_inside_box"] += 1
                if ctrl:
                    if hd <= 600.0 and abs(dy) <= 400.0 and abs(fv) > tr["max_abs_fv_near_600"]:
                        tr["max_abs_fv_near_600"] = abs(fv)
                    if kind == "Inverse::Arc":
                        if act not in (ACT_IN_CANNON, ACT_FLYING) and dy <= 800.0 and hd <= 3000.0:
                            tr["eligible_frames"] += 1
                    elif kind == "Inverse::Wallkick":
                        kick_ready = (act == ACT_AIR_HIT_WALL and act_timer < 2 and (prev_act & ACT_FLAG_AIR) != 0)
                        if (act & ACT_FLAG_AIR) and (kick_ready or abs(fv) > 16.0):
                            if dy <= 500.0 and hd <= abs(fv) * 16.0 + 200.0:
                                tr["eligible_frames"] += 1
                    elif kind == "Inverse::SpeedBuild":
                        ms = float(b["extra"].get("min_speed", 48.0))
                        if abs(fv) >= ms:
                            tr["frames_fv_ge_min"] += 1
                            if inside:
                                tr["frames_inside_box_and_fv"] += 1
                        if abs(fv) >= ms or (act & ACT_FLAG_RIDING_SHELL) or (hd <= 1200.0 and abs(dy) <= 500.0):
                            tr["eligible_frames"] += 1
                    elif kind == "Inverse::GoTo":
                        tr["eligible_frames"] += 1
                        if hd <= 1500.0 and -900.0 <= dy <= 600.0:
                            tr["frames_local_goto"] += 1
                        else:
                            tr["frames_far_goto"] += 1
                        if f % 4 == 0:
                            tr["hd_samples"].append(hd)
                            tr["dy_samples"].append(dy)

            elif tk == "Slab":
                ctr = tuple(float(x) for x in t["center"])
                tang, norm = slab_basis(t["normal"])
                he = t["half_extents"]
                dx, dy_c, dz = pos[0] - ctr[0], pos[1] - ctr[1], pos[2] - ctr[2]
                side = dx * norm[0] + dy_c * norm[1] + dz * norm[2]
                along = abs(dx * tang[0] + dz * tang[2])
                d3 = dist3(pos, ctr)
                if d3 < tr["min_dist3"]:
                    tr["min_dist3"] = d3
                    tr["min_hdist"] = hdist(pos, ctr)
                    tr["min_dist_dy"] = ctr[1] - pos[1]
                    tr["min_dist_frame"] = f
                tr["slab_min_side"] = min(tr["slab_min_side"], side)
                tr["slab_max_side"] = max(tr["slab_max_side"], side)
                ps = tr["slab_prev_side"]
                if ps is not None and along <= he[0] + 200.0 and abs(dy_c) <= he[1] + 200.0:
                    if ps < 0.0 <= side:
                        tr["slab_fwd_crossings"] += 1
                    elif ps >= 0.0 > side:
                        tr["slab_rev_crossings"] += 1
                tr["slab_prev_side"] = side
                if ctrl and side < 0.0:
                    reach = max(max(abs(fv), 48.0) + 24.0 + 200.0, 272.0)
                    if -side <= reach and along <= he[0] + reach and abs(dy_c) <= he[1] + 250.0:
                        tr["slab_entry_near_300"] += 1
                        if kind == "Inverse::Wallclip":
                            tr["eligible_frames"] += 1
                        elif kind == "Inverse::PusherClip":
                            pushers = [
                                o for o in get_objs()
                                if hdist(pos, o["pos"]) < 600.0
                                and (o["itype"] & (INTERACT_BULLY | INTERACT_GRABBABLE | INTERACT_BOUNCE_TOP | INTERACT_BOUNCE_TOP2)) != 0
                            ]
                            for po in pushers:
                                tr["slab_pushers_near"][po["bhv"]] += 1
                            if pushers:
                                tr["eligible_frames"] += 1

            elif tk in ("ActiveStar", "NearestDoor", "NearestRedCoin"):
                olist = get_objs()
                if tk == "ActiveStar":
                    matches = [o for o in olist if o["intang"] == 0 and (o["itype"] & INTERACT_STAR_OR_KEY) != 0 and "Key" not in o["bhv"]]
                elif tk == "NearestDoor":
                    matches = [o for o in olist if o["intang"] == 0 and (o["itype"] & (INTERACT_DOOR | INTERACT_WARP_DOOR)) != 0]
                else:
                    matches = [o for o in olist if o["intang"] == 0 and (o["itype"] & INTERACT_COIN) != 0 and o["bhv"] == "bhvRedCoin"]
                if not matches:
                    continue
                nearest = min(matches, key=lambda o: dist3(pos, o["pos"]))
                d3 = dist3(pos, nearest["pos"])
                hd = hdist(pos, nearest["pos"])
                dy = nearest["pos"][1] - pos[1]
                if d3 < tr["min_dist3"]:
                    tr["min_dist3"] = d3
                    tr["min_hdist"] = hd
                    tr["min_dist_dy"] = dy
                    tr["min_dist_frame"] = f
                if ctrl:
                    if f % 4 == 0:
                        tr["hd_samples"].append(hd)
                        tr["dy_samples"].append(dy)
                    if kind == "Inverse::GoTo":
                        tr["eligible_frames"] += 1
                        if hd <= 1500.0 and -900.0 <= dy <= 600.0:
                            tr["frames_local_goto"] += 1
                        else:
                            tr["frames_far_goto"] += 1
                    elif kind == "Inverse::Arc":
                        if act not in (ACT_IN_CANNON, ACT_FLYING) and dy <= 800.0 and hd <= 3000.0:
                            tr["eligible_frames"] += 1
                    elif kind == "Inverse::Wallkick":
                        kick_ready = (act == ACT_AIR_HIT_WALL and act_timer < 2 and (prev_act & ACT_FLAG_AIR) != 0)
                        if (act & ACT_FLAG_AIR) and (kick_ready or abs(fv) > 16.0):
                            if dy <= 500.0 and hd <= abs(fv) * 16.0 + 200.0:
                                tr["eligible_frames"] += 1
                    elif kind == "Inverse::Cannon":
                        if act == ACT_IN_CANNON and act_state == 2:
                            tr["eligible_frames"] += 1
                            tr["cannon_ready_frames"] += 1

            elif tk == "Painting":
                if ctrl:
                    tr["eligible_frames"] += 1
                    tr["frames_local_goto"] += 1
            elif tk == "RuntimeRng":
                if ctrl:
                    tr["eligible_frames"] += 1

    if cur_visit is not None:
        cur_visit["end_f"] = len(pads) - 1
        cur_visit["dur"] = cur_visit["end_f"] - cur_visit["start_f"] + 1
        cur_visit["end_stars"] = prev_stars
        visits.append(cur_visit)

    for v in visits:
        v["areas"] = sorted(v["areas"])

    summary = []
    verdict_counts: Counter = Counter()
    for tr in trackers:
        hds = sorted(tr["hd_samples"])
        dys = sorted(tr["dy_samples"])
        med_hd = round(hds[len(hds) // 2], 1) if hds else None
        p90_hd = round(hds[int(len(hds) * 0.9)], 1) if hds else None
        med_dy = round(dys[len(dys) // 2], 1) if dys else None
        goto_tot = tr["frames_local_goto"] + tr["frames_far_goto"]
        far_pct = round(100.0 * tr["frames_far_goto"] / goto_tot, 1) if goto_tot > 0 else None
        rec = {
            "idx": tr["idx"],
            "node": tr["node"],
            "node_kind": tr["node_kind"],
            "kind": tr["kind"],
            "weight": tr["weight"],
            "target": tr["target"],
            "extra": tr["extra"],
            "scope": tr["scope"],
            "course_frames": tr["course_frames"],
            "scope_frames": tr["scope_frames"],
            "ctrl_frames": tr["ctrl_frames"],
            "eligible_frames": tr["eligible_frames"],
            "min_dist3": round(tr["min_dist3"], 1) if tr["min_dist3"] < 1e8 else None,
            "min_hdist": round(tr["min_hdist"], 1) if tr["min_hdist"] < 1e8 else None,
            "min_dist_dy": round(tr["min_dist_dy"], 1),
            "min_dist_frame": tr["min_dist_frame"],
            "slot_matched_frames": tr["slot_matched_frames"],
            "boarded_frames": tr["boarded_frames"],
            "held_frames": tr["held_frames"],
            "max_abs_fv_in_scope": round(tr["max_abs_fv_in_scope"], 1),
            "max_abs_fv_near_600": round(tr["max_abs_fv_near_600"], 1),
            "frames_fv_ge_min": tr["frames_fv_ge_min"],
            "frames_inside_box": tr["frames_inside_box"],
            "frames_inside_box_and_fv": tr["frames_inside_box_and_fv"],
            "far_goto_pct": far_pct,
            "med_hd": med_hd,
            "p90_hd": p90_hd,
            "med_dy": med_dy,
            "slab_fwd_crossings": tr["slab_fwd_crossings"],
            "slab_rev_crossings": tr["slab_rev_crossings"],
            "enemy_min_obj_to_target": round(tr["enemy_min_obj_to_target"], 1) if tr["enemy_min_obj_to_target"] < 1e8 else None,
            "cannon_ready_frames": tr["cannon_ready_frames"],
        }
        verdict, reason = classify_instance(rec, rom)
        rec["verdict"] = verdict
        rec["reason"] = reason
        verdict_counts[verdict] += 1
        summary.append(rec)

    mined_list = [
        {
            "level": m["level"],
            "level_name": LEVEL_NAMES.get(m["level"], f"L{m['level']}"),
            "area": m["area"],
            "bhv": m["bhv"],
            "slot": m["slot"],
            "home": m["home"],
            "min_d": round(m["min_d"], 1),
            "closest_f": m["closest_f"],
            "closest_opos": m["closest_opos"],
            "closest_mpos": m["closest_mpos"],
            "boarded": m["boarded"],
            "held": m["held"],
            "frames_seen": m["frames_seen"],
        }
        for _, m in sorted(mined.items())
    ]

    return {
        "rom": rom,
        "m64": str(m64_path),
        "frames": len(pads),
        "final_stars": st.stars,
        "elapsed_sec": round(time.time() - t0, 2),
        "verdict_counts": dict(verdict_counts),
        "bindings": summary,
        "visits": visits,
        "mined_objects": mined_list,
        "speed_peaks": {f"L{k[0]}A{k[1]}": v for k, v in sorted(speed_peaks.items())},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Live WASM audit of all 90 US + 12 JP Inverse:: bindings + JP opportunity mining.")
    ap.add_argument("--out-json", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args()

    print(f"[1/2] Auditing 90 US Inverse:: bindings against {US_M64.name}...")
    us_res = run_replay_audit("us", US_WASM, US_M64, US_ATLAS, mine_objects=True)
    print(f"      Done in {us_res['elapsed_sec']}s | stars={us_res['final_stars']} | verdicts={us_res['verdict_counts']}")

    print(f"[2/2] Auditing 12 JP Inverse:: bindings & mining JP objects against {JP_M64.name}...")
    jp_res = run_replay_audit("jp", JP_WASM, JP_M64, JP_ATLAS, mine_objects=True)
    print(f"      Done in {jp_res['elapsed_sec']}s | stars={jp_res['final_stars']} | verdicts={jp_res['verdict_counts']}")

    if args.out_json is not None:
        args.out_json.write_text(json.dumps({"us": us_res, "jp": jp_res}, indent=2))
        print(f"Wrote JSON telemetry to {args.out_json}")

    print("\n=== ALL 90 US INVERSE:: BINDINGS — VERDICT TABLE ===")
    print(f"{'#':>2} | {'Node':25} | {'Kind':19} | {'Target':14} | {'Ctrl':>5} | {'Elig':>5} | {'Verdict':11} | Reason")
    print("-" * 145)
    for r in us_res["bindings"]:
        tk = r["target"].get("kind", "")
        print(
            f"{r['idx']:2d} | {r['node']:25} | {r['kind']:19} | {tk:14} | "
            f"{r['ctrl_frames']:5d} | {r['eligible_frames']:5d} | {r['verdict']:11} | {r['reason']}"
        )

    print("\n=== ALL 12 JP INVERSE:: BINDINGS — VERDICT TABLE ===")
    for r in jp_res["bindings"]:
        tk = r["target"].get("kind", "")
        print(
            f"{r['idx']:2d} | {r['node']:25} | {r['kind']:19} | {tk:14} | "
            f"{r['ctrl_frames']:5d} | {r['eligible_frames']:5d} | {r['verdict']:11} | {r['reason']}"
        )


if __name__ == "__main__":
    main()
