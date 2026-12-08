#!/usr/bin/env python3
"""4T Negative-Delta Milestone-1 Speedup Sweep — Round 3 (`V000` Secret-Level & `V009 TotWC` Goldmine!).

Already banked:
- `v000_vcutm_reds_fast.m64`: SAVED -21f (`V000` now 4,150f = -86f vs US 4,236f!)
- `v018_bob_s1_king_fast.m64`: SAVED -8f (`V018` now 1,262f = -33f vs US 1,295f!)
- `v014_exact_rng`: +12f (`1,847f`, SAVED -120f vs `v014_welded_fast`!)
- `V026` US-replay: +0f (`1,289f`, SAVED -24f vs `v026_opt`, 35% RNG pass rate!)

Round 3 targets:
1. `v000_vcutm_r2` (2.5m on `v000_vcutm_reds_fast.m64` — push -21f -> -35..-55f!)
2. `v009_totwc_reds` (2.0m on `V009 TotWC` 8 Red Coins flying, 1-star unambiguous!)
3. `v000_moat_to_ccm` (1.5m on `L16A1 Moat -> L6A1 -> L5A2`, zone:5.2!)
4. `v000_grounds_moatclip` (1.5m on `L16A1 -> L18A1 VCutM` moat clip, zone:18.1!)
5. `v016_wf_s6_wall` (1.25m), `v006_ccm_s6_wk` (1.25m), `v025_bbh_s4_mgr` (1.25m)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_ROOT = os.path.join(ROOT, "runs/jp120_pass2/neg_delta")
os.makedirs(OUT_ROOT, exist_ok=True)
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(ROOT, "oss2/atlases/star120_jp.json")

sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.pass2_compiler import read_save_stars_bytes
from gpu_matrix.solve_hub_edges import fix_jp_m64_header


def find_visit_bounds(gen, pads, target_visit_idx: int):
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    prev_lv = 0; prev_st = 0; vs = 0; vi = 0
    in_c = False; c_en = 0; prev_m = read_save_stars_bytes(s)
    for i, p in enumerate(pads):
        g.step_game(p)
        if not in_c and s.level not in (6, 26, 0, 1, 16):
            in_c = True; c_en = i
        if s.level in (6, 26) and prev_lv not in (6, 26, 0, 1, 16) and s.stars > prev_st:
            m = read_save_stars_bytes(s)
            if vi == target_visit_idx:
                dm = [a & ~b for a, b in zip(m, prev_m)]
                return vs, c_en, i + 1, int(s.level), int(s.area), int(s.stars), dm
            vs = i + 1; prev_st = s.stars; prev_m = m; vi += 1; in_c = False
        prev_lv = s.level
    raise RuntimeError(f"Visit idx {target_visit_idx} not found!")


def run_segment(gen, hdr, base_pads, name: str, sp_from: int, v_start: int, v_exit: int, goal: str, exit_lv: int, exit_ar: int, end_st: int, delta_mask, minutes: float = 1.5, seed_rng: int = 103):
    wdir = os.path.join(OUT_ROOT, f"work_{name}")
    shutil.rmtree(wdir, ignore_errors=True)
    os.makedirs(wdir, exist_ok=True)
    seed_m64 = os.path.join(wdir, "seed.m64")
    best_m64 = os.path.join(wdir, "best.m64")
    jp_core.save_m64(seed_m64, hdr, base_pads[:v_exit])
    fix_jp_m64_header(seed_m64)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jp_core.JP_ROM
    env["OSS_TRIAL_FROM"] = str(sp_from)
    env["OSS_TRIAL_GOAL"] = goal
    env["OSS_SPEED_FROM"] = str(sp_from)
    env["OSS_SPEED_TO"] = str(v_exit + 5)
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SELECT"] = "route"
    env["OSS_SPEED_EXPLORE"] = "0.50"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

    cmd = [
        ATLAS_BIN, STAR120_JP, f"{minutes:.2f}", str(seed_rng),
        "--mode", "speedup",
        "--rom", jp_core.JP_ROM,
        "--load-m64", seed_m64,
        "--out", wdir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{name}] dur={v_exit-v_start}f sp_from={sp_from} -> {v_exit} goal={goal} ({minutes:.2f}m, 4T) ===", flush=True)
    t0 = time.time()
    rec = {"name": name, "orig_dur": v_exit - v_start, "orig_exit": v_exit, "new_exit": v_exit, "saved_f": 0, "verified": False}
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
        dt = time.time() - t0
        tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial", "best=", "exported", "done:"))][-3:]
        print(f"  done in {dt:.1f}s (rc={proc.returncode}): {' | '.join(tail)}", flush=True)
    except subprocess.TimeoutExpired:
        print(f"  [TIMEOUT after {time.time()-t0:.1f}s — skipping]", flush=True)
        shutil.rmtree(wdir, ignore_errors=True)
        return rec

    if os.path.exists(best_m64):
        _, cpads = jp_core.load_m64(best_m64)
        if len(cpads) >= sp_from and cpads[:sp_from] == base_pads[:sp_from]:
            g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
            for i, p in enumerate(cpads):
                g.step_game(p)
                if i + 1 >= sp_from and s.stars >= end_st and s.level == exit_lv and s.area == exit_ar:
                    m = read_save_stars_bytes(s)
                    if delta_mask is None or all((m[k] & delta_mask[k]) == delta_mask[k] for k in range(25)):
                        new_ex = i + 1
                        if new_ex < v_exit:
                            saved = v_exit - new_ex
                            out_m64 = os.path.join(OUT_ROOT, f"{name}_fast.m64")
                            jp_core.save_m64(out_m64, hdr, cpads[:new_ex])
                            fix_jp_m64_header(out_m64)
                            rec.update({"new_exit": new_ex, "new_dur": new_ex - v_start, "saved_f": saved, "verified": True, "end_rng": f"0x{s.rng:04x}", "out_m64": out_m64})
                            print(f"  [SAVED -{saved}f!!] {name}: {v_exit-v_start}f -> {new_ex-v_start}f (exit={new_ex}, rng=0x{s.rng:04x}) -> {out_m64}", flush=True)
                        else:
                            print(f"  [NO GAIN] {name}: new_ex={new_ex} vs orig={v_exit}", flush=True)
                        break
    shutil.rmtree(wdir, ignore_errors=True)
    return rec


def main():
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr_v26, pads_v26 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    hdr_vc, pads_vc = jp_core.load_m64(os.path.join(OUT_ROOT, "v000_vcutm_reds_fast.m64"))

    # First save verified v000_full_4150f.m64 (-86f vs US 4,236f!)
    v000_best = list(pads_vc) + list(pads_v26[2619:4171])
    v000_path = os.path.join(OUT_ROOT, "v000_best_full.m64")
    jp_core.save_m64(v000_path, hdr_vc, v000_best)
    fix_jp_m64_header(v000_path)
    print(f"Initialized {v000_path}: {len(v000_best)}f (delta vs US 4,236f = {len(v000_best)-4236:+d}f)", flush=True)

    results = []

    # 1. V000 VCutM R2 (2.5m from 2,598f -> push -21f -> -35..-55f!)
    r1 = run_segment(gen, hdr_vc, pads_vc, "v000_vcutm_r2", 1780, 0, len(pads_vc), "stars:1@16.1", 16, 1, 1, None, 2.5, 201)
    results.append(r1)
    if r1["verified"]:
        _, pads_vc2 = jp_core.load_m64(r1["out_m64"])
        v000_cand = list(pads_vc2) + list(pads_v26[2619:4171])
        # Verify full V000 chain
        g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
        for p in v000_cand: g.step_game(p)
        if s.stars == 2 and s.level == 6 and s.area == 1:
            v000_best = v000_cand
            jp_core.save_m64(v000_path, hdr_vc, v000_best)
            fix_jp_m64_header(v000_path)
            print(f"  [UPDATED v000_best_full.m64!] {len(v000_best)}f (delta vs US 4,236f = {len(v000_best)-4236:+d}f!)", flush=True)

    # 2. V009 TotWC 8 Red Coins Flying (2.0m, 1-star unambiguous! currently 739f = -5f vs US)
    vs, c_en, v_ex, ex_lv, ex_ar, end_st, dm = find_visit_bounds(gen, pads_v26, 8)
    results.append(run_segment(gen, hdr_v26, pads_v26, "v009_totwc_reds", max(vs, c_en - 5), vs, v_ex, f"stars:{end_st}@{ex_lv}.{ex_ar}", ex_lv, ex_ar, end_st, dm, 2.0, 202))

    # 3. V000 Castle Grounds Moat -> Castle Door -> Lobby -> CCM (zone:5.2!)
    # Find exact L16->L5A2 transition in v000_best
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    vc_end = None; ccm_en = None
    for i, p in enumerate(v000_best):
        g.step_game(p)
        if vc_end is None and s.stars == 1 and s.level == 16: vc_end = i + 1
        if ccm_en is None and s.level == 5 and s.area == 2: ccm_en = i + 1; break
    results.append(run_segment(gen, hdr_vc, v000_best, "v000_moat_to_ccm", vc_end, vc_end, ccm_en, "zone:5.2", 5, 2, 1, None, 1.5, 203))

    # 4. V000 Castle Grounds Intro -> Moat Clip -> VCutM (1575 -> 1785, zone:18.1!)
    results.append(run_segment(gen, hdr_vc, v000_best, "v000_grounds_moatclip", 1575, 1575, 1786, "zone:18.1", 18, 1, 0, None, 1.5, 204))

    # 5. Remaining short clean visits (V016 WF:S6, V006 CCM:S6, V025 BBH:S4)
    for name, tidx, sseed in [
        ("v016_wf_s6_wall",  15, 205),
        ("v006_ccm_s6_wk",   5,  206),
        ("v025_bbh_s4_mgr",  24, 207),
    ]:
        vs, c_en, v_ex, ex_lv, ex_ar, end_st, dm = find_visit_bounds(gen, pads_v26, tidx)
        results.append(run_segment(gen, hdr_v26, pads_v26, name, max(vs, c_en - 5), vs, v_ex, f"stars:{end_st}@{ex_lv}.{ex_ar}", ex_lv, ex_ar, end_st, dm, 1.25, sseed))

    tot_saved = sum(r["saved_f"] for r in results)
    json.dump({"round3_saved_f": tot_saved, "results": results}, open(os.path.join(OUT_ROOT, "leaderboard_r3.json"), "w"), indent=2)
    print(f"\n=== ROUND 3 COMPLETE: total saved = -{tot_saved}f ===", flush=True)


if __name__ == "__main__":
    main()
