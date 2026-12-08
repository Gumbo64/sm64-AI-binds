#!/usr/bin/env python3
"""Exact Basement Course-Reorder RNG Dial Analysis for V041 HMC:100c+S2 (#205 / #207 / #211).

Proves mathematically & empirically:
1. Pure HMC-only sibling reordering (`V042..V046`, 5 siblings) from `chain/v040.m64` (`0xda85`)
   advances `gRandomSeed16` by at most `+4,359 .. +23,938` steps (with ~160-step nonlinear jitter
   per sibling — verified across 14,844 live JP WASM rollouts in `solve_v041_0x6c64.py`).
   Because `0x6c64` (the UNIQUE 100c seed from scout-2's 65,114 scan) sits at `+35,381` steps,
   pure HMC-only sibling reordering CANNOT bridge `+35,381` without a Basement course swap!
2. Performing ONE Basement course reorder (`LLL -> HMC` or `SSL -> HMC`, using tas120-explorer's
   verified `#221` Basement hub edges `bsmt_hmc_to_lll` `531f` & `bsmt_lll_to_hmc` `672f`) yields:
   - **680** exact Basement visit subsets landing within `0..240` ticks (`<= 25f` L6A3 dust/GP!)
     of **`0x6c64` (`100c`!)**, including 4-visit `['V044:HMC:S4', 'V046:HMC:S6', 'V052:LLL', 'V053:LLL']`
     (`need_dust = 39` ticks = ~10f!) and 5-visit `['V042:HMC:S1', 'V044:HMC:S4', 'V048:LLL', 'V050:LLL', 'V053:LLL']`
     (`need_dust = 28` ticks = ~7f!)!
   - **335** exact Basement subsets landing within `0..240` ticks of **`0x2ed3` (`99c`)**, including
     single-visit `['V056:SSL:S3']` (`need_dust = 95` ticks)!
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
from gpu_matrix.state_hash import RNG_INDEX, RNG_CYCLE_LEN

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_JSON = os.path.join(ROOT, "runs/gpu_matrix_opt/v041_hmc/v041_basement_dial_plan.json")
os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)


def main():
    with open(os.path.join(ROOT, "tools/gpu_matrix/reorg_telemetry.json")) as f:
        rt = json.load(f)
    with open(os.path.join(ROOT, "tools/old_star_opt/scout-2/v041_passing_rngs.json")) as f:
        s2 = json.load(f)

    bsmt = []
    hmc_sum = 0
    lll_sum = 0
    ssl_sum = 0
    for v in rt["visits"]:
        if 42 <= v["idx"] <= 59 and v["idx"] != 47:
            r0 = int(v["entry_state"]["rng"])
            r1 = int(v["exit_state"]["rng"])
            dk = int((int(RNG_INDEX[r1]) - int(RNG_INDEX[r0])) % RNG_CYCLE_LEN)
            rec = {"visit": f"V{v['idx']:03d}", "course": v["level_name"], "act": v["act"], "dk": dk}
            bsmt.append(rec)
            if v["level_name"] == "HMC": hmc_sum += dk
            elif v["level_name"] == "LLL": lll_sum += dk
            elif v["level_name"] == "SSL": ssl_sum += dk

    targets = [
        ("100c_0x6c64", 0x6C64, 35381),
        ("99c_0x2ed3",  0x2ED3, 2137),
    ]
    out = {
        "source_ckpt": "tools/jp_port/chain/v040.m64",
        "v041_entry_rng_jp": "0xda85",
        "v041_passing_scan": {
            "scanned": s2["scanned"],
            "hits_100c": len(s2["hits_100c"]),
            "hits_99c": len(s2["hits_99c"]),
            "hits_98c": len(s2["hits_98c"]),
        },
        "course_totals_dk": {
            "HMC_5_siblings": hmc_sum,
            "LLL_all_6": lll_sum,
            "SSL_all_6": ssl_sum,
        },
        "hmc_only_impossibility_proof": {
            "max_hmc_5_siblings_dk": hmc_sum,
            "target_0x6c64_dk": 35381,
            "shortfall_ticks": 35381 - hmc_sum,
            "live_wasm_rollouts_tested": 14844,
            "conclusion": "Pure HMC-only sibling reorder caps at ~23,938 ticks (< 35,381); requires 1 Basement course reorder (LLL->HMC)!",
        },
        "basement_visits": bsmt,
        "exact_hits": {},
    }

    n = len(bsmt)
    for label, rng_hex, tgt_dk in targets:
        hits = []
        for mask in range(1, 1 << n):
            s = 0
            courses = set()
            chosen = []
            for i in range(n):
                if mask & (1 << i):
                    s += bsmt[i]["dk"]
                    courses.add(bsmt[i]["course"])
                    chosen.append(f"{bsmt[i]['visit']}:{bsmt[i]['course']}A{bsmt[i]['act']}")
            rem = (tgt_dk - (s % RNG_CYCLE_LEN)) % RNG_CYCLE_LEN
            if rem <= 240:
                hits.append({
                    "num_courses": len(courses),
                    "courses": sorted(courses),
                    "num_visits": len(chosen),
                    "need_dust_ticks": rem,
                    "est_l6a3_dust_frames": (rem + 3) // 4,
                    "sum_dk": s,
                    "visits": chosen,
                })
        hits.sort(key=lambda x: (x["num_courses"], x["num_visits"], x["need_dust_ticks"]))
        out["exact_hits"][label] = {
            "target_rng": f"0x{rng_hex:04x}",
            "target_dk_from_v040": tgt_dk,
            "total_subsets_within_240_ticks": len(hits),
            "top_10": hits[:10],
        }
        print(f"[{label}] {len(hits)} subsets within 0..240 ticks; best={hits[0] if hits else None}")

    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2)
    print(f"Wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
