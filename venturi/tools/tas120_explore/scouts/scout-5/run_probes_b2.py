#!/usr/bin/env python3
"""Slice-5 Batch 2 fix-verification JP probes (strictly 2 CPU threads, 45-60s each)."""
import json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT_ROOT, "tools/tas120_explore/scouts/scout-5")
sys.path.insert(0, SCOUT_DIR)
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from run_probes import run_probe
from sm64_binds import SM64GameGenerator


def check_cells_rc(run_dir, stage_id, rc_field=4, extra_id=None):
    rc_hist = {}
    extra_vals = {}
    max_stars = 0
    for ln in open(os.path.join(OBRRT_ROOT, run_dir, "cells.jsonl")):
        r = json.loads(ln)
        for o, f, v in r["key"]:
            if o == 0 and f == 2 and v > max_stars:
                max_stars = v
            if o == stage_id and f == rc_field:
                rc_hist[v] = rc_hist.get(v, 0) + 1
            if extra_id is not None and o == extra_id and f == 2:
                extra_vals[v] = extra_vals.get(v, 0) + 1
    print(f"  [CELLS {run_dir}] max_stars={max_stars} rc_hist={sorted(rc_hist.items())} extra_left={sorted(extra_vals.items())}", flush=True)


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. SSL:S6 Pyramid Interior WITH SecretTriggerTouch facet!
    def patch_ssl_pyr(node):
        node["children"].append({
            "kind": "SecretTriggerTouch",
            "name": "SSLPyramidSecrets",
            "params": {"emit_pos": False, "step": 400, "max_left": 5},
        })

    run_probe(
        gen, "ssl_s6_pyr_fixed",
        os.path.join(SCOUT_DIR, "ssl_pyramid_entry.m64"),
        ["Course_SSL", "Course_SSL_Pyramid"],
        "stars:62",
        minutes=0.75,
        dw_extra={"Secrets::Tour": 70.0, "SecretTrigger::Touch": 55.0, "Star::Collect": 80.0, "Mission::ReachHiddenStar": 75.0, "Mission::ReachStar": 0.0, "WarpFloor::Enter": 0.0},
        stage_patch={"Course_SSL_Pyramid": patch_ssl_pyr},
        extra_env={"OBRRT_GEO": "1"},
    )
    # Inspect secret counts in ssl_s6_pyr_fixed
    # Find SSLPyramidSecrets id from objectives.json
    objs = json.load(open(os.path.join(OBRRT_ROOT, "runs/scout_scout-5_ssl_s6_pyr_fixed/objectives.json")))
    sec_id = next((o["id"] for o in objs if o["name"] == "SSLPyramidSecrets"), None)
    pyr_id = next((o["id"] for o in objs if o["name"] == "Course_SSL_Pyramid"), None)
    check_cells_rc("runs/scout_scout-5_ssl_s6_pyr_fixed", pyr_id, 4, sec_id)

    # 2. SSL:S6 Exterior -> Pyramid TopHole (does Pyramid::TopHole drop into 8.2 in 45s?)
    run_probe(
        gen, "ssl_s6_ext_tophole",
        os.path.join(SCOUT_DIR, "ssl_entry.m64"),
        ["Course_SSL", "Course_SSL_Pyramid"],
        "zone:8.2",
        minutes=0.75,
        dw_extra={"Pyramid::TopHole": 80.0, "PyramidPillar::*": 65.0, "WarpHole::Enter": 40.0, "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0},
        stage_patch={"Course_SSL_Pyramid": patch_ssl_pyr},
        extra_env={"OBRRT_GEO": "1"},
    )

    # 3. JRB:S4 Fresh Act 2 (collect all 8 red coins + grab ship deck star!)
    run_probe(
        gen, "jrb_s4_fresh",
        os.path.join(OBRRT_ROOT, "runs/jp120_cleanup/blitz_02_jrb_s2/course_entry.m64"),
        ["Course_JRB", "Course_JRB_Ship"],
        "stars:99",
        minutes=1.0,
        dw_extra={"RedCoin::Next": 70.0, "RedCoin::Chain2": 55.0, "Mission::ReachRedCoinStar": 80.0, "Star::Collect": 80.0, "Eel::TouchTail": 0.0, "Mission::ReachStar": 0.0},
        extra_env={"OBRRT_GEO": "1"},
    )
    check_cells_rc("runs/scout_scout-5_jrb_s4_fresh", 5, 4)

    # 4. HMC:S2 Focused 60s (low non-red Star::Collect noise, high Hmc::DriveCoin + RedCoin::Ride/Next)
    run_probe(
        gen, "hmc_s2_60s",
        os.path.join(SCOUT_DIR, "hmc_entry.m64"),
        ["Course_HMC"],
        "stars:45",
        minutes=1.0,
        dw_extra={"Mission::ReachStar": 0.0, "Star::Collect": 2.0, "Hmc::DriveCoin": 75.0, "RedCoin::Ride": 65.0, "RedCoin::Next": 60.0, "RedCoin::Chain2": 45.0, "Mission::ReachRedCoinStar": 85.0},
        extra_env={"OBRRT_GEO": "1"},
    )
    check_cells_rc("runs/scout_scout-5_hmc_s2_60s", 5, 4)


if __name__ == "__main__":
    main()
