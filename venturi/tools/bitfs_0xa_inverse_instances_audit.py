#!/usr/bin/env python3
"""Programmatic audit of ALL 30 Inverse:: binding instances in bitfs_0xa_jp.json
(comparing master 7c2fca8 / v16 vs cdc022a / Fable v17) against live JP WASM
v16 (f=6000) and v17 (f=6061 OOB Bully Battery) states and v16 search telemetry.
"""
import json
import math
import subprocess
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
WT_ATLAS = Path("/tmp/squad_wt/wt-neon-bitfs-inv-instances/venturi/engine/atlases/bitfs_0xa_jp.json")
MAIN_ATLAS = VENTURI_DIR / "engine" / "atlases" / "bitfs_0xa_jp.json"

# Live ground-truth states verified on sm64_headless.jp.wasm:
# v16 f=6000 (v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64):
V16_MARIO = (-1843.829, -2937.226, -652.417)
V16_BULLY = (-1792.956, -2977.769, -409.164)
BULLY_HOME = (2340.0, -2764.0, 580.0)
PYR1_PIVOT = (-1945.0, -3225.0, -715.0)
SEESAW73_POS = (4454.0, -2226.0, 266.0)
ELEV75_POS = (2867.0, -1279.0, 307.0)

# v17 f=6061 (v17_bitfs_0xa_oob_bully_battery_jp.m64):
V17_MARIO = (-1692.407, -3029.057, -594.850)
V17_BULLY = (-1710.663, -3181.000, -378.964)  # OOB act=2 fv=46.4658


def extract_inverse_instances(atlas_path: Path):
    data = json.loads(atlas_path.read_text())
    rows = []

    def walk(node, ancestors):
        nm = node["name"]
        params = node.get("params", {})
        for b in params.get("bound_directives", []):
            if b["kind"].startswith("Inverse::"):
                rows.append({
                    "idx": len(rows) + 1,
                    "lens": nm,
                    "lens_params": {k: v for k, v in params.items() if k != "bound_directives"},
                    "ancestors": list(ancestors),
                    "kind": b["kind"],
                    "weight": b.get("weight"),
                    "target": b.get("target", {}),
                    "extra": {k: v for k, v in b.items() if k not in ("kind", "weight", "target")},
                })
        for ch in node.get("children", []):
            walk(ch, ancestors + [nm])

    walk(data["atlas"], [])
    return data, rows


def target_center(t):
    k = t.get("kind")
    if k == "Box":
        mn, mx = t["min"], t["max"]
        return tuple((mn[i] + mx[i]) * 0.5 for i in range(3))
    if k == "Contact" or k == "EnemyPose":
        return tuple(t["pos"])
    if k == "Slab":
        return tuple(t["center"])
    if k == "ElevatorRide":
        return ELEV75_POS
    if k == "SeesawPitch":
        return SEESAW73_POS
    if k == "PyramidTilt":
        return tuple(t["squish"]) if "squish" in t else (PYR1_PIVOT[0], -2918.0, PYR1_PIVOT[2])
    if k == "Platform":
        if t.get("beh_hint") == "bhvActivatedBackAndForthPlatform":
            return ELEV75_POS
        return (-1945.0, -3070.0, 0.0)
    return (0.0, 0.0, 0.0)


def hdist(a, b):
    return math.hypot(a[0] - b[0], a[2] - b[2])


def audit_instance(row_v16, row_v17):
    idx = row_v16["idx"]
    kind = row_v16["kind"]
    lens = row_v16["lens"]
    t = row_v16["target"]
    tk = t.get("kind")
    c = target_center(t)
    hd16 = hdist(V16_MARIO, c)
    dy16 = c[1] - V16_MARIO[1]

    # Determine eligibility & failure mode at v16 (f=6000) based on exact Rust resolve.rs logic
    if kind == "Inverse::DynGeo":
        if tk == "ElevatorRide":
            status = "ALWAYS_REJECT (77,562 VelOrAction)"
            verdict = "SCOPE_LENS"
            reason = "Course_BitFS global binding; requires floor_obj==75 (dy=+1658u, hd=4907u). Move under an UpperDeck/Elevator Lens."
        elif tk == "SeesawPitch":
            status = "ALWAYS_REJECT (77,562 NoSolution)"
            verdict = "SCOPE_LENS"
            reason = "Course_BitFS global binding; actor() requires dist<1500 to slot 73 (actual 6365u). Move under a Seesaw73 Lens (or prune for Pyr1 route)."
        elif tk == "PyramidTilt":
            if "squish" in t:
                status = "PARTIAL_REJECT (10,466 Other)"
                verdict = "RECALIBRATE"
                reason = "Hardcodes lava-floor squish [-1945,-3071,-356] (v3 lava squish, burns Mario!). Replace with OOB-rim tilt / steep-ceiling release tilt."
            elif t.get("nx") == -0.41:
                status = "ELIGIBLE (met in v16)"
                verdict = "KEEP"
                reason = "Valid negative-X steep tilt on slot 84 (raises +X underside into steep-ceiling range |nx| in [0.33..0.40])."
            else:
                status = "ELIGIBLE (met in v16)"
                verdict = "RECALIBRATE"
                reason = "Diagonal (0.34, 0.42) targets Track-lip non-lava squish (z=-306), useful only when Track 85 is aligned; lower weight when Bully 27 is on Pyr1."
    elif kind == "Inverse::Arc":
        if tk == "Platform" and t.get("beh_hint") == "bhvActivatedBackAndForthPlatform":
            status = "ALWAYS_REJECT (NoSolution: dy>800|hd>3000)"
            verdict = "SCOPE_LENS"
            reason = "Course_BitFS global binding; dy=+1658u, hd=4907u trips resolve.rs:444 feasibility gate on 100% of lower cells. Move under UpperDeck Lens."
        elif tk == "Box" and lens == "Course_BitFS":
            status = "ALWAYS_REJECT (NoSolution: dy>800|hd>3000)"
            verdict = "SCOPE_LENS"
            reason = f"Course_BitFS global binding; dy={dy16:+.0f}u, hd={hd16:.0f}u trips resolve.rs:444 on 100% of lower cells. Move under UpperDeck/Elevator Lens."
        elif tk == "Platform" and t.get("beh_hint") == "bhvPlatformOnTrack":
            status = "ELIGIBLE_IN_ZONE (low yield)"
            verdict = "KEEP_LOW"
            reason = "Only active in BitFSPyramid2Zone; useful for Track 85 boarding/carry, keep low weight (1-2)."
        else:
            status = "ELIGIBLE_IN_ZONE (Track box)"
            verdict = "RECALIBRATE"
            reason = "Box [-2400,-3450,-280]..[-1100,-2000,280] overlaps GoTo #4 & #20; tighten Y to [-3070,-2860] (actual Track top)."
    elif kind == "Inverse::GoTo":
        if lens == "Course_BitFS":
            if hd16 < 1000 and abs(dy16) < 600:
                status = "ALWAYS_ELIGIBLE (GoTo flood)"
                verdict = "RECALIBRATE"
                reason = f"Near-pyramid Track box (hd={hd16:.0f}u) is redundant with #20 inside BitFSPyramid2Zone and pulls Mario off Pyr1 into lava; scope to Track approach or drop."
            else:
                status = f"ALWAYS_ELIGIBLE_DISTANT (GoTo 72.64% flood! hd={hd16:.0f}u dy={dy16:+.0f}u)"
                verdict = "SCOPE_LENS" if c[1] >= -1300 else "PRUNE_OR_SCOPE"
                reason = f"NO feasibility gate for GoTo in resolve.rs! Globally eligible from Pyr1 even at hd={hd16:.0f}u, dy={dy16:+.0f}u -> drives 72.64% GoTo flood! Must move under a spatial Lens."
        else:
            # BitFSPyramid2Zone GoTo #20, #21
            if idx == 20:
                status = "ELIGIBLE_IN_ZONE (pulls Mario to lava y=-3450)"
                verdict = "RECALIBRATE"
                reason = "Y min=-3450 (379u below lava!) and Z=[-280,280] pulls Mario off Pyr1 straight into burning sheet when Track is absent. Restrict Y>=-3065 or drop."
            else:
                status = "ELIGIBLE_IN_ZONE (west lip)"
                verdict = "KEEP_LOW"
                reason = "West lip box [-2300,-3050,-520]..[-2000,-2200,-350] covers Pyr1 west edge; trim Y max (-2200 -> -2850) and lower weight (4 -> 1.5)."
    elif kind == "Inverse::SpeedBuild":
        status = "BROKEN_DIRECTIVE (20,995 elig, 1,745 tried, 0 met!)"
        verdict = "PRUNE_OR_FIX"
        reason = "min_speed=48 triggers EdgeRun::detect on SURFACE_DEFAULT Pyr1 where 0-A walking caps at 32 & max non-Bully speed <48 -> 0/1,745! Fable v17 wrongly boosted weight 10->12."
    elif kind == "Inverse::EnemyLure":
        if tk == "Contact" and t.get("mode") == "Throw":
            pos = t["pos"]
            if pos == [-1945, -2918, -715]:
                status = "DORMANT_ON_PYR1 (Other rejects; shelf/track only)"
                verdict = "SCOPE_LENS"
                reason = "bullyfst::escort(Route::Pyramid) only binds on shelf [-230,-2866,333] or Track 85 handoff! Already completed in v16; scope to shelf/track Lens."
            else:
                status = f"UPSTREAM_BACKWARDS (pulls Bully EAST to x={pos[0]}! 0/272 met)"
                verdict = "PRUNE_OR_SCOPE"
                reason = f"Upstream escort waypoint {pos} is {pos[0]-V16_BULLY[0]:+.0f}u EAST of Pyr1! On v16 it either rejects (VelOrAction/Other) or tries to throw Bully 27 BACK EAST off Pyr1!"
        elif tk == "Contact" and t.get("mode") == "Launch":
            status = "ALWAYS_REJECT_ON_PYR1 (3,268 Dist + VelOrAction)"
            verdict = "SCOPE_LENS"
            reason = "bullyfst::bind requires hdist(home=(2340,580)) <= 1000 (actual 4,258u). Move under BullyHome Lens (x in [1340..3340])."
        elif tk == "EnemyPose":
            status = "ALWAYS_REJECT_ON_PYR1 (9,055 NoSolution)"
            verdict = "SCOPE_LENS"
            reason = "Targets Bully pose [2590,-2764,266] (4,383u east!) and requires chase mode; 0% bind rate on Pyr1. Move under BullyHome Lens."
        else:
            status = "UNKNOWN"
            verdict = "REVIEW"
            reason = ""
    elif kind == "Inverse::PusherClip":
        status = "DEAD_DIRECTIVE (0/0/0, 9,055 NoSolution)"
        verdict = "SCOPE_LENS_OR_PRUNE"
        reason = "Slab at [2662,-2720,266] is 4,455u east of Pyr1; 100% NoSolution (9,055/9,055). Fable v17 kept weight=1 so it still runs & rejects on every BitFSBullyNear cell!"
    else:
        status = "OTHER"
        verdict = "REVIEW"
        reason = ""

    return {
        "idx": idx,
        "lens": lens,
        "kind": kind,
        "target_kind": tk,
        "w_v16": row_v16["weight"],
        "w_v17": row_v17["weight"],
        "center": tuple(round(x, 1) for x in c),
        "hd_v16": round(hd16, 1),
        "dy_v16": round(dy16, 1),
        "status": status,
        "verdict": verdict,
        "reason": reason,
    }


def main():
    _, r16 = extract_inverse_instances(WT_ATLAS)
    _, r17 = extract_inverse_instances(MAIN_ATLAS)
    assert len(r16) == 30 and len(r17) == 30, (len(r16), len(r17))

    verdicts = {}
    print(f"{'#':>2} | {'Lens':21} | {'Kind':19} | {'w16->17':7} | {'hd16':>6} | {'dy16':>6} | {'Verdict':19} | Status")
    print("-" * 135)
    for a, b in zip(r16, r17):
        res = audit_instance(a, b)
        verdicts[res["verdict"]] = verdicts.get(res["verdict"], 0) + 1
        print(
            f"{res['idx']:2d} | {res['lens']:21} | {res['kind']:19} | {str(res['w_v16']):>3}->{str(res['w_v17']):<3} | "
            f"{res['hd_v16']:6.0f} | {res['dy_v16']:+6.0f} | {res['verdict']:19} | {res['status']}"
        )
    print("\nVerdict breakdown:", verdicts)


if __name__ == "__main__":
    main()
