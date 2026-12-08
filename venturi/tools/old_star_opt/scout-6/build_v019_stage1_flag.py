#!/usr/bin/env python3
"""Stage 1 of V019 (BoB:100c+S2):
Starting continuously from v019_post_koopa.m64 (25,489f, Koopa racing!),
climb straight to the BoB summit flag (2880, 4293, -4600) using Teleporter / +Y progress
and touch the flag FIRST (KoopaRace::ReachFlag won=1) in ~700-1000f!
"""
import json
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "tools/old_star_opt/scout-6/atlas_v019_stage1_flag.json"

a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
a["name"] = "V019Stage1Flag"
a["doc"] = "Fast cannonless climb to BoB summit flag to lock KoopaRace won=1 before collecting 100c."

excl = set(a["config"].get("exclude_directives", []))
excl.update(["Cannon::Enter", "Cannon::Fire", "Post::Pound", "Post::Circle",
             "RedCoin::Next", "RedCoin::Chain2", "WingRed::Next", "Secrets::Tour", "SecretTrigger::Touch"])
a["config"]["exclude_directives"] = sorted(excl)

a["config"]["directive_weights"] = {
    "KoopaRace::ReachFlag": 90.0,
    "Teleporter::Enter": 45.0,
    "Cap::Collect": 18.0,
    "Fly::Start": 18.0,
    "Coin::Collect": 2.0,
    "Coins::ClusterTour": 2.0,
    "KoopaRace::Claim": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
    "Mission::ReachStar": 0.0,
    "Mission::ReachBox": 0.0,
    "Mission::ReachRedCoinStar": 0.0,
    "Object::Break": 4.0,
    "Enemy::Defeat": 0.0,
    "Cannon::Enter": 0.0,
    "Cannon::Fire": 0.0,
}

for ch in a["atlas"]["children"]:
    if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
        p = ch["params"]
        p["min_stars"] = 21
        p["max_stars"] = 22
        p["key_coins"] = False
        p["key_coin_pareto"] = False
        p["key_supply_sig"] = False
        p["require_100c_first"] = False
        p["stage_bonus"] = 50
        p["progress"] = {"kind": "axis", "axis": "y", "offset": 0.0, "step": 400.0, "weight": 5}
        p.pop("directive_rules", None)
        ch["children"] = [
            {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 250}},
        ]
    elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
        ch["params"]["min_stars"] = 23

OUT.write_text(json.dumps(a, indent=2))
print("Wrote", OUT)
