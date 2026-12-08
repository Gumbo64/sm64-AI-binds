#!/usr/bin/env python3
"""Build the verified 109-visit 2-Axis JP-vs-US Visit Matrix (JSON + Markdown).

Combines:
  - tools/tas120_explore/jp_visit_matrix_109.json (4-way controlled JP-vs-US probe:
    MATCH_ALL, 3x SHIFTED RNG/GT, MATCH_RNG, MATCH_GT, PD, post-dialog RNG)
  - tools/jp_port/sync_report.json (stage1_pass from real prior-room state, eliminating
    the 8 Castle-Grounds-warp camera-init artifacts on V030/V043/V065/V067/V073/V082/V090/V097)
  - Frame-by-frame forensic root-cause diagnostics for every Axis 2 >= 2 visit.
"""
import json
import os

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SR_PATH = os.path.join(BASE, "tools/jp_port/sync_report.json")
PROBE_PATH = os.path.join(BASE, "tools/tas120_explore/jp_visit_matrix_109.json")
OUT_JSON = os.path.join(BASE, "tools/tas120_explore/jp_visit_matrix_109_final.json")
OUT_MD = os.path.join(BASE, "docs/JP120_VISIT_MATRIX.md")

# Verified forensic overrides / annotations where frame-by-frame inspection
# resolved either (a) a warp-harness camera artifact on a known stage1_pass visit,
# or (b) the exact JP-vs-US mechanic cause.
FORENSIC = {
    # --- Family A: mario_ready_to_speak() 1-frame JP auto-dialog diff (0x20001306) ---
    2:  ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+41.5u) entering Tuxie Mother 0x20001306 (rel=575) + 100c; DONE in pace33"),
    3:  ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+47.4u) entering Racing Penguin 0x20001306 (rel=322); DONE in pace33"),
    11: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+33.0u) entering Whomp King 0x20001306 (rel=327); DONE in pace33"),
    18: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+47.0u) entering King Bob-omb 0x20001306 (rel=362); solved in chain/v018.m64 + battletest PASS"),
    19: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+49.7u) entering Koopa the Quick 0x20001306 (rel=146) + 100c; needs KoopaRace facet/splice"),
    23: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() / Big Boo dialog 0x20001306 (rel=475, 2.9u)"),
    59: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+19.3u) entering Eyerok 0x20001306 (rel=577); battletest PASS in atlas_search"),
    69: ("Needs Re-search", 2, "Family A: Post-Ukiki dialog (dlgs=[79,80]) 3u drift (rel=425) + death-exit; battletest PASS in atlas_search"),
    77: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+73.3u) entering Koopa the Quick 0x20001306 (rel=1107) + 100c; needs KoopaRace facet/splice"),
    80: ("Needs Re-search", 2, "Family A: JP mario_ready_to_speak() +1f (+18.5u) entering Wiggler 0x20001306 (rel=625); battletest PASS in atlas_search"),

    # --- Family A (but Lockstep STILL PASSES 3/3 trivially!) ---
    37: ("Trivial", 2, "JP mario_ready_to_speak() 9.8u offset at Bowser 2 0x20001306 (rel=671), but Lockstep still passes 3/3 shifted RNG"),
    108: ("Trivial", 2, "JP mario_ready_to_speak() 87u offset at Bowser 3 0x20001306 (rel=814), but Lockstep still passes 3/3 shifted RNG"),

    # --- Family B: JP Wall-Bonk fv=0 & Steep Wall-Kick Bonk (#ifdef VERSION_JP) ---
    53: ("Needs Re-search", 3, "Family B (MAJOR JP PHYSICS): ACT_RIDING_SHELL_JUMP wall touch zeroes fv (61.7->0.0) on JP at rel=325; route slightly wider / atlas_search"),
    96: ("Needs Re-search", 3, "Family B (MAJOR JP PHYSICS): ACT_SLIDE_KICK wall touch zeroes fv (50.9->0.0) on JP at rel=206, losing 12.4 vy on double jump"),
    107: ("Needs Re-search", 3, "Family B (MAJOR JP PHYSICS): fv=395 BLJ wall-kick triggers ACT_BACKWARD_AIR_KB bonk on JP vs ACT_AIR_HIT_WALL (0x8a7) on US at rel=540"),

    # --- Family C: Castle Hub NPCs (MIPS / Toad) ---
    38: ("Needs Re-search", 3, "Family C: fv=-269 slide-grab ACT_PICKING_UP misses MIPS1 by 1f on JP (rel=348); battletest PASS in atlas_search"),
    47: ("Needs Re-search", 2, "Family C: Basement MIPS2 approach/grab diff (rel=122..135); battletest PASS in atlas_search"),
    74: ("Needs Re-search", 2, "Family C: Upstairs Toad2 approach/A->B talk diff (rel=158)"),

    # --- Family D: BBH Platform/Collision ---
    27: ("Needs Re-search", 2, "Family D: After 1460f exact 0.00u sync, JP lands 0x4000470 at (2868.5,782.9,2093.6) vs US airborne 0x3000880 (rel=1461)"),

    # --- CotMC Dialog TimeStop (pure dialog timing!) ---
    40: ("Almost Trivial", 1, "Exact d=0.00u to Green Cap Switch DIALOG_130; JP TIME_STOP_DIALOG 0x42 stays active ~4f longer blocking red coin #4 (rel=325..329). Lockstep ts&0x42 wait or battletest PASS"),

    # --- Upgraded Lockstep wins (formerly needs_repair / stage2_recovered) ---
    17: ("Trivial", 1, "Upgraded Lockstep passes 3/3 shifted RNG (formerly stage2_recovered)"),
    20: ("Trivial", 0, "Upgraded Lockstep passes 3/3 shifted RNG (formerly stage2_recovered)"),
    29: ("Trivial", 0, "VCutM SBLJ -> Grounds -> Basement Moat Door: upgraded Lockstep pause-menu guard passes 3/3 shifted RNG!"),
    63: ("Trivial", 0, "JRB S2: upgraded Lockstep passes 3/3 shifted RNG (formerly needs_repair)"),

    # --- Pure gGlobalTimer phase visits (NO RNG manip needed!) ---
    24: ("Almost Trivial", 0, "Pure gGlobalTimer phase (gt=True, rng=False): BBH moving platform cycle"),
    48: ("Almost Trivial", 1, "Pure gGlobalTimer phase (gt=True, rng=False) + dlg 97: LLL platform/bully cycle"),
    49: ("Almost Trivial", 0, "Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle"),
    50: ("Almost Trivial", 0, "Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle"),
    51: ("Almost Trivial", 0, "Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle"),
    52: ("Almost Trivial", 0, "Pure gGlobalTimer phase (gt=True, rng=False): LLL platform cycle"),

    # --- Pure RNG Manip visits ---
    26: ("RNG Manip", 0, "Pure entry RNG (rng=True, gt=False): BBH Eye/Boo RNG"),
    57: ("RNG Manip", 1, "Pure entry RNG (rng=True, gt=False) + 100c dlg 13: SSL Pokey/FlyGuy coin RNG"),
    70: ("RNG Manip", 1, "100c + dlg 13 (SR ran 2361f exact to 3f before 100c star; warp harness hit TTM Upstairs cam artifact at rel=88)"),
    75: ("RNG Manip", 0, "Pure entry RNG (rng=True, gt=False): THI Goomba/Chuckya RNG"),
    79: ("RNG Manip", 0, "Mild entry RNG (sh=1/3, rng=True, gt=True; passed stage1 in SR)"),
    81: ("RNG Manip", 1, "100c + dlg 13 (SR ran 1077f exact to 2f before 100c star; SL Snowman/Moneybag coin RNG)"),
    91: ("RNG Manip", 1, "Pure entry RNG (rng=True, gt=False) + 100c dlg 13: WDW Skeeter/Heave-Ho coin RNG"),
    94: ("RNG Manip", 1, "Pure entry RNG (rng=True, gt=False) + 100c dlg 13: RR FlyGuy/Lakitu coin RNG"),

    # --- Extreme RNG Manip visits (RNG+GT or TTC_SPEED_RANDOM) ---
    14: ("Extreme RNG Manip", 1, "Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: WF Piranha/Thwomp/coin scatter"),
    41: ("Extreme RNG Manip", 1, "Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: HMC rocks/Snufit/Eye coins"),
    62: ("Extreme RNG Manip", 1, "Needs BOTH entry RNG + gGlobalTimer (all=1, rng=False, gt=False) + 100c dlg 13: JRB Clam/Unagi/ring coins"),
    101: ("Extreme RNG Manip", 1, "TTC_SPEED_RANDOM (1189 RNG ticks): d=0.00u ALL THE WAY to rel=1358 (100c + 8/8 reds) when RNG matches, then 3u walk into spawned S6! (Pass 1 shortcut: enter STOPPED/SLOW)"),
    102: ("Extreme RNG Manip", 0, "TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)"),
    103: ("Extreme RNG Manip", 0, "TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)"),
    104: ("Extreme RNG Manip", 0, "TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)"),
    105: ("Extreme RNG Manip", 0, "TTC_SPEED_RANDOM: pure entry RNG (all=1, rng=True, gt=False), 0 version diff (Pass 1 shortcut: enter STOPPED/SLOW)"),

    # --- 8 stage1_pass visits with Castle-Grounds-warp camera/state artifact ---
    30: ("Trivial", 1, "stage1_pass in SR (0.0u end_dist, 100c dlg 13); warp harness had minor 2.5u sub drift at rel=1955"),
    43: ("Trivial", 0, "stage1_pass in SR (0.0u end_dist, HMC S3 death-exit PU BLJ); warp harness sensitive to prior-room float"),
    65: ("Trivial", 0, "stage1_pass in SR (JRB S5); minor 1f star-grab timing"),
    67: ("Trivial", 0, "stage1_pass in SR (0.0u end_dist, Secret Aquarium); warp harness missed water entry vel (ed=2.04)"),
    73: ("Trivial", 0, "stage1_pass in SR (0.0u end_dist, TTM S6); warp harness hit TTM Upstairs cam-init artifact at rel=88"),
    82: ("Almost Trivial", 0, "stage1_pass in SR; sh=1/3, rng=True, gt=True in probe (mild SL Igloo/Bully phase)"),
    87: ("Almost Trivial", 0, "stage1_pass in SR; sh=2/3, rng=True, gt=True in probe (mild WDW Heave-Ho/elevator phase)"),
    90: ("Trivial", 0, "stage1_pass in SR (0.0u end_dist, WDW S6 PU BLJ); warp harness sensitive to prior-room float"),
    97: ("Trivial", 0, "stage1_pass in SR (0.0u end_dist, RR S1); warp harness hit Upstairs cam-init artifact at rel=88"),
}


def main():
    sr = json.load(open(SR_PATH))["per_visit_audit"]
    pr = {v["visit_idx"]: v for v in json.load(open(PROBE_PATH))["visits"]}

    rows = []
    a1_counts = {}
    a2_counts = {}
    cross = {}

    for s in sr:
        idx = s["visit_idx"]
        p = pr[idx]
        if idx in FORENSIC:
            a1, a2, note = FORENSIC[idx]
        else:
            a1 = p["axis1_stitching"]
            a2 = p["axis2_version_diff"]
            if a2 == 0:
                note = "Bit-exact Lockstep across 3/3 shifted RNG & GT"
            elif a2 == 1:
                note = f"Lockstep passes 3/3 shifted RNG & GT (dlgs={s['dialogs_in_visit']})"
            else:
                note = "Lockstep passes"

        a1_counts[a1] = a1_counts.get(a1, 0) + 1
        a2_counts[a2] = a2_counts.get(a2, 0) + 1
        cross[(a1, a2)] = cross.get((a1, a2), 0) + 1

        rows.append({
            "visit_idx": idx,
            "level": s["level"],
            "level_name": s["level_name"],
            "act": s["act"],
            "entry_frame": s["entry_frame"],
            "exit_frame": s["exit_frame"],
            "us_dur": s["us_duration"],
            "stars_before": s["stars_before"],
            "stars_after": s["stars_after"],
            "stars_collected": s["stars_collected"],
            "dialogs": s["dialogs_in_visit"],
            "rng_ticks": p["rng_ticks"],
            "ttc_speed": p["ttc_speed"],
            "axis1_stitching": a1,
            "axis2_version_diff": a2,
            "shifted_pass": p["shifted_pass_rate"],
            "match_all_pass": p["match_all_pass"],
            "match_rng_pass": p["match_rng_pass"],
            "match_gt_pass": p["match_gt_pass"],
            "note": note,
        })

    assert len(rows) == 109
    assert sum(len(r["stars_collected"]) for r in rows) == 120

    with open(OUT_JSON, "w") as fp:
        json.dump({
            "total_visits": 109,
            "total_stars": 120,
            "axis1_counts": a1_counts,
            "axis2_counts": {str(k): v for k, v in sorted(a2_counts.items())},
            "visits": rows,
        }, fp, indent=2)

    a1_order = ["Trivial", "Almost Trivial", "RNG Manip", "Extreme RNG Manip", "Needs Re-search", "Impossible"]
    a2_labels = {
        0: "0 (Identical)",
        1: "1 (Textbox/Dialog timing only)",
        2: "2 (Minor actor/physics/hitbox/camera diff)",
        3: "3 (Major JP-vs-US mechanic/physics diff)",
    }

    lines = []
    lines.append("# JP 120-Star Visit Matrix (`V000..V108` of `tasvideos-7310M-120star.m64`)")
    lines.append("")
    lines.append("Automated 2-axis diagnostic across **all 109 visits (120 stars + Bowser 3 Ending)** comparing US `7310M` against `baserom.jp.z64` under 4 controlled `jp_core.LockstepSession` conditions (`MATCH_ALL`, 3x `SHIFTED` RNG+GT, `MATCH_RNG`, `MATCH_GT`) plus frame-by-frame forensic inspection.")
    lines.append("")
    lines.append("- Raw probe data: `tools/tas120_explore/jp_visit_matrix_109.json`")
    lines.append("- Reconciled final JSON: `tools/tas120_explore/jp_visit_matrix_109_final.json`")
    lines.append("- Probe script: `tools/tas120_explore/audit_jp_divergence.py`")
    lines.append("")
    lines.append("## 1. 2-Axis Cross-Tab Summary (All 109 Visits)")
    lines.append("")
    lines.append("| Axis 1 \\ Axis 2 | `0` Identical | `1` Dialog/TS only | `2` Minor JP diff | `3` Major JP diff | **Total** | **Remaining `V014..V108`** |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for a1 in a1_order:
        c0 = cross.get((a1, 0), 0)
        c1 = cross.get((a1, 1), 0)
        c2 = cross.get((a1, 2), 0)
        c3 = cross.get((a1, 3), 0)
        tot = c0 + c1 + c2 + c3
        rem = sum(1 for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == a1)
        lines.append(f"| **{a1}** | {c0} | {c1} | {c2} | {c3} | **{tot}** | **{rem}** |")
    t0 = a2_counts.get(0, 0)
    t1 = a2_counts.get(1, 0)
    t2 = a2_counts.get(2, 0)
    t3 = a2_counts.get(3, 0)
    lines.append(f"| **Total** | **{t0}** | **{t1}** | **{t2}** | **{t3}** | **109** | **95** |")
    lines.append("")

    lines.append("## 2. Pass-1 Fast-Stitch Action Lists (`V014..V108` — 95 Remaining Visits)")
    lines.append("")
    triv_rem = [f"V{r['visit_idx']:03d} ({r['level_name']})" for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == "Trivial"]
    alm_rem = [f"V{r['visit_idx']:03d} ({r['level_name']})" for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == "Almost Trivial"]
    rng_rem = [r for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == "RNG Manip"]
    erng_rem = [r for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == "Extreme RNG Manip"]
    nrs_rem = [r for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == "Needs Re-search"]
    lines.append(f"### A. Blast Straight Through with Lockstep (`{len(triv_rem) + len(alm_rem)}` visits: `{len(triv_rem)} Trivial` + `{len(alm_rem)} Almost Trivial`)")
    lines.append(f"- **Trivial (`{len(triv_rem)}`)** — pure `LockstepSession` passes unconditionally (incl. **`V029 VCutM SBLJ`**, **`V037 Bowser 2`**, **`V063 JRB S2`**, **`V108 Bowser 3`**): {', '.join(triv_rem)}")
    lines.append(f"- **Almost Trivial (`{len(alm_rem)}`)** — pure `gGlobalTimer` cycle wait (NO RNG manip!) or `TIME_STOP_DIALOG` wait: {', '.join(alm_rem)}")
    lines.append("  - **LLL 5-pack (`V048, V049, V050, V051, V052`) + `V024 BBH`**: 100% pure `gGlobalTimer` phase (`gt=True, rng=False`) — just match hub wait frames!")
    lines.append("  - **`V040 CotMC`**: `d=0.00u` to Green Cap Switch `DIALOG_130`; JP holds `TIME_STOP_DIALOG` (`0x42`) ~4f longer blocking red coin #4. Holding neutral until `(sj.time_stop & 0x42) == 0` in `LockstepSession` (or 1f switch tweak) makes it pass.")
    lines.append("")

    lines.append(f"### B. Pure RNG Manip Visits (`{len(rng_rem)}` visits in `V014..V108`)")
    lines.append("Matching `gRandomSeed16` via hub/previous-stage dust particles, skids, jumps, or micro-waits makes `LockstepSession` replay the course verbatim:")
    for r in rng_rem:
        lines.append(f"- **V{r['visit_idx']:03d} {r['level_name']} A{r['act']}** `{r['stars_collected']}` (`A2={r['axis2_version_diff']}`, `rng_ticks={r['rng_ticks']}`): {r['note']}")
    lines.append("")

    lines.append(f"### C. Extreme RNG Manip Visits (`{len(erng_rem)}` visits in `V014..V108`)")
    lines.append("Need **both** `gRandomSeed16` + `gGlobalTimer` alignment, or `TTC_SPEED_RANDOM` (`ttc_speed=2`, 1,189 ticks):")
    for r in erng_rem:
        lines.append(f"- **V{r['visit_idx']:03d} {r['level_name']} A{r['act']}** `{r['stars_collected']}` (`A2={r['axis2_version_diff']}`, `rng_ticks={r['rng_ticks']}`): {r['note']}")
    lines.append("- **Pass 1 Speed Tip**: On `V101..V105 TTC`, enter on `STOPPED` (`ttc_speed=0`, hand at 12) or `SLOW` (`ttc_speed=1`) and use `atlas_search` for Pass 1 instead of fighting `TTC_SPEED_RANDOM` RNG manip!")
    lines.append("")

    lines.append(f"### D. True JP-vs-US Version Differences (`Axis 2 >= 2` — ONLY `{len(nrs_rem)}` Needs Re-search visits left in `V014..V108`, plus `2` Trivial Bowser fights!)")
    lines.append("Every genuine JP-vs-US mechanic difference falls into just **4 root-cause families**:")
    lines.append("")
    lines.append("1. **Family A — `mario_ready_to_speak()` +1f JP Auto-Dialog Entry (`ACT_READING_AUTOMATIC_DIALOG` `0x20001306`, `Axis 2 = 2`)**:")
    lines.append("   - **Root cause**: On US, `mario_ready_to_speak()` accepts landing/walking actions 1 frame earlier than JP (`#ifdef VERSION_US`), so JP takes 1 extra frame (`+18..73u`) before freezing into `0x20001306`.")
    lines.append("   - **Visits**: `V002`, `V003`, `V011` (already done), **`V018 BoB S1`** (already in `chain/v018.m64`), **`V019 BoB 100c+S2`**, **`V023 BBH S1`**, **`V059 SSL Eyerok`** (battletest PASS), **`V069 TTM Ukiki`** (battletest PASS), **`V077 THI 100c+S3`**, **`V080 THI Wiggler`** (battletest PASS). *(Also affects `V037 Bowser 2` & `V108 Bowser 3`, which STILL pass `Trivial`!)*")
    lines.append("   - **General Fix / Shortcut**: Releasing stick / braking 1 frame earlier (`u_trigger - 1`) before the NPC dialog trigger makes JP freeze at the exact US coordinate! For full re-search on `V019`/`V077`, add a `KoopaRace` facet/directive in `star120_jp.json`.")
    lines.append("2. **Family B — JP Wall-Bonk `fv = 0` & Steep Wall-Kick Bonk (`#ifdef VERSION_JP`, `Axis 2 = 3` — MAJOR PHYSICS DIFF)**:")
    lines.append("   - **Root cause**: On JP, wall contact in air (`ACT_RIDING_SHELL_JUMP`, `ACT_SLIDE_KICK`) zeroes `forwardVel -> 0.0` (US preserves `fv`), and steep high-speed wall-kicks bonk (`ACT_BACKWARD_AIR_KB`) instead of entering `ACT_AIR_HIT_WALL` (`0x8a7`).")
    lines.append("   - **Visits (ONLY 3 in the entire 120★ TAS!)**: **`V053 LLL 100c+S5`** (`rel=325`, shell jump wall touch `fv: 61.7->0`), **`V096 RR S4`** (`rel=206`, slide-kick wall touch `fv: 50.9->0`, `-12.4` double-jump `vy`), **`V107 BitS`** (`rel=540`, `fv=395` BLJ wall-kick bonks).")
    lines.append("   - **General Fix**: Steer 5–15u wider around the wall before `rel_diff`, or solve via Rust `atlas_search` (no US-only wall-slide conservation).")
    lines.append("3. **Family C — Castle Hub NPCs (`MIPS1`, `MIPS2`, `Toad2`, `Axis 2 = 2..3`)**:")
    lines.append("   - **Visits**: **`V038 Castle MIPS1+Toad1`** (`Axis 2 = 3`, `fv=-269` slide-grab misses MIPS by 1f; battletest PASS), **`V047 Castle MIPS2`** (`Axis 2 = 2`; battletest PASS), **`V074 Castle Toad2`** (`Axis 2 = 2`).")
    lines.append("4. **Family D — BBH Platform/Collision (`Axis 2 = 2`)**:")
    lines.append("   - **Visit**: **`V027 BBH 100c+S2`** (`rel=1461`, after 1,460 frames of `0.00u` sync, JP lands `0x4000470` at `(2868.5, 782.9, 2093.6)` where US stays airborne).")
    lines.append("")

    lines.append("## 3. Proposals for `@oss2-engine` & `jp_core.LockstepSession`")
    lines.append("")
    lines.append("1. **`jp_core.LockstepSession` (2 quick wins for `@jp120-pace`)**:")
    lines.append("   - **Post-dialog `TIME_STOP_DIALOG` (`0x42`) flush**: fixes **`V040 CotMC`** (`d=0.00u` through switch press).")
    lines.append("   - **1-frame `ACT_READING_AUTOMATIC_DIALOG` (`0x20001306`) brake lookahead**: when US is about to enter `0x20001306` on frame `u+1`, test neutral/opposite stick on JP frame `j` to eliminate the `+18..73u` JP overshoot across **Family A** (`V018`, `V019`, `V023`, `V059`, `V077`, `V080`)!")
    lines.append("   - **Carry-over state awareness**: remember `m->slideYaw` / `m->slideVelX/Z` and `sSelectionFlags` persist across level warps in SM64.")
    lines.append("2. **Rust `star120_jp.json` / `objectives` (for `@oss2-engine` Pass 1 & Pass 2)**:")
    lines.append("   - **`KoopaRace` facet/directive (`Course_BoB` `V019` + `Course_THI_Huge` `V077`)**: the ONLY missing course-mechanic facet among all 15 remaining `Needs Re-search` visits! Tracks `bhvKoopa` race phase (`waiting -> racing -> at_flag -> post_race_dialog -> star_spawned`) + `bhvKoopaRaceEndpoint` flag proximity.")
    lines.append("   - **Optional `KoopaShell` ride helper (`Course_LLL` `V053`)**: if `V053` needs full re-search around the JP shell wall-bonk (`rel=325`), a shell-mount/ride preference speeds up LLL 100c.")
    lines.append("   - *(All other `Needs Re-search` visits — `V018`, `V023`, `V027`, `V038`, `V047`, `V059`, `V069`, `V074`, `V080`, `V096`, `V107` — ALREADY have full facet/directive coverage in `star120_jp.json`!)*")
    lines.append("")

    lines.append("## 4. Full 109-Visit 2-Axis Table (`V000..V108`)")
    lines.append("")
    lines.append("| Visit | Level | Act | US Frames | Stars | Axis 1 (Stitching) | Axis 2 (JP Diff) | Shifted | RNG / GT | RNG Ticks | Notes / Root Cause |")
    lines.append("|---|---|---:|---:|---|---|---:|---|---|---:|---|")
    for r in rows:
        stars_s = ", ".join(r["stars_collected"]) if r["stars_collected"] else "*(none/key/setup)*"
        rg = f"R:{'Y' if r['match_rng_pass'] else ('N' if r['match_rng_pass'] is False else '-')} G:{'Y' if r['match_gt_pass'] else ('N' if r['match_gt_pass'] is False else '-')}"
        lines.append(
            f"| V{r['visit_idx']:03d} | {r['level_name']} | {r['act']} | {r['entry_frame']}..{r['exit_frame']} ({r['us_dur']}f) | {stars_s} | **{r['axis1_stitching']}** | `{r['axis2_version_diff']}` | {r['shifted_pass']} | {rg} | {r['rng_ticks']} | {r['note']} |"
        )
    lines.append("")

    with open(OUT_MD, "w") as fp:
        fp.write("\n".join(lines))

    print("Wrote:", OUT_JSON)
    print("Wrote:", OUT_MD)
    print("Axis 1:", a1_counts)
    print("Axis 2:", dict(sorted(a2_counts.items())))
    print("Remaining V014..V108 Axis 1:", {a1: sum(1 for r in rows if r["visit_idx"] >= 14 and r["axis1_stitching"] == a1) for a1 in a1_order})


if __name__ == "__main__":
    main()
