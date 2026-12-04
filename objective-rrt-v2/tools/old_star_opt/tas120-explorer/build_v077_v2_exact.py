#!/usr/bin/env python3
"""Build & live-verify v077_exact_rng_package_v2.json on baserom.jp.z64:
  - Course: 2,697f (-607f vs #348 3,304f; -3,063f vs #298 5,760f; +431f vs US 2,266f)
  - Full live JP WASM verification (ZERO RAM edits during replay!):
      1. 64/64 ALL-GT (0..3f zero-RNG L13A2 Act-Select wait)
      2. 8/8 pre-S3 cs_thi star masks (0x03..0x3b -> |= 0x44, bit-identical exit_rng)
      3. All 33/33 All-4-Mod-4 L6A2 micro-dial slots end-to-end from L6A2 -> L13A2(0x8a22) -> L6A2!
  - Keeps #348's v077_exact_rng_package.json 100% intact.
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def make_l13a2_as_pads(gt_wait: int):
    return [(0, 0, 0)] * (26 + int(gt_wait)) + [(0x8000, 0, 0)] + [(0, 0, 0)] * 16


def main():
    t0 = time.time()
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    v1_pkg = json.load(open(os.path.join(out_dir, "v077_exact_rng_package.json")))
    best_v2 = json.load(open(os.path.join(out_dir, "_v077_v2_course_best.json")))
    course_pads = [tuple(p) for p in best_v2["course_pads"]]
    as0 = make_l13a2_as_pads(0)
    assert course_pads[:43] == as0, f"course_pads[:43] mismatch vs make_l13a2_as_pads(0)!"
    l13a1_pads = course_pads[43:]
    print(f"Loaded _v077_v2_course_best.json: course={len(course_pads)}f (as=43f + l13a1={len(l13a1_pads)}f), ref_exit={best_v2['exit_rng']}", flush=True)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    sn_l6a2 = jc.dump_mutable(jp_gen, g)
    l6_pos = list(s.pos)
    l6_act = s.action
    l6_gt0 = s.gt
    print(f"L6A2 anchor: pos={l6_pos} act=0x{l6_act:x} gt={l6_gt0} rng=0x{s.rng:04x} st={s.stars}", flush=True)

    # First check base slot (ticks=0 or base_us_329f) to get exact L13A2 state & check 64/64 GT!
    base_slot = min(v1_pkg["micro_dial_slots"], key=lambda x: (x["extra_frames"], x["ticks"]))
    base_hub = [tuple(p) for p in base_slot["hub_pads"]]
    base_req_rng = int(base_slot["req_l6a2_rng"], 16)
    print(f"Base slot: tag={base_slot['tag']} hub_dur={len(base_hub)}f req_l6=0x{base_req_rng:04x}", flush=True)

    # Step base_hub from L6A2 with req_l6a2_rng set ONCE before replay (ZERO RAM edits during replay!)
    def run_from_l6a2(hub_pads, req_rng, gt_delta=0, cs_thi_override=None, target_mod=1, override_gw=None):
        jc.restore_mutable(jp_gen, g, sn_l6a2); s.refresh_base()
        ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = req_rng & 0xFFFF
        if gt_delta:
            ctypes.c_uint32.from_address(s.base + jc.JP["gGlobalTimer"]).value = (l6_gt0 + gt_delta) & 0xFFFFFFFF
        if cs_thi_override is not None:
            ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value = cs_thi_override
        st0 = s.stars
        cs0 = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
        for b, sx, sy in hub_pads:
            g.step_game(GamePad(b, sx, sy))
        l13a2_rng = s.rng
        l13a2_gt = s.gt
        gw = override_gw if override_gw is not None else ((target_mod - (l13a2_gt + 44)) % 4)
        for b, sx, sy in make_l13a2_as_pads(gw):
            g.step_game(GamePad(b, sx, sy))
        for idx_c, (b, sx, sy) in enumerate(l13a1_pads):
            g.step_game(GamePad(b, sx, sy))
            if idx_c == 0:
                l13a1_rng = s.rng
                l13a1_gt = s.gt
        cs_end = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
        exp_st = st0 + 2 + (bin(cs0).count("1") - 2)
        ok = (
            l13a2_rng == 0x8A22
            and l13a1_rng == 0xAE79
            and s.stars == exp_st
            and cs_end == (cs0 | 0x44)
            and s.level == 6
            and s.area == 2
            and s.action == 0x192D
            and not s.in_save_menu()
        )
        return ok, {
            "l13a2_rng": l13a2_rng,
            "l13a1_rng": l13a1_rng,
            "l13a1_gt_mod4": l13a1_gt % 4,
            "gw": gw,
            "st": s.stars,
            "cs_end": cs_end,
            "lvl": s.level,
            "area": s.area,
            "act": s.action,
            "pos": list(s.pos),
            "exit_rng": s.rng,
            "in_save": s.in_save_menu(),
        }

    # Check which target_mod (0..3) works on dg=0..3!
    ok0, info0 = run_from_l6a2(base_hub, base_req_rng, gt_delta=0, target_mod=1)
    print(f"Base sanity (mod=1): ok={ok0} info={info0}", flush=True)
    assert ok0, f"Base sanity failed! {info0}"
    ref_exit_rng = info0["exit_rng"]

    # Check all 4 mod4 residues on dg=0 to see whether it is mod4-strict or unconditional!
    mod_ok = []
    for m in range(4):
        ok_m, inf_m = run_from_l6a2(base_hub, base_req_rng, gt_delta=0, override_gw=m)
        mod_ok.append((m, inf_m["l13a1_gt_mod4"], ok_m, f"0x{inf_m['exit_rng']:04x}"))
    print(f"gw=0..3 probe on dg=0: {mod_ok}", flush=True)

    # 1. FULL 64/64 ALL-GT AUDIT!
    gt_pass = 0
    gt_rngs = set()
    gt_fails = []
    for dg in range(64):
        ok_g, inf_g = run_from_l6a2(base_hub, base_req_rng, gt_delta=dg, target_mod=1)
        if ok_g and inf_g["exit_rng"] == ref_exit_rng:
            gt_pass += 1
            gt_rngs.add(inf_g["exit_rng"])
        else:
            gt_fails.append((dg, ok_g, inf_g["st"], f"0x{inf_g['exit_rng']:04x}", inf_g["lvl"], f"0x{inf_g['act']:x}"))
    print(f"64/64 ALL-GT audit: {gt_pass}/64 PASS (exit_rngs={[f'0x{r:04x}' for r in gt_rngs]}) fails={gt_fails[:5]}", flush=True)

    # 2. FULL 8/8 pre-S3 cs_thi MASK AUDIT!
    pre_masks = [0x03, 0x0B, 0x13, 0x1B, 0x23, 0x2B, 0x33, 0x3B]
    mask_pass = 0
    for m in pre_masks:
        ok_m, inf_m = run_from_l6a2(base_hub, base_req_rng, gt_delta=0, cs_thi_override=m, target_mod=1)
        if ok_m and inf_m["exit_rng"] == ref_exit_rng and inf_m["cs_end"] == (m | 0x44):
            mask_pass += 1
        else:
            print(f"  MASK FAIL 0x{m:02x}: ok={ok_m} info={inf_m}", flush=True)
    print(f"8/8 pre-S3 cs_thi mask audit: {mask_pass}/8 PASS (bit-identical exit=0x{ref_exit_rng:04x})", flush=True)

    # 3. LIVE-VERIFY ALL 33/33 All-4-Mod-4 L6A2 MICRO-DIAL SLOTS!
    verified_slots = []
    for s_v1 in v1_pkg["micro_dial_slots"]:
        req_r = int(s_v1["req_l6a2_rng"], 16)
        hp = [tuple(p) for p in s_v1["hub_pads"]]
        ok_s, inf_s = run_from_l6a2(hp, req_r, gt_delta=0, target_mod=1)
        if ok_s and inf_s["exit_rng"] == ref_exit_rng:
            base_tot = len(hp) + len(course_pads)
            verified_slots.append({
                "req_l6a2_rng": s_v1["req_l6a2_rng"],
                "ticks": int(s_v1["ticks"]),
                "ticks_mod4": int(s_v1["ticks_mod4"]),
                "hub_dur": len(hp),
                "extra_frames": int(s_v1["extra_frames"]),
                "base_total_dur": base_tot,
                "base_delta_vs_us": base_tot - 2595,
                "tag": s_v1["tag"],
                "hub_pads": s_v1["hub_pads"],
            })
        else:
            print(f"  SLOT FAIL {s_v1['req_l6a2_rng']} ({s_v1['tag']}): ok={ok_s} info={inf_s}", flush=True)
    by_m = {m: sum(1 for x in verified_slots if x["ticks_mod4"] == m) for m in range(4)}
    print(f"All-4-Mod-4 L6A2 micro-dial slots: {len(verified_slots)}/{len(v1_pkg['micro_dial_slots'])} PASS (by mod4: {by_m})", flush=True)

    assert gt_pass == 64, f"GT audit failed: {gt_pass}/64"
    assert mask_pass == 8, f"Mask audit failed: {mask_pass}/8"
    assert len(verified_slots) == len(v1_pkg["micro_dial_slots"]), "Not all slots verified!"

    v2_pkg = {
        "visit": "V077 THI:100c+S3 (v2 fast BLJ1+o123+o114+BLJ2)",
        "version": 2,
        "rom": "baserom.jp.z64",
        "us_dur": 2595,
        "us_hub_dur": 329,
        "us_course_dur": 2266,
        "pass1_ref_course_dur": 5760,
        "v1_ref_course_dur": int(v1_pkg["jp_course_dur"]),
        "jp_base_hub_dur": 329,
        "jp_as_base_dur": 43,
        "jp_l13a1_dur": len(l13a1_pads),
        "jp_course_dur": len(course_pads),
        "jp_base_dur": 329 + len(course_pads),
        "jp_base_delta_vs_us": (329 + len(course_pads)) - 2595,
        "course_savings_vs_v1_348": len(course_pads) - int(v1_pkg["jp_course_dur"]),
        "course_savings_vs_298": len(course_pads) - 5760,
        "target_l13a2_rng": "0x8a22",
        "target_l13a1_rng": "0xae79",
        "target_l13a1_gt_mod4": 1,
        "gt_invariance": "64/64 ALL-GT (0..3f zero-RNG L13A2 Act-Select wait: gt_wait=(1-(l13a2_gt+44))%4)",
        "thi_mask_invariance": "8/8 pre-S3 cs_thi masks (0x03,0x0b,0x13,0x1b,0x23,0x2b,0x33,0x3b -> |= 0x44)",
        "l6a2_entry_anchor": v1_pkg["l6a2_entry_anchor"],
        "exit_l6a2_rng": f"0x{ref_exit_rng:04x}",
        "exit_l6a2_act": "0x192d",
        "exit_l6a2_pos": [round(x, 2) for x in info0["pos"]],
        "l13a1_pads": [list(p) for p in l13a1_pads],
        "micro_dial_slots": verified_slots,
    }
    v2_path = os.path.join(out_dir, "v077_exact_rng_package_v2.json")
    with open(v2_path, "w") as fp:
        json.dump(v2_pkg, fp)
    print(
        f"\n>>> SHIPPED & LIVE-VERIFIED {v2_path} ({time.time()-t0:.1f}s)!!\n"
        f"    course={v2_pkg['jp_course_dur']}f ({v2_pkg['course_savings_vs_v1_348']:+d}f vs #348 {v2_pkg['v1_ref_course_dur']}f, "
        f"{v2_pkg['course_savings_vs_298']:+d}f vs #298 5760f, {v2_pkg['jp_course_dur']-2266:+d}f vs US 2266f)\n"
        f"    base={v2_pkg['jp_base_dur']}f ({v2_pkg['jp_base_delta_vs_us']:+d}f vs US 2595f), exit_rng={v2_pkg['exit_l6a2_rng']} ({v2_pkg['exit_l6a2_act']})\n"
        f"    64/64 ALL-GT PASS | 8/8 cs_thi masks PASS | {len(verified_slots)}/33 All-4-Mod-4 L6A2 slots PASS <<<",
        flush=True,
    )


if __name__ == "__main__":
    main()
