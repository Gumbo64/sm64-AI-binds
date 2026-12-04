#!/usr/bin/env python3
"""Slice-5 Batch 3 final probes (2T, 60s each): SSL:S6 end-to-end (8.1->8.2->S6) & HMC:S2 without Star::Collect noise."""
import json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT_ROOT, "tools/tas120_explore/scouts/scout-5")
sys.path.insert(0, SCOUT_DIR)
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from run_probes import run_probe
from run_probes_b2 import check_cells_rc
from sm64_binds import SM64GameGenerator


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. Trace exact 7310M V062 JRB ship-boarding path (US) for exact waypoints
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    v62 = json.load(open(C.ROUTE_JSON))["visits"][62]
    g = us_gen.create_game(); s = C.FastState(g, C.US)
    for p in us_pads[:v62["entry_frame"]]: g.step_game(p)
    print("=== 7310M V062 JRB ship boarding trace (x>1500 & y>1050) ===", flush=True)
    last_rc = -1
    for f in range(v62["entry_frame"], v62["exit_frame"]):
        g.step_game(us_pads[f])
        p = s.pos
        if s.red_coins != last_rc:
            last_rc = s.red_coins
            print(f"  f={f} (rel={f-v62['entry_frame']}) RC={s.red_coins} c={s.coins} pos=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f})", flush=True)
        elif p[0] > 1800 and p[1] > 1100 and (f % 30 == 0):
            print(f"  f={f} (rel={f-v62['entry_frame']}) APPROACH pos=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f}) act=0x{s.action:x}", flush=True)

    # 2. SSL:S6 End-to-End from outside 8.1 -> Pyramid::TopHole -> 8.2 -> SSLPyramidSecrets (ObjectCount + SecretTriggerTouch) -> S6
    def patch_ssl_pyr(node):
        node["children"].append({
            "kind": "ObjectCount",
            "name": "SSLPyramidSecretsCount",
            "params": {"bhv": ["bhvHiddenStarTrigger"], "max_count": 5},
        })
        node["children"].append({
            "kind": "SecretTriggerTouch",
            "name": "SSLPyramidSecrets",
            "params": {"emit_pos": False, "step": 400, "max_left": 5},
        })

    run_probe(
        gen, "ssl_s6_full_fixed",
        os.path.join(SCOUT_DIR, "ssl_entry.m64"),
        ["Course_SSL", "Course_SSL_Pyramid"],
        "stars:62",
        minutes=1.0,
        dw_extra={
            "Pyramid::TopHole": 80.0,
            "PyramidPillar::*": 65.0,
            "Secrets::Tour": 75.0,
            "SecretTrigger::Touch": 55.0,
            "Mission::ReachHiddenStar": 80.0,
            "Star::Collect": 85.0,
            "Mission::ReachStar": 0.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Klepto::Hit": 0.0,
            "WarpFloor::Enter": 0.0,
        },
        stage_patch={"Course_SSL_Pyramid": patch_ssl_pyr},
        extra_env={"OBRRT_GEO": "1"},
    )
    objs = json.load(open(os.path.join(OBRRT_ROOT, "runs/scout_scout-5_ssl_s6_full_fixed/objectives.json")))
    sec_id = next((o["id"] for o in objs if o["name"] == "SSLPyramidSecrets"), None)
    pyr_id = next((o["id"] for o in objs if o["name"] == "Course_SSL_Pyramid"), None)
    check_cells_rc("runs/scout_scout-5_ssl_s6_full_fixed", pyr_id, 4, sec_id)

    # 3. HMC:S2 Clean (clear Course_HMC stage-level Star::Collect override so non-red stars don't steal 61 rollouts!)
    def patch_hmc_clean(node):
        node["params"]["directive_weights"] = {"Tech::FastExit": 0.0, "Star::Collect": 0.0}

    run_probe(
        gen, "hmc_s2_clean",
        os.path.join(SCOUT_DIR, "hmc_entry.m64"),
        ["Course_HMC"],
        "stars:45",
        minutes=1.0,
        dw_extra={
            "Mission::ReachStar": 0.0,
            "Star::Collect": 0.0,
            "Hmc::DriveCoin": 75.0,
            "RedCoin::Ride": 65.0,
            "RedCoin::Next": 60.0,
            "RedCoin::Chain2": 45.0,
            "Mission::ReachRedCoinStar": 85.0,
            "Hmc::MetalSwitch": 0.0,
        },
        stage_patch={"Course_HMC": patch_hmc_clean},
        extra_env={"OBRRT_GEO": "1"},
    )
    check_cells_rc("runs/scout_scout-5_hmc_s2_clean", 5, 4)


if __name__ == "__main__":
    main()
