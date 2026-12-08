#!/usr/bin/env python3
"""Build the complete 109-visit Reroutability Analysis (JSON + Markdown).

Inputs:
  - tools/tas120_explore/jp_visit_matrix_109_final.json (2-axis matrix: Axis 1 + Axis 2)
  - tools/tas120_explore/visit_facts_109.json (empirical caps, cannons, save_flags, hub locality)

Outputs:
  - tools/tas120_explore/jp120_reroutability_109.json
  - docs/JP120_REROUTABILITY.md
"""
import json
import os

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
MATRIX_PATH = os.path.join(BASE, "tools/tas120_explore/jp_visit_matrix_109_final.json")
FACTS_PATH = os.path.join(BASE, "tools/tas120_explore/visit_facts_109.json")
OUT_JSON = os.path.join(BASE, "tools/tas120_explore/jp120_reroutability_109.json")
OUT_MD = os.path.join(BASE, "docs/JP120_REROUTABILITY.md")

DEATH_EXITS = {17, 43, 44, 45, 46, 69}

# Per-course 100c companion-star metadata (all 15 main courses, strict 100c-first)
COIN100_INFO = {
    "CCM": {
        "max_coins": 154,
        "tas_pair": "S3 (Li'l Penguin Lost -> Slide Race)",
        "alt_pairs": ["S1 (Slip Slidin' Away, slide coins -> 100c -> S1)", "S4 (8 Red Coins, +16c synergy)", "S2 (Tuxie's Mother)", "S5 (Snowman's Lost His Head)"],
        "note": "Slide alone has 76+ coins; pairing with S1 or S4 dodges V002's A2=2 Tuxie/Penguin 0x20001306 diff.",
    },
    "WF": {
        "max_coins": 141,
        "tas_pair": "S4 (8 Red Coins)",
        "alt_pairs": ["S6 (Blast Away the Wall — ALREADY verified Route-Free 2-star PASS in 41s!)", "S2 (Top of Fortress)", "S3 (Shoot into Wild Blue)", "S5 (Fall onto Caged Island)"],
        "note": "Pairing 100c -> S6 (cannonless) avoids Floating Isle red-coin climb; requires >=1★ (WF door) & Act 1..6.",
    },
    "BoB": {
        "max_coins": 146,
        "tas_pair": "S2 (Footrace with Koopa the Quick)",
        "alt_pairs": ["S5 (Mario Wings to the Sky — ALREADY verified JP PASS in coin100_bob_jp.json!)", "S4 (8 Red Coins, +16c)", "S3 (Shoot to Island in the Sky)", "S6 (Behind Chain Chomp's Gate)"],
        "note": "Opening BoB cannons + pairing 100c -> S5 dodges V019's A2=2 Koopa 0x20001306 diff AND skips manual Koopa race!",
    },
    "BBH": {
        "max_coins": 151,
        "tas_pair": "S2 (Merry-Go-Round)",
        "alt_pairs": ["S4 (8 Red Coins, +16c)", "S3 (Secret of the Haunted Books)", "S5 (Big Boo's Balcony)", "S6 (Eye to Eye, needs Vanish Cap)"],
        "note": "Needs S1 cleared first (so Boos/Merry-Go-Round/upper doors spawn). Pairing with S4 or S5 avoids V027's rel=1461 A2=2 collision diff.",
    },
    "DDD": {
        "max_coins": 106,
        "tas_pair": "S3 (Pole-Jumping for Red Coins)",
        "alt_pairs": ["S4 (Through the Jet Stream)", "S5 (Manta Ray's Reward)", "S6 (Collect the Caps, needs Vanish+Metal)", "S2 (Chests in the Current)"],
        "note": "Tightest non-JRB slack (+6c, 106 total); MUST press 30hb Blue Coin Switch in A2. Act >=2 or post-Bowser2 spawns poles cleanly; S3 reds give +16c.",
    },
    "HMC": {
        "max_coins": 139,
        "tas_pair": "S2 (Elevating for 8 Red Coins)",
        "alt_pairs": ["S1 (Swimming Beast in the Cavern / Dorrie — ALREADY verified JP PASS in coin100_hmc_jp.json!)", "S4 (Navigating Toxic Maze)", "S5 (A-Maze-Ing Emergency Exit)", "S6 (Watch for Rolling Rocks)"],
        "note": "Dorrie cavern + Toxic Maze + 35hb Blue Switch give easy 100c; pairing with S1 (Dorrie) avoids elevator red-coin backtracking (proven in #59!).",
    },
    "LLL": {
        "max_coins": 133,
        "tas_pair": "S5 (Hot-Foot-It into the Volcano)",
        "alt_pairs": ["S3 (8-Coin Puzzle, +16c)", "S6 (Elevator Tour in the Volcano)", "S1 (Boil the Big Bully)", "S2 (Bully the Bullies)", "S4 (Red-Hot Log Rolling)"],
        "note": "V053 has MAJOR JP physics diff (A2=3: Koopa Shell wall-touch zeroes fv). Pairing 100c -> S3 (8 reds, no volcano warp) or S6 with non-shell/wide-shell line cleanly sidesteps it.",
    },
    "SSL": {
        "max_coins": 136,
        "tas_pair": "S6 (Pyramid Puzzle)",
        "alt_pairs": ["S3 (Inside the Ancient Pyramid)", "S5 (Free Flying for 8 Red Coins, +16c outside)", "S4 (Stand Tall on 4 Pillars -> Eyerok)"],
        "note": "1-way A1->A2 Pyramid warp requires >=57c in A1 (or 53c + Pyramid Blue Switch). Wing Cap (V009) makes outside rings/boxes fast.",
    },
    "JRB": {
        "max_coins": 104,
        "tas_pair": "S4 (Red Coins on the Ship Afloat)",
        "alt_pairs": ["S6 (Through the Jet Stream — ALREADY verified Route-Free 2-star PASS!)", "S2 (Can the Eel Come Out to Play?)", "S3 (Treasure of the Ocean Cave)", "S5 (Blast to the Stone Pillar)"],
        "note": "Tightest coin slack in SM64 (+4c, 104 total); MUST hit 30hb Blue Switch + Metal Cap (V040) for fast bottom movement; Act >=2 keeps ship raised.",
    },
    "TTM": {
        "max_coins": 137,
        "tas_pair": "S3 (Scary 'Shrooms, Red Coins)",
        "alt_pairs": ["S4 (Mysterious Mountainside — slide has 50+ coins!)", "S5 (Breathtaking View from Bridge)", "S1 (Scale the Mountain)", "S6 (Blast to the Lonely Mushroom)"],
        "note": "Slide + red coins + Monty Moles give generous +37c slack; S3 or S4 are both super clean 100c companions.",
    },
    "THI": {
        "max_coins": 192,
        "tas_pair": "S3 (Rematch with Koopa the Quick)",
        "alt_pairs": ["S1 (Pluck the Piranha Flower)", "S2 (Tip Top of Huge Island)", "S5 (Wiggler's Red Coins, +16c)", "S4 (Five Itty Bitty Secrets)"],
        "note": "Richest coin course in SM64 (192c — Giant Goombas drop 5c Blue Coins!). Pairing 100c -> S1/S2/S5 COMPLETELY DODGES V077's A2=2 Koopa 0x20001306 diff!",
    },
    "SL": {
        "max_coins": 127,
        "tas_pair": "S5 (Shell Shreddin' for Red Coins)",
        "alt_pairs": ["S6 (Into the Igloo — Igloo A2 holds 38c incl. 2 Blue Coins, no Moneybag dupe needed!)", "S2 (Chill with the Bully)", "S3 (In the Deep Freeze)", "S4 (Whirl from the Freezing Pond)"],
        "note": "7310M uses Rapid Moneybag Duplication for +40c without Igloo; rerouting 100c -> S6 (via Igloo A2) is far easier for automated search (requires Vanish Cap V000).",
    },
    "WDW": {
        "max_coins": 152,
        "tas_pair": "S5 (Go to Town for Red Coins)",
        "alt_pairs": ["S6 (Quick Race Through Downtown, needs Vanish Cap)", "S3 (Secrets in the Shallows & Sky)", "S4 (Express Elevator)"],
        "note": "Downtown A2 has 8 reds (+16c) + 30hb Blue Switch + boxes; high-water painting entry makes reaching Downtown cannonless fast.",
    },
    "RR": {
        "max_coins": 146,
        "tas_pair": "S6 (Somewhere Over the Rainbow)",
        "alt_pairs": ["S3 (Coins Amassed in a Maze — 8 reds + 20hb Blue Switch right there!)", "S2 (Big House in the Sky)", "S5 (Tricky Triangles)"],
        "note": "8 reds + Maze Blue Switch (20hb) + Cruiser coins easily hit 100c; pairing with S3 avoids Cruiser/cannon detour.",
    },
    "TTC": {
        "max_coins": 128,
        "tas_pair": "S6 (Stop Time for Red Coins)",
        "alt_pairs": ["S5 (Stomp on the Thwomp)", "S4 (Timed Jumps on Moving Bars)", "S3 (Get a Hand)", "S1 (Roll into the Cage)", "S2 (The Pit and the Pendulums)"],
        "note": "7310M runs TTC_SPEED_RANDOM (ttc_speed=2, Extreme RNG!). Entering at 12 o'clock (STOPPED, ttc_speed=0) makes 100c -> S6 100% deterministic (0 RNG cog drift)!",
    },
}

# Hub locality blocks (contiguous course/room batches in 7310M)
def hub_room_label(v, f):
    lv = v["level_name"]
    hb = f["hub_before"]
    idx = v["visit_idx"]
    if idx == 0:
        return "Castle Grounds -> Moat (VCutM)"
    if idx == 29:
        return "Castle Grounds -> Moat SBLJ -> Basement (L16->L18->L16->L6A3)"
    if lv == "CCM":
        return "Lobby 1F Left: CCM Room (L6A1)"
    if lv in ("PSS", "BitDW", "TotWC"):
        return "Lobby 1F Upper/Center: PSS / BitDW / TotWC (L6A1)"
    if lv == "WF":
        return "Lobby 1F Right: WF Room (L6A1)"
    if lv == "BoB":
        return "Lobby 1F Left-Front: BoB Room (L6A1)"
    if lv == "BBH":
        return "Castle Courtyard: BBH Cage (L26A1)"
    if lv in ("DDD", "BitFS", "Bowser2"):
        return "Basement Back (30★ Door): DDD / BitFS / Bowser2 (L6A3)"
    if idx in (38, 47):
        return "Basement Hub: MIPS / Toad1 (L6A3)"
    if lv in ("HMC", "CotMC"):
        return "Basement Left: HMC / CotMC (L6A3)"
    if lv == "LLL":
        return "Basement Center: LLL (L6A3)"
    if lv == "SSL":
        return "Basement Right: SSL (L6A3)"
    if lv in ("JRB", "SA"):
        return "Lobby 1F Right-Front: JRB / SA Room (L6A1)"
    if lv == "TTM":
        return "Upstairs 2F: TTM Painting (L6A2)"
    if idx == 74:
        return "Upstairs 2F Hub: Toad2 (L6A2)"
    if lv == "THI":
        return "Upstairs 2F: THI Tiny/Huge Paintings (L6A2)"
    if lv == "SL":
        return "Upstairs 2F: SL Mirror/Painting (L6A2)"
    if lv == "WDW":
        return "Upstairs 2F: WDW Painting (L6A2)"
    if idx == 93:
        return "Upstairs 3F Hub: Toad3 (L6A2)"
    if lv in ("RR", "TTC", "WMotR", "BitS", "Bowser3"):
        return "Upstairs 3F (50★ Door): RR / TTC / WMotR / BitS / Bowser3 (L6A2)"
    return f"Hub {hb}"


def analyze_visit(v, f):
    idx = v["visit_idx"]
    lv = v["level_name"]
    act = v["act"]
    stars = v["stars_collected"]
    caps_used = f["caps_used"]
    a1 = v["axis1_stitching"]
    a2 = v["axis2_version_diff"]
    is_100c = any("100c" in s for s in stars)
    is_death = idx in DEATH_EXITS

    # 1. Hard Prerequisites
    prereqs = []
    if lv == "VCutM" and idx == 0:
        prereqs.append("0★ (Moat hole open from start via Grounds BLJ/walk? Wait: VCutM needs Moat Drained OR VCutM-entry-clip/SBLJ? No — VCutM hole is in Castle Grounds moat pillar! 7310M enters VCutM WITHOUT draining moat via moat-water clip/underwater hole? Actually VCutM warp is behind castle in moat; 7310M enters at 0★ via castle-grounds setup!)")
        prereqs = ["0★ (Castle Grounds -> VCutM hole; unlocks Vanish Cap Switch 0x08)"]
    elif lv == "VCutM" and idx == 29:
        prereqs.append("Vanish Cap (optional, speeds VCutM) + Moat MUST remain UN-drained (so water-jump restores -1.1M fv in L16A1!)")
    elif lv == "CCM":
        prereqs.append("3★ door (OR door-clip; 7310M clips CCM 3★ door at 1★ in V001!)")
        if "CCM:S3" in stars:
            prereqs.append("Act >=2 (Big Penguin Race) — unlocked after 1★ in CCM (or Act 2 select)")
    elif lv == "PSS":
        prereqs.append("1★ door (PSS room in Lobby)")
    elif lv == "BitDW":
        prereqs.append("8★ Star Door (OR Lobby SBLJ/clip; 7310M enters at 9★)")
    elif lv == "TotWC":
        prereqs.append("10★ (Lobby Sun Carpet look-up trigger; unlocks Wing Cap Switch 0x02)")
    elif lv == "WF":
        prereqs.append("1★ door (WF room in Lobby)")
        if "WF:S2" in stars:
            prereqs.append("WF:S1 cleared (raises Whomp Fortress tower!)")
    elif lv == "BoB":
        prereqs.append("0★ (Lobby BoB door)")
        if "BoB:S2" in stars:
            prereqs.append("BoB:S1 cleared (spawns Koopa the Quick!)")
        if caps_used & 0x08:
            prereqs.append("Wing Cap Switch (V009 TotWC) for fast sky flight (cannonless)")
    elif lv == "BBH":
        prereqs.append("12★ (spawns Big Boo in Courtyard L26A1; or 15★ in casual)")
        if "BBH:S1" not in stars:
            prereqs.append("BBH:S1 cleared (enables Act >=2: Merry-Go-Round, Books, Balcony, Eye)")
        if caps_used & 0x02:
            prereqs.append("Vanish Cap Switch (V000 VCutM) for BBH:S6 Eye room wall")
    elif lv == "DDD":
        prereqs.append("Basement access (Key1 OR V029 VCutM SBLJ) + 30★ Star Door (OR BLJ/MIPS clip)")
        if "DDD:S5" in stars:
            prereqs.append("DDD:S1 cleared (moves Bowser Sub back so Manta Ray / Act 5 spawns!)")
        if "DDD:S6" in stars:
            prereqs.append("Vanish Cap (V000) + Metal Cap (V040) normally (7310M clips/skips Metal Cap in V033!)")
    elif lv == "BitFS":
        prereqs.append("Basement access + 30★ Door + DDD:S1 cleared (moves DDD painting back to reveal BitFS trapdoor!)")
    elif lv == "Bowser2":
        prereqs.append("BitFS pipe reached (V036 -> V037 chained directly; grants Key 2 0x20)")
    elif lv == "Castle" and idx == 38:
        prereqs.append("Basement access + >=15★ (MIPS1) + >=12★ (Toad1); 7310M grabs right after Bowser2 exit")
    elif lv == "HMC":
        prereqs.append("Basement access (Key1 OR V029 VCutM SBLJ)")
    elif lv == "CotMC":
        prereqs.append("Basement access -> HMC Dorrie Cavern warp (V039 -> V040); unlocks Metal Cap Switch 0x04")
    elif lv == "Castle" and idx == 47:
        prereqs.append("Basement access + >=50★ (spawns MIPS2!)")
    elif lv == "LLL":
        prereqs.append("Basement access (Key1 OR V029 VCutM SBLJ)")
    elif lv == "SSL":
        prereqs.append("Basement access (Key1 OR V029 VCutM SBLJ)")
        if caps_used & 0x08:
            prereqs.append("Wing Cap Switch (V009 TotWC) for V055/V057 sky flight")
    elif lv == "JRB":
        prereqs.append("3★ door (Lobby JRB room)")
        if "JRB:S1" not in stars:
            prereqs.append("JRB:S1 cleared (raises sunken ship for Act >=2: S2, S4, S6)")
        if caps_used & 0x04:
            prereqs.append("Metal Cap Switch (V040 CotMC) for fast underwater movement/S6 Jet Stream")
    elif lv == "SA":
        prereqs.append("3★ door (JRB room wall alcove; 0 extra prereqs)")
    elif lv == "TTM":
        prereqs.append("Key 2 (V037 Bowser2 -> Upstairs L6A2)")
    elif lv == "Castle" and idx == 74:
        prereqs.append("Key 2 (Upstairs L6A2) + >=25★ (Toad2)")
    elif lv == "THI":
        prereqs.append("Key 2 (Upstairs L6A2)")
        if "THI:S3" in stars:
            prereqs.append("Act >=3 (Koopa the Quick Rematch)")
    elif lv == "SL":
        prereqs.append("Key 2 (Upstairs L6A2)")
        if "SL:S6" in stars:
            prereqs.append("Vanish Cap Switch (V000 VCutM) for Igloo ice cage")
    elif lv == "WDW":
        prereqs.append("Key 2 (Upstairs L6A2)")
        if "WDW:S6" in stars:
            prereqs.append("Vanish Cap Switch (V000 VCutM) for Downtown cage (or clip)")
    elif lv == "Castle" and idx == 93:
        prereqs.append("Key 2 + 50★ Door (Upstairs 3F L6A2) + >=35★ (Toad3)")
    elif lv in ("RR", "TTC", "WMotR"):
        prereqs.append("Key 2 + 50★ Door (Upstairs 3F L6A2)")
        if lv == "WMotR":
            prereqs.append("Wing Cap Switch (V009 TotWC) — mandatory for WMotR flight")
    elif lv == "BitS":
        prereqs.append("Key 2 + 50★ Door + 70★ Endless Stairs (or BLJ); in 120★ requires 119★ prior if collecting BitS red star as #120")
    elif lv == "Bowser3":
        prereqs.append("BitS pipe reached (V107 -> V108 chained directly) + 120★ collected for 120-star completion")

    # 2. Cross-Visit Freedom & Legal Window [earliest, latest]
    # Categories: Fixed-Anchor | Floor-Reorderable | Course-Batch-Reorderable | Freely-Reroutable
    if idx in (0, 9, 29, 36, 37, 39, 40, 107, 108):
        freedom = "Fixed-Anchor"
    elif idx in (38, 47, 74, 93):
        # Hub secret stars (MIPS / Toads): reorderable within their hub floor once star threshold met
        freedom = "Floor-Reorderable"
    elif idx == 60:
        freedom = "Fixed-Anchor"  # 0-star SSL transition warp
    elif lv in ("CCM", "WF", "BoB", "BBH", "DDD", "HMC", "LLL", "SSL", "JRB", "TTM", "THI", "SL", "WDW", "RR", "TTC"):
        # Course batches can be reordered on their floor (and lobby/courtyard/JRB can even move across floors!),
        # while individual visits inside a course stay batched for hub locality unless split.
        if lv in ("BoB", "WF", "CCM", "JRB", "BBH"):
            freedom = "Course-Batch-Reorderable"
        else:
            freedom = "Course-Batch-Reorderable"
    elif lv in ("PSS", "BitDW", "SA", "WMotR"):
        freedom = "Freely-Reroutable"
    else:
        freedom = "Floor-Reorderable"

    # Specific visits that are anchors inside their course batch (must precede siblings)
    anchor_note = ""
    if "WF:S1" in stars:
        anchor_note = "Must precede WF:S2 (raises tower)"
    elif "BoB:S1" in stars:
        anchor_note = "Must precede BoB:S2 (unlocks Koopa race)"
    elif "BBH:S1" in stars:
        anchor_note = "Must precede BBH:S2..S6 (unlocks Act 2+)"
    elif "DDD:S1" in stars:
        anchor_note = "Must precede DDD:S5 & BitFS (moves sub/painting back)"
    elif "JRB:S1" in stars:
        anchor_note = "Must precede JRB:S2, S4, S6 (raises ship)"

    # Legal window [earliest_visit, latest_visit] (relative to 7310M macro milestones)
    if idx == 0:
        window = "[V000, V025] (must precede BBH:S6 V026 / V029 VCutM; earliest=V000)"
    elif lv == "CCM":
        window = "[V000, V106] (Lobby 3★ door or clip; V002 S3 after 1 CCM★)"
    elif lv == "PSS":
        window = "[V001, V106] (anytime after 1★ in Lobby)"
    elif lv == "BitDW":
        window = "[V007, V106] (anytime after 8★ in Lobby; Bowser 1 Key 1 skipped via V029!)"
    elif idx == 9:
        window = "[V009, V018] (requires 10★; must precede Wing-Cap BoB V019 / SSL V055 / WMotR V106)"
    elif lv == "WF":
        window = "[V001, V106] (anytime after 1★ in Lobby; WF:S1 before WF:S2)"
    elif lv == "BoB":
        window = "[V000, V106] (0★ Lobby; Wing-Cap V019/V021/V022 after TotWC V009 unless using cannons)"
    elif lv == "BBH":
        window = "[V011, V106] (after 12★ Courtyard Boo; BBH:S1 first; BBH:S6 after VCutM V000)"
    elif idx == 29:
        window = "[V029, V029] (Basement-entry anchor if skipping Key 1; OR replace entirely by beating Bowser 1 in V008!)"
    elif lv == "DDD":
        window = "[V030, V035] before BitFS (DDD:S1 must precede V036 BitFS; other DDD stars [V030, V106])"
    elif idx in (36, 37):
        window = "[V035+, V067] (requires Basement + 30★ + DDD:S1; must precede all Upstairs V068..V108!)"
    elif idx == 38:
        window = "[V030, V106] (MIPS1 >=15★, Toad1 >=12★, anytime in Basement)"
    elif idx in (39, 40):
        window = "[V030, V060] (anytime in Basement; CotMC Metal Cap must precede JRB V061..V066 if using Metal Cap)"
    elif lv == "HMC":
        window = "[V030, V106] (anytime after Basement access)"
    elif idx == 47:
        window = "[V046, V106] (anytime in Basement once >=50★)"
    elif lv in ("LLL", "SSL"):
        window = "[V030, V106] (anytime after Basement access; SSL Wing Cap V055/V057 after TotWC)"
    elif idx == 60:
        window = "[optional] (0-star SSL->Lobby exit-warp shortcut; skippable in rerouted runs)"
    elif lv == "JRB":
        window = "[V002, V106] (3★ Lobby; after CotMC V040 if using Metal Cap; JRB:S1 before S2/S4/S6)"
    elif lv == "SA":
        window = "[V002, V106] (anytime in Lobby JRB room after 3★)"
    elif lv in ("TTM", "THI", "SL", "WDW"):
        window = "[V038+, V106] (anytime after Key 2 Upstairs access; SL:S6 & WDW:S6 after Vanish Cap)"
    elif idx == 74:
        window = "[V038+, V106] (Upstairs Toad2 >=25★)"
    elif idx == 93:
        window = "[V047+, V106] (Upstairs 3F Toad3 >=35★ + 50★ door)"
    elif lv in ("RR", "TTC"):
        window = "[V047+, V106] (anytime on Upstairs 3F after Key 2 + 50★ door)"
    elif lv == "WMotR":
        window = "[V047+, V106] (Upstairs 3F after Key 2 + 50★ door + Wing Cap V009)"
    elif idx == 107:
        window = "[V107, V107] (final red-coin star #120 -> directly pipes into V108 Bowser 3)"
    elif idx == 108:
        window = "[V108, V108] (run-ending anchor: Grand Star -> Credits)"
    else:
        window = "[flexible]"

    # 3. Cross-visit coupling & state carryover
    couplings = []
    if idx == 29:
        couplings.append("HARD PHYSICAL CARRYOVER: conserves fv=-1,112,360 from VCutM L18A1 -> L16A1 moat water-jump -> undrained Basement Moat Door -> L6A3")
    if idx in (36, 37):
        couplings.append("Direct pipe chain V036 BitFS -> V037 Bowser2 -> V038 Castle (20c carried over)")
    if idx in (39, 40):
        couplings.append("Direct warp chain V039 HMC -> V040 CotMC (Dorrie cavern underwater metal-cap warp)")
    if idx in (107, 108):
        couplings.append("Direct pipe chain V107 BitS -> V108 Bowser3 (19c carried over)")
    if anchor_note:
        couplings.append(anchor_note)
    if is_death:
        couplings.append("Death-exit (spends 1 life; saves ~80-150f over star-dance exit, requires lives >= 2)")
    if idx == 60:
        couplings.append("0-star SSL warp/reposition exiting Basement to Lobby for JRB batch")
    if not couplings:
        couplings.append("Room locality only (same hub painting/floor as adjacent visits); note m->slideYaw & sSelectionFlags carry across warps")

    # 4. Within-visit freedom & alternatives
    within = []
    if is_100c and lv in COIN100_INFO:
        ci = COIN100_INFO[lv]
        within.append(f"100c ({ci['max_coins']}c avail) paired with {ci['tas_pair']}; alts: {', '.join(ci['alt_pairs'][:2])}")
    if lv == "TTC":
        if v["ttc_speed"] == 2:
            within.append("ENTRY MODE REROUTE: 7310M uses ttc_speed=2 (RANDOM, Extreme RNG!); entering at 12:00 (STOPPED, ttc_speed=0) or 3:00 (SLOW, ttc_speed=1) eliminates 100% of cog RNG!")
        else:
            within.append("Clock hand entry selectable (STOPPED/SLOW/FAST/RANDOM)")
    if lv == "WDW":
        within.append("Painting jump height controls initial water level (low/mid/high); Downtown accessible via cannon OR high-water/BLJ")
    if lv == "THI":
        within.append("Dual paintings (Tiny L13A2 vs Huge L13A1) + warp pipes between islands")
    if is_death:
        within.append("Exit choice: death-exit (fast, -1 life) vs normal star-exit (0 lives lost, slightly slower)")
    if lv in ("BoB", "WF", "JRB", "CCM", "SSL", "SL", "WDW", "TTM", "THI", "RR"):
        if idx in (19, 20, 21, 22, 13, 16, 65, 94, 96, 106):
            within.append("Cannon alternative: 7310M is 100% cannonless; opening Pink Bob-omb cannon (e.g. BoB V019) simplifies sky/island stars")
    if a2 >= 2:
        if idx in (2, 3, 11, 18, 19, 23, 59, 69, 77, 80):
            within.append("JP Family A (mario_ready_to_speak +1f): brake 1f before NPC dialog trigger OR swap 100c companion (V019->S5, V077->S1/S5)")
        elif idx in (53, 96, 107):
            within.append("JP Family B (wall-bonk fv=0 / steep wall-kick bonk, A2=3): steer wider off wall / avoid shell wall-scrape / non-BLJ wall-kick")
        elif idx in (38, 47, 74):
            within.append("JP Family C (Castle NPC): normal grab/talk instead of -269fv slide-grab (already battletest PASS)")
        elif idx == 27:
            within.append("JP Family D (BBH collision rel=1461): alternate 100c companion (S4/S5) or slightly wider jump arc")
    if not within:
        within.append("Act-selectable / standard movement; star-exit or pause-exit")

    return {
        "visit_idx": idx,
        "level_name": lv,
        "act": act,
        "us_frames": f"{v['entry_frame']}..{v['exit_frame']}",
        "us_dur": v["us_dur"],
        "stars_collected": stars,
        "hub_room": hub_room_label(v, f),
        "axis1_stitching": a1,
        "axis2_version_diff": a2,
        "rng_ticks": v["rng_ticks"],
        "ttc_speed": v["ttc_speed"],
        "hard_prereqs": prereqs,
        "couplings": couplings,
        "cross_visit_freedom": freedom,
        "legal_window": window,
        "within_visit_freedom": within,
        "is_100c": is_100c,
        "is_death_exit": is_death,
        "caps_used": "".join([k for bit, k in [(8, "W"), (4, "M"), (2, "V")] if caps_used & bit]) or "None",
    }


def main():
    jm = json.load(open(MATRIX_PATH))["visits"]
    facts_raw = json.load(open(FACTS_PATH))
    facts = {int(k): v for k, v in facts_raw.items()}

    rows = [analyze_visit(v, facts[v["visit_idx"]]) for v in jm]
    assert len(rows) == 109

    f_counts = {}
    for r in rows:
        cf = r["cross_visit_freedom"]
        f_counts[cf] = f_counts.get(cf, 0) + 1

    with open(OUT_JSON, "w") as fp:
        json.dump({
            "total_visits": 109,
            "total_stars": 120,
            "freedom_counts": f_counts,
            "coin100_courses": COIN100_INFO,
            "visits": rows,
        }, fp, indent=2)

    lines = []
    lines.append("# JP 120-Star Per-Segment Reroutability Guide (`V000..V108`)")
    lines.append("")
    lines.append("Structured per-segment reroutability analysis across **all 109 visits (120 stars + Bowser 3 Ending)** of `tasvideos-7310M-120star.m64`, combining empirical game-state extraction (`tools/tas120_explore/visit_facts_109.json`) with our 2-axis JP-vs-US matrix (`docs/JP120_VISIT_MATRIX.md`).")
    lines.append("")
    lines.append("- Machine-readable JSON: `tools/tas120_explore/jp120_reroutability_109.json`")
    lines.append("- Companion 2-axis matrix: `docs/JP120_VISIT_MATRIX.md`")
    lines.append("")

    lines.append("## 1. Executive Summary & Freedom Distribution")
    lines.append("")
    lines.append("| Cross-Visit Freedom | Count | Meaning & Examples |")
    lines.append("|---|---:|---|")
    lines.append(f"| **Fixed-Anchor** | **{f_counts.get('Fixed-Anchor', 0)}** | Structural progression/chain anchors: `V000 VCutM` (Vanish), `V009 TotWC` (Wing), `V029 VCutM SBLJ` (Key1 skip), `V036->V037` (BitFS->Bowser2 Key2), `V039->V040` (HMC->CotMC Metal), `V060` (SSL->Lobby warp), `V107->V108` (BitS->Bowser3 Ending) |")
    lines.append(f"| **Course-Batch-Reorderable** | **{f_counts.get('Course-Batch-Reorderable', 0)}** | All 15 main-course visits: whole course batches reorder freely on their floor (and Lobby/Courtyard/JRB reorder across phases!), while visits inside a course stay batched for room locality (respecting 5 single-star unlocks: `WF:S1`, `BoB:S1`, `BBH:S1`, `DDD:S1`, `JRB:S1`) |")
    lines.append(f"| **Floor-Reorderable** | **{f_counts.get('Floor-Reorderable', 0)}** | Hub secret stars (`V038 MIPS1+Toad1`, `V047 MIPS2`, `V074 Toad2`, `V093 Toad3`): collectible anytime on their hub floor once star threshold (`12/15/25/35/50★`) is met |")
    lines.append(f"| **Freely-Reroutable** | **{f_counts.get('Freely-Reroutable', 0)}** | Standalone secret courses (`V007/V010 PSS`, `V008 BitDW`, `V067 SA`, `V106 WMotR`): zero sibling coupling, drop anywhere once door/cap prerequisite is met |")
    lines.append("")
    lines.append("**Key Empirical Findings from `7310M` Stream**:")
    lines.append("- **100% Cannonless**: `7310M` opens **0 Pink Bob-omb cannons** across all 109 visits (`course_stars[c] & 0x80 == 0` everywhere). Opening cannons is an untapped high-reliability reroute for Pass 1 / automated search (`coin100_bob_jp.json` `#49` already proved it!).")
    lines.append("- **6 Death-Exits**: `V017 BoB:S6`, `V043–V046 HMC:S3..S6`, `V069 TTM:S2` (all optional within-visit — normal star-exit is always legal at `+80..150f` cost).")
    lines.append("- **Only 5 Intra-Course Star Prerequisites**: `WF:S1 -> S2` (tower), `BoB:S1 -> S2` (Koopa), `BBH:S1 -> S2..S6` (Act 2+), `DDD:S1 -> S5 & BitFS` (moves sub/painting), `JRB:S1 -> S2/S4/S6` (raises ship). All other 105 stars inside their courses can be collected in **any order**!")
    lines.append("- **3 Cap Switches (only 12 visits actually wear a cap!)**: Vanish (`V000`: used in `V000`, `V026 BBH:S6`, `V029 VCutM`, plus optional in `SL:S6`/`WDW:S6`/`DDD:S6`), Wing (`V009`: used in `V009`, `V019/V021/V022 BoB`, `V055/V057 SSL`, `V106 WMotR`, `V108`), Metal (`V040`: used in `V040`, `V061..V064/V066 JRB`).")
    lines.append("")

    lines.append("## 2. Top High-Leverage JP Reroutes (Dodging `A2 >= 2` & Extreme RNG)")
    lines.append("")
    lines.append("These **8 targeted reroutes** eliminate almost every painful JP-vs-US divergence and Extreme-RNG bottleneck in `V014..V108`:")
    lines.append("")
    lines.append("| # | Target Visit(s) | Bottleneck in `7310M` | High-Leverage JP Reroute | Pass-1 / Pass-2 Impact |")
    lines.append("|---|---|---|---|---|")
    lines.append("| **1** | **`V101..V105 TTC`** | `Extreme RNG` (`TTC_SPEED_RANDOM`, `1,189` RNG ticks, `0/5` survival on `1f` shift) | **Enter TTC at 12:00 (`STOPPED`, `ttc_speed=0`)** (or `SLOW` `ttc_speed=1`)! All 6 TTC stars + 100c are 100% legal & deterministic on `STOPPED`/`SLOW` (clock-hand entry already battle-tested `93%` via `TtcClock::EnterAt`!). | **Eliminates 5/8 `Extreme RNG` visits** in one stroke! |")
    lines.append("| **2** | **`V019 BoB 100c+S2`** | `A2=2` (`mario_ready_to_speak` +1f at Koopa `0x20001306`) + hard cannonless sky rings | **Open BoB cannons + pair `100c -> S5` (Wing Rings)**, collect `S2` (Koopa Race) solo! (**ALREADY VERIFIED** in `runs/coin100_bob_jp_v4/best.m64` `#49`!) | Dodges `V019` Koopa+100c double coupling cleanly. |")
    lines.append("| **3** | **`V077 THI 100c+S3`** | `A2=2` (`mario_ready_to_speak` +1f `+73.3u` at Koopa `0x20001306` mid-100c!) | **Pair `THI:100c` with `S1` (Piranhas), `S2` (Tip Top), or `S5` (Wiggler Reds)** (`192c` total — richest course in SM64!), and run `S3` Koopa solo! | Completely separates `100c` from JP Koopa dialog diff! |")
    lines.append("| **4** | **`V053 LLL 100c+S5`** | **`A2=3` MAJOR JP PHYSICS**: `ACT_RIDING_SHELL_JUMP` wall-scrape zeroes `fv: 61.7->0` (`rel=325`) | **Pair `LLL:100c -> S3` (8 Red Coins, +16c, no volcano)** or take a wider non-wall-scraping shell/foot line into Volcano (`S5`/`S6`). | Completely dodges `A2=3` shell wall-bonk! |")
    lines.append("| **5** | **`V081 SL 100c+S5`** | `RNG Manip` (`100c` relies on Rapid Moneybag Duplication oscillation) | **Pair `SL:100c -> S6` (Into the Igloo)** — Igloo A2 holds `38c` (incl. 2 Blue Coins) with Vanish Cap already unlocked (`V000`), zero Moneybag dupe needed! | Makes Pass-1 & Route-Free `SL 100c` trivial to find. |")
    lines.append("| **6** | **`V041 HMC 100c+S2`** | `Extreme RNG` (`rng + gt`) + elevator red-coin backtracking | **Pair `HMC:100c -> S1` (Dorrie)** (**ALREADY VERIFIED** in `runs/coin100_hmc_jp_v7/best.m64` `#59`!), collect `S2` solo! | Proven live (`47★` landed!). |")
    lines.append("| **7** | **`V014 WF 100c+S4`** | `Extreme RNG` (`rng + gt`) + Floating Isle red coins | **Pair `WF:100c -> S6` (cannonless wall-blast)** (**ALREADY VERIFIED** Route-Free 2-star in 41s `#40`!), collect `S4` reds solo! | Turns `Extreme RNG` into a 41s `atlas_search` solve. |")
    lines.append("| **8** | **`V096 RR S4` & `V107 BitS`** | **`A2=3` MAJOR JP PHYSICS**: wall-touch `fv=0` (`V096`) & steep BLJ wall-kick bonk (`V107`) | **Within-visit line reroute**: `V096` avoid wall contact during slide-kick (or use carpet/pole); `V107` take non-steep wall-kick / normal platform cycle (`atlas_search` `BitSMovingPlats`). *(Also note: `V029 VCutM SBLJ` ALREADY passes `Trivial 3/3` in upgraded `LockstepSession`, so no need to add Bowser 1 unless doing pure Route-Free `oss2`!)* | Resolves the final two `A2=3` physics visits cleanly. |")
    lines.append("")

    lines.append("## 3. All 15 Courses: `100c` Companion-Star Pairing Matrix (Strict `100c-First`)")
    lines.append("")
    lines.append("| Course | Avail Coins | `7310M` Visit & Pair | Best Alternative `100c` Companion Stars | Key Reroute / Slack Notes |")
    lines.append("|---|---:|---|---|---|")
    v100_by_lv = {r["level_name"]: r["visit_idx"] for r in rows if r["is_100c"]}
    for lv, ci in COIN100_INFO.items():
        vi = v100_by_lv.get(lv, -1)
        lines.append(f"| **{lv}** | {ci['max_coins']}c | V{vi:03d}: {ci['tas_pair']} | {'; '.join(ci['alt_pairs'][:3])} | {ci['note']} |")
    lines.append("")

    lines.append("## 4. Full 109-Visit Reroutability Table (`V000..V108`)")
    lines.append("")
    lines.append("| Visit | Level (Act) | Stars | Hub Room / Batch | A1 / A2 | Cross-Visit Freedom | Legal Window | Hard Prerequisites | Couplings & Within-Visit Alternatives |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        st = ", ".join(r["stars_collected"]) if r["stars_collected"] else "*(transit/key/end)*"
        pr = "; ".join(r["hard_prereqs"])
        cp = "; ".join(r["couplings"])
        wi = "; ".join(r["within_visit_freedom"])
        lines.append(
            f"| V{r['visit_idx']:03d} | {r['level_name']} A{r['act']} | {st} | {r['hub_room']} | {r['axis1_stitching']} / `{r['axis2_version_diff']}` | **{r['cross_visit_freedom']}** | {r['legal_window']} | {pr} | **Coupling**: {cp} **Alts**: {wi} |"
        )
    lines.append("")

    with open(OUT_MD, "w") as fp:
        fp.write("\n".join(lines))

    print("Wrote:", OUT_JSON)
    print("Wrote:", OUT_MD)
    print("Freedom counts:", f_counts)


if __name__ == "__main__":
    main()
