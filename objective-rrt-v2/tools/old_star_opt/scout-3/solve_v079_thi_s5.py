#!/usr/bin/env python3
"""Bonus solve & Frame-0 JP WASM verify V079 THI:S5 (us_dur=862f, u=98134..98995, thi_bit=0x10)
from exact chain/v078.m64 (132,742f, 79★, thi_mask=0x09 -> 80★, thi_mask=0x19) so BOTH V079 and V080
are delivered under runs/old_star_opt/scout-3/!"""
from __future__ import annotations

import ctypes
import math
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


def verify_v079_frame0(m64_path: str, seed_m64: str):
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
            if first_a2 is None and sj.level == 13 and sj.area == 2:
                first_a2 = i
            if first_a2 is not None and first_a1 is None and sj.level == 13 and sj.area == 1:
                first_a1 = i
            if first_a1 is not None and exit_f is None and sj.level == 6 and sj.area == 2:
                exit_f = i
    gsb = sj.base + jp_core.JP["gSaveBuffer"]
    thi = ctypes.c_uint8.from_address(gsb + 0x0C + 12).value
    raw = open(m64_path, "rb").read(0x100)
    crc = struct.unpack_from("<I", raw, 0xE4)[0]
    cc = struct.unpack_from("<H", raw, 0xE8)[0]
    visit_dur = (exit_f - first_a2 + 1) if (first_a2 is not None and exit_f is not None) else None
    passed = (
        pref == n_seed
        and crc == 0x4EAA3D0E
        and cc == 0x004A
        and exit_f is not None
        and sj.stars == 80
        and (thi & 0x10) != 0
    )
    return {
        "passed": passed,
        "len": len(mp),
        "prefix_match": f"{pref}/{n_seed}",
        "first_a2": first_a2,
        "first_a1": first_a1,
        "exit_f": exit_f,
        "visit_dur": visit_dur,
        "delta_vs_us_862": (visit_dur - 862) if visit_dur is not None else None,
        "stars": sj.stars,
        "thi_mask": f"0x{thi:02x}",
        "exit_pos": [round(x, 1) for x in sj.pos],
        "exit_act": f"0x{sj.action:x}",
        "exit_rng": f"0x{sj.rng:04x}",
    }


def eval_cov(gen_jp, full, a2_idx, n_trials=20):
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in full[:a2_idx]:
        g.step_game(p)
    snap = jp_core.dump_mutable(gen_jp, g)
    tail = full[a2_idx:]
    rp, rgp = 0, 0
    rr = random.Random(42)
    for _ in range(n_trials):
        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 80: rp += 1
        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = sj.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 80: rgp += 1
    return f"{rp}/{n_trials}", f"{rgp}/{n_trials}"


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gu = gen_us.create_game()
    for i in range(98134):
        gu.step_game(us_pads[i])
    snap_us = jp_core.dump_mutable(gen_us, gu)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in p78:
        gj.step_game(p)
    snap_jp78 = jp_core.dump_mutable(gen_jp, gj)

    # Walk from chain/v078.m64 (-4693, 2157, 1828) NORTH into thi_huge painting (-4682, 1306, -3450)!
    # Wait: check exact thi_huge painting coords in L6A2: from v074 we know (-5602, 1306, -3440) is right at thi_huge!
    wps = [(-4693.0, 200.0, 350.0), (-4693.0, -2400.0, 350.0), (-5602.0, -3520.0, 120.0)]
    best = None
    for delay_f in range(0, 10):
        jp_core.restore_mutable(gen_jp, gj, snap_jp78)
        out = list(p78)
        for _ in range(delay_f):
            p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
        wi = 0
        for t in range(550):
            if sj.level == 13 and sj.area == 2:
                break
            if sj.action == 0x00001327 or sj.dialog != -1:
                p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
            else:
                while wi < len(wps) - 1 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
                    wi += 1
                tx, tz, _ = wps[wi]
                btn = 0x8000 if (wi == 2 and sj.pos[2] < -3050.0 and t % 14 < 6) else 0
                p = sv87.steer(sj, tx, tz, btn=btn, mag=80.0)
            gj.step_game(p); out.append(p)
        if not (sj.level == 13 and sj.area == 2):
            if delay_f == 0:
                print(f"[V079] didn't reach L13A2: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) L{sj.level}A{sj.area}", flush=True)
            continue
        a2_idx = len(out)
        snap_a2 = jp_core.dump_mutable(gen_jp, gj)
        for pd in (None, (1.5, 0.5, 12.0), (2.5, 0.8, 18.0)):
            jp_core.restore_mutable(gen_jp, gj, snap_a2)
            jp_core.restore_mutable(gen_us, gu, snap_us)
            cand = list(out)
            ls = jp_core.LockstepSession(gu, 98134, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd)
            while ls.u_idx <= 98995 and (len(cand) - a2_idx) < 950:
                ls.step_once()
                if sj.level == 6 and sj.area == 2:
                    break
            if sj.level == 6 and sj.area == 2 and sj.stars == 80:
                dur = len(cand) - a2_idx
                print(f"*** V079 THI:S5 HIT!! delay={delay_f} pd={pd}: dur={dur}f (DELTA={dur-862:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                if best is None or dur < best[0]:
                    best = (dur, a2_idx, list(cand), f"delay={delay_f},pd={pd}")
                if dur <= 863:
                    break
        if best and best[0] <= 863:
            break

    if best:
        dur, a2_idx, full, desc = best
        out_p = f"{OUT_DIR}/v079_thi_s5_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = verify_v079_frame0(out_p, seed_m64)
        cov = eval_cov(gen_jp, full, a2_idx, n_trials=20)
        print(f"\n>>> CHAMPION V079 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
