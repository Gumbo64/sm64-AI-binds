#!/usr/bin/env python3
"""Isolated battle-test harness for 7310M 120-star hardest tricks & 100c routes.

Extracts real US entry .m64 prefixes from tasvideos-7310M-120star.m64 (plus optional JP
checkpoints where present), generates single-visit mini-atlases derived from star120_jp.json,
and runs bounded (RAYON_NUM_THREADS=4, OSS_MAX_SAVE_MB=512) --mode explore battle-tests.
"""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
US_M64 = Path("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64")
US_ROM = Path("/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64")
JP_ROM = Path("/workspaces/sm64-combined/baserom.jp.z64")
STAR120_ATLAS = ROOT / "oss2/atlases/star120_jp.json"
ROUTE_JSON = ROOT / "docs/star120_7310m_route.json"
ATLAS_SEARCH = ROOT / "target/release/atlas_search"

OUT_BASE = ROOT / "tools/tas120_explore"
SEED_DIR = OUT_BASE / "seeds"
ATLAS_DIR = OUT_BASE / "atlases"
ATLAS_V2_DIR = OUT_BASE / "atlases_v2"
RUNS_DIR = ROOT / "runs"

# Scenarios mapped to star120_jp.json Stage names, hub exit stages, and OSS_TRIAL_GOALs.
SCENARIOS = [
    # Group A: Death-exits & VCutM SBLJ
    {
        "name": "v017_bob_s6_death",
        "batch": "A",
        "visit_idx": 17,
        "stages": ["Course_BoB", "Lobby_0to33"],
        "goal": "stars:20@6.1",
        "doc": "BoB S6 Behind Chain Chomp's Gate + Death-Exit (stars 19->20@6.1, 0 lives lost).",
    },
    {
        "name": "v043_hmc_s3_death",
        "batch": "A",
        "visit_idx": 43,
        "stages": ["Course_HMC", "Basement_33to74"],
        "goal": "stars:48@6.3",
        "doc": "HMC S3 Metal-Head Mario Can Move + Pit Death-Exit (stars 47->48@6.3).",
    },
    {
        "name": "v044_hmc_s4_death",
        "batch": "A",
        "visit_idx": 44,
        "stages": ["Course_HMC", "Basement_33to74"],
        "goal": "stars:49@6.3",
        "doc": "HMC S4 Navigating the Toxic Maze + Death-Exit (stars 48->49@6.3).",
    },
    {
        "name": "v045_hmc_s5_death",
        "batch": "A",
        "visit_idx": 45,
        "stages": ["Course_HMC", "Basement_33to74"],
        "goal": "stars:50@6.3",
        "doc": "HMC S5 A-Maze-Ing Emergency Exit + Death-Exit (stars 49->50@6.3).",
    },
    {
        "name": "v046_hmc_s6_death",
        "batch": "A",
        "visit_idx": 46,
        "stages": ["Course_HMC", "Basement_33to74"],
        "goal": "stars:51@6.3",
        "doc": "HMC S6 Watch for Rolling Rocks + Death-Exit (stars 50->51@6.3).",
    },
    {
        "name": "v069_ttm_s2_death",
        "batch": "A",
        "visit_idx": 69,
        "stages": ["Course_TTM", "Course_TTM_Slide", "Course_TTM_A3", "Course_TTM_A4", "Upstairs_74to118"],
        "goal": "stars:76@6.2",
        "doc": "TTM S2 Mystery of the Monkey Cage (Ukiki hold + Wind Pit Death-Exit, 75->76@6.2).",
    },
    {
        "name": "v029_vcutm_sblj",
        "batch": "A",
        "visit_idx": 29,
        "stages": ["VCutM_SBLJ", "Basement_33to74", "Lobby_0to33"],
        "goal": "zone:6.3",
        "doc": "VCutM Exit SBLJ at 33* ([1466,-1720,-6002]) -> Castle Basement 6.3.",
    },
    # Group B: Bosses, Dialogs & Cap Courses
    {
        "name": "v018_bob_s1_kbb",
        "batch": "B",
        "visit_idx": 18,
        "stages": ["Course_BoB", "Lobby_0to33"],
        "goal": "stars:21@6.1",
        "doc": "BoB S1 Big Bob-omb on the Summit (KBB boss throws + dialog, 20->21@6.1).",
    },
    {
        "name": "v037_bowser2",
        "batch": "B",
        "visit_idx": 37,
        "stages": ["Bowser2", "Basement_33to74"],
        "goal": "keys:1@6.3",
        "doc": "Bowser in the Fire Sea boss fight -> Key 2 (SAVE_FLAG_HAVE_KEY_2) -> Basement 6.3.",
    },
    {
        "name": "v040_cotmc",
        "batch": "B",
        "visit_idx": 40,
        "stages": ["Course_CotMC", "Course_HMC", "Basement_33to74"],
        "goal": "stars:44",
        "doc": "Cavern of the Metal Cap: Switch cutscene skip + 8 red coins (43->44).",
    },
    {
        "name": "v059_ssl_eyerok",
        "batch": "B",
        "visit_idx": 59,
        "stages": ["Course_SSL", "Course_SSL_Pyramid", "Course_SSL_Eyerok", "Basement_33to74"],
        "goal": "stars:66@6.3",
        "doc": "SSL S4 Stand Tall on the Four Pillars -> Pyramid -> Eyerok boss (65->66@6.3).",
    },
    {
        "name": "v080_thi_wiggler",
        "batch": "B",
        "visit_idx": 80,
        "stages": ["Course_THI_Huge", "Course_THI_Tiny", "Course_THI_Cave", "Upstairs_74to118"],
        "goal": "stars:89@6.2",
        "doc": "THI S6 Make Wiggler Squirm: Huge/Tiny drain -> Cave Wiggler boss (88->89@6.2).",
    },
    # Group C: Multi-area / Rides / MIPS / TTC 100c
    {
        "name": "v030_ddd_100c_s3",
        "batch": "C",
        "visit_idx": 30,
        "stages": ["Course_DDD", "Course_DDD_Sub", "Basement_33to74"],
        "goal": "stars:35@6.3",
        "doc": "DDD 100c + S3 (multi-area tunnel + submarine/rings/red coins, 33->35@6.3).",
    },
    {
        "name": "v091_wdw_100c_s5",
        "batch": "C",
        "visit_idx": 91,
        "stages": ["Course_WDW", "Course_WDW_Town", "Upstairs_74to118"],
        "goal": "stars:102@6.2",
        "doc": "WDW 100c + S5 Downtown (water height + Downtown cannon/BLJ, 100->102@6.2).",
    },
    {
        "name": "v094_rr_100c_s6",
        "batch": "C",
        "visit_idx": 94,
        "stages": ["Course_RR", "Upstairs_74to118"],
        "goal": "stars:106@6.2",
        "doc": "RR 100c + S6 The Big House in the Sky (carpet rides/poles/wallkick, 104->106@6.2).",
    },
    {
        "name": "v101_ttc_100c_s6",
        "batch": "C",
        "visit_idx": 101,
        "stages": ["Course_TTC", "Upstairs_74to118"],
        "goal": "stars:114@6.2",
        "doc": "TTC 100c + S6 Stop Time for Red Coins (gTTCSpeedSetting=2 RANDOM + 35hb switch + Bob-omb clone, 112->114@6.2).",
        "extra_root_params": {"key_course_stars": True},
    },
    {
        "name": "v038_mips1",
        "batch": "C",
        "visit_idx": 38,
        "stages": ["Basement_33to74"],
        "goal": "stars:42",
        "doc": "Castle Basement MIPS 1 catch + dialog (41->42).",
    },
    {
        "name": "v047_mips2",
        "batch": "C",
        "visit_idx": 47,
        "stages": ["Basement_33to74"],
        "goal": "stars:52",
        "doc": "Castle Basement MIPS 2 catch + dialog (51->52).",
    },
    # Group D: Wing / Dupe / Endgame
    {
        "name": "v081_sl_100c_s5",
        "batch": "D",
        "visit_idx": 81,
        "stages": ["Course_SL", "Course_SL_Igloo", "Upstairs_74to118"],
        "goal": "stars:91@6.2",
        "doc": "SL 100c + S5 Shell Shreddin' (Moneybag 60-coin dupe at [-2553,1154,-3882], 89->91@6.2).",
    },
    {
        "name": "v106_wmotr",
        "batch": "D",
        "visit_idx": 106,
        "stages": ["Course_WMotR", "Upstairs_118to120"],
        "goal": "stars:119@6.2",
        "doc": "WMotR 8 Wing Cap Red Coins (118->119@6.2).",
    },
    {
        "name": "v107_bits",
        "batch": "D",
        "visit_idx": 107,
        "stages": ["Course_BitS", "Bowser3"],
        "goal": "stars:120@34.1",
        "doc": "BitS 8 Red Coins + Pipe to Bowser 3 (119->120@34.1).",
    },
    # Group E: Iconic 120-star tricks (Cap courses, Cannonless/Owlless, BitFS, Volcano, TTM 4-area, TTC Clock Entry, Bowser 3 Ending)
    {
        "name": "v000_vcutm",
        "batch": "E",
        "visit_idx": 0,
        "stages": ["Course_VCutM", "CastleGrounds"],
        "goal": "stars:1",
        "doc": "VCutM Vanish Cap Switch CutsceneSkip + 8 Red Coins (0->1).",
    },
    {
        "name": "v009_totwc",
        "batch": "E",
        "visit_idx": 9,
        "stages": ["Course_TotWC", "Lobby_0to33"],
        "goal": "stars:11",
        "doc": "TotWC Wing Cap Switch CutsceneSkip + 8 Wing Red Coins (10->11).",
    },
    {
        "name": "v016_wf_s6_cless",
        "batch": "E",
        "visit_idx": 16,
        "stages": ["Course_WF", "Lobby_0to33"],
        "goal": "stars:19@6.1",
        "doc": "WF S6 Blast Away the Wall / Cannonless (Wf::ClessBelow + Wf::Cless, 18->19@6.1).",
    },
    {
        "name": "v015_wf_s5_owlless",
        "batch": "E",
        "visit_idx": 15,
        "stages": ["Course_WF", "Lobby_0to33"],
        "goal": "stars:18@6.1",
        "doc": "WF S5 Fall onto the Caged Island / Owlless (17->18@6.1).",
    },
    {
        "name": "v036_bitfs",
        "batch": "E",
        "visit_idx": 36,
        "stages": ["Course_BitFS", "Bowser2"],
        "goal": "stars:41@33.1",
        "doc": "BitFS 8 Red Coins + Pipe to Bowser 2 (40->41@33.1).",
    },
    {
        "name": "v049_lll_s6_volcano",
        "batch": "E",
        "visit_idx": 49,
        "stages": ["Course_LLL", "Course_LLL_Volcano", "Basement_33to74"],
        "goal": "stars:54@6.3",
        "doc": "LLL S6 Elevator Tour in the Volcano / Volcano Shortcut (53->54@6.3).",
    },
    {
        "name": "v070_ttm_100c_s3",
        "batch": "E",
        "visit_idx": 70,
        "stages": ["Course_TTM", "Course_TTM_Slide", "Course_TTM_A3", "Course_TTM_A4", "Upstairs_74to118"],
        "goal": "stars:78@6.2",
        "doc": "TTM 4-Area 100c + S3 + Bob-omb Clone (76->78@6.2).",
    },
    {
        "name": "v100_ttc_clock_entry",
        "batch": "E",
        "visit_idx": 100,
        "entry_offset": -120,
        "stages": ["Upstairs_74to118", "Course_TTC"],
        "goal": "zone:14.1",
        "doc": "Castle Upstairs 6.2 -> ClockHand facet + TtcClock::EnterAt -> TTC 14.1.",
    },
    {
        "name": "v059_ssl_eyerok_arena",
        "batch": "E",
        "visit_idx": 59,
        "entry_offset": 452,
        "stages": ["Course_SSL_Eyerok", "Basement_33to74"],
        "goal": "stars:66@6.3",
        "doc": "SSL S4 Eyerok arena (8.3) direct boss capability check (Eyerok::Wake + Eyerok::PunchEye, 65->66@6.3).",
    },
    {
        "name": "v080_thi_wiggler_cave",
        "batch": "E",
        "visit_idx": 80,
        "entry_offset": 428,
        "stages": ["Course_THI_Cave", "Upstairs_74to118"],
        "goal": "stars:89@6.2",
        "doc": "THI S6 Wiggler Cave (13.3) direct boss capability check (Wiggler::Stomp + WIGGLER_SHRINK + Star::Collect, 88->89@6.2).",
    },
    {
        "name": "v108_bowser3_ending",
        "batch": "E",
        "visit_idx": 108,
        "entry_offset": 250,
        "stages": ["Bowser3", "Ending"],
        "goal": "stars:120@16.1",
        "doc": "Bowser 3 (120*) -> 3 Bomb Throws -> Grand Star Ending -> Castle Grounds 16.1.",
    },
]


def slice_m64(src_bytes: bytes, n_frames: int, dst_path: Path):
    hdr = bytearray(src_bytes[:0x400])
    # Update length_vis (0x0C, u32 LE) and length_samples (0x18, u32 LE)
    hdr[0x0C:0x10] = (2 * n_frames).to_bytes(4, "little")
    hdr[0x18:0x1C] = n_frames.to_bytes(4, "little")
    body = src_bytes[0x400 : 0x400 + 4 * n_frames]
    assert len(body) == 4 * n_frames, f"short m64 body: {len(body)} != {4*n_frames}"
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(bytes(hdr) + body)


def build_mini_atlas(base_atlas: dict, scenario: dict, visit: dict, v2: bool = False) -> dict:
    stage_map = {c["name"]: c for c in base_atlas["atlas"]["children"]}
    children = []
    for sys_name in ("Busy", "Dialog", "SaveMenu", "ActSelect"):
        children.append(copy.deepcopy(stage_map[sys_name]))
    stages = list(scenario["stages"])
    if v2 and scenario["name"] == "v029_vcutm_sblj" and "CastleGrounds" not in stages:
        stages.append("CastleGrounds")

    for st_name in stages:
        node = copy.deepcopy(stage_map[st_name])
        # Ensure exit hub stages admit the post-visit star count too (e.g., TTC exits at 114* where Upstairs_74to118 had max_stars=117).
        if st_name.startswith(("Lobby_", "Basement_", "Upstairs_")):
            node["params"].pop("max_stars", None)
            if v2 and visit["stars_after"] > visit["stars_before"] and scenario["visit_idx"] not in (38, 47, 100):
                # Prevent premature 1-star exit from leaking into another course in hub!
                node["params"]["min_stars"] = visit["stars_after"]
            else:
                node["params"]["min_stars"] = min(node["params"].get("min_stars", 0), visit["stars_before"])
        else:
            # Relax max_stars slightly to stars_after so collecting both 100c+mission doesn't pop out of stage!
            if "max_stars" in node["params"]:
                node["params"]["max_stars"] = max(node["params"]["max_stars"], visit["stars_after"])
            if "min_stars" in node["params"]:
                node["params"]["min_stars"] = min(node["params"]["min_stars"], visit["stars_before"])
        children.append(node)

    out = copy.deepcopy(base_atlas)
    out["name"] = f"BT_{scenario['name']}{'_v2' if v2 else ''}"
    out["version"] = "us"
    out["doc"] = scenario["doc"]
    out["atlas"]["name"] = f"BT_{scenario['name']}_Atlas"
    out["atlas"]["children"] = children
    for k, v in scenario.get("extra_root_params", {}).items():
        out["atlas"]["params"][k] = v

    if v2:
        # Include all SAVE_FLAG_UNLOCKED_* door bits (0x10FCC0) + caps/moat/DDD/Toads/MIPS (0x1F00030E) = 0x1F10FFCE
        out["atlas"]["params"]["key_save_mask"] = 521207758
        apply_v2_upgrades(out, scenario, visit)
    return out


def apply_v2_upgrades(atlas_obj: dict, scenario: dict, visit: dict):
    name = scenario["name"]
    children = atlas_obj["atlas"]["children"]
    by_name = {c["name"]: c for c in children}
    sb = visit["stars_before"]

    # 1. 100c courses: enable strict require_100c_first + keep star120_jp.json's 3-phase has_100c/min_coins/max_coins rules!
    is_100c = name in ("v030_ddd_100c_s3", "v070_ttm_100c_s3", "v081_sl_100c_s5", "v091_wdw_100c_s5", "v094_rr_100c_s6", "v101_ttc_100c_s6")
    if is_100c:
        atlas_obj["config"]["directive_weights"]["TwoStar::CoinRun"] = 18.0
        atlas_obj["config"]["directive_weights"]["Coins::Reach100"] = 24.0
        atlas_obj["config"]["directive_weights"]["Coins::Milestone"] = 14.0
        atlas_obj["config"]["directive_weights"]["Coins::ClusterTour"] = 24.0
        atlas_obj["config"]["directive_weights"]["CoinFormation::Sweep"] = 10.0
        for st_name in scenario["stages"]:
            if not st_name.startswith("Course_"):
                continue
            p = by_name[st_name]["params"]
            p["require_100c_first"] = True
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "TwoStar::CoinRun": 28.0,
                        "Coins::Reach100": 28.0,
                        "Coins::Milestone": 20.0,
                        "Coins::ClusterTour": 28.0,
                        "CoinFormation::Sweep": 16.0,
                        "BlueCoinSwitch::Press": 24.0,
                        "BlueCoinSwitch::Run": 28.0,
                        "HiddenBlueCoin::Collect": 24.0,
                        "RedCoin::Next": 16.0,
                        "RedCoin::Chain2": 10.0,
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachBox": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "BigBully::PushOff": 0.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 40.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 32.0,
                        "RedCoin::Next": 28.0,
                        "Mission::ReachStar": 24.0,
                        "Mission::ReachRedCoinStar": 24.0,
                        "BigBully::PushOff": 24.0,
                    },
                },
            ]
        if name == "v101_ttc_100c_s6":
            c = by_name["Course_TTC"]
            c["params"]["progress"] = {"kind": "axis", "axis": "y", "offset": -5000.0, "step": 600.0, "weight": 3}
            c["children"].extend([
                {"kind": "Lens", "name": "TTCBLJStep", "params": {"center": [505, -4407, -721], "radius": 450, "grid_log2": 7, "speed_step": 32, "yaw_sectors": 8, "payoff_speed": 90}},
                {"kind": "Lens", "name": "TTCBobombClone", "params": {"center": [560, -4538, 1860], "radius": 500, "grid_log2": 7}},
            ])
        elif name == "v081_sl_100c_s5":
            by_name["Course_SL"]["children"].append(
                {"kind": "Lens", "name": "SLMoneybagDupe", "params": {"center": [-2553, 1154, -3882], "radius": 450, "grid_log2": 7}}
            )

    # 2. VCutM SBLJ: fix VCutMSBLJLens coords + CastleGrounds 33* moat door exit to 6.3
    elif name == "v029_vcutm_sblj":
        vcutm = by_name["VCutM_SBLJ"]
        for ch in vcutm["children"]:
            if ch["name"] == "VCutMSBLJLens":
                ch["params"]["center"] = [1287, -1400, -6503]
                ch["params"]["radius"] = 450
                ch["params"]["payoff_speed"] = 120
        cg = by_name["CastleGrounds"]
        cg["params"]["stage_bonus"] = 23
        cg["params"]["min_stars"] = 33
        cg["params"]["max_stars"] = 33
        cg["params"]["directive_rules"] = [
            {"min_stars": 33, "weights": {"Door::Enter": 32.0, "Tech::MoatDoorWarp": 24.0, "Pole::Climb": 0.0, "Npc::Talk": 0.0}}
        ]
        cg["children"].append(
            {"kind": "Lens", "name": "BasementMoatDoor", "params": {"center": [3350, -511, -2850], "radius": 600, "grid_log2": 7}}
        )

    # 3. WMotR: wear Wing Cap + allow cannon/buddy to reach y=4600 NW cloud (silence non-wing RedCoin::Next/Chain2)!
    elif name == "v106_wmotr":
        by_name["Course_WMotR"]["params"]["directive_weights"] = {
            "Cap::Collect": 32.0,
            "Object::Break": 24.0,
            "Fly::Start": 28.0,
            "WingRed::Next": 32.0,
            "Npc::Talk": 20.0,
            "Cannon::Enter": 24.0,
            "Cannon::Fire": 36.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Star::Collect": 32.0,
        }

    # 4. BitS & BitFS: keep Mission::BowserCourse so Mario climbs the spline, block Bowser stage until red star collected!
    elif name == "v107_bits":
        by_name["Bowser3"]["params"]["min_stars"] = 120
        by_name["Course_BitS"]["params"]["directive_rules"] = [
            {
                "max_stars": 119,
                "weights": {
                    "RedCoin::Next": 28.0,
                    "RedCoin::Chain2": 10.0,
                    "Mission::ReachRedCoinStar": 28.0,
                    "Mission::BowserCourse": 18.0,
                    "Star::Collect": 32.0,
                    "PurpleSwitch::Press": 20.0,
                    "Pipe::Enter": 0.0,
                    "BowserStage::Enter": 0.0,
                },
            },
            {
                "min_stars": 120,
                "weights": {"Pipe::Enter": 36.0, "Mission::BowserCourse": 32.0, "BowserStage::Enter": 32.0},
            },
        ]
    elif name == "v036_bitfs":
        # Keep Bowser2 below Course_BitFS stage_bonus AND disable Bowser2 fight while stars <= 40
        # so Mission::BowserCourse still climbs the BitFS spline without winning Key 2 (+1000 stage_prog)!
        by_name["Bowser2"]["params"]["stage_bonus"] = 20
        by_name["Bowser2"]["params"]["directive_rules"] = [
            {"max_stars": 40, "weights": {"*": 0.0}},
        ]
        by_name["Course_BitFS"]["params"]["directive_rules"] = [
            {
                "max_stars": 40,
                "weights": {
                    "RedCoin::Next": 28.0,
                    "RedCoin::Chain2": 10.0,
                    "Mission::ReachRedCoinStar": 28.0,
                    "Mission::BowserCourse": 18.0,
                    "Star::Collect": 32.0,
                    "Pipe::Enter": 0.0,
                    "BowserStage::Enter": 0.0,
                },
            },
            {
                "min_stars": 41,
                "weights": {"Pipe::Enter": 36.0, "Mission::BowserCourse": 32.0, "BowserStage::Enter": 32.0},
            },
        ]

    # 5. CotMC & VCutM & TotWC: focus CutsceneSkip + Cap Box + RedCoins
    elif name == "v040_cotmc":
        by_name["Course_CotMC"]["params"]["directive_weights"] = {
            "CapSwitch::CutsceneSkip": 32.0,
            "CapSwitch::Press": 0.0,
            "Object::Break": 36.0,
            "Cap::Collect": 32.0,
            "RedCoin::Next": 24.0,
            "Mission::ReachRedCoinStar": 24.0,
            "Star::Collect": 32.0,
        }
    elif name == "v000_vcutm":
        by_name["Course_VCutM"]["params"]["directive_weights"] = {
            "CapSwitch::CutsceneSkip": 32.0,
            "CapSwitch::Press": 0.0,
            "Object::Break": 20.0,
            "Cap::Collect": 28.0,
            "RedCoin::Next": 28.0,
            "Mission::ReachRedCoinStar": 28.0,
            "Star::Collect": 32.0,
        }
    elif name == "v009_totwc":
        by_name["Course_TotWC"]["params"]["directive_weights"] = {
            "CapSwitch::CutsceneSkip": 28.0,
            "CapSwitch::Press": 0.0,
            "WingRed::Next": 36.0,
            "Fly::Start": 24.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Star::Collect": 36.0,
        }

    # 6. HMC S3..S5: ensure PurpleSwitchPress facet + boost MetalSwitch + Elevator + Tech::FastExit
    elif name in ("v043_hmc_s3_death", "v044_hmc_s4_death", "v045_hmc_s5_death"):
        if not any(ch.get("kind") == "PurpleSwitchPress" for ch in by_name["Course_HMC"]["children"]):
            by_name["Course_HMC"]["children"].append(
                {"kind": "PurpleSwitchPress", "name": "HMCMetalSwitchFacet", "params": {"step": 600, "max_dist": 1200}}
            )
        w = {
            "Hmc::MetalSwitch": 32.0,
            "PurpleSwitch::Press": 24.0,
            "Object::Break": 16.0,
            "Cap::Collect": 24.0,
            "Platform::Board": 18.0,
            "Platform::Ride": 18.0,
            "Tech::FastExit": 24.0,
            "Star::Collect": 18.0,
            "Mission::ReachStar": 16.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "BlueCoinSwitch::Press": 0.0,
        }
        if name == "v043_hmc_s3_death":
            w["Star::Collect"] = 14.0
        by_name["Course_HMC"]["params"]["directive_weights"] = w

    # 7. TTM S2: mountain vertical progress + Ukiki::ToCage priority
    elif name == "v069_ttm_s2_death":
        c = by_name["Course_TTM"]
        c["params"]["progress"] = {"kind": "axis", "axis": "y", "offset": -4000.0, "step": 600.0, "weight": 3}
        c["params"]["directive_weights"] = {
            "Ukiki::ToCage": 32.0,
            "Object::Grab": 12.0,
            "Tech::FastExit": 20.0,
            "Star::Collect": 12.0,
        }

    # 8. THI S6 Wiggler: Tiny (61) > Huge (60) so Tiny drains IslandTop FIRST, then Huge enters Cave (68)!
    elif name == "v080_thi_wiggler":
        by_name["Course_THI_Tiny"]["params"]["stage_bonus"] = 61
        by_name["Course_THI_Huge"]["params"]["stage_bonus"] = 60
        by_name["Course_THI_Huge"]["params"]["directive_weights"] = {
            "WarpHole::Enter": 36.0, "Pipe::Enter": 2.0, "PurpleSwitch::Press": 0.0, "Npc::Talk": 0.0,
            "FirePiranha::Hit": 0.0, "Object::Break": 0.0, "Enemy::Defeat": 0.0, "Coin::Collect": 0.0,
            "Post::Circle": 0.0, "Mario::PosDist": 0.05,
        }
        if not any(ch.get("kind") == "IslandTopPound" for ch in by_name["Course_THI_Tiny"]["children"]):
            by_name["Course_THI_Tiny"]["children"].append(
                {"kind": "IslandTopPound", "name": "THIIslandTop", "params": {}}
            )
        by_name["Course_THI_Tiny"]["params"]["directive_weights"] = {
            "IslandTop::Pound": 32.0, "Pipe::Enter": 10.0, "PurpleSwitch::Press": 0.0, "Npc::Talk": 0.0,
            "Object::Break": 0.0, "Enemy::Defeat": 0.0, "Coin::Collect": 0.0,
        }
        by_name["Course_THI_Cave"]["params"]["stage_bonus"] = 68
        by_name["Course_THI_Cave"]["params"]["directive_weights"] = {
            "Wiggler::Stomp": 32.0, "Star::Collect": 36.0,
        }
    elif name == "v080_thi_wiggler_cave":
        by_name["Course_THI_Cave"]["params"]["stage_bonus"] = 68
        by_name["Course_THI_Cave"]["params"]["directive_weights"] = {
            "Wiggler::Stomp": 36.0, "Star::Collect": 36.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0,
        }
    elif name == "v059_ssl_eyerok_arena":
        by_name["Course_SSL_Eyerok"]["params"]["stage_bonus"] = 52
        by_name["Course_SSL_Eyerok"]["params"]["directive_weights"] = {
            "Eyerok::Wake": 36.0, "Eyerok::PunchEye": 36.0, "Star::Collect": 36.0,
        }

    # 9. SSL S4 Eyerok: disable front door (quicksand pit blocks Eyerok!), knock out 4 Pillars 1-by-1 before TopHole!
    elif name == "v059_ssl_eyerok":
        by_name["Course_SSL"]["params"]["directive_weights"] = {
            "PyramidPillar::Touch": 36.0, "Pyramid::TopHole": 8.0, "WarpHole::Enter": 0.0,
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Klepto::Hit": 0.0, "Npc::Talk": 0.0,
        }
        pyr = by_name["Course_SSL_Pyramid"]
        pyr["params"].pop("progress", None)
        pyr["params"]["stage_bonus"] = 47
        pyr["params"]["directive_weights"] = {
            "WarpFloor::Enter": 36.0, "Secrets::Tour": 0.0, "Star::Collect": 0.0, "Mission::ReachStar": 0.0,
        }
        by_name["Course_SSL_Eyerok"]["params"]["stage_bonus"] = 52
        by_name["Course_SSL_Eyerok"]["params"]["directive_weights"] = {
            "Eyerok::Wake": 32.0, "Eyerok::PunchEye": 36.0, "Star::Collect": 36.0,
        }

    # 10. BoB S1 KBB & BoB S6 GateClip/Post
    elif name == "v018_bob_s1_kbb":
        by_name["Course_BoB"]["params"]["progress"] = {"kind": "axis", "axis": "y", "offset": 0.0, "step": 600.0, "weight": 3}
        by_name["Course_BoB"]["params"]["directive_weights"] = {
            "Boss::GrabRelease": 32.0, "Boss::Hit": 28.0, "Npc::Talk": 14.0, "Star::Collect": 32.0,
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Mission::ReachBox": 0.0, "Secrets::Tour": 0.0, "Post::Pound": 0.0,
        }
    elif name == "v017_bob_s6_death":
        by_name["Course_BoB"]["params"]["directive_weights"] = {
            "Bobomb::GateClip": 32.0, "Post::Pound": 28.0, "Tech::FastExit": 24.0, "Star::Collect": 32.0,
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Boss::Hit": 0.0, "Boss::GrabRelease": 0.0,
            "Mission::ReachBox": 0.0, "Secrets::Tour": 0.0,
        }

    # 11. MIPS 1: keep StarDoor::Enter (Mario starts in Bowser 2 room behind 30* door!) + Mips::Catch
    elif name == "v038_mips1":
        by_name["Basement_33to74"]["params"]["directive_weights"] = {
            "StarDoor::Enter": 28.0, "Mips::Catch": 36.0, "Star::Collect": 32.0,
            "Painting::Enter": 0.0, "BowserStage::Enter": 0.0, "Pillar::Pound": 0.0, "Npc::Talk": 0.0,
        }

    # 12. WF Cannonless / Owlless & LLL Volcano & TTC Clock Entry
    elif name == "v016_wf_s6_cless":
        by_name["Course_WF"]["params"]["directive_weights"] = {
            "Wf::ClessBelow": 36.0, "Wf::Cless": 36.0, "Star::Collect": 16.0,
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Boss::WhompFast": 0.0, "Owlless::Cage": 0.0,
        }
    elif name == "v015_wf_s5_owlless":
        by_name["Course_WF"]["params"]["progress"] = {"kind": "axis", "axis": "y", "offset": 0.0, "step": 600.0, "weight": 3}
        by_name["Course_WF"]["params"]["directive_weights"] = {
            "Tech::WfClimb": 32.0, "Owlless::Cage": 36.0, "Star::Collect": 18.0,
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Wf::Cless": 0.0, "Wf::ClessBelow": 0.0,
        }
    elif name == "v049_lll_s6_volcano":
        by_name["Course_LLL"]["params"]["directive_weights"] = {
            "WarpHole::Enter": 36.0, "BigBully::PushOff": 0.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0,
        }
        by_name["Course_LLL_Volcano"]["params"]["stage_bonus"] = 48
        by_name["Course_LLL_Volcano"]["params"]["directive_weights"] = {
            "Lll::VolcanoShortcut": 36.0, "Star::Collect": 12.0,
        }
    elif name == "v100_ttc_clock_entry":
        by_name["Upstairs_74to118"]["params"]["directive_weights"] = {
            "TtcClock::EnterAt": 36.0, "Painting::Enter": 0.0, "Npc::Talk": 0.0, "StarDoor::Enter": 0.0, "Door::Enter": 0.0,
        }


def prepare():
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    ATLAS_DIR.mkdir(parents=True, exist_ok=True)
    ATLAS_V2_DIR.mkdir(parents=True, exist_ok=True)
    base_atlas = json.loads(STAR120_ATLAS.read_text())
    route = json.loads(ROUTE_JSON.read_text())
    visits = {v["visit_idx"]: v for v in route["visits"]}
    m64_bytes = US_M64.read_bytes()

    manifest = []
    for sc in SCENARIOS:
        v = visits[sc["visit_idx"]]
        ef = max(1, v["entry_frame"] + sc.get("entry_offset", 0))
        seed_path = SEED_DIR / f"{sc['name']}.m64"
        slice_m64(m64_bytes, ef, seed_path)
        atlas_obj = build_mini_atlas(base_atlas, sc, v, v2=False)
        atlas_path = ATLAS_DIR / f"{sc['name']}.json"
        atlas_path.write_text(json.dumps(atlas_obj, indent=2))
        atlas_v2_obj = build_mini_atlas(base_atlas, sc, v, v2=True)
        atlas_v2_path = ATLAS_V2_DIR / f"{sc['name']}.json"
        atlas_v2_path.write_text(json.dumps(atlas_v2_obj, indent=2))
        manifest.append({
            **sc,
            "entry_frame": ef,
            "exit_frame": v["exit_frame"],
            "duration": v["duration"],
            "stars_before": v["stars_before"],
            "stars_after": v["stars_after"],
            "seed_m64": str(seed_path),
            "atlas_json": str(atlas_path),
            "atlas_v2_json": str(atlas_v2_path),
        })
    (OUT_BASE / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Prepared {len(manifest)} battle-test scenarios (v1 & v2) in {OUT_BASE}")


def inspect_run_dir(run_dir: Path, scenario: dict, trial_from: int) -> dict:
    import re
    stats_path = run_dir / "stats.json"
    cells_path = run_dir / "cells.jsonl"
    stdout_path = run_dir / "stdout.log"
    stats = json.loads(stats_path.read_text()) if stats_path.exists() else {}
    stdout_txt = stdout_path.read_text() if stdout_path.exists() else ""

    # Parse cells.jsonl key fields: [0,0]=lvl<<8|area, [0,1]=keys?, [0,2]=stars, [0,3]=save_flags
    post_cells = 0
    total_cells = 0
    max_stars = scenario["stars_before"]
    max_keys = 0
    zones = set()
    max_coins = 0
    if cells_path.exists():
        for line in cells_path.read_text().splitlines():
            if not line.strip():
                continue
            total_cells += 1
            try:
                c = json.loads(line)
            except Exception:
                continue
            if c.get("frames", 0) < trial_from:
                continue
            post_cells += 1
            for node_id, field_idx, val in c.get("key", []):
                if node_id == 0:
                    if field_idx == 0:
                        zones.add(f"{val >> 8}.{val & 0xff}")
                    elif field_idx == 1:
                        max_keys = max(max_keys, int(val))
                    elif field_idx == 2:
                        max_stars = max(max_stars, int(val))
                else:
                    # Course stage coin/pareto field check: heuristic if field_idx >= 8 and 0 <= val <= 200
                    pass

    # Parse stdout for trial best, exported best, and latest groups/milestones lines
    trial_best = None
    for m in re.finditer(r"trial \(.*\): best=(\d+)f", stdout_txt):
        trial_best = int(m.group(1))
    exported = None
    m_exp = re.search(r"exported .*?: cell=(\d+) frames=(\d+) stars=(\d+) keys=(\d+)", stdout_txt)
    if m_exp:
        exported = {
            "cell": int(m_exp.group(1)),
            "frames": int(m_exp.group(2)),
            "stars": int(m_exp.group(3)),
            "keys": int(m_exp.group(4)),
        }
        max_stars = max(max_stars, exported["stars"])
        max_keys = max(max_keys, exported["keys"])

    last_groups = ""
    last_milestones = ""
    for line in stdout_txt.splitlines():
        s = line.strip()
        if s.startswith("groups (cells/expansions/progress%):"):
            last_groups = s
        elif "| " in s and ("frames" in s or "cells" in s):
            last_milestones = s.split("| ", 1)[1]

    # Top GA directive sinks by frames
    ga_kinds = stats.get("ga", {}).get("kinds", {})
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
    )[:6]

    goal_hit = trial_best is not None or (exported is not None and (
        (scenario["goal"].startswith("stars:") and exported["stars"] >= scenario["stars_after"])
    ))

    return {
        "name": scenario["name"],
        "batch": scenario["batch"],
        "trial_from": trial_from,
        "goal": scenario["goal"],
        "goal_hit": goal_hit,
        "trial_best": trial_best,
        "delta_vs_7310m": (trial_best - scenario["exit_frame"]) if trial_best is not None else None,
        "exported": exported,
        "post_cells": post_cells,
        "total_cells": total_cells,
        "max_stars": max_stars,
        "target_stars": scenario["stars_after"],
        "max_keys": max_keys,
        "zones": sorted(zones),
        "last_groups": last_groups,
        "last_milestones": last_milestones,
        "top_ga": top_ga,
        "iterations": stats.get("iterations"),
        "frames_total": stats.get("frames"),
        "best_run_m64": str(run_dir / "best.m64") if (run_dir / "best.m64").exists() else None,
    }


def run_one(sc: dict, minutes: float, twostar: str = "0", export_m64: bool = False, v2: bool = False, geo: str = "1") -> dict:
    run_dir = RUNS_DIR / f"battletest_{sc['name']}{'_v2' if v2 else ''}"
    if run_dir.exists():
        import shutil
        shutil.rmtree(run_dir)
    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = str(US_ROM)
    env["OSS_TRIAL_FROM"] = str(sc["entry_frame"])
    env["OSS_TRIAL_GOAL"] = sc["goal"]
    if geo == "1":
        env["OBRRT_GEO"] = "1"
        env["OBRRT_GEO_STEER"] = "1"
        env["OBRRT_FLY"] = "1"
    else:
        env.pop("OBRRT_GEO", None)
        env.pop("OBRRT_GEO_STEER", None)
        env.pop("OBRRT_FLY", None)
    if twostar == "1":
        env["OBRRT_TWOSTAR"] = "1"
    else:
        env.pop("OBRRT_TWOSTAR", None)

    atlas_path = sc["atlas_v2_json"] if v2 else sc["atlas_json"]
    cmd = [
        str(ATLAS_SEARCH),
        atlas_path,
        str(minutes),
        "1",
        "--mode", "explore",
        "--load-m64", sc["seed_m64"],
        "--out", str(run_dir),
    ]
    if export_m64:
        cmd += ["--export-m64", str(run_dir / "best.m64")]

    t0 = time.time()
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    dt = time.time() - t0
    (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
    res = inspect_run_dir(run_dir, sc, sc["entry_frame"])
    res["returncode"] = proc.returncode
    res["wall_secs"] = round(dt, 1)
    # Extract key stdout lines
    for line in proc.stdout.splitlines():
        if "TRIAL GOAL" in line or "best" in line.lower() or "load-m64" in line:
            res.setdefault("highlights", []).append(line.strip())
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--batch", type=str, default=None, help="Run batch A/B/C/D or ALL")
    ap.add_argument("--only", type=str, default=None, help="Substring filter for scenario name")
    ap.add_argument("--minutes", type=float, default=1.0, help="Minutes per scenario")
    ap.add_argument("--twostar", type=str, default="0", choices=["0", "1"], help="Set OBRRT_TWOSTAR")
    ap.add_argument("--v2", action="store_true", help="Use v2 upgraded mini-atlases")
    ap.add_argument("--tag", type=str, default="baseline", help="Result filename tag")
    args = ap.parse_args()

    manifest_path = OUT_BASE / "manifest.json"
    if args.prepare or not manifest_path.exists():
        prepare()
        if args.prepare and not args.batch and not args.only:
            return

    manifest = json.loads(manifest_path.read_text())
    only_terms = [t.strip() for t in args.only.split(",") if t.strip()] if args.only else []
    todo = [
        s for s in manifest
        if (args.batch is None or args.batch == "ALL" or s["batch"] == args.batch)
        and (not only_terms or any(t in s["name"] for t in only_terms))
    ]
    print(f"Running {len(todo)} battle-tests (minutes={args.minutes}, OBRRT_TWOSTAR={args.twostar}, v2={args.v2}, tag={args.tag})")
    results = []
    for sc in todo:
        print(f"\n>>> [{sc['batch']}] {sc['name']} (entry={sc['entry_frame']}, goal={sc['goal']}) ...", flush=True)
        res = run_one(sc, args.minutes, twostar=args.twostar, export_m64=True, v2=args.v2)
        results.append(res)
        status = "PASS" if res["goal_hit"] else "FAIL"
        top_sinks = ", ".join(f"{x['kind']}:{x['frames_m']}M({x['met']}/{x['tried']})" for x in res["top_ga"][:3])
        print(
            f"    {status} wall={res['wall_secs']}s rc={res['returncode']} post={res['post_cells']} "
            f"stars={res['max_stars']}/{res['target_stars']} keys={res['max_keys']} zones={res['zones']} "
            f"best={res['trial_best']} (d={res['delta_vs_7310m']}) | topGA=[{top_sinks}]",
            flush=True,
        )
    out_path = OUT_BASE / f"results_{args.tag}.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"\nSaved {len(results)} results to {out_path}")


if __name__ == "__main__":
    main()
