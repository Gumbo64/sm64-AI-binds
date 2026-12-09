#!/usr/bin/env python3
"""5-Second Geometric Coverage Audit of ALL RngLens Volumes in star120_{jp,us}.json.

Streams `master_live_120star_jp.m64` (for `star120_jp.json`) and `tasvideos-7310M-120star.m64`
(for `star120_us.json`) in a single fast pass, checking EVERY `RngLens` node against live
controllable Mario trajectories and flagging:
  - DEAD_LENS: 0 controllable hits (wrong center, too small radius, wrong stars/coins!)
  - PARTIAL_CUTOFF: box/sphere cuts off a significant fraction of controllable frames in the
    target (level, area, stars, coins) slice (like TTC ±1600 XZ cutting off 29.7%!)
  - Exact live Mario bounding box `[min_x..max_x, min_y..max_y, min_z..max_z]` and closest
    approach distance for every lens, plus ready-to-paste geometry fixes for `v78`!
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))

import jp_core as jc
from sm64_binds import SM64GameGenerator


def extract_rng_lenses(atlas_path: str) -> List[Dict[str, Any]]:
    data = json.load(open(atlas_path))
    out: List[Dict[str, Any]] = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("kind") == "RngLens":
                out.append({"name": node.get("name", "?"), "params": node.get("params", {})})
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(node, list):
            for it in node:
                walk(it)

    walk(data)
    return out


def point_in_geom(pos: Tuple[float, float, float], pr: Dict[str, Any]) -> Tuple[bool, float]:
    """Return `(inside, distance_outside)` for sphere (`center`/`radius`) or AABB (`min`/`max`)."""
    x, y, z = pos
    if "center" in pr and "radius" in pr:
        cx, cy, cz = pr["center"]
        r = float(pr["radius"])
        d = math.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2)
        return (d <= r), max(0.0, d - r)
    if "min" in pr and "max" in pr:
        mn = pr["min"]
        mx = pr["max"]
        dx = max(mn[0] - x, 0.0, x - mx[0])
        dy = max(mn[1] - y, 0.0, y - mx[1])
        dz = max(mn[2] - z, 0.0, z - mx[2])
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        return (d == 0.0), d
    return True, 0.0


def audit_atlas(rom_tag: str, atlas_path: str, m64_path: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    lenses = extract_rng_lenses(atlas_path)
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)

    # Index lenses by (level, area) for O(1) per-frame lookup!
    by_la: Dict[Tuple[int, int], List[int]] = {}
    stats = []
    for idx, ln in enumerate(lenses):
        pr = ln["params"]
        lv = int(pr.get("level", -1))
        ar = int(pr.get("area", -1))
        by_la.setdefault((lv, ar), []).append(idx)
        stats.append({
            "name": ln["name"],
            "level": lv,
            "area": ar,
            "params": pr,
            "is_box": ("min" in pr and "max" in pr),
            "slice_ctrl_frames": 0,
            "hit_all_frames": 0,
            "hit_ctrl_frames": 0,
            "min_dist_outside": 1e9,
            "closest_pos": None,
            "closest_frame": None,
            "slice_bbox_min": [1e9, 1e9, 1e9],
            "slice_bbox_max": [-1e9, -1e9, -1e9],
            "outside_bbox_min": [1e9, 1e9, 1e9],
            "outside_bbox_max": [-1e9, -1e9, -1e9],
            "outside_y_in_range_frames": 0,  # Specifically checks horizontal XZ cutoff when Y is inside box!
            "y_in_range_frames": 0,
        })

    # Also track total controllable frames per level (for multi-box course coverage like TTC!)
    course_ctrl_frames: Dict[Tuple[int, int], int] = {}
    course_covered_frames: Dict[Tuple[int, int], int] = {}
    course_bbox: Dict[Tuple[int, int], List[List[float]]] = {}

    for f, p in enumerate(pads):
        lv, ar = st.level, st.area
        idxs = by_la.get((lv, ar))
        if idxs:
            ctrl = not st.busy()
            pos = st.pos
            stars = st.stars
            coins = st.coins
            if ctrl:
                course_ctrl_frames[(lv, ar)] = course_ctrl_frames.get((lv, ar), 0) + 1
                bb = course_bbox.setdefault((lv, ar), [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]])
                for axis in range(3):
                    if pos[axis] < bb[0][axis]: bb[0][axis] = pos[axis]
                    if pos[axis] > bb[1][axis]: bb[1][axis] = pos[axis]
            any_hit_ctrl = False
            for idx in idxs:
                s = stats[idx]
                pr = s["params"]
                ms = pr.get("min_stars")
                xs = pr.get("max_stars")
                mc = pr.get("min_coins")
                xc = pr.get("max_coins")
                if ms is not None and stars < ms: continue
                if xs is not None and stars > xs: continue
                if mc is not None and coins < mc: continue
                if xc is not None and coins > xc: continue

                inside, dout = point_in_geom(pos, pr)
                if ctrl:
                    s["slice_ctrl_frames"] += 1
                    for axis in range(3):
                        if pos[axis] < s["slice_bbox_min"][axis]: s["slice_bbox_min"][axis] = pos[axis]
                        if pos[axis] > s["slice_bbox_max"][axis]: s["slice_bbox_max"][axis] = pos[axis]
                    if s["is_box"]:
                        mn, mx = pr["min"], pr["max"]
                        if mn[1] <= pos[1] <= mx[1]:
                            s["y_in_range_frames"] += 1
                            if not inside:
                                s["outside_y_in_range_frames"] += 1
                                for axis in range(3):
                                    if pos[axis] < s["outside_bbox_min"][axis]: s["outside_bbox_min"][axis] = pos[axis]
                                    if pos[axis] > s["outside_bbox_max"][axis]: s["outside_bbox_max"][axis] = pos[axis]
                    if dout < s["min_dist_outside"]:
                        s["min_dist_outside"] = dout
                        s["closest_pos"] = [round(v, 1) for v in pos]
                        s["closest_frame"] = f
                if inside:
                    s["hit_all_frames"] += 1
                    if ctrl:
                        s["hit_ctrl_frames"] += 1
                        any_hit_ctrl = True
            if ctrl and any_hit_ctrl:
                course_covered_frames[(lv, ar)] = course_covered_frames.get((lv, ar), 0) + 1
        g.step_game(p)

    # Summarize flags and suggested fixes!
    report_lenses = []
    flagged = []
    for s in stats:
        pr = s["params"]
        sc = s["slice_ctrl_frames"]
        hc = s["hit_ctrl_frames"]
        ha = s["hit_all_frames"]
        flag = "OK"
        note = ""
        if hc == 0:
            flag = "DEAD_ZERO_CTRL_HITS" if ha == 0 else "BUSY_ONLY_ZERO_CTRL_HITS"
            note = f"hit_all={ha}, hit_ctrl=0, slice_ctrl={sc}, min_dist_outside={round(s['min_dist_outside'],1)}u at f={s['closest_frame']} pos={s['closest_pos']}"
        elif s["is_box"] and s["y_in_range_frames"] > 0:
            cut_pct = 100.0 * s["outside_y_in_range_frames"] / s["y_in_range_frames"]
            if cut_pct >= 5.0:
                flag = "BOX_HORIZONTAL_CUTOFF"
                note = (
                    f"Cuts off {s['outside_y_in_range_frames']}/{s['y_in_range_frames']} ({cut_pct:.1f}%) "
                    f"controllable frames in its Y-band! Outside bbox: "
                    f"X=[{s['outside_bbox_min'][0]:.0f}..{s['outside_bbox_max'][0]:.0f}], "
                    f"Z=[{s['outside_bbox_min'][2]:.0f}..{s['outside_bbox_max'][2]:.0f}]"
                )
        elif hc < 5 and s["level"] in (6, 16, 26):
            flag = "NARROW_PRE_PAINTING_CHOKE"
            note = f"Only {hc} controllable hit frames (hit_all={ha}); consider widening radius slightly."

        rec = {
            "name": s["name"],
            "level": s["level"],
            "area": s["area"],
            "flag": flag,
            "hit_ctrl_frames": hc,
            "hit_all_frames": ha,
            "slice_ctrl_frames": sc,
            "min_dist_outside": round(s["min_dist_outside"], 1) if s["min_dist_outside"] < 1e8 else None,
            "closest_frame": s["closest_frame"],
            "closest_pos": s["closest_pos"],
            "y_in_range_frames": s["y_in_range_frames"],
            "outside_y_in_range_frames": s["outside_y_in_range_frames"],
            "note": note,
        }
        if s["slice_ctrl_frames"] > 0:
            rec["slice_bbox_min"] = [round(v, 0) for v in s["slice_bbox_min"]]
            rec["slice_bbox_max"] = [round(v, 0) for v in s["slice_bbox_max"]]
        report_lenses.append(rec)
        if flag != "OK":
            flagged.append(rec)

    # Course-level aggregate for multi-box courses (e.g. L14A1 TTC)
    course_summary = {}
    for (lv, ar), tot in sorted(course_ctrl_frames.items()):
        cov = course_covered_frames.get((lv, ar), 0)
        bb = course_bbox[(lv, ar)]
        course_summary[f"L{lv}A{ar}"] = {
            "ctrl_frames": tot,
            "covered_ctrl_frames": cov,
            "coverage_pct": round(100.0 * cov / max(1, tot), 2),
            "mario_bbox_min": [round(v, 0) for v in bb[0]],
            "mario_bbox_max": [round(v, 0) for v in bb[1]],
        }

    return {
        "rom": rom_tag,
        "atlas": atlas_path,
        "m64": m64_path,
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "total_lenses": len(lenses),
        "flagged_count": len(flagged),
        "flagged": flagged,
        "course_summary": course_summary,
        "lenses": report_lenses,
    }


def main() -> None:
    jp_res = audit_atlas(
        "jp",
        os.path.join(BASE_DIR, "engine/atlases/star120_jp.json"),
        os.path.join(BASE_DIR, "runs/ds_swarm/master_live_120star_jp.m64"),
    )
    us_res = audit_atlas(
        "us",
        os.path.join(BASE_DIR, "engine/atlases/star120_us.json"),
        jc.US_M64,
    )
    out = {"jp": jp_res, "us": us_res}
    out_path = os.path.join(BASE_DIR, "runs/gpu_gates/rng_lens_geometry_audit.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as fp:
        json.dump(out, fp, indent=2)

    for tag, r in (("JP", jp_res), ("US", us_res)):
        print(f"\n=== {tag} RngLens Geometry Audit ({r['total_lenses']} lenses, {r['elapsed_s']}s) | FLAGGED: {r['flagged_count']} ===")
        for fl in r["flagged"]:
            print(f"  [{fl['flag']:25s}] {fl['name']:32s} L{fl['level']}A{fl['area']} | {fl['note']}")
        # Print L14A1 TTC course coverage explicitly
        if "L14A1" in r["course_summary"]:
            print(f"  TTC L14A1 aggregate: {r['course_summary']['L14A1']}")
    print(f"\nSaved: {out_path}")


if __name__ == "__main__":
    main()
