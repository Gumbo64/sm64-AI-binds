#!/usr/bin/env python3
"""Audit all 2F (V074..V092) visit donors: duration, delta vs US, L6A2 entry/exit state,
RNG+GT invariance (pure jp_core, no numpy), and exact RNG tick deltas mod 65114.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
sys.path.insert(0, str(ROOT / "runs" / "old_star_opt" / "scout-6" / "v091_exact_rng"))

import sm64_binds
import jp_core as jc

JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"

# Precompute RNG 65114 cycle table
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

def get_state(sj):
    return {
        "lv": sj.level_num,
        "area": sj.area_idx,
        "act": int(sj.action),
        "pos": [round(float(sj.pos[0]), 2), round(float(sj.pos[1]), 2), round(float(sj.pos[2]), 2)],
        "yaw": int(sj.face_yaw),
        "stars": int(sj.num_stars),
        "coins": int(sj.num_coins),
        "rng": int(sj.rng),
        "gt": int(sj.global_timer),
        "ttm": int(sj.course_stars[11]),
        "thi": int(sj.course_stars[12]),
        "sl": int(sj.course_stars[9]),
        "wdw": int(sj.course_stars[10]),
        "sf": int(sj.save_flags),
    }

# Exact visits to audit: (name, donor_m64, base_m64, course_idx_or_sf, req_bit, us_dur, course_lv)
# course_idx: 11=TTM, 12=THI, 9=SL, 10=WDW, None=2F Toad (sf bit 0x02000000)
AUDITS = [
    ("V074_2FToad", "tools/jp_port/chain/v074.m64", "tools/jp_port/chain/v073.m64", None, 0x02000000, 398, 6),
    ("V075_THI_S2", "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64", "tools/jp_port/chain/v074.m64", 12, 0x02, 1140, 13),
    ("V076_THI_S1", "tools/jp_port/chain/v076.m64", "tools/jp_port/chain/v075.m64", 12, 0x01, 1397, 13),
    ("V078_THI_S4", "tools/jp_port/chain/v078.m64", "tools/jp_port/chain/v077.m64", 12, 0x08, 1218, 13),
    ("V079_THI_S5", "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64", "tools/jp_port/chain/v078.m64", 12, 0x10, 1126, 13),
    ("V080_THI_S6", "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64", "tools/jp_port/chain/v079.m64", 12, 0x20, 1044, 13),
    ("V082_SL_S6",  "tools/jp_port/chain/v082.m64", "tools/jp_port/chain/v081.m64", 9, 0x20, 720, 10),
    ("V083_SL_S1",  "tools/jp_port/chain/v083.m64", "tools/jp_port/chain/v082.m64", 9, 0x01, 637, 10),
    ("V084_SL_S2",  "tools/jp_port/chain/v084.m64", "tools/jp_port/chain/v083.m64", 9, 0x02, 756, 10),
    ("V085_SL_S3",  "tools/jp_port/chain/v085.m64", "tools/jp_port/chain/v084.m64", 9, 0x04, 567, 10),
    ("V086_SL_S4",  "tools/jp_port/chain/v086.m64", "tools/jp_port/chain/v085.m64", 9, 0x08, 769, 10),
    ("V087_WDW_S3", "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64", "tools/jp_port/chain/v086.m64", 10, 0x04, 1485, 11),
    ("V088_WDW_S1_s1", "runs/old_star_opt/scout-1/v088_opt.m64", "tools/jp_port/chain/v087.m64", 10, 0x01, 729, 11),
    ("V088_WDW_S1_s2", "runs/old_star_opt/scout-2/v088_opt.m64", "tools/jp_port/chain/v087.m64", 10, 0x01, 729, 11),
    ("V089_WDW_S4", "tools/jp_port/chain/v089.m64", "tools/jp_port/chain/v088.m64", 10, 0x08, 623, 11),
    ("V090_WDW_S6", "tools/jp_port/chain/v090.m64", "tools/jp_port/chain/v089.m64", 10, 0x20, 801, 11),
    ("V092_WDW_S2", "tools/jp_port/chain/v092.m64", "tools/jp_port/chain/v091.m64", 10, 0x02, 770, 11),
]

def find_prefix_len(p1, p2):
    n = min(len(p1), len(p2))
    for i in range(n):
        if p1[i] != p2[i]:
            return i
    return n

def main():
    loaded = {}
    for name, dm, bm, *_ in AUDITS:
        for p in (dm, bm):
            if p not in loaded:
                _, pads = jc.load_m64(str(ROOT / p))
                loaded[p] = jc.pads_to_tuples(pads)

    # Find exact prefix cut for each audit
    cuts = []
    for rec in AUDITS:
        name, dm, bm, cidx, bit, us_dur, clv = rec
        dp = loaded[dm]
        bp = loaded[bm]
        lcp = find_prefix_len(dp, bp)
        # Also check if donor diverges slightly before end of base
        cuts.append((name, dm, bm, cidx, bit, us_dur, clv, lcp, len(bp), len(dp), len(dp) - len(bp)))
        print(f"{name:15s}: base={len(bp):6d} donor={len(dp):6d} lcp={lcp:6d} (base-lcp={len(bp)-lcp:3d}) slice={len(dp)-lcp:4d} (dur_vs_base={len(dp)-len(bp):4d}, us={us_dur:4d})")

    # Now replay ONCE from frame 0 through chain/v073..v092, capturing save state at every needed base_m64 end/lcp!
    # Wait: check if chain/v073..v092 are all exact prefixes of chain/v092?
    c92 = loaded["tools/jp_port/chain/v092.m64"]
    print("\nChecking prefix nesting against chain/v092:")
    for k in sorted(loaded.keys()):
        if "chain/v0" in k:
            lcp92 = find_prefix_len(loaded[k], c92)
            print(f"  {Path(k).name}: len={len(loaded[k])} lcp_with_v092={lcp92} diff={len(loaded[k])-lcp92}")

if __name__ == "__main__":
    main()
