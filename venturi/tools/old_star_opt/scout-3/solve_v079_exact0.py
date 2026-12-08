#!/usr/bin/env python3
"""SOLVE & FRAME-0 VERIFY V079 THI:S5 (Wiggler's Red Coins, us_dur=862f, u=98134..98995, DEFERRED in chain/)
TO EXACT +0f (862f!!) FROM exact chain/v078.m64 (132,742/132,742)!
task-1839 proved 15.0% (6/40) of (rng, gt) states pass V079 THI:S5 at LITERALLY +0f (862f, 0.000u verbatim)!
We sweep ~80 distinct L6A2 jump/dive/crouch timings during the walk from v078 to thi_huge painting
(ZERO extra visit frames -> +0f!) and verify Frame-0 + 20-trial RNG & RNG+GT coverage."""
from __future__ import annotations

import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v079_thi_s5 as sv79
from sm64_binds.Sm64Game import GamePad

JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def main():
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in p78:
        gj.step_game(p)
    snap78 = jp_core.dump_mutable(gen_jp, gj)

    wps = [(-4693.0, 200.0, 350.0), (-4693.0, -2400.0, 350.0), (-5602.0, -3520.0, 120.0)]
    seen = set()
    hits = []
    for k_t in range(130, 330, 5):
        for btn_k in (0x4000, 0x2000, 0x8000):
            jp_core.restore_mutable(gen_jp, gj, snap78)
            out = list(p78)
            wi = 0
            for t in range(550):
                if sj.level == 13 and sj.area == 2:
                    break
                if sj.action == 0x00001327 or sj.dialog != -1:
                    p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                else:
                    while wi < 2 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
                        wi += 1
                    btn = 0x8000 if (wi == 2 and sj.pos[2] < -3050.0 and t % 14 < 6) else 0
                    if k_t <= t < k_t + 3:
                        btn = btn_k
                    p = sv87.steer(sj, wps[wi][0], wps[wi][1], btn=btn, mag=80.0)
                gj.step_game(p); out.append(p)
            if not (sj.level == 13 and sj.area == 2):
                continue
            key = (sj.rng, len(out) % 64)
            if key in seen:
                continue
            seen.add(key)
            a2_idx = len(out)
            # Replay EXACT US V079 pads (98134..98995 = 862f -> +0f!!)
            for u_i in range(98134, 98996):
                up = us_pads[u_i]
                gj.step_game(up); out.append(up)
                if sj.level == 6 and sj.area == 2:
                    break
            if sj.level == 6 and sj.area == 2 and sj.stars == 80:
                dur = len(out) - a2_idx
                print(f"*** BOOM!! V079 THI:S5 +0f SOLVED!! k_t={k_t} btn=0x{btn_k:04x} hub={a2_idx-len(p78)}f dur={dur}f (DELTA={dur-862:+d}f!!) exit_rng=0x{sj.rng:04x} ***", flush=True)
                hits.append((len(out), dur, a2_idx, list(out), f"k_t={k_t},btn=0x{btn_k:04x}"))
                if len(hits) >= 2:
                    break
        if len(hits) >= 2:
            break

    print(f"Tested {len(seen)} distinct (rng, gt%64) entries, hits={len(hits)}", flush=True)
    if hits:
        hits.sort(key=lambda x: (x[1], x[0]))
        _, dur, a2_idx, full, desc = hits[0]
        out_p = f"{OUT_DIR}/v079_thi_s5_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv79.verify_v079_frame0(out_p, seed_m64)
        cov = sv79.eval_cov(gen_jp, full, a2_idx, n_trials=20)
        print(f"\n>>> CHAMPION V079 ({desc}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={cov[0]} rng+gt={cov[1]}", flush=True)


if __name__ == "__main__":
    main()
