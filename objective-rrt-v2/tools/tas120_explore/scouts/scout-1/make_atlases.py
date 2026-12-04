#!/usr/bin/env python3
"""Build scratch JP atlases for V108 Bowser 3 Ending and V107 BitS smoke probes under scouts/scout-1/."""
import json, copy
from pathlib import Path

BASE = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = BASE / "tools/tas120_explore/scouts/scout-1"
star120 = json.loads((BASE / "oss2/atlases/star120_jp.json").read_text())

# Map stage name -> node
stages_by_name = {c["name"]: c for c in star120["atlas"]["children"]}
core_children = [copy.deepcopy(stages_by_name[n]) for n in ("Busy", "Dialog", "SaveMenu", "ActSelect")]

# 1. V108 Bowser 3 Ending JP smoke atlas (testing exact star120_jp.json Bowser3 + Ending stages on JP ROM!)
b3 = copy.deepcopy(stages_by_name["Bowser3"])
b3["params"]["min_stars"] = 0  # seed from v107_prefix/best.m64 has 99* on JP
ending = copy.deepcopy(stages_by_name["Ending"])
ending["params"]["min_stars"] = 0

v108_atlas = copy.deepcopy(star120)
v108_atlas["name"] = "Scout1_V108_Bowser3_JP"
v108_atlas["version"] = "jp"
v108_atlas["atlas"]["name"] = "Scout1_V108_Bowser3_JP_Atlas"
v108_atlas["atlas"]["children"] = core_children + [b3, ending]
(OUT / "v108_bowser3_jp.json").write_text(json.dumps(v108_atlas, indent=2))
print("Wrote", OUT / "v108_bowser3_jp.json")

# 2. V107 BitS JP smoke atlas A: exact star120_jp.json Course_BitS + Bowser3 (widened min_stars=0)
#    WITH directive_rules gating Pipe::Enter/BowserStage::Enter until BitS:S1 (100* from 99* seed!)
#    AND centered BitSMovingPlats [350, 2600, -1000] r=1800 to test hypothesis!
bits_fixed = copy.deepcopy(stages_by_name["Course_BitS"])
bits_fixed["params"]["min_stars"] = 0
bits_fixed["params"]["directive_rules"] = [
    {
        "max_stars": 99,
        "weights": {
            "RedCoin::Next": 32.0,
            "RedCoin::Chain2": 10.0,
            "Mission::ReachRedCoinStar": 32.0,
            "Star::Collect": 36.0,
            "PurpleSwitch::Press": 20.0,
            "Mission::BowserCourse": 12.0,
            "Pipe::Enter": 0.0,
            "BowserStage::Enter": 0.0,
        },
    },
    {
        "min_stars": 100,
        "weights": {
            "Pipe::Enter": 36.0,
            "Mission::BowserCourse": 32.0,
            "BowserStage::Enter": 32.0,
        },
    },
]
# Fix BitSMovingPlats center z: 0 -> -1000, radius: 1000 -> 1800
for ch in bits_fixed["children"]:
    if ch["name"] == "BitSMovingPlats":
        ch["params"]["center"] = [350, 2600, -1000]
        ch["params"]["radius"] = 1800

b3_100 = copy.deepcopy(stages_by_name["Bowser3"])
b3_100["params"]["min_stars"] = 100

v107_atlas = copy.deepcopy(star120)
v107_atlas["name"] = "Scout1_V107_BitS_JP_FixedRules"
v107_atlas["version"] = "jp"
v107_atlas["atlas"]["name"] = "Scout1_V107_BitS_JP_Atlas"
v107_atlas["atlas"]["children"] = core_children + [bits_fixed, b3_100]
(OUT / "v107_bits_jp_fixed.json").write_text(json.dumps(v107_atlas, indent=2))
print("Wrote", OUT / "v107_bits_jp_fixed.json")
