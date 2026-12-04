#!/usr/bin/env python3
"""Solve & Frame-0 JP WASM verify V087 WDW:S3 (us_dur=919f, u=106258..107176) to EXACT +0f!
Emits:
  1. `runs/old_star_opt/scout-3/v087_wdw_s3_from_v088_opt.m64` (exact chain/v088 prefix + low-water WDW entry + Act 1 +0f!)
  2. `runs/old_star_opt/scout-3/v087_wdw_s3_from_v086_opt.m64` (direct drop-in replacement for deferred chain/v087 from chain/v086!)
Also runs 10-trial random (rng, gt) perturbation coverage audit for #211."""
from __future__ import annotations

import ctypes
import json
import math
import os
import random
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds.Sm64Game import GamePad

US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
CHAIN = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain"
OUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/old_star_opt/scout-3"
os.makedirs(OUT_DIR, exist_ok=True)


def steer(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def save_jp_m64(path: str, template_hdr: bytes, pads):
    hdr = bytearray(template_hdr[:0x400])
    body = bytearray()
    for p in pads:
        body += struct.pack(">Hbb", p.button & 0xFFFF, int(p.stick_x), int(p.stick_y))
    struct.pack_into("<I", hdr, 0x18, len(pads))
    struct.pack_into("<I", hdr, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", hdr, 0xE8, 0x004A)
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(body)


def verify_v087_frame0(m64_path: str, seed_m64: str, expected_stars: int, expected_wdw_bit: int = 0x04):
    _, sp = jp_core.load_m64(seed_m64)
    _, mp = jp_core.load_m64(m64_path)
    n_seed = len(sp)
    pref = sum(1 for i in range(min(n_seed, len(mp))) if (sp[i].button, sp[i].stick_x, sp[i].stick_y) == (mp[i].button, mp[i].stick_x, mp[i].stick_y))
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    first_a2 = None
    first_a1 = None
    exit_f = None
    for i, p in enumerate(mp):
        g.step_game(p)
        if i >= n_seed:
            if first_a2 is None and sj.level == 11 and sj.area == 2:
                first_a2 = i
            if first_a1 is None and sj.level == 11 and sj.area == 1:
                first_a1 = i
            if first_a1 is not None and exit_f is None and sj.level == 6 and sj.area == 2:
                exit_f = i
    gsb = sj.base + jp_core.JP["gSaveBuffer"]
    wdw = ctypes.c_uint8.from_address(gsb + 0x0C + 10).value
    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]
    visit_dur = (exit_f - first_a2 + 1) if (first_a2 is not None and exit_f is not None) else None
    ic_dur = (exit_f - first_a1 + 1) if (first_a1 is not None and exit_f is not None) else None
    passed = (
        pref == n_seed
        and crc == 0x4EAA3D0E
        and cc == 0x004A
        and exit_f is not None
        and sj.stars == expected_stars
        and (wdw & expected_wdw_bit) != 0
    )
    return {
        "passed": passed,
        "len": len(mp),
        "prefix_match": f"{pref}/{n_seed}",
        "first_a2": first_a2,
        "first_a1": first_a1,
        "exit_f": exit_f,
        "visit_dur": visit_dur,
        "delta_vs_us_919": (visit_dur - 919) if visit_dur is not None else None,
        "in_course_dur": ic_dur,
        "delta_ic_vs_876": (ic_dur - 876) if ic_dur is not None else None,
        "stars": sj.stars,
        "wdw_mask": f"0x{wdw:02x}",
        "exit_pos": [round(x, 1) for x in sj.pos],
        "exit_act": f"0x{sj.action:x}",
        "exit_rng": f"0x{sj.rng:04x}",
    }


def solve_from_seed(gen_us, gen_jp, us_pads, seed_m64, wps_to_wdw, need_left_for_act1: bool, out_m64: str, expected_stars: int):
    hdr, sp = jp_core.load_m64(seed_m64)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in sp:
        g.step_game(p)
    out = list(sp)
    wi = 0
    hit_a2_len = None
    for t in range(800):
        if sj.level == 11 and sj.area == 2:
            hit_a2_len = len(out)
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            while wi < len(wps_to_wdw) - 1 and math.hypot(sj.pos[0] - wps_to_wdw[wi][0], sj.pos[2] - wps_to_wdw[wi][1]) <= wps_to_wdw[wi][2]:
                wi += 1
            tx, tz, _, m = wps_to_wdw[wi]
            btn = 0
            if m == "low_wdw":
                # Tiny 2-frame low hop right at painting so water level is LOW (y=1203..1260)!
                if sj.pos[2] < 120.0 and t % 18 in (0, 1):
                    btn = 0x8000
            elif m == "walk":
                if t % 35 == 10: btn = 0x2000
                elif t % 35 == 11: btn = 0xA000
            p = steer(sj, tx, tz, btn=btn, mag=80.0)
        g.step_game(p); out.append(p)
    if hit_a2_len is None:
        print(f"FAILED to reach L11A2 from {seed_m64}: pos={sj.pos}")
        return None

    # On L11A2 Act Select: select Act 1 cleanly!
    for t in range(80):
        if sj.level == 11 and sj.area == 1:
            break
        if need_left_for_act1 and t in (6, 7, 8):
            p = GamePad(0, -127, 0)
        elif t >= (10 if need_left_for_act1 else 0) and t % 2 == 0:
            p = GamePad(0x8000, 0, 0)
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p); out.append(p)
    print(f"  Entered L11A1 act={sj.act} (a2->a1={len(out)-hit_a2_len}f), rng=0x{sj.rng:04x}, gt={sj.gt}", flush=True)

    # Snapshot right at L11A1 entry to test exact +0f Lockstep AND 10-trial random (rng, gt) coverage!
    entry_snap = jp_core.dump_mutable(gen_jp, g)
    entry_out_len = len(out)

    # Sync Lockstep directly with US u=106301..107176!
    gu = gen_us.create_game()
    for i in range(106301):
        gu.step_game(us_pads[i])
    ls = jp_core.LockstepSession(gu, 106301, g, us_pads, jp_pads_out=out, jp_gen=gen_jp)
    while ls.u_idx <= 107176 and (len(out) - entry_out_len) < 950:
        ls.step_once()
        if ls.sj.level == 6 and ls.sj.area == 2:
            break
    save_jp_m64(out_m64, hdr, out)
    res = verify_v087_frame0(out_m64, seed_m64, expected_stars)
    print(f"  [VERIFY {os.path.basename(out_m64)}] {json.dumps(res)}", flush=True)

    # 10-trial RNG & RNG+GT open-loop coverage test (replaying the exact fixed course tail!)
    course_tail = out[entry_out_len:]
    rng_pass, rng_gt_pass = 0, 0
    rng_gen = random.Random(42)
    for trial in range(10):
        # RNG-only perturbation
        jp_core.restore_mutable(gen_jp, g, entry_snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_gen.randrange(65536)
        s0 = sj.stars
        for p in course_tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == s0 + 1:
            rng_pass += 1
        # RNG + GT perturbation
        jp_core.restore_mutable(gen_jp, g, entry_snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_gen.randrange(65536)
        gt_addr = sj.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(gt_addr).value = (ctypes.c_uint32.from_address(gt_addr).value + rng_gen.randint(1, 63)) & 0xFFFFFFFF
        s0 = sj.stars
        for p in course_tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == s0 + 1:
            rng_gt_pass += 1
    res["rng_coverage_10"] = f"{rng_pass}/10"
    res["rng_gt_coverage_10"] = f"{rng_gt_pass}/10"
    print(f"  [COVERAGE] rng={rng_pass}/10 rng+gt={rng_gt_pass}/10", flush=True)
    return res


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)

    # 1. From chain/v088.m64 (right in front of WDW painting, 86* -> 87*, wdw 0x01 -> 0x05)
    print("=== V087 WDW:S3 from chain/v088.m64 ===", flush=True)
    solve_from_seed(
        gen_us, gen_jp, us_pads,
        f"{CHAIN}/v088.m64",
        [(-656.0, -250.0, 120.0, "low_wdw")],
        need_left_for_act1=True,
        out_m64=f"{OUT_DIR}/v087_wdw_s3_from_v088_opt.m64",
        expected_stars=87,
    )

    # 2. Direct drop-in for deferred chain/v087 from chain/v086.m64 (SL -> low-water WDW Act 1, 85* -> 86*, wdw 0x00 -> 0x04)
    print("=== V087 WDW:S3 from chain/v086.m64 (direct drop-in for deferred v087!) ===", flush=True)
    solve_from_seed(
        gen_us, gen_jp, us_pads,
        f"{CHAIN}/v086.m64",
        [
            (2700.0, 1200.0, 220.0, "walk"),
            (1950.0, 1828.0, 120.0, "door"),
            (1300.0, 1828.0, 160.0, "door"),
            (600.0, 1100.0, 200.0, "door"),
            (-656.0, 500.0, 160.0, "door"),
            (-656.0, -250.0, 120.0, "low_wdw"),
        ],
        need_left_for_act1=False,
        out_m64=f"{OUT_DIR}/v087_wdw_s3_opt.m64",
        expected_stars=86,
    )


if __name__ == "__main__":
    main()
