#!/usr/bin/env python3
"""Probe D: Targeted 30s JP probes for S1 + Pole::Climb (from y=-1627) and S5 Moving Bars (from y=+1052)."""
import json
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT = os.path.join(ROOT, "tools/tas120_explore/scouts/scout-2")
sys.path.insert(0, SCOUT)
from probeB_all_stars import make_probe_atlas, run_probe

if __name__ == "__main__":
    # D1: From coin100_ttc_jp_upper_mid.m64 (y=-1627, rc=8) -> test S1 (-1450,-1130,-1050) + Pole::Climb (-1080,-840,1573)
    dw_s1_pole = {
        "Mission::ReachStar": 14.0,
        "Star::Collect": 5.0,
        "Platform::Board": 24.0,
        "Platform::Ride": 24.0,
        "Pole::Climb": 28.0,
        "WallKick::Climb": 14.0,
        "TripleJumpWallKick::Climb": 14.0,
        "BlueCoinSwitch::Press": 12.0,
        "RedCoin::Next": 0.0,
        "Coins::ClusterTour": 0.0,
        "Coins::Reach100": 0.0,
    }
    a_d1 = make_probe_atlas("D1_s1_pole", dw_s1_pole, include_rng=False, y_offset=5000.0)

    # D2: From coin100_ttc_jp_v5_top.m64 (y=+1052) -> test S5 (-1050, 2400, -790) + climb toward y=6000
    dw_s5 = {
        "Mission::ReachStar": 16.0,
        "Star::Collect": 5.0,
        "Platform::Board": 20.0,
        "Platform::Ride": 20.0,
        "WallKick::Climb": 18.0,
        "TripleJumpWallKick::Climb": 18.0,
        "RedCoin::Next": 0.0,
        "Coins::ClusterTour": 0.0,
        "Coins::Reach100": 0.0,
    }
    a_d2 = make_probe_atlas("D2_s5_upper", dw_s5, include_rng=False, y_offset=5000.0)

    r1 = run_probe("D1_s1_pole_slow0", os.path.join(ROOT, "runs/coin100_ttc_jp_upper_mid.m64"), a_d1, minutes=0.50)
    r2 = run_probe("D2_s5_upper_slow0", os.path.join(ROOT, "runs/coin100_ttc_jp_v5_top.m64"), a_d2, minutes=0.50)
    json.dump([r1, r2], open(os.path.join(SCOUT, "summary_probeD.json"), "w"), indent=2)
