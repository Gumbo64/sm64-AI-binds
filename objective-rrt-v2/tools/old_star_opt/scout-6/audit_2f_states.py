#!/usr/bin/env python3
"""Single-pass WASM audit of all 2F visit donors (V074..V092):
- exact entry/star/exit frame & L6A2 pos/act
- exact RNG tick delta mod 65114
- 5-sample RNG+GT invariance check
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))

import jp_core as jc

def build_rng_table():
    r = 0
    idx = {}
    seq = []
    while r not in idx:
        idx[r] = len(seq)
        seq.append(r)
        if r == 0x560A:
            r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            r = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            r = s1 ^ 0x8180
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()

def rng_dist(a, b):
    ia = RNG_IDX.get(a & 0xFFFF)
    ib = RNG_IDX.get(b & 0xFFFF)
    if ia is None or ib is None:
        return None
    return (ib - ia) % len(RNG_SEQ)

def st(sj):
    cs = sj.course_stars
    return {
        "lv": int(sj.level),
        "area": int(sj.area),
        "act": int(sj.action),
        "pos": [round(float(sj.pos[0]), 2), round(float(sj.pos[1]), 2), round(float(sj.pos[2]), 2)],
        "yaw": int(sj.yaw),
        "stars": int(sj.stars),
        "rng": int(sj.rng),
        "gt": int(sj.gt),
        "ttm": int(cs[11]),
        "thi": int(cs[12]),
        "sl": int(cs[9]),
        "wdw": int(cs[10]),
        "sf": int(sj.save_flags),
    }

DONORS = [
    ("V074_2FToad",   "tools/jp_port/chain/v074.m64",                          130152, False, None, 0x02000000, 6),
    ("V075_THI_S2",   "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64",         130895, True,  12,   0x02,       13),
    ("V076_THI_S1",   "tools/jp_port/chain/v076.m64",                          130811, False, 12,   0x01,       13),
    ("V078_THI_S4",   "tools/jp_port/chain/v078.m64",                          131831, False, 12,   0x08,       13),
    ("V079_THI_S5",   "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64",         132742, False, 12,   0x10,       13),
    ("V080_THI_S6",   "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64", 132742, False, 12,   0x20,       13),
    ("V082_SL_S6",    "tools/jp_port/chain/v082.m64",                          134709, False, 9,    0x20,       10),
    ("V083_SL_S1",    "tools/jp_port/chain/v083.m64",                          135178, False, 9,    0x01,       10),
    ("V084_SL_S2",    "tools/jp_port/chain/v084.m64",                          135815, False, 9,    0x02,       10),
    ("V085_SL_S3",    "tools/jp_port/chain/v085.m64",                          136571, False, 9,    0x04,       10),
    ("V086_SL_S4",    "tools/jp_port/chain/v086.m64",                          137138, False, 9,    0x08,       10),
    ("V087_WDW_S3",   "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64",         137907, False, 10,   0x04,       11),
    ("V088_WDW_S1_s1","runs/old_star_opt/scout-1/v088_opt.m64",                137907, False, 10,   0x01,       11),
    ("V088_WDW_S1_s2","runs/old_star_opt/scout-2/v088_opt.m64",                137907, False, 10,   0x01,       11),
    ("V089_WDW_S4",   "tools/jp_port/chain/v089.m64",                          139049, False, 10,   0x08,       11),
    ("V090_WDW_S6",   "tools/jp_port/chain/v090.m64",                          139672, False, 10,   0x20,       11),
    ("V092_WDW_S2",   "tools/jp_port/chain/v092.m64",                          140473, False, 10,   0x02,       11),
]

TEST_PERTURBS = [
    (0x1234, 77),
    (0x5678, 193),
    (0x9abc, 311),
    (0xdef0, 509),
    (0x4321, 999),
]

def main():
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pads92 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))

    needed_92 = sorted(set([sf for _, _, sf, v74, *_ in DONORS if not v74] + [130811]))
    max_92 = max(needed_92)

    snaps = {}
    game = gen.create_game()
    sj = jc.FastState(game, jc.JP)
    for i in range(max_92):
        if i in needed_92:
            snaps[("c92", i)] = jc.dump_mutable(gen, game)
        game.step_game(pads92[i])
    if max_92 in needed_92:
        snaps[("c92", max_92)] = jc.dump_mutable(gen, game)
    print(f"Captured {len(snaps)} chain/v092 snapshots up to frame {max_92}", flush=True)

    jc.restore_mutable(gen, game, snaps[("c92", 130811)])
    for i in range(130811, 130895):
        game.step_game(pads74[i])
    snaps[("v74", 130895)] = jc.dump_mutable(gen, game)
    print("Captured v074@130895 snapshot", flush=True)

    results = {}
    for name, dm, sf, is_v74, cidx, bit, clv in DONORS:
        _, dpads = jc.load_m64(str(ROOT / dm))
        snap = snaps[("v74" if is_v74 else "c92", sf)]
        jc.restore_mutable(gen, game, snap)
        sj.refresh_base()
        s0 = st(sj)
        entered_f = None
        entered_st = None
        star_f = None
        exit_l6_f = None
        exit_l6_st = None
        dur = len(dpads) - sf

        for k in range(dur):
            game.step_game(dpads[sf + k])
            if entered_f is None and clv != 6 and sj.level == clv:
                entered_f = k + 1
                entered_st = st(sj)
            if star_f is None:
                if cidx is None:
                    if (int(sj.save_flags) & bit) and not (s0["sf"] & bit):
                        star_f = k + 1
                else:
                    if (int(sj.course_stars[cidx]) & bit) and not (s0[["", "", "", "", "", "", "", "", "", "sl", "wdw", "ttm", "thi"][cidx]] & bit):
                        star_f = k + 1
            if star_f is not None and exit_l6_f is None and sj.level == 6 and int(sj.action) in (0x1926, 0x192d):
                exit_l6_f = k + 1
                exit_l6_st = st(sj)

        s1 = st(sj)
        drng_total = rng_dist(s0["rng"], s1["rng"])
        drng_course = rng_dist(entered_st["rng"], s1["rng"]) if entered_st else None

        rg_pass = 0
        rg_drngs = []
        for trng, dgt in TEST_PERTURBS:
            jc.restore_mutable(gen, game, snap)
            sj.refresh_base()
            jc.write_bytes(game, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
            jc.write_bytes(game, jc.JP["gGlobalTimer"], struct.pack("<I", (s0["gt"] + dgt) & 0xFFFFFFFF))
            for k in range(dur):
                game.step_game(dpads[sf + k])
            if cidx is None:
                final_ok = bool(int(sj.save_flags) & bit) and sj.level == 6
            else:
                final_ok = bool(int(sj.course_stars[cidx]) & bit) and sj.level == 6 and int(sj.action) in (0x1926, 0x192d)
            if final_ok:
                rg_pass += 1
                rg_drngs.append(rng_dist(trng, int(sj.rng)))

        same_drng = (len(set(rg_drngs)) == 1 and rg_drngs[0] == drng_total) if rg_drngs else False
        rec = {
            "name": name,
            "donor": dm,
            "start_f": sf,
            "dur": dur,
            "enter_f": entered_f,
            "star_f": star_f,
            "exit_l6_f": exit_l6_f,
            "s0": s0,
            "entered": entered_st,
            "s1": s1,
            "drng_total": drng_total,
            "drng_course": drng_course,
            "rg_pass": f"{rg_pass}/{len(TEST_PERTURBS)}",
            "drng_const": same_drng,
            "rg_drngs": rg_drngs,
        }
        results[name] = rec
        print(
            f"{name:15s} dur={dur:4d} ent={str(entered_f):>4s} star={str(star_f):>4s} l6={str(exit_l6_f):>4s} "
            f"s0=L{s0['lv']}A{s0['area']} {s0['act']:#06x} {s0['pos']} -> "
            f"s1=L{s1['lv']}A{s1['area']} {s1['act']:#06x} {s1['pos']} "
            f"RG={rg_pass}/5 drng={drng_total} const={same_drng}",
            flush=True,
        )

    out_dir = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "audit_2f_donors.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"\nSaved {out_path}", flush=True)

if __name__ == "__main__":
    main()
