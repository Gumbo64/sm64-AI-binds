#!/usr/bin/env python3
"""Build V019 BoB:100c+S2 v2 atlas using proven coin100_bob_jp.json coin weights
(NO RedCoin spam, NO key_red_coins explosion, NO cannon cheat, + KoopaRace::ReachFlag/Claim!).
"""
import json
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "tools/old_star_opt/scout-6/atlas_v019_bob_100c_s2_v2.json"

a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
a["name"] = "V019BoB100cS2JP"
a["doc"] = "Single-visit JP V019 BoB:100c (first) + S2 Koopa Race (second, cannonless!)."

# Exclude cannon directives completely so Mario NEVER triggers Koopa cannon-cheat!
excl = set(a["config"].get("exclude_directives", []))
excl.update(["Cannon::Enter", "Cannon::Fire", "Post::Pound"])
a["config"]["exclude_directives"] = sorted(excl)

dw = a["config"]["directive_weights"]
dw["Cannon::Enter"] = 0.0
dw["Cannon::Fire"] = 0.0
dw["KoopaRace::ReachFlag"] = 24.0
dw["KoopaRace::Claim"] = 0.0
dw["Teleporter::Enter"] = 18.0

for ch in a["atlas"]["children"]:
    if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
        p = ch["params"]
        p["min_stars"] = 21
        p["max_stars"] = 23
        p["require_100c_first"] = True
        p["key_coins"] = True
        p["coin_step"] = 10
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["stage_bonus"] = 50
        p["directive_rules"] = [
            # Phase 1 (0..99c): collect 100c fast AND allow KoopaRace::ReachFlag so Mario beats Koopa to summit!
            {
                "has_100c": False,
                "max_coins": 99,
                "weights": {
                    "Star::Collect": 0.0,
                    "Mission::*": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Mission::ReachBox": 0.0,
                    "Mission::ReachHiddenStar": 0.0,
                    "RedCoin::Next": 0.0,
                    "RedCoin::Chain2": 0.0,
                    "WingRed::Next": 0.0,
                    "WingRed::*": 0.0,
                    "SecretTrigger::Touch": 0.0,
                    "Secrets::Tour": 0.0,
                    "Npc::Talk": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "Post::Pound": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Tech::FastExit": 0.0,
                    "KoopaRace::ReachFlag": 22.0,
                },
            },
            # Phase 2 (>=100c, 100c star spawned): grab 100c star IMMEDIATELY!
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 70.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Spawn100NearStar": 0.0,
                    "Coins::Milestone": 0.0,
                    "CoinFormation::Sweep": 0.0,
                    "Coin::Collect": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "TwoStar::WingRing": 0.0,
                    "Enemy::Defeat": 0.0,
                    "Post::Circle": 0.0,
                    "Object::Break": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Fly::Start": 0.0,
                    "Fly::*": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "Mission::*": 0.0,
                },
            },
            # Phase 3 (has_100c == True): reach summit flag (if not yet reached) -> Claim S2 -> collect S2 star!
            {
                "has_100c": True,
                "weights": {
                    "KoopaRace::ReachFlag": 65.0,
                    "KoopaRace::Claim": 80.0,
                    "Star::Collect": 80.0,
                    "Teleporter::Enter": 24.0,
                    "Cap::Collect": 16.0,
                    "Fly::Start": 16.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Spawn100NearStar": 0.0,
                    "Coins::Milestone": 0.0,
                    "CoinFormation::Sweep": 0.0,
                    "Coin::Collect": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "TwoStar::WingRing": 0.0,
                    "Enemy::Defeat": 0.0,
                    "Post::Circle": 0.0,
                    "Object::Break": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Mission::*": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Mission::ReachBox": 0.0,
                    "Mission::ReachHiddenStar": 0.0,
                    "RedCoin::Next": 0.0,
                },
            },
        ]
        # Add KoopaRaceReachFlag & KoopaRaceClaim facets alongside BoBCap & BoBStar!
        ch["children"] = [
            {"kind": "CapState", "name": "BoBCap", "params": {"timer_step": 150}},
            {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 300}},
            {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"max_dist": 1400}},
            {"kind": "StarCollect", "name": "BoBStar", "params": {"step": 600, "max_dist": 1200, "emit_pos": False}},
        ]
    elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
        ch["params"]["min_stars"] = 23
        ch["params"]["stage_bonus"] = 120

OUT.write_text(json.dumps(a, indent=2))
print("Wrote", OUT)
