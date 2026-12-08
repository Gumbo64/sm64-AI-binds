#!/usr/bin/env python3
"""1T (nice -n 10) Independent Frame-0 Continuous JP WASM Verification & 20-Trial #211 RNG/RNG+GT Audit
for all 3 #244/#254 deliverables owned by scout-3:
  1. V079 THI:S5 (runs/old_star_opt/scout-3/v079_thi_s5_opt.m64)
  2. V104 TTC:S2 FAST=1 Rocket (runs/old_star_opt/scout-3/v104_ttc_s2_fast1_rocket_opt.m64)
  3. V105 TTC:S5 FAST=1 Rocket (runs/old_star_opt/scout-3/v105_ttc_s5_fast1_rocket_opt.m64)
Writes complete verified portfolio JSON to runs/old_star_opt/scout-3/portfolio_244.json.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/scout-3")

DELIVERABLES = [
    {
        "visit": "V079",
        "name": "THI:S5 (Wiggler's Red Coins)",
        "m64": os.path.join(OUT_ROOT, "v079_thi_s5_opt.m64"),
        "prefix_m64": os.path.join(BASE, "tools/jp_port/chain/v078.m64"),
        "course_level": 13,
        "course_idx": 12,
        "expect_stars": 80,
        "expect_mask": 0x19,
        "expect_add_bit": 0x10,
        "expect_exit": (6, 2),
        "us_dur": 862,
        "base_dur": None,  # DEFERRED in chain!
        "check_ttc_speed": False,
        "test_invariance": False,  # Already audited in #258 (3/20 RNG, 4/20 RNG+GT)
        "known_invariance": {"rng": "3/20", "rng_gt": "4/20"},
    },
    {
        "visit": "V104",
        "name": "TTC:S2 (The Pit and the Pendulums, FAST=1 Rocket)",
        "m64": os.path.join(OUT_ROOT, "v104_ttc_s2_fast1_rocket_opt.m64"),
        "prefix_m64": os.path.join(BASE, "tools/jp_port/chain/v100.m64"),
        "course_level": 14,
        "course_idx": 13,
        "expect_stars": 96,
        "expect_mask": 0x06,
        "expect_add_bit": 0x02,
        "expect_exit": (6, 2),
        "us_dur": 602,
        "base_dur": 3712,
        "check_ttc_speed": True,
        "test_invariance": True,
    },
    {
        "visit": "V105",
        "name": "TTC:S5 (Timed Jumps on Moving Bars, FAST=1 Rocket)",
        "m64": os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64"),
        "prefix_m64": os.path.join(BASE, "tools/jp_port/chain/v100.m64"),
        "course_level": 14,
        "course_idx": 13,
        "expect_stars": 96,
        "expect_mask": 0x14,
        "expect_add_bit": 0x10,
        "expect_exit": (6, 2),
        "us_dur": 631,
        "base_dur": 4407,
        "check_ttc_speed": True,
        "test_invariance": True,
    },
]

# 20 deterministic diverse RNG seeds and GT offsets for #211 invariance testing
RNG_SEEDS_20 = [
    0x0001, 0x0123, 0x1337, 0x2468, 0x3579,
    0x4242, 0x5555, 0x6789, 0x7FFF, 0x8000,
    0x9ABC, 0xAAAA, 0xBEEF, 0xCAFE, 0xDEAD,
    0xECEC, 0xF00D, 0xFEED, 0xFACE, 0xFFFF,
]
GT_OFFSETS_20 = [
    1, 2, 3, 5, 7, 11, 13, 17, 23, 29,
    37, 41, 53, 67, 89, 113, 151, 211, 307, 509,
]


def verify_one(jp_gen, spec):
    t0 = time.time()
    hdr, pads = jc.load_m64(spec["m64"])
    _, pref_pads = jc.load_m64(spec["prefix_m64"])
    pref_len = len(pref_pads)
    crc1 = struct.unpack("<I", hdr[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr[0xE8:0xEA])[0]
    prefix_exact = (pads[:pref_len] == pref_pads)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + spec["course_idx"]
    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    spd_addr = jc.JP["gTTCSpeedSetting"]

    entry_f = None
    star_f = None
    exit_f = None
    cs_before = None
    cs_after = None
    ttc_speed_entry = None
    snap_entry = None
    max_y = -9999.0
    max_vy = -9999.0

    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= pref_len:
            if entry_f is None and s.level == spec["course_level"] and s.area == 1:
                entry_f = i + 1
                cs_before = ctypes.c_uint8.from_address(s.base + cs_addr).value
                if spec["check_ttc_speed"]:
                    ttc_speed_entry = ctypes.c_int16.from_address(s.base + spd_addr).value
                if spec["test_invariance"]:
                    snap_entry = jc.dump_mutable(jp_gen, g)
            if entry_f is not None and s.level == spec["course_level"]:
                if s.pos[1] > max_y:
                    max_y = float(s.pos[1])
                if s.vel[1] > max_vy:
                    max_vy = float(s.vel[1])
            if star_f is None and s.stars >= spec["expect_stars"]:
                star_f = i + 1
                cs_after = ctypes.c_uint8.from_address(s.base + cs_addr).value
            if star_f is not None and exit_f is None and (s.level, s.area) == spec["expect_exit"]:
                exit_f = i + 1

    end_level, end_area = s.level, s.area
    end_stars = s.stars
    end_mask = ctypes.c_uint8.from_address(s.base + cs_addr).value
    end_act = s.action
    end_pos = [round(float(x), 1) for x in s.pos]
    end_rng = ctypes.c_uint16.from_address(s.base + rng_addr).value

    visit_dur = len(pads) - pref_len
    exit_dur = (exit_f - pref_len) if exit_f is not None else None
    course_dur = (exit_f - entry_f) if (exit_f is not None and entry_f is not None) else None

    # 20-trial RNG-only and 20-trial RNG+GT invariance audit from L14A1 entry!
    inv = {}
    if spec["test_invariance"] and snap_entry is not None:
        g2 = jp_gen.create_game()
        s2 = jc.FastState(g2, jc.JP)
        tail = pads[entry_f:]
        rng_ok = 0
        for sd in RNG_SEEDS_20:
            jc.restore_mutable(jp_gen, g2, snap_entry)
            s2.refresh_base()
            ctypes.c_uint16.from_address(s2.base + rng_addr).value = sd
            for p in tail:
                g2.step_game(p)
            m_end = ctypes.c_uint8.from_address(s2.base + cs_addr).value
            if (s2.level, s2.area) == spec["expect_exit"] and s2.stars == spec["expect_stars"] and m_end == spec["expect_mask"]:
                rng_ok += 1

        rng_gt_ok = 0
        for sd, dgt in zip(RNG_SEEDS_20, GT_OFFSETS_20):
            jc.restore_mutable(jp_gen, g2, snap_entry)
            s2.refresh_base()
            ctypes.c_uint16.from_address(s2.base + rng_addr).value = sd
            gt0 = ctypes.c_uint32.from_address(s2.base + gt_addr).value
            ctypes.c_uint32.from_address(s2.base + gt_addr).value = (gt0 + dgt) & 0xFFFFFFFF
            for p in tail:
                g2.step_game(p)
            m_end = ctypes.c_uint8.from_address(s2.base + cs_addr).value
            if (s2.level, s2.area) == spec["expect_exit"] and s2.stars == spec["expect_stars"] and m_end == spec["expect_mask"]:
                rng_gt_ok += 1

        inv = {"rng": f"{rng_ok}/20", "rng_gt": f"{rng_gt_ok}/20", "rng_pass": rng_ok, "rng_gt_pass": rng_gt_ok}
    else:
        inv = spec.get("known_invariance", {})

    ok = (
        len(hdr) == 0x400
        and crc1 == 0x4EAA3D0E
        and cc == 0x004A
        and prefix_exact
        and (end_level, end_area) == spec["expect_exit"]
        and end_stars == spec["expect_stars"]
        and end_mask == spec["expect_mask"]
        and (not spec["check_ttc_speed"] or ttc_speed_entry == 1)
    )

    rec = {
        "visit": spec["visit"],
        "name": spec["name"],
        "m64": os.path.relpath(spec["m64"], BASE),
        "prefix_m64": os.path.relpath(spec["prefix_m64"], BASE),
        "prefix_frames": pref_len,
        "prefix_exact": prefix_exact,
        "header_bytes": len(hdr),
        "crc1": f"0x{crc1:08x}",
        "country_code": f"0x{cc:04x}",
        "len_frames": len(pads),
        "visit_dur": visit_dur,
        "exit_dur": exit_dur,
        "course_dur": course_dur,
        "us_dur": spec["us_dur"],
        "delta_vs_us": visit_dur - spec["us_dur"],
        "base_dur": spec["base_dur"],
        "saved_vs_base": (spec["base_dur"] - visit_dur) if spec["base_dur"] is not None else None,
        "entry_f": entry_f,
        "star_f": star_f,
        "exit_f": exit_f,
        "ttc_speed": ttc_speed_entry,
        "max_vy": round(max_vy, 2),
        "peak_y": round(max_y, 1),
        "end_zone": f"L{end_level}A{end_area}",
        "end_stars": end_stars,
        "course_mask_before": f"0x{cs_before:02x}" if cs_before is not None else None,
        "course_mask_after": f"0x{end_mask:02x}",
        "exit_act": f"0x{end_act:08x}",
        "exit_pos": end_pos,
        "exit_rng": f"0x{end_rng:04x}",
        "invariance_211": inv,
        "verified_frame0_pass": ok,
        "verify_sec": round(time.time() - t0, 1),
    }

    print(
        f"[{spec['visit']}] PASS={ok} len={len(pads)} visit={visit_dur}f (exit_dur={exit_dur}f, course={course_dur}f, US={spec['us_dur']}f, delta={visit_dur-spec['us_dur']:+d}f, saved={rec['saved_vs_base']}) "
        f"| pref={pref_len}/{pref_len}({prefix_exact}) crc={rec['crc1']} cc={rec['country_code']} "
        f"| spd={ttc_speed_entry} max_vy=+{rec['max_vy']} peak_y={rec['peak_y']} "
        f"| end={rec['end_zone']} {end_stars}* mask={rec['course_mask_before']}->{rec['course_mask_after']} act={rec['exit_act']} pos={end_pos} rng={rec['exit_rng']} "
        f"| #211={inv}",
        flush=True,
    )
    return rec


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    results = [verify_one(jp_gen, d) for d in DELIVERABLES]
    out_json = os.path.join(OUT_ROOT, "portfolio_244.json")
    with open(out_json, "w") as f:
        json.dump(
            {
                "agent": "scout-3",
                "assignment": "#244 / #254",
                "all_pass": all(r["verified_frame0_pass"] for r in results),
                "deliverables": results,
            },
            f,
            indent=2,
        )
    print(f"\nWrote verified portfolio -> {out_json} (all_pass={all(r['verified_frame0_pass'] for r in results)})", flush=True)


if __name__ == "__main__":
    main()
