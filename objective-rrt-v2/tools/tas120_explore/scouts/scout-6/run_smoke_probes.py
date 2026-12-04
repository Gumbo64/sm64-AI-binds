#!/usr/bin/env python3
"""Slice 6 JP ROM (baserom.jp.z64) 35s smoke probes on star120_jp.json stages.
Strictly RAYON_NUM_THREADS=2, OSS_SAVE_BUDGET_MB=256, writes ONLY under
tools/tas120_explore/scouts/scout-6/ and runs/scout_scout-6_*.
"""
import copy
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
ATLAS_SEARCH = ROOT / "target/release/atlas_search"
STAR120 = ROOT / "oss2/atlases/star120_jp.json"
SCOUT_DIR = ROOT / "tools/tas120_explore/scouts/scout-6"
SEEDS_DIR = SCOUT_DIR / "seeds"
ATLAS_OUT = SCOUT_DIR / "atlases"
ATLAS_OUT.mkdir(parents=True, exist_ok=True)


def build_scoped_atlas(full_atlas: dict, stage_names: list[str], out_path: Path):
    """Extract exact Stage nodes from star120_jp.json preserving all facets/rules/config."""
    a = copy.deepcopy(full_atlas)
    base_children = []
    wanted = set(stage_names)
    for ch in a["atlas"]["children"]:
        if ch["kind"] != "Stage":
            base_children.append(ch)
        elif ch["name"] in wanted:
            # Keep exact star120_jp.json facets/directive_rules/weights; widen star gates for isolated test
            ch["params"].pop("min_stars", None)
            ch["params"].pop("max_stars", None)
            ch["params"].pop("min_keys", None)
            ch["params"].pop("max_keys", None)
            base_children.append(ch)
    a["atlas"]["children"] = base_children
    out_path.write_text(json.dumps(a, indent=2))
    return out_path


def inspect_stats(run_dir: Path, seed_frames: int) -> dict:
    st_path = run_dir / "stats.json"
    if not st_path.exists():
        return {"error": "no stats.json"}
    st = json.loads(st_path.read_text())
    ga_kinds = st.get("ga", {}).get("kinds", {})
    top_ga = sorted(
        (
            {
                "kind": k,
                "frames_m": round(v.get("frames", 0) / 1e6, 2),
                "tried": v.get("tried", 0),
                "met": v.get("met", 0),
                "added": v.get("added", 0),
            }
            for k, v in ga_kinds.items()
        ),
        key=lambda x: -x["frames_m"],
    )[:10]

    # Parse stdout for groups, max coins, max stars, goal hit
    stdout = (run_dir / "stdout.log").read_text() if (run_dir / "stdout.log").exists() else ""
    groups_line = ""
    best_lines = []
    trial_hit = None
    for line in stdout.splitlines():
        s = line.strip()
        if s.startswith("groups ("):
            groups_line = s
        if "TRIAL GOAL" in s or "new best" in s.lower() or "exported" in s.lower():
            best_lines.append(s)
        if "TRIAL GOAL" in s:
            trial_hit = s

    # Inspect cells/summary if present
    summary = {}
    sp = run_dir / "summary.json"
    if sp.exists():
        try:
            summary = json.loads(sp.read_text())
        except Exception:
            pass

    return {
        "iterations": st.get("iterations"),
        "frames_m": round(st.get("frames", 0) / 1e6, 2),
        "cells": st.get("cells"),
        "seed_frames": seed_frames,
        "trial_hit": trial_hit,
        "groups": groups_line,
        "summary_keys": {k: summary.get(k) for k in ("best", "max_stars", "max_coins", "max_red_coins", "zones") if k in summary},
        "best_lines": best_lines[-5:],
        "top_ga": top_ga,
        "all_ga_zero_met": [
            {"kind": k, "tried": v.get("tried", 0), "added": v.get("added", 0), "frames_m": round(v.get("frames", 0) / 1e6, 2)}
            for k, v in ga_kinds.items()
            if v.get("tried", 0) >= 15 and v.get("met", 0) == 0
        ],
    }


def m64_frames(p: Path) -> int:
    return (p.stat().st_size - 1024) // 4


def main():
    full = json.loads(STAR120.read_text())
    probes = [
        {
            "id": "v019_bob_100c_s2",
            "seed": SEEDS_DIR / "v019_spawn.m64",
            "stages": ["Course_BoB", "Lobby_0to33"],
            "goal": "stars:23@6.1",
            "minutes": 0.58,
            "doc": "V019 BoB A2 (21->23★: 100c + Koopa Race S2) on star120_jp.json Course_BoB",
        },
        {
            "id": "v027_bbh_100c_s2",
            "seed": SEEDS_DIR / "v027_spawn.m64",
            "stages": ["Course_BBH", "Courtyard_BBH"],
            "goal": "stars:32@26.1",
            "minutes": 0.58,
            "doc": "V027 BBH A2 (30->32★: 100c + S2) on star120_jp.json Course_BBH",
        },
        {
            "id": "v041_hmc_100c_s2",
            "seed": SEEDS_DIR / "v041_42_spawn.m64",
            "stages": ["Course_HMC", "Basement_33to74"],
            "goal": "stars:46@6.3",
            "minutes": 0.58,
            "doc": "V041 HMC A1 (44->46★: 100c + S2) on star120_jp.json Course_HMC",
        },
        {
            "id": "v053_lll_100c_s5",
            "seed": SEEDS_DIR / "v053_spawn.m64",
            "stages": ["Course_LLL", "Course_LLL_Volcano", "Basement_33to74"],
            "goal": "stars:58@6.3",
            "minutes": 0.58,
            "doc": "V053 LLL A5 (56->58★: 100c + S5 Volcano) on star120_jp.json Course_LLL+Volcano",
        },
        {
            "id": "v057_ssl_100c_s6",
            "seed": SEEDS_DIR / "v057_spawn.m64",
            "stages": ["Course_SSL", "Course_SSL_Pyramid", "Course_SSL_Eyerok", "Basement_33to74"],
            "goal": "stars:63@6.3",
            "minutes": 0.58,
            "doc": "V057 SSL A2 (61->63★: 100c + S6 Pyramid Puzzle) on star120_jp.json Course_SSL+Pyramid",
        },
    ]

    results = {}
    for p in probes:
        pid = p["id"]
        seed_f = m64_frames(p["seed"])
        atlas_p = build_scoped_atlas(full, p["stages"], ATLAS_OUT / f"{pid}.json")
        run_dir = ROOT / f"runs/scout_scout-6_{pid}"
        if run_dir.exists():
            shutil.rmtree(run_dir)

        env = os.environ.copy()
        env["RAYON_NUM_THREADS"] = "2"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = JP_ROM
        env["OSS_TRIAL_FROM"] = str(seed_f)
        env["OSS_TRIAL_GOAL"] = p["goal"]
        env["OBRRT_TWOSTAR"] = "1"
        env["OBRRT_GEO"] = "1"
        env["OBRRT_GEO_STEER"] = "1"
        env["OBRRT_FLY"] = "1"

        cmd = [
            str(ATLAS_SEARCH),
            str(atlas_p),
            str(p["minutes"]),
            "1",
            "--mode", "explore",
            "--load-m64", str(p["seed"]),
            "--out", str(run_dir),
        ]
        print(f"\n>>> Running [{pid}] ({p['doc']}) seed_f={seed_f} goal={p['goal']} (35s, 2T JP)...", flush=True)
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
        dt = time.time() - t0
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
        info = inspect_stats(run_dir, seed_f)
        info["rc"] = proc.returncode
        info["wall_s"] = round(dt, 1)
        results[pid] = info

        print(f"    rc={proc.returncode} wall={dt:.1f}s frames={info.get('frames_m')}M cells={info.get('cells')} hit={info.get('trial_hit')}", flush=True)
        print(f"    groups: {info.get('groups')}", flush=True)
        for bl in info.get("best_lines", [])[-3:]:
            print(f"    best: {bl}", flush=True)
        print("    top_ga:", flush=True)
        for g in info.get("top_ga", [])[:7]:
            print(f"      {g['kind']:28s} {g['frames_m']:5.2f}M  tried={g['tried']:4d} met={g['met']:4d} add={g['added']:4d}", flush=True)
        if info.get("all_ga_zero_met"):
            print("    DEAD (met=0, tried>=15):", info["all_ga_zero_met"][:6], flush=True)

    (SCOUT_DIR / "smoke_probes_results.json").write_text(json.dumps(results, indent=2))
    print("\nSaved results to smoke_probes_results.json", flush=True)


if __name__ == "__main__":
    main()
