#!/usr/bin/env python3
"""Fast 4-core (spawn) staged early-abort passing-(RNG,GT) basin discovery for V041 (HMC) & V057 (SSL).

Tests real JP WASM `baserom.jp.z64` directly from exact continuous pre-course checkpoints
(`chain/v040.m64` for V041 HMC, `chain/v056.m64` for V057 SSL), perturbing `gRandomSeed16`
(and `gGlobalTimer % 64` for V041) right at course-load frame to map the exact passing basin density
and list concrete passing seeds we can hit via 5! sibling reorder + 0f toggles!
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
import time
from typing import Any, Dict, List, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import RNG_INDEX, RNG_CYCLE_LEN, RNG_FROM_INDEX, save_snapshot, load_snapshot

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE_DIR, "runs/gpu_matrix_opt")
os.makedirs(OUT_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# Worker for V041 HMC:100c+S2 (with #163 nudge1294: dx=-4, dy=-4 at rel=1294!)
# ---------------------------------------------------------------------------

def _worker_v041(args):
    seed_chunk, dgt_list = args
    ensure_paths()
    import jp_core as jc
    from gpu_matrix.state_hash import save_snapshot, load_snapshot, write_mem

    _hu, us_pads = jc.load_m64(jc.US_M64)
    _hj, jp_v40 = jc.load_m64(os.path.join(CHAIN_DIR, "v040.m64"))
    _hj1, jp_v41 = jc.load_m64(os.path.join(CHAIN_DIR, "v041.m64"))

    gen_us = jc.SM64GameGenerator.from_file(jc.US_ROM)
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g_us = gen_us.create_game()
    g_jp = gen_jp.create_game()
    su = jc.FastState(g_us, jc.US)
    sj = jc.FastState(g_jp, jc.JP)

    # Align US at exact first frame of L7A1 in V041 (us 55039..57706)
    u_l7 = None
    for i, p in enumerate(us_pads):
        g_us.step_game(p)
        if i >= 55035 and su.level == 7 and su.area == 1:
            u_l7 = i
            break
    # Record US V041 inputs & Lakitu yaws from u_l7 .. 57706
    us_seq = []
    us_yaws = []
    for u in range(u_l7 + 1, 57710):
        us_yaws.append(su.lakitu_yaw)
        p = us_pads[u]
        us_seq.append((p.button, p.stick_x, p.stick_y))
        g_us.step_game(p)

    # Step JP to exact pre-load frame of L7A1 inside chain/v041.m64 (1 frame BEFORE level becomes 7.1!)
    j_pre_l7 = None
    for i, p in enumerate(jp_v41):
        prev_lv = sj.level
        prev_ar = sj.area
        g_jp.step_game(p)
        if i >= len(jp_v40) and not (prev_lv == 7 and prev_ar == 1) and sj.level == 7 and sj.area == 1:
            j_pre_l7 = i
            break
    # Re-step to j_pre_l7 - 1 so we mutate RNG & GT RIGHT BEFORE L7A1 object spawn!
    g_jp = gen_jp.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for i in range(j_pre_l7):
        g_jp.step_game(jp_v41[i])
    snap_pre = save_snapshot(g_jp)
    enter_pad = jp_v41[j_pre_l7]
    base_gt = sj.gt

    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    import struct

    # Apply #163 nudge at rel=1294 (dx=-4, dy=-4)
    hits = []
    near = []
    for rng_val in seed_chunk:
        for dgt in dgt_list:
            load_snapshot(g_jp, snap_pre)
            write_mem(g_jp, rng_addr, struct.pack("<H", rng_val & 0xFFFF))
            write_mem(g_jp, gt_addr, struct.pack("<I", (base_gt + dgt) & 0xFFFFFFFF))
            g_jp.step_game(enter_pad)
            # Now at rel=0 inside L7A1!
            start_stars = sj.stars
            ok_100 = False
            ok_s2 = False
            max_c = 0
            aborted = False
            for rel, (btn, sx, sy) in enumerate(us_seq):
                if rel == 1294:
                    sx = max(-128, min(127, sx - 4))
                    sy = max(-128, min(127, sy - 4))
                p_raw = jc.GamePad(btn, sx, sy)
                dyaw = (sj.lakitu_yaw - us_yaws[rel]) & 0xFFFF
                tp = jc.turned_pad(p_raw, dyaw) if sj.level == 7 and not sj.busy() else p_raw
                g_jp.step_game(tp)
                c = sj.coins
                if c > max_c:
                    max_c = c
                # Staged early-abort checks! (At rel=95 US has >=12c, at rel=540 >=40c, at rel=1320 >=70c)
                if rel == 100 and max_c < 9:
                    aborted = True; break
                if rel == 550 and max_c < 38:
                    aborted = True; break
                if rel == 1350 and max_c < 68:
                    aborted = True; break
                if rel == 2100 and max_c < 90:
                    aborted = True; break
                if sj.level == 6 and sj.area == 3 and sj.stars >= start_stars + 2:
                    ok_s2 = True
                    break
            if ok_s2 and max_c >= 100:
                hits.append((rng_val, dgt, max_c, rel))
            elif max_c >= 97:
                near.append((rng_val, dgt, max_c, rel))
    return hits, near


# ---------------------------------------------------------------------------
# Worker for V057 SSL:100c+S6 (verbatim L8A1 -> >=57c TopHole -> 0.00u L8A2!)
# ---------------------------------------------------------------------------

def _worker_v057(seed_chunk):
    ensure_paths()
    import jp_core as jc
    from gpu_matrix.state_hash import save_snapshot, load_snapshot, write_mem
    import struct

    _hu, us_pads = jc.load_m64(jc.US_M64)
    _hj0, jp_v56 = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    _hj1, jp_v57 = jc.load_m64(os.path.join(CHAIN_DIR, "v057.m64"))

    gen_us = jc.SM64GameGenerator.from_file(jc.US_ROM)
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g_us = gen_us.create_game()
    g_jp = gen_jp.create_game()
    su = jc.FastState(g_us, jc.US)
    sj = jc.FastState(g_jp, jc.JP)

    # Align US at exact first frame of L8A1 in V057 (71268..73556; L8A2 enters at ~72390)
    u_l8 = None
    for i, p in enumerate(us_pads):
        g_us.step_game(p)
        if i >= 71265 and su.level == 8 and su.area == 1:
            u_l8 = i
            break
    # Record US L8A1 inputs until L8A2 entry!
    us_seq = []
    us_yaws = []
    u_l8a2 = None
    for u in range(u_l8 + 1, 72500):
        us_yaws.append(su.lakitu_yaw)
        p = us_pads[u]
        us_seq.append((p.button, p.stick_x, p.stick_y))
        g_us.step_game(p)
        if su.level == 8 and su.area == 2:
            u_l8a2 = u
            break

    # Step JP to exact pre-load frame of L8A1 inside chain/v057.m64!
    j_pre_l8 = None
    for i, p in enumerate(jp_v57):
        prev_lv, prev_ar = sj.level, sj.area
        g_jp.step_game(p)
        if i >= len(jp_v56) and not (prev_lv == 8 and prev_ar == 1) and sj.level == 8 and sj.area == 1:
            j_pre_l8 = i
            break
    g_jp = gen_jp.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for i in range(j_pre_l8):
        g_jp.step_game(jp_v57[i])
    snap_pre = save_snapshot(g_jp)
    enter_pad = jp_v57[j_pre_l8]
    rng_addr = jc.JP["gRandomSeed16"]

    hits = []
    near = []
    for rng_val in seed_chunk:
        load_snapshot(g_jp, snap_pre)
        write_mem(g_jp, rng_addr, struct.pack("<H", rng_val & 0xFFFF))
        g_jp.step_game(enter_pad)
        entered_a2 = False
        coins_a2 = 0
        for rel, (btn, sx, sy) in enumerate(us_seq):
            p_raw = jc.GamePad(btn, sx, sy)
            dyaw = (sj.lakitu_yaw - us_yaws[rel]) & 0xFFFF
            tp = jc.turned_pad(p_raw, dyaw) if sj.level == 8 and sj.area == 1 and not sj.busy() else p_raw
            g_jp.step_game(tp)
            # Early abort at rel=530 if missed the -7c coin cluster (US has >=36c by rel=530!)
            if rel == 530 and sj.coins < 33:
                break
            if sj.level == 8 and sj.area == 2:
                entered_a2 = True
                coins_a2 = sj.coins
                break
        if entered_a2 and coins_a2 >= 57:
            hits.append((rng_val, coins_a2, rel))
        elif entered_a2 and coins_a2 >= 50:
            near.append((rng_val, coins_a2, rel))
    return hits, near


def main():
    ctx = mp.get_context("spawn")

    # 1. Screen V057 SSL across 2,000 evenly-spaced RNG seeds (plus US 0x38ae control!)
    t0 = time.time()
    n_ssl = 2000
    ssl_seeds = [0x38AE] + [int(RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // n_ssl)) % RNG_CYCLE_LEN]) for i in range(n_ssl)]
    chunks_ssl = [ssl_seeds[i::4] for i in range(4)]
    with ctx.Pool(4) as pool:
        res_ssl = pool.map(_worker_v057, chunks_ssl)
    ssl_hits = [h for r in res_ssl for h in r[0]]
    ssl_near = [n for r in res_ssl for n in r[1]]
    t_ssl = time.time() - t0
    print(f"[V057 SSL] Screened {len(ssl_seeds)} RNG seeds in {t_ssl:.1f}s -> "
          f"PASS (>=57c in L8A2): {len(ssl_hits)} ({100*len(ssl_hits)/len(ssl_seeds):.2f}%), "
          f"NEAR (50..56c): {len(ssl_near)}", flush=True)
    for h in ssl_hits[:15]:
        print(f"  V057 HIT: rng=0x{h[0]:04x} (idx={RNG_INDEX[h[0]]}) coins_L8A2={h[1]} rel={h[2]}")

    # 2. Screen V041 HMC across 800 RNG seeds × dgt=50 (US exact gt%64!) + test US 0x6c64 control!
    t1 = time.time()
    n_hmc = 800
    hmc_seeds = [0x6C64] + [int(RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // n_hmc)) % RNG_CYCLE_LEN]) for i in range(n_hmc)]
    chunks_hmc = [(hmc_seeds[i::4], [50]) for i in range(4)]
    with ctx.Pool(4) as pool:
        res_hmc = pool.map(_worker_v041, chunks_hmc)
    hmc_hits = [h for r in res_hmc for h in r[0]]
    hmc_near = [n for r in res_hmc for n in r[1]]
    t_hmc = time.time() - t1
    print(f"[V041 HMC] Screened {len(hmc_seeds)} RNG seeds (dgt=50) in {t_hmc:.1f}s -> "
          f"PASS (100c+S2!): {len(hmc_hits)} ({100*len(hmc_hits)/len(hmc_seeds):.2f}%), "
          f"NEAR (>=97c): {len(hmc_near)}", flush=True)
    for h in hmc_hits[:15]:
        print(f"  V041 HIT: rng=0x{h[0]:04x} (idx={RNG_INDEX[h[0]]}) dgt={h[1]} max_c={h[2]} rel={h[3]}")
    for n in hmc_near[:10]:
        print(f"  V041 NEAR: rng=0x{n[0]:04x} (idx={RNG_INDEX[n[0]]}) dgt={n[1]} max_c={n[2]} rel={n[3]}")

    out = {
        "v057_ssl": {
            "screened": len(ssl_seeds), "elapsed_s": round(t_ssl, 2),
            "hit_count": len(ssl_hits), "hit_rate_pct": round(100 * len(ssl_hits) / len(ssl_seeds), 3),
            "hits": [{"rng": f"0x{h[0]:04x}", "idx": int(RNG_INDEX[h[0]]), "coins": h[1], "rel": h[2]} for h in ssl_hits],
            "near_count": len(ssl_near),
        },
        "v041_hmc": {
            "screened": len(hmc_seeds), "elapsed_s": round(t_hmc, 2),
            "hit_count": len(hmc_hits), "hit_rate_pct": round(100 * len(hmc_hits) / len(hmc_seeds), 3),
            "hits": [{"rng": f"0x{h[0]:04x}", "idx": int(RNG_INDEX[h[0]]), "dgt": h[1], "coins": h[2], "rel": h[3]} for h in hmc_hits],
            "near": [{"rng": f"0x{n[0]:04x}", "idx": int(RNG_INDEX[n[0]]), "dgt": n[1], "coins": n[2], "rel": n[3]} for n in hmc_near[:30]],
        },
    }
    out_path = os.path.join(OUT_DIR, "passing_basins_v041_v057.json")
    with open(out_path, "w") as f:
        json.dump(out, f, indent=2)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
