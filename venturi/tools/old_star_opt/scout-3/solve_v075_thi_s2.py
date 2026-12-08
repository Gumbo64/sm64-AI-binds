#!/usr/bin/env python3
"""Solve & Frame-0 JP WASM verify V075 THI:S2 (us_dur=521f, u=92660..93180, DEFERRED in chain/v075)
directly from exact chain/v074.m64 (130,895f, ALREADY on L13A2 Act Select!).
Tests:
  1. Act-Select wait w=0..20 (shifts Goomba phase/RNG cleanly -> <= +10f!)
  2. Surgical rel=100..115 micro-steer/jump over the Goomba (100% RNG-free variant for #211!)
Also audits 10-trial RNG & RNG+GT coverage."""
from __future__ import annotations

import ctypes
import json
import math
import os
import random
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def verify_v075_frame0(m64_path: str, seed_m64: str):
    _, sp = jp_core.load_m64(seed_m64)
    _, mp = jp_core.load_m64(m64_path)
    n_seed = len(sp)
    pref = sum(1 for i in range(min(n_seed, len(mp))) if (sp[i].button, sp[i].stick_x, sp[i].stick_y) == (mp[i].button, mp[i].stick_x, mp[i].stick_y))
    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    first_a1 = None
    exit_f = None
    for i, p in enumerate(mp):
        g.step_game(p)
        if i >= n_seed:
            if first_a1 is None and sj.level == 13 and sj.area == 1:
                first_a1 = i
            if first_a1 is not None and exit_f is None and sj.level == 6 and sj.area == 2:
                exit_f = i
    gsb = sj.base + jp_core.JP["gSaveBuffer"]
    thi = ctypes.c_uint8.from_address(gsb + 0x0C + 12).value
    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]
    dur = (exit_f - n_seed + 1) if exit_f is not None else None
    passed = (
        pref == n_seed
        and crc == 0x4EAA3D0E
        and cc == 0x004A
        and exit_f is not None
        and sj.stars == 78
        and (thi & 0x02) != 0
    )
    return {
        "passed": passed,
        "len": len(mp),
        "prefix_match": f"{pref}/{n_seed}",
        "first_a1": first_a1,
        "exit_f": exit_f,
        "visit_dur": dur,
        "delta_vs_us_521": (dur - 521) if dur is not None else None,
        "stars": sj.stars,
        "thi_mask": f"0x{thi:02x}",
        "exit_pos": [round(x, 1) for x in sj.pos],
        "exit_act": f"0x{sj.action:x}",
        "exit_rng": f"0x{sj.rng:04x}",
    }


def eval_coverage(gen_jp, full_pads, a1_idx):
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in full_pads[:a1_idx]:
        g.step_game(p)
    snap = jp_core.dump_mutable(gen_jp, g)
    tail = full_pads[a1_idx:]
    rp, rgp = 0, 0
    rr = random.Random(42)
    for _ in range(10):
        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 78: rp += 1
        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = sj.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 78: rgp += 1
    return f"{rp}/10", f"{rgp}/10"


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)

    gj = gen_jp.create_game()
    for p in sp: gj.step_game(p)
    snap_j = jp_core.dump_mutable(gen_jp, gj)

    gu = gen_us.create_game()
    for i in range(92660): gu.step_game(us_pads[i])
    snap_u = jp_core.dump_mutable(gen_us, gu)

    # Phase 1: Sweep Act-Select wait w=0..25 (with both pd=None and pd=(2.0,0.6,12.0))!
    best_hit = None
    for pd in (None, (2.0, 0.6, 12.0)):
        for w in range(0, 26):
            jp_core.restore_mutable(gen_jp, gj, snap_j)
            jp_core.restore_mutable(gen_us, gu, snap_u)
            out = list(sp)
            for _ in range(w):
                p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
            ls = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd)
            while ls.u_idx <= 93180 and (len(out) - len(sp)) < 600:
                ls.step_once()
                if ls.sj.level == 6 and ls.sj.area == 2:
                    break
            if ls.sj.level == 6 and ls.sj.area == 2 and ls.sj.stars == 78:
                dur = len(out) - len(sp)
                print(f"[PHASE1 HIT!] pd={pd} w={w}: dur={dur}f (delta={dur-521:+d}f) rng=0x{ls.sj.rng:04x}", flush=True)
                if best_hit is None or dur < best_hit[0]:
                    best_hit = (dur, out, pd, w)
                    if dur <= 525:
                        break
        if best_hit and best_hit[0] <= 525:
            break

    # Phase 2: Also test a tiny 1-2 frame jump/steer dodge around rel=95..112 (Goomba dodge!) for 0f/100% RNG-free!
    if best_hit is None or best_hit[0] > 522:
        print("=== Testing surgical Goomba dodge at rel=95..112 ===", flush=True)
        for dodge_sx in (-127, -80, 80, 127):
            for dodge_sy in (-80, 0, 80):
                for d_start in (100, 104, 107):
                    jp_core.restore_mutable(gen_jp, gj, snap_j)
                    jp_core.restore_mutable(gen_us, gu, snap_u)
                    out = list(sp)
                    ls = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(2.5, 0.8, 22.0))
                    while ls.u_idx <= 93180 and (len(out) - len(sp)) < 580:
                        rel = ls.u_idx - 92660
                        if d_start <= rel < d_start + 5:
                            # Override stick briefly to clear Huge Goomba, then PD-relock!
                            up = us_pads[ls.u_idx]
                            ls._step_us()
                            ls._step_jp(GamePad(up.button, dodge_sx, dodge_sy))
                        else:
                            ls.step_once()
                        if ls.sj.level == 6 and ls.sj.area == 2:
                            break
                    if ls.sj.level == 6 and ls.sj.area == 2 and ls.sj.stars == 78:
                        dur = len(out) - len(sp)
                        print(f"[PHASE2 DODGE HIT!] dsx={dodge_sx} dsy={dodge_sy} d_start={d_start}: dur={dur}f (delta={dur-521:+d}f) rng=0x{ls.sj.rng:04x}", flush=True)
                        if best_hit is None or dur < best_hit[0]:
                            best_hit = (dur, out, f"dodge({dodge_sx},{dodge_sy},{d_start})", 0)
                        out_d = f"{OUT_DIR}/v075_thi_s2_dodge_opt.m64"
                        sv87.save_jp_m64(out_d, hdr, out)
                        v_d = verify_v075_frame0(out_d, seed_m64)
                        cov = eval_coverage(gen_jp, out, v_d["first_a1"])
                        print(f"  DODGE VERIFY: {v_d} cov={cov}", flush=True)
                        break
                if best_hit and isinstance(best_hit[2], str):
                    break
            if best_hit and isinstance(best_hit[2], str):
                break

    if best_hit:
        dur, out, desc, w = best_hit
        out_path = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_path, hdr, out)
        v = verify_v075_frame0(out_path, seed_m64)
        cov = eval_coverage(gen_jp, out, v["first_a1"])
        print(f"[BEST V075] desc={desc} w={w} VERIFY={v} cov={cov}", flush=True)
    else:
        print("NO HIT YET on V075 — need deeper rel=110 inspection!")


if __name__ == "__main__":
    main()
