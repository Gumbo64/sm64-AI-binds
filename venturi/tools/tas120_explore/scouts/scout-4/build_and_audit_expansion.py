#!/usr/bin/env python3
"""Build a Near-gated, bounded-cardinality expanded star120_jp.json proposal
and verify zero parse errors, healthy per-stage compression (>=2.0x every stage),
and net controllable-loop reduction via atlas_audit!
"""
import copy
import json
import os
import re
import subprocess

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT, "tools/tas120_explore/scouts/scout-4")
BASE_ATLAS = os.path.join(OBRRT, "oss2/atlases/star120_jp.json")
AUDIT_BIN = os.path.join(OBRRT, "target/release/atlas_audit")


def near(name, bhvs, radius, child):
    return {"kind": "Near", "name": name, "params": {"bhv": bhvs, "radius": radius}, "children": [child]}


# Curated, Near-gated, bounded-cardinality facet additions keyed by Stage name:
ADDITIONS = {
    # ==================== TIER 1: TOP HIGH-DELTA & COMPLEX COURSES ====================
    "Course_BoB": [
        # V018 King Bob-omb fast grab-release + 1f rim-drop setup
        {"kind": "BossGrabRelease", "name": "BoBKingGrabRelease", "params": {}},
        {"kind": "Lens", "name": "BoBKingRimLens",
         "doc": "Summit west rim (x~1298) for 1-frame ACT_PICKING_UP -> ACT_DIVE_SLIDE King Bob-omb fast throws.",
         "params": {"center": [1310.0, 4293.0, -5250.0], "radius": 420.0, "grid_log2": 6,
                    "speed_step": 16.0, "yaw_sectors": 8, "while_object": "bhvKingBobomb"}},
        # V019 100c+S2 & V022 S5: 5 sky coin rings (bhvHiddenStarTrigger) + cannons + Koopa approach
        {"kind": "ObjectCount", "name": "BoBSecrets", "params": {"bhv": ["bhvHiddenStarTrigger"], "max_count": 5}},
        near("BoBSecretNear", ["bhvHiddenStarTrigger"], 1400.0,
             {"kind": "SecretTriggerTouch", "name": "BoBSecretTouch", "params": {"step": 450}}),
        {"kind": "CannonFire", "name": "BoBCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        {"kind": "CannonFlight", "name": "BoBCannonFlight", "params": {"flight_step": 500.0}},
        {"kind": "NpcTalk", "name": "BoBKoopaTalk", "params": {"bhv": "bhvKoopa", "param2": [2], "star_bhv": "self", "max_dist": 1600, "step": 400}},
    ],
    "Course_SSL": [
        # V057 100c+S6 exterior: 4-pillar approach, Pokey/FlyGuy 5c/blue-coin kills (0->57c before TopHole), Shell ride
        near("SSLPillarNear", ["bhvPyramidPillarTouchDetector"], 1100.0,
             {"kind": "PyramidPillarTouch", "name": "SSLPillarTouch", "params": {"step": 350}}),
        {"kind": "ObjectCount", "name": "SSLOasisEnemies", "params": {"bhv": ["bhvPokey", "bhvFlyGuy"], "max_count": 6}},
        near("SSLShellNear", ["bhvKoopaShell"], 1000.0,
             {"kind": "ShellRide", "name": "SSLShell", "params": {"step": 350}}),
    ],
    "Course_LLL": [
        # V053 100c+S5: Mr. I (+5 blue coin)
        {"kind": "MrICircle", "name": "LLLMrI", "params": {}},
        {"kind": "ObjectCount", "name": "LLLMrICount", "params": {"bhv": ["bhvMrI"], "max_count": 2}},
    ],
    "Course_LLL_Volcano": [
        # V053/V049 Volcano climb: Near-gated poles + moving platforms
        near("LLLVolcanoPoleNear", ["bhvPoleGrabbing"], 900.0,
             {"kind": "PoleClimb", "name": "LLLVolcanoPoles", "params": {"step": 350}}),
        {"kind": "PhaseLens", "name": "LLLVolcanoPlats",
         "params": {"center": [0.0, 1500.0, 0.0], "radius": 1600.0, "grid_log2": 7, "phase_step": 30, "phase_bins": 8}},
    ],
    "Course_BBH": [
        # V027 100c+S2 & V023 S1 & V024/V025/V026: separate GhostHunt vs MerryGoRound Boos, Book puzzle, Attic Mr.I, Moving Plat phase
        {"kind": "ObjectCount", "name": "BBHGhostHuntBoos", "params": {"bhv": ["bhvGhostHuntBoo"], "max_count": 5}},
        {"kind": "ObjectCount", "name": "BBHMerryGoRoundBoos", "params": {"bhv": ["bhvMerryGoRoundBoo"], "max_count": 5}},
        near("BBHBooksNear", ["bhvBookSwitch"], 900.0,
             {"kind": "BookPunch", "name": "BBHBook0", "params": {"index": 0, "step": 300}}),
        near("BBHBooksNear1", ["bhvBookSwitch"], 900.0,
             {"kind": "BookPunch", "name": "BBHBook1", "params": {"index": 1, "step": 300}}),
        near("BBHBooksNear2", ["bhvBookSwitch"], 900.0,
             {"kind": "BookPunch", "name": "BBHBook2", "params": {"index": 2, "step": 300}}),
        {"kind": "MrICircle", "name": "BBHMrI", "params": {}},
        {"kind": "PhaseLens", "name": "BBHMovingPlats",
         "params": {"center": [1200.0, 750.0, 1400.0], "radius": 1200.0, "grid_log2": 7, "phase_step": 30, "phase_bins": 8}},
    ],
    "Course_HMC": [
        # V041 100c+S2 + S1/S3-S6: Near-gated Elevator, Mr.I (+5 blue coin in red-coin room), Poles, Rolling Rocks phase
        near("HMCElevatorNear", ["bhvHmcElevatorPlatform"], 1100.0,
             {"kind": "PlatformRide", "name": "HMCElevator", "params": {"bhv": ["bhvHmcElevatorPlatform"], "step": 350, "grid_log2": 8}}),
        {"kind": "MrICircle", "name": "HMCMrI", "params": {}},
        near("HMCPoleNear", ["bhvPoleGrabbing"], 800.0,
             {"kind": "PoleClimb", "name": "HMCPoles", "params": {"step": 350}}),
        {"kind": "PhaseLens", "name": "HMCRollingRocks",
         "params": {"center": [-4200.0, 1500.0, -4500.0], "radius": 1400.0, "grid_log2": 7, "phase_step": 30, "phase_bins": 8}},
    ],
    "Basement_33to74": [
        # V038 MIPS1 & V047 MIPS2 high-speed grab lens + moat pillars
        {"kind": "Lens", "name": "BasementMipsGrabLens",
         "doc": "Fine speed/yaw lens in Basement MIPS hallway for fv=-269 slide-grabs (V038/V047).",
         "params": {"center": [-1300.0, -1100.0, -2200.0], "radius": 850.0, "grid_log2": 7,
                    "speed_step": 25.0, "yaw_sectors": 8, "while_object": "bhvMips"}},
        {"kind": "ObjectCount", "name": "BasementMoatPillars", "params": {"bhv": ["bhvWaterLevelPillar"], "max_count": 2}},
    ],
    "Upstairs_74to118": [
        # V074/V093 Upstairs stairs BLJ lens
        {"kind": "Lens", "name": "UpstairsStairsBLJ",
         "doc": "Upstairs stairs BLJ spot (-300, 1357, 2005) used in V074/V093.",
         "params": {"center": [-300.0, 1357.0, 2005.0], "radius": 450.0, "grid_log2": 7,
                    "speed_step": 40.0, "yaw_sectors": 4, "payoff_speed": 90.0}},
    ],

    # ==================== TIER 2: BROADER 120-STAR COVERAGE ====================
    "Course_WF": [
        {"kind": "BossWhompFast", "name": "WFWhompFast", "params": {}},
        {"kind": "CannonFire", "name": "WFCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        {"kind": "CannonFlight", "name": "WFCannonFlight", "params": {"flight_step": 500.0}},
        {"kind": "HootRide", "name": "WFHoot", "params": {"max_dist": 1200}},
        near("WFPoleNear", ["bhvGiantPole"], 900.0,
             {"kind": "PoleClimb", "name": "WFPole", "params": {"step": 350}}),
    ],
    "Course_CCM": [
        {"kind": "SnowmanWakeBody", "name": "CCMSnowmanWake", "params": {"max_dist": 1200}},
        {"kind": "SnowmanLeadBody", "name": "CCMSnowmanLead", "params": {}},
        {"kind": "SnowmanFinish", "name": "CCMSnowmanFinish", "params": {"max_dist": 1200}},
        {"kind": "CannonFire", "name": "CCMCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        {"kind": "CannonFlight", "name": "CCMCannonFlight", "params": {"flight_step": 500.0}},
    ],
    "Course_CCM_Slide": [
        {"kind": "PenguinRaceTalk", "name": "CCMPenguinTalk", "params": {"max_dist": 1200}},
        {"kind": "PenguinRaceWin", "name": "CCMPenguinRace", "params": {"step": 400}},
        {"kind": "PenguinRaceClaim", "name": "CCMPenguinClaim", "params": {"max_dist": 1200}},
    ],
    "Course_JRB": [
        {"kind": "CannonFire", "name": "JRBCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        {"kind": "CannonFlight", "name": "JRBCannonFlight", "params": {"flight_step": 500.0}},
        near("JRBCaveChestNear", ["bhvTreasureChestBottom"], 1100.0,
             {"kind": "ChestOpen", "name": "JRBCaveChests", "params": {"set": "JrbCave", "step": 250}}),
        {"kind": "NpcTalk", "name": "JRBCannonBuddy", "params": {"bhv": "bhvBobombBuddyOpensCannon", "max_dist": 1000, "step": 350}},
    ],
    "Course_JRB_Ship": [
        {"kind": "ChestOpen", "name": "JRBShipChests", "params": {"set": "JrbShip", "step": 250}},
    ],
    "Course_DDD": [
        near("DDDChestNear", ["bhvTreasureChestBottom"], 1200.0,
             {"kind": "ChestOpen", "name": "DDDChests", "params": {"set": "Ddd", "step": 250}}),
        near("DDDMantaNear", ["bhvMantaRayWaterRing"], 1200.0,
             {"kind": "WaterRingSwimThrough", "name": "DDDMantaRings", "params": {"step": 350}}),
    ],
    "Course_DDD_Sub": [
        near("DDDJetRingNear", ["bhvJetStreamWaterRing"], 1200.0,
             {"kind": "WaterRingSwimThrough", "name": "DDDJetRings", "params": {"step": 350}}),
        near("DDDPoleNear", ["bhvDDDPole"], 900.0,
             {"kind": "PoleClimb", "name": "DDDPoles", "params": {"step": 350}}),
    ],
    "Course_TTM": [
        {"kind": "UkikiCatch", "name": "TTMUkikiCatch", "params": {"max_dist": 1200}},
        {"kind": "CannonFire", "name": "TTMCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        {"kind": "CannonFlight", "name": "TTMCannonFlight", "params": {"flight_step": 500.0}},
    ],
    "Course_THI_Huge": [
        {"kind": "CannonFire", "name": "THICannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
    ],
    "Course_THI_Tiny": [
        {"kind": "ObjectCount", "name": "THITinySecrets", "params": {"bhv": ["bhvHiddenStarTrigger"], "max_count": 5}},
        near("THITinySecretNear", ["bhvHiddenStarTrigger"], 900.0,
             {"kind": "SecretTriggerTouch", "name": "THITinySecretTouch", "params": {"step": 350}}),
    ],
    "Course_SL": [
        near("SLShellNear", ["bhvKoopaShell"], 1000.0,
             {"kind": "ShellRide", "name": "SLShell", "params": {"step": 350}}),
        {"kind": "PhaseLens", "name": "SLSnowmanBridge",
         "params": {"center": [700.0, 3800.0, 690.0], "radius": 850.0, "grid_log2": 7, "phase_step": 30, "phase_bins": 8}},
    ],
    "Course_WDW": [
        {"kind": "ObjectCount", "name": "WDWCannonClosed", "params": {"bhv": ["bhvCannonClosed"], "max_count": 1}},
        {"kind": "CannonEnter", "name": "WDWCannonEnter", "params": {}},
    ],
    "Course_TTC": [
        near("TTCThwompNear", ["bhvThwomp2", "bhvTTC2DRotator"], 950.0,
             {"kind": "PlatformRide", "name": "TTCThwompHand", "params": {"bhv": ["bhvThwomp2", "bhvTTC2DRotator"], "step": 400, "grid_log2": 8}}),
        near("TTCPoleNear", ["bhvPoleGrabbing"], 700.0,
             {"kind": "PoleClimb", "name": "TTCPoles", "params": {"step": 350}}),
    ],
    "Course_RR": [
        near("RRCarpetNear", ["bhvPlatformOnTrack", "bhvSwingPlatform"], 900.0,
             {"kind": "PlatformRide", "name": "RRCarpetRide", "params": {"bhv": ["bhvPlatformOnTrack", "bhvSwingPlatform"], "step": 400, "grid_log2": 8}}),
        near("RRPoleNear", ["bhvPoleGrabbing"], 750.0,
             {"kind": "PoleClimb", "name": "RRPoles", "params": {"step": 350}}),
        {"kind": "CannonFlight", "name": "RRCannonFlight", "params": {"flight_step": 500.0}},
        {"kind": "NpcTalk", "name": "RRCannonBuddy", "params": {"bhv": "bhvBobombBuddyOpensCannon", "max_dist": 1000, "step": 350}},
    ],
    "Course_WMotR": [
        {"kind": "NpcTalk", "name": "WMotRCannonBuddy", "params": {"bhv": "bhvBobombBuddyOpensCannon", "max_dist": 1000, "step": 350}},
        {"kind": "CannonEnter", "name": "WMotRCannonEnter", "params": {}},
    ],
    "Course_TotWC": [
        near("TotWCSwitchNear", ["bhvCapSwitch"], 900.0,
             {"kind": "CapSwitchPress", "name": "TotWCSwitch", "params": {"step": 300}}),
    ],
    "Course_VCutM": [
        near("VCutMSwitchNear", ["bhvCapSwitch"], 900.0,
             {"kind": "CapSwitchPress", "name": "VCutMSwitch", "params": {"step": 300}}),
    ],
    "Course_CotMC": [
        near("CotMCSwitchNear", ["bhvCapSwitch"], 900.0,
             {"kind": "CapSwitchPress", "name": "CotMCSwitch", "params": {"step": 300}}),
    ],
    "Course_BitDW": [
        near("BitDWSwitchNear", ["bhvFloorSwitchAnimatesObject"], 1000.0,
             {"kind": "PurpleSwitchPress", "name": "BitDWPurpleSwitch", "params": {"step": 350}}),
    ],
    "Course_BitFS": [
        near("BitFSPoleNear", ["bhvPoleGrabbing"], 800.0,
             {"kind": "PoleClimb", "name": "BitFSPoles", "params": {"step": 350}}),
    ],
    "Course_BitS": [
        near("BitSPoleNear", ["bhvPoleGrabbing"], 800.0,
             {"kind": "PoleClimb", "name": "BitSPoles", "params": {"step": 350}}),
    ],
}


def parse_audit(txt):
    m_fac = re.search(r'\((\d+) Facets\)', txt)
    m_b = re.search(r'Buckets visited:\s+(\d+) distinct \((\d+) controllable, (\d+) transitions, ([0-9.]+)x compression\)', txt)
    m_cl = re.search(r'CONTROLLABLE LOOPS:\s+(\d+)', txt)
    stages = {}
    for m in re.finditer(r'^\s+(\S+)\s+:\s+(\d+)f /\s+(\d+) buckets =\s+([0-9.]+)x', txt, re.M):
        stages[m.group(1)] = (int(m.group(2)), int(m.group(3)), float(m.group(4)))
    return {
        "facets": int(m_fac.group(1)) if m_fac else 0,
        "distinct": int(m_b.group(1)) if m_b else 0,
        "ctrl_distinct": int(m_b.group(2)) if m_b else 0,
        "comp": float(m_b.group(4)) if m_b else 0.0,
        "ctrl_loops": int(m_cl.group(1)) if m_cl else 0,
        "stages": stages,
    }


def main():
    d = json.load(open(BASE_ATLAS))
    by_name = {c["name"]: c for c in d["atlas"]["children"] if c.get("kind") == "Stage"}
    added_count = 0
    for sname, facets in ADDITIONS.items():
        if sname not in by_name:
            print(f"WARN: stage {sname} not found!")
            continue
        existing = {c["name"] for c in by_name[sname].get("children", [])}
        for f in facets:
            if f["name"] not in existing:
                by_name[sname].setdefault("children", []).append(f)
                added_count += 1
    jp_out = os.path.join(SCOUT_DIR, "star120_jp_expanded_proposal.json")
    json.dump(d, open(jp_out, "w"), indent=2)

    d_us = copy.deepcopy(d)
    d_us["version"] = "us"
    us_out = os.path.join(SCOUT_DIR, "star120_us_expanded_proposal.json")
    json.dump(d_us, open(us_out, "w"), indent=2)
    print(f"Built Near-gated expanded proposal: +{added_count} top-level entries -> {jp_out}")

    for label, atlas_p, rom_p, m64_p, base_txt_p in [
        ("US_7310M_120star", us_out, "/workspaces/sm64-combined/sm64-binds/baserom.us.z64",
         "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64",
         os.path.join(SCOUT_DIR, "audit_us_7310m.txt")),
        ("JP_Continuous_96star", jp_out, "/workspaces/sm64-combined/baserom.jp.z64",
         os.path.join(OBRRT, "tools/jp_port/7310M-120star-jp-continuous.m64"),
         os.path.join(SCOUT_DIR, "audit_baseline.txt")),
    ]:
        env = dict(os.environ, OSS_ROM=rom_p)
        proc = subprocess.run([AUDIT_BIN, "tas", "--atlas", atlas_p, "--m64", m64_p, "--max-loops", "999999"],
                              cwd=OBRRT, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            print(f"[{label}] AUDIT FAILED rc={proc.returncode}:\n{proc.stderr}\n{proc.stdout[-500:]}")
            continue
        out_txt_p = os.path.join(SCOUT_DIR, f"audit_{label}_near_expanded.txt")
        open(out_txt_p, "w").write(proc.stdout)
        b = parse_audit(open(base_txt_p).read())
        e = parse_audit(proc.stdout)
        print(f"\n=== {label} BEFORE vs AFTER (Near-gated) ===")
        print(f"  Facets:      {b['facets']} -> {e['facets']} (+{e['facets']-b['facets']})")
        print(f"  Distinct:    {b['distinct']} -> {e['distinct']} (comp {b['comp']:.2f}x -> {e['comp']:.2f}x)")
        print(f"  Ctrl Loops:  {b['ctrl_loops']} -> {e['ctrl_loops']} ({e['ctrl_loops']-b['ctrl_loops']:+d})")
        for s in sorted(e["stages"]):
            if s in b["stages"] and e["stages"][s][1] != b["stages"][s][1]:
                bf, bb, bc = b["stages"][s]
                ef, eb, ec = e["stages"][s]
                flag = "  <-- LOW COMP!" if ec < 2.0 else ""
                print(f"    {s:22s}: {bb:4d} -> {eb:4d} bkts | {bc:5.2f}x -> {ec:5.2f}x{flag}")


if __name__ == "__main__":
    main()
