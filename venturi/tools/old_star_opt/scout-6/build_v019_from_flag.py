#!/usr/bin/env python3
"""Create v019_flag_won.m64 (chain/v019.m64[:27610] — continuous from Frame 0 through v018.m64,
with KoopaRace won=1 PERMANENTLY LOCKED at f=27610!) and build atlas_v019_from_flag.json."""
import json
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

OUT_DIR = ROOT / "tools/old_star_opt/scout-6"
hdr, pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v019.m64"))
# Slice right at f=27610 where Mario already won the race (70u from flag, 540f ahead of Koopa!)
# Append 12 frames of running south off the summit lip so Mario starts descending toward coins immediately
seed_pads = list(pads[:27610])
seed_path = OUT_DIR / "v019_flag_won.m64"
jc.save_m64(str(seed_path), hdr, seed_pads)
print(f"Saved {seed_path}: len={len(seed_pads)} (+{len(seed_pads)-24924}f from v018.m64)")

a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
a["name"] = "V019FromFlagJP"
a["doc"] = "Single-visit JP V019 from flag-won summit (27610f): 100c FIRST -> KoopaRace::Claim S2 SECOND -> 6.1 (23★)."

excl = set(a["config"].get("exclude_directives", []))
excl.update(["Cannon::Enter", "Cannon::Fire", "Post::Pound", "KoopaRace::ReachFlag"])
a["config"]["exclude_directives"] = sorted(excl)

dw = a["config"]["directive_weights"]
dw["Cannon::Enter"] = 0.0
dw["Cannon::Fire"] = 0.0
dw["KoopaRace::ReachFlag"] = 0.0
dw["KoopaRace::Claim"] = 0.0
dw["Teleporter::Enter"] = 12.0
dw["RedCoin::Next"] = 14.0
dw["TwoStar::CoinRun"] = 30.0
dw["TwoStar::WingRing"] = 48.0
dw["Coins::ClusterTour"] = 42.0
dw["Coins::Reach100"] = 36.0
dw["Coins::Spawn100NearStar"] = 44.0
dw["CoinFormation::Sweep"] = 32.0
dw["Coin::Collect"] = 24.0
dw["Enemy::Defeat"] = 24.0
dw["Post::Circle"] = 18.0
dw["Object::Break"] = 12.0
dw["Cap::Collect"] = 28.0
dw["Fly::Start"] = 22.0

for ch in a["atlas"]["children"]:
    if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
        p = ch["params"]
        p["min_stars"] = 21
        p["max_stars"] = 23
        p["require_100c_first"] = True
        p["key_coins"] = True
        p["coin_step"] = 5
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["stage_bonus"] = 50
        p["directive_rules"] = [
            # Phase 1 (0..99c): pure fast 100c collection (NO early star exits, NO Koopa claim yet!)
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
                    "RedCoin::Chain2": 0.0,
                    "WingRed::Next": 0.0,
                    "WingRed::*": 0.0,
                    "SecretTrigger::Touch": 0.0,
                    "Secrets::Tour": 0.0,
                    "Npc::Talk": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "KoopaRace::ReachFlag": 0.0,
                    "Post::Pound": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Tech::FastExit": 0.0,
                },
            },
            # Phase 2 (>=100c, 100c star spawned): grab 100c star IMMEDIATELY!
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 85.0,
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
                    "RedCoin::Next": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Fly::Start": 0.0,
                    "Fly::*": 0.0,
                    "KoopaRace::Claim": 0.0,
                    "Mission::*": 0.0,
                },
            },
            # Phase 3 (has_100c == True): climb/teleport/fly back to Koopa at summit -> Claim S2 -> grab S2 star!
            {
                "has_100c": True,
                "weights": {
                    "KoopaRace::Claim": 90.0,
                    "Star::Collect": 90.0,
                    "Teleporter::Enter": 45.0,
                    "Cap::Collect": 24.0,
                    "Fly::Start": 24.0,
                    "Npc::Talk": 35.0,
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
                    "RedCoin::Next": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                    "Mission::*": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Mission::ReachBox": 0.0,
                    "Mission::ReachHiddenStar": 0.0,
                },
            },
        ]
        # Note: NO max_dist on BoBKoopaClaim so it keys distance buckets ALL the way from bottom of BoB to summit!
        ch["children"] = [
            {"kind": "CapState", "name": "BoBCap", "params": {"timer_step": 150}},
            {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"step": 400, "max_bucket": 30}},
            {"kind": "StarCollect", "name": "BoBStar", "params": {"step": 600, "max_dist": 1200, "emit_pos": False}},
        ]
    elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
        ch["params"]["min_stars"] = 23
        ch["params"]["stage_bonus"] = 120

atlas_path = OUT_DIR / "atlas_v019_from_flag.json"
atlas_path.write_text(json.dumps(a, indent=2))
print("Wrote", atlas_path)
