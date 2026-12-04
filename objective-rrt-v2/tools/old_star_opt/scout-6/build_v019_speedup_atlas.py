#!/usr/bin/env python3
"""Build a surgical 2-stage --mode speedup atlas for tools/jp_port/chain/v019.m64
(24,924f -> 40,281f: BoB:S2 [21->22★] + BoB:100c+S5 [22->24★] -> 6.1)."""
import json
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "tools/old_star_opt/scout-6/atlas_v019_speedup.json"

a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
a["name"] = "V019SpeedupJP"
a["doc"] = "Speedup atlas for chain/v019.m64 (24924->40281f): Stage 1 BoB:S2 (21★) + Stage 2 BoB:100c+S5 (22..23★) -> 6.1 (24★)."

# Ensure fast speedup config (keep cannons available in Stage 2, suppressed in Stage 1!)
a["config"]["exclude_directives"] = ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait"]
dw = a["config"]["directive_weights"]
dw["KoopaRace::ReachFlag"] = 40.0
dw["KoopaRace::Claim"] = 60.0
dw["Teleporter::Enter"] = 24.0
dw["Painting::Enter"] = 45.0
dw["Door::Enter"] = 35.0
dw["Cannon::Enter"] = 18.0
dw["Cannon::Fire"] = 30.0
dw["Npc::Talk"] = 18.0

base_children = [c for c in a["atlas"]["children"] if c["kind"] != "Stage"]
bob_template = [c for c in a["atlas"]["children"] if c["kind"] == "Stage" and c["name"] == "Course_BoB"][0]

# Hub stage for entering BoB at 21★ and 22★
hub_mid = {
    "kind": "Stage",
    "name": "Lobby_BoB_Mid",
    "params": {
        "level": 6,
        "area": 1,
        "min_stars": 21,
        "max_stars": 23,
        "grid_log2": 9,
        "stage_bonus": 30,
        "directive_weights": {
            "Painting::Enter": 60.0,
            "Door::Enter": 45.0,
            "StarDoor::Enter": 0.0,
            "WarpHole::Enter": 0.0,
            "Npc::Talk": 0.0,
        },
    },
    "children": [],
}

# Stage 1: BoB:S2 Koopa Race (21★ -> 22★), NO cannons!
bob_s2 = {
    "kind": "Stage",
    "name": "Course_BoB_S2",
    "params": {
        "level": 9,
        "min_stars": 21,
        "max_stars": 21,
        "grid_log2": 8,
        "y_grid_log2": 8,
        "stage_bonus": 40,
        "progress": {"kind": "axis", "axis": "y", "offset": 0.0, "step": 400.0, "weight": 4},
        "directive_weights": {
            "KoopaRace::ReachFlag": 75.0,
            "KoopaRace::Claim": 85.0,
            "Star::Collect": 85.0,
            "Teleporter::Enter": 40.0,
            "Npc::Talk": 30.0,
            "Cap::Collect": 16.0,
            "Fly::Start": 16.0,
            "Cannon::Enter": 0.0,
            "Cannon::Fire": 0.0,
            "Coin::Collect": 0.0,
            "Coins::ClusterTour": 0.0,
            "Coins::Reach100": 0.0,
            "TwoStar::CoinRun": 0.0,
            "TwoStar::WingRing": 0.0,
            "CoinFormation::Sweep": 0.0,
            "RedCoin::Next": 0.0,
            "Mission::ReachStar": 0.0,
            "Mission::ReachBox": 0.0,
        },
    },
    "children": [
        {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 250}},
        {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"max_dist": 1600}},
        {"kind": "StarCollect", "name": "BoBStarS2", "params": {"step": 600, "max_dist": 1200, "emit_pos": False}},
    ],
}

# Stage 2: BoB:100c+S5 (22★ -> 24★) using proven coin100_bob_jp.json params!
bob_100c = json.loads(json.dumps(bob_template))
bob_100c["name"] = "Course_BoB_100c_S5"
bob_100c["params"]["min_stars"] = 22
bob_100c["params"]["max_stars"] = 23
bob_100c["params"]["stage_bonus"] = 70
# Make sure Npc::Talk / Cannon::Enter / Cannon::Fire allowed if useful, plus WingRing / ClusterTour
bob_100c["params"]["directive_weights"] = {
    "KoopaRace::ReachFlag": 0.0,
    "KoopaRace::Claim": 0.0,
    "Cannon::Enter": 18.0,
    "Cannon::Fire": 32.0,
}

# Done Hub stage (24★ @ 6.1)
hub_done = {
    "kind": "Stage",
    "name": "Hub_Exit_BoB",
    "params": {
        "level": 6,
        "area": 1,
        "min_stars": 24,
        "grid_log2": 9,
        "stage_bonus": 150,
    },
    "children": [],
}

a["atlas"]["children"] = base_children + [hub_mid, bob_s2, bob_100c, hub_done]
OUT.write_text(json.dumps(a, indent=2))
print("Wrote", OUT)
