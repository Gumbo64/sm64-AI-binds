#!/usr/bin/env python3
"""Generate focused V019 (BoB:100c+S2, cannonless during Koopa Race!) atlas for #149 atlas_search."""
import copy
import json
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "tools/old_star_opt/scout-6/atlas_v019_bob_100c_s2.json"

full = json.loads((ROOT / "oss2/atlases/star120_jp.json").read_text())
a = copy.deepcopy(full)

# Keep base helpers + Course_BoB + Lobby_0to33 (exit at 23★!)
children = []
for ch in a["atlas"]["children"]:
    if ch["kind"] != "Stage":
        children.append(ch)
    elif ch["name"] == "Course_BoB":
        p = ch["params"]
        p.pop("min_stars", None)
        p.pop("max_stars", None)
        p.pop("min_keys", None)
        p.pop("max_keys", None)
        p["require_100c_first"] = True
        p["key_coins"] = True
        p["coin_step"] = 5
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["key_red_coins"] = True
        p["key_red_coin_mask"] = True
        p["red_coin_star"] = 3
        p["stage_bonus"] = 20
        # NEVER enter cannon during Koopa Race (cheat disqualification!)
        p["directive_weights"] = {
            "Cannon::Enter": 0.0,
            "Cannon::Fire": 0.0,
            "Post::Pound": 0.0,
            "Tech::FastExit": 0.0,
            "Bobomb::GateClip": 0.0,
            "Mission::ReachBox": 0.0,
            "Secrets::Tour": 0.0,
            "SecretTrigger::Touch": 0.0,
        }
        p["directive_rules"] = [
            # Phase 1 (0..99c): collect 100c fast (Wing Cap rings, red coins, clusters, coin run)
            # AND allow touching Koopa Race flag early so Koopa never wins! Never claim S2 before 100c!
            {
                "has_100c": False,
                "min_coins": 0,
                "max_coins": 99,
                "weights": {
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Mission::ReachBox": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "Npc::Talk": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Coins::ClusterTour": 36.0,
                    "Coins::Reach100": 34.0,
                    "Coins::Milestone": 20.0,
                    "TwoStar::CoinRun": 36.0,
                    "TwoStar::WingRing": 40.0,
                    "Coins::Spawn100NearStar": 44.0,
                    "RedCoin::Next": 22.0,
                    "Object::Break": 22.0,
                    "Cap::Collect": 28.0,
                    "Fly::Start": 26.0,
                    "Teleporter::Enter": 14.0,
                    "KoopaRace::ReachFlag": 18.0,
                },
            },
            # Phase 2 (>=100c, 100c star spawned): grab 100c star IMMEDIATELY!
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 70.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                },
            },
            # Phase 3 (has_100c == True): finish Koopa Race -> Claim S2 -> grab S2 star!
            {
                "has_100c": True,
                "weights": {
                    "KoopaRace::ReachFlag": 60.0,
                    "KoopaRace::Claim": 75.0,
                    "Star::Collect": 75.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Mission::ReachBox": 0.0,
                    "RedCoin::Next": 0.0,
                    "RedCoin::Chain2": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "TwoStar::WingRing": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Teleporter::Enter": 24.0,
                },
            },
        ]
        # Keep CapState, KoopaRaceReachFlag, KoopaRaceClaim, StarCollect
        ch["children"] = [
            c for c in ch["children"]
            if c["kind"] in ("CapState", "KoopaRaceReachFlag", "KoopaRaceClaim", "StarCollect", "RngLens")
        ]
        children.append(ch)
    elif ch["name"] == "Lobby_0to33":
        ch["params"]["min_stars"] = 23
        ch["params"]["max_stars"] = 24
        ch["params"]["stage_bonus"] = 120
        ch["children"] = []
        children.append(ch)

a["atlas"]["children"] = children
# Also globally exclude Cannon::Enter/Fire for V019 safety!
excl = set(a["config"].get("exclude_directives", []))
excl.update(["Cannon::Enter", "Cannon::Fire", "Post::Pound", "Post::Circle"])
a["config"]["exclude_directives"] = sorted(excl)

OUT.write_text(json.dumps(a, indent=2))
print("Wrote", OUT)
