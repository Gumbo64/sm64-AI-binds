#!/usr/bin/env python3
"""4T Milestone-1 Hub-Transition Speedup Sweep (`V000..V028`, ZERO overlap with @scout-2 / @scout-3!).

Targets ALL 8 long hub transitions in Milestone 1 using unambiguous `zone:L.A` goals:
1. `bbh_courtyard_reentry` (`L26A1 -> L4A1`, 374f — **5x MULTIPLIER** across V024..V028!)
2. `v000_moat_to_lobby` (`L16A1 Moat -> L6A1`, 466f)
3. `v000_lobby_to_ccm` (`L6A1 -> L5A2`, 243f)
4. `v006_ccm_to_pss` (`L6A1 -> L27A1`, 395f)
5. `v007_pss_to_bitdw` (`L6A1 -> L17A1`, 298f)
6. `v009_totwc_to_pss` (`L6A1 -> L27A1`, 300f)
7. `v010_pss_to_wf` (`L6A1 -> L24A1`, 339f)
8. `v016_wf_to_bob` (`L6A1 -> L9A1`, 431f)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_ROOT = os.path.join(ROOT, "runs/jp120_pass2/hub_opt")
os.makedirs(OUT_ROOT, exist_ok=True)
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(ROOT, "oss2/atlases/star120_jp.json")

sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.solve_hub_edges import fix_jp_m64_header


def find_hub_bounds(gen, pads, target_visit_idx: int):
    """Return (v_start, idle_f, c_enter, dst_lv, dst_ar) for 0-based trace visit idx."""
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    prev_lv = 0; prev_st = 0; vs = 0; vi = 0
    in_c = False; c_en = 0; dst_lv = 0; dst_ar = 0; idle_f = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if not in_c and idle_f is None and i > vs + 80 and s.action == jp_core.ACT_IDLE:
            idle_f = i
        if not in_c and s.level not in (6, 26, 0, 1, 16):
            in_c = True; c_en = i + 1; dst_lv = int(s.level); dst_ar = int(s.area)
        if s.level in (6, 26) and prev_lv not in (6, 26, 0, 1, 16) and s.stars > prev_st:
            if vi == target_visit_idx:
                return vs, (idle_f or vs), c_en, dst_lv, dst_ar
            vs = i + 1; prev_st = s.stars; vi += 1; in_c = False; idle_f = None
        prev_lv = s.level
    raise RuntimeError(f"Visit idx {target_visit_idx} not found!")


def run_hub(gen, hdr, base_pads, name: str, sp_from: int, v_start: int, c_enter: int, dst_lv: int, dst_ar: int, minutes: float = 1.25, seed_rng: int = 301):
    wdir = os.path.join(OUT_ROOT, f"work_{name}")
    shutil.rmtree(wdir, ignore_errors=True)
    os.makedirs(wdir, exist_ok=True)
    seed_m64 = os.path.join(wdir, "seed.m64")
    best_m64 = os.path.join(wdir, "best.m64")
    jp_core.save_m64(seed_m64, hdr, base_pads[:c_enter + 5])
    fix_jp_m64_header(seed_m64)

    goal = f"zone:{dst_lv}.{dst_ar}"
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jp_core.JP_ROM
    env["OSS_TRIAL_FROM"] = str(sp_from)
    env["OSS_TRIAL_GOAL"] = goal
    env["OSS_SPEED_FROM"] = str(sp_from)
    env["OSS_SPEED_TO"] = str(c_enter + 5)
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
    print(f"\n=== [{name}] hub_dur={c_enter-v_start}f (walk={c_enter-sp_from}f) sp_from={sp_from} -> {c_enter} goal={goal} ({minutes:.2f}m, 4T) ===", flush=True)
    t0 = time.time()
    rec = {"name": name, "orig_hub": c_enter - v_start, "orig_enter": c_enter, "new_enter": c_enter, "saved_f": 0, "verified": False}
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
        dt = time.time() - t0
        tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial", "best=", "exported", "done:"))][-3:]
        print(f"  done in {dt:.1f}s (rc={proc.returncode}): {' | '.join(tail)}", flush=True)
    except subprocess.TimeoutExpired:
        print(f"  [TIMEOUT after {time.time()-t0:.1f}s]", flush=True)
        shutil.rmtree(wdir, ignore_errors=True)
        return rec

    if os.path.exists(best_m64):
        _, cpads = jp_core.load_m64(best_m64)
        if len(cpads) >= sp_from and cpads[:sp_from] == base_pads[:sp_from]:
            g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
            for i, p in enumerate(cpads):
                g.step_game(p)
                if i + 1 >= sp_from and s.level == dst_lv and (dst_ar == 0 or s.area == dst_ar):
                    new_en = i + 1
                    if new_en < c_enter:
                        saved = c_enter - new_en
                        out_m64 = os.path.join(OUT_ROOT, f"{name}_fast.m64")
                        jp_core.save_m64(out_m64, hdr, cpads[:new_en])
                        fix_jp_m64_header(out_m64)
                        rec.update({"new_enter": new_en, "new_hub": new_en - v_start, "saved_f": saved, "verified": True, "end_rng": f"0x{s.rng:04x}", "out_m64": out_m64})
                        print(f"  [SAVED -{saved}f!!] {name}: {c_enter-v_start}f -> {new_en-v_start}f (enter={new_en}, rng=0x{s.rng:04x}) -> {out_m64}", flush=True)
                    else:
                        print(f"  [NO GAIN] {name}: new_en={new_en} vs orig={c_enter}", flush=True)
                    break
    shutil.rmtree(wdir, ignore_errors=True)
    return rec


def main():
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr, pads = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    results = []

    # 1. BBH Courtyard re-entry (trace idx 23: V024! 5x multiplier across V024..V028!)
    vs, idf, cen, dlv, dar = find_hub_bounds(gen, pads, 23)
    results.append(run_hub(gen, hdr, pads, "bbh_courtyard_reentry", idf, vs, cen, dlv, dar, 1.5, 301))

    # 2. V000 Moat -> Lobby (2619 -> 3085, zone:6.1) & Lobby -> CCM (3085 -> 3328, zone:5.2)
    results.append(run_hub(gen, hdr, pads, "v000_moat_to_lobby", 2619, 2619, 3085, 6, 1, 1.25, 302))
    results.append(run_hub(gen, hdr, pads, "v000_lobby_to_ccm",  3085, 3085, 3328, 5, 2, 1.25, 303))

    # 3. Long 1F lobby hub edges!
    for name, tidx, sseed in [
        ("v006_ccm_to_pss",   6,  304),
        ("v007_pss_to_bitdw", 7,  305),
        ("v009_totwc_to_pss", 9,  306),
        ("v010_pss_to_wf",    10, 307),
        ("v016_wf_to_bob",    16, 308),
    ]:
        vs, idf, cen, dlv, dar = find_hub_bounds(gen, pads, tidx)
        results.append(run_hub(gen, hdr, pads, name, idf, vs, cen, dlv, dar, 1.25, sseed))

    tot_saved = sum(r["saved_f"] for r in results)
    json.dump({"hub_saved_f": tot_saved, "results": results}, open(os.path.join(OUT_ROOT, "hub_leaderboard.json"), "w"), indent=2)
    print(f"\n=== HUB SWEEP COMPLETE: total saved = -{tot_saved}f ===", flush=True)


if __name__ == "__main__":
    main()
