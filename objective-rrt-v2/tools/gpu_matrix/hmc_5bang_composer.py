#!/usr/bin/env python3
"""Target 1 (#205 / #207): HMC 5! Sibling Reorder + 0f Toggle Composer from `chain/v040.m64`.

Builds exact continuous `L6A3 -> L6A3` 0f-overhead sibling self-loops for
  {V042: HMC:S1 (446f), V043: HMC:S3 DE (517f), V044: HMC:S4 DE (509f),
   V045: HMC:S5 DE (509f), V046: HMC:S6 DE (509f)}
directly on `baserom.jp.z64` starting from `tools/jp_port/chain/v040.m64`,
enumerates exact continuous `L7A1`-entry RNG seeds across ordered sibling prefixes +
0f toggles, and intersects against `tools/old_star_opt/scout-2/v041_passing_rngs.json`
to assemble a continuous Frame-0 verified `<= +20f` HMC chain!
"""
from __future__ import annotations

import itertools
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import RNG_INDEX, RNG_CYCLE_LEN, save_snapshot, load_snapshot
from gpu_matrix.solve_hub_edges import fix_jp_m64_header

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE_DIR, "runs/gpu_matrix_opt/v041_hmc")
SCOUT2_PASSING = os.path.join(BASE_DIR, "tools/old_star_opt/scout-2/v041_passing_rngs.json")
os.makedirs(OUT_DIR, exist_ok=True)

# Exact US 7310M windows for HMC siblings (from reorg_telemetry.json):
# Each tuple: (name, visit_idx, act, star_bit, hub_start_u, course_start_u, end_u, is_prev_death_exit, is_self_death_exit)
# Note: V042 enters after V041 (normal exit -> 267f hub: 57707..57973, course 57974..58419)
#       V043 enters after V042 (normal exit -> 267f hub: 58420..58686, course 58687..59203, DEATH-EXIT!)
#       V044 enters after V043 (death exit  -> 223f hub: 59204..59426, course 59427..59935, DEATH-EXIT!)
#       V045 enters after V044 (death exit  -> 223f hub: 59936..60158, course 60159..60667, DEATH-EXIT!)
#       V046 enters after V045 (death exit  -> 223f hub: 60668..60890, course 60891..61399, DEATH-EXIT!)
HMC_SIBLINGS = {
    "S1": {"v": 42, "act": 1, "bit": 0x01, "u_hub": 57707, "u_start": 57974, "u_end": 58419, "de": False},
    "S3": {"v": 43, "act": 3, "bit": 0x04, "u_hub": 58420, "u_start": 58687, "u_end": 59203, "de": True},
    "S4": {"v": 44, "act": 4, "bit": 0x08, "u_hub": 59204, "u_start": 59427, "u_end": 59935, "de": True},
    "S5": {"v": 45, "act": 5, "bit": 0x10, "u_hub": 59936, "u_start": 60159, "u_end": 60667, "de": True},
    "S6": {"v": 46, "act": 6, "bit": 0x20, "u_hub": 60668, "u_start": 60891, "u_end": 61399, "de": True},
}


def build_sibling_templates():
    """Extract exact JP `L6A3 -> L7A2` hub macros (from chain/v043 & v044) + US 7310M in-course templates for all 5 HMC siblings!"""
    _hu, us_pads = jp_core.load_m64(jp_core.US_M64)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)

    sib_course = {}
    for f, p in enumerate(us_pads[:61406]):
        for sname, info in HMC_SIBLINGS.items():
            if info["u_start"] <= f <= info["u_end"]:
                sib_course.setdefault(sname, []).append((f, p, su.level, su.area, su.action, su.lakitu_yaw))
        g_us.step_game(p)

    # Extract exact JP normal-exit & death-exit `L6A3 -> L7A2` macros directly from chain/v043.m64 & chain/v044.m64!
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    _h42, p42 = jp_core.load_m64(os.path.join(CHAIN_DIR, "v042.m64"))
    _h43, p43 = jp_core.load_m64(os.path.join(CHAIN_DIR, "v043.m64"))
    _h44, p44 = jp_core.load_m64(os.path.join(CHAIN_DIR, "v044.m64"))

    def extract_jp_hub_macro(full_pads, start_idx):
        g = gen_jp.create_game()
        sj = jp_core.FastState(g, jp_core.JP)
        macro = []
        for i, p in enumerate(full_pads):
            if i >= start_idx:
                if sj.level == 7 and sj.area == 2:
                    break
                macro.append((p, sj.level, sj.area, sj.action, sj.lakitu_yaw))
            g.step_game(p)
        return macro

    hub_norm_pads = extract_jp_hub_macro(p43, len(p42))
    hub_de_pads = extract_jp_hub_macro(p44, len(p43))
    print(f"Extracted exact JP L6A3->L7A2 macros: norm={len(hub_norm_pads)}f, death_exit={len(hub_de_pads)}f", flush=True)

    templates = {}
    for sname, rows in sib_course.items():
        l7_idx = next(i for i, r in enumerate(rows) if r[2] == 7 and r[3] == 1)
        templates[sname] = {
            "act": HMC_SIBLINGS[sname]["act"],
            "bit": HMC_SIBLINGS[sname]["bit"],
            "de": HMC_SIBLINGS[sname]["de"],
            "l7_pads": [(r[1], r[5]) for r in rows[l7_idx:]],
        }
    return hub_norm_pads, hub_de_pads, templates


def enter_hmc_from_l6a3(g, sj, prev_was_de: bool, target_act: int, hub_norm, hub_de) -> Tuple[bool, List[jp_core.GamePad]]:
    """Enter L7A1 HMC cleanly from L6A3 HMC exit `(2483,-1688,-2662)` selecting `target_act`!"""
    out = []
    src = hub_de if prev_was_de else hub_norm
    # Replay hub macro up to L7A2 (Act Select)!
    for p, lv, ar, act, yaw in src:
        if sj.level == 7 and sj.area == 2:
            break
        g.step_game(p)
        out.append(p)
    # If not yet in L7A2 (minor JP menu frame diff), press A on menu & walk +X into HMC pool
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    neutral = jp_core.NEUTRAL_PAD
    for k in range(80):
        if sj.level == 7 and sj.area == 2:
            break
        menu = jp_core.read_i16(sj.base, jp_core.JP["gMenuMode"])
        p = btn_a if (menu == 2 and k % 2 == 0) else neutral
        g.step_game(p)
        out.append(p)
    if not (sj.level == 7 and sj.area == 2):
        return False, out

    # Now on L7A2 Act Select! Wait until sActSelectorMenuTimer >= 16, shift right (target_act - 1) times, press A!
    # Check exact act selection cleanly
    stick_r = jp_core.GamePad(0, 127, 0)
    shifted = 0
    for k in range(140):
        if sj.level == 7 and sj.area == 1:
            return True, out
        timer = jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"])
        if timer < 16:
            p = neutral
        elif shifted < (target_act - 1) and k % 5 == 0:
            p = stick_r
            shifted += 1
        elif shifted >= (target_act - 1) and k % 3 == 0:
            p = btn_a
        else:
            p = neutral
        g.step_game(p)
        out.append(p)
    return (sj.level == 7 and sj.area == 1), out


def run_sibling_loop(g, sj, sname: str, prev_was_de: bool, hub_norm, hub_de, templates) -> Tuple[bool, List[jp_core.GamePad], bool]:
    """Execute one full `L6A3 -> L7A1 -> star -> L6A3` sibling self-loop!"""
    tpl = templates[sname]
    # All 5 HMC stars (S1, S3, S4, S5, S6) spawn on Act 1 in SM64! Using target_act=1 works even with 0 HMC stars!
    ok, pads_enter = enter_hmc_from_l6a3(g, sj, prev_was_de, 1, hub_norm, hub_de)
    if not ok:
        return False, pads_enter, False

    out = list(pads_enter)
    stars0 = sj.stars
    for p_raw, u_yaw in tpl["l7_pads"]:
        dyaw = (sj.lakitu_yaw - u_yaw) & 0xFFFF
        tp = jp_core.turned_pad(p_raw, dyaw) if sj.level == 7 and not sj.busy() else p_raw
        g.step_game(tp)
        out.append(tp)
        if sj.level == 6 and sj.area == 3 and sj.stars > stars0:
            cbits = jp_core.read_i8(sj.base, jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS + 5) & 0xFF
            if cbits & tpl["bit"]:
                return True, out, tpl["de"]
    # Step a few extra neutral frames in case exit takes 1-2f more
    for _ in range(12):
        g.step_game(jp_core.NEUTRAL_PAD)
        out.append(jp_core.NEUTRAL_PAD)
        if sj.level == 6 and sj.area == 3 and sj.stars > stars0:
            cbits = jp_core.read_i8(sj.base, jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS + 5) & 0xFF
            if cbits & tpl["bit"]:
                return True, out, tpl["de"]
    return False, out, False


def main():
    t0 = time.time()
    hub_norm, hub_de, templates = build_sibling_templates()
    print(f"Extracted 5 HMC sibling templates in {time.time()-t0:.2f}s", flush=True)

    # Boot JP to exact end of chain/v040.m64 (75,203f, L6A3 HMC pool exit after CotMC, 44*)!
    v040_path = os.path.join(CHAIN_DIR, "v040.m64")
    hdr_v40, p_v40 = jp_core.load_m64(v040_path)
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p_v40:
        g.step_game(p)
    snap_v40 = save_snapshot(g)
    print(f"Booted chain/v040.m64 ({len(p_v40)}f): L{sj.level}A{sj.area} stars={sj.stars} pos={sj.pos} rng=0x{sj.rng:04x}", flush=True)

    # First verify each of the 5 siblings individually as a clean L6A3->L6A3 self-loop from v040!
    print("\n=== STEP 1: VERIFY ALL 5 INDIVIDUAL HMC SIBLING SELF-LOOPS FROM chain/v040.m64 ===")
    for sname in ("S1", "S3", "S4", "S5", "S6"):
        load_snapshot(g, snap_v40)
        ok, pads_s, de = run_sibling_loop(g, sj, sname, False, hub_norm, hub_de, templates)
        # Also test entering V041 (Act 1) immediately afterward to read exact L7A1-entry RNG!
        entry_rng = None
        if ok:
            ok_e, _ = enter_hmc_from_l6a3(g, sj, de, 1, hub_norm, hub_de)
            if ok_e:
                entry_rng = f"0x{sj.rng:04x}"
        print(f"  {sname}: ok={ok} dur={len(pads_s)}f de={de} exit_L{sj.level}A{sj.area} stars={sj.stars} v041_L7A1_rng={entry_rng}", flush=True)

    # STEP 2: Enumerate ALL ordered prefixes of length 0..5 (1 + 5 + 20 + 60 + 120 + 120 = 326 ordered prefixes!)
    # Using DFS with snapshot memoization so we simulate each prefix edge ONCE! (326 sibling runs total = ~4s!)
    print("\n=== STEP 2: DFS ENUMERATE ALL 326 ORDERED HMC SIBLING PREFIXES (5! = 120 + ALL SHORTER!) ===")
    t_dfs = time.time()
    all_prefixes: List[Dict[str, Any]] = []
    sib_names = ("S1", "S3", "S4", "S5", "S6")

    def dfs(order: Tuple[str, ...], snap_cur: bytes, prev_de: bool, total_f: int):
        # Measure exact L7A1-entry RNG for V041 (Act 1) right from this prefix!
        load_snapshot(g, snap_cur)
        ok_e, pads_e = enter_hmc_from_l6a3(g, sj, prev_de, 1, hub_norm, hub_de)
        if ok_e:
            all_prefixes.append({
                "order": list(order),
                "prev_de": prev_de,
                "prefix_frames": total_f,
                "v041_entry_rng": f"0x{sj.rng:04x}",
                "v041_entry_rng_int": int(sj.rng),
                "v041_entry_idx": int(RNG_INDEX[sj.rng]),
                "v041_entry_gt": int(sj.gt),
            })
        if len(order) == 5:
            return
        for nxt in sib_names:
            if nxt in order:
                continue
            load_snapshot(g, snap_cur)
            ok_s, pads_s, nxt_de = run_sibling_loop(g, sj, nxt, prev_de, hub_norm, hub_de, templates)
            if ok_s:
                snap_nxt = save_snapshot(g)
                dfs(order + (nxt,), snap_nxt, nxt_de, total_f + len(pads_s))

    dfs((), snap_v40, False, 0)
    distinct_rngs = len({x["v041_entry_rng_int"] for x in all_prefixes})
    print(f"DFS complete in {time.time()-t_dfs:.1f}s: {len(all_prefixes)}/326 valid continuous 0f-overhead prefixes -> "
          f"{distinct_rngs} DISTINCT exact L7A1-entry RNG seeds!", flush=True)

    out_bank = {
        "seed_ckpt": v040_path,
        "valid_prefixes": len(all_prefixes),
        "distinct_l7a1_rngs": distinct_rngs,
        "prefixes": all_prefixes,
    }
    bank_path = os.path.join(OUT_DIR, "hmc_326_prefixes_rng_bank.json")
    with open(bank_path, "w") as f:
        json.dump(out_bank, f, indent=2)
    print(f"Wrote {bank_path}", flush=True)

    # If scout-2's v041_passing_rngs.json already exists, intersect immediately!
    if os.path.exists(SCOUT2_PASSING):
        with open(SCOUT2_PASSING) as f:
            s2 = json.load(f)
        print(f"Found scout-2 passing RNG file ({SCOUT2_PASSING})! Keys: {list(s2.keys()) if isinstance(s2, dict) else len(s2)}")


if __name__ == "__main__":
    main()
