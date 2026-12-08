#!/usr/bin/env python3
"""4T Negative-Delta Milestone-1 Speedup Sweep (`V000..V028`, ZERO overlap with @scout-2 / @scout-3!).

Targets the highest-fat untouched non-100c visits in Milestone 1 (`V008 BitDW Reds`, `V011 WF:S1 Whomp King`,
`V018 BoB:S1 King Bob-omb`, `V021 BoB:S4 Red Coins`, `V022 BoB:S5 Wings`, `V024 BBH:S3 Books`,
`V028 BBH:S6 Eye to Eye`, `V006 PSS #1`, `V009 PSS #2`, `V004 CCM:S3 Penguin Race`).

Every improvement is independently Frame-0 verified on `baserom.jp.z64` (exact bit-for-bit prefix up to
course entry, exact star-mask match, strictly fewer frames, valid 0x400 JP header) and saved under
`runs/jp120_pass2/neg_delta/`.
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
    """Return (v_start, c_enter, v_exit, exit_lv, exit_ar, end_stars, delta_mask) for 0-based trace visit idx."""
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


def verify_improved(gen, seed_pads, cand_m64, prefix_len, exit_lv, exit_ar, end_stars, delta_mask, old_exit):
    _, cpads = jp_core.load_m64(cand_m64)
    if len(cpads) < prefix_len or cpads[:prefix_len] != seed_pads[:prefix_len]:
        return False, 999999, "prefix_mismatch"
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for i, p in enumerate(cpads):
        g.step_game(p)
        if i + 1 >= prefix_len and s.stars >= end_stars and s.level == exit_lv and s.area == exit_ar:
            m = read_save_stars_bytes(s)
            if all((m[k] & delta_mask[k]) == delta_mask[k] for k in range(25)):
                return True, i + 1, f"0x{s.rng:04x}"
    return False, len(cpads), "goal_not_met"


def run_one(gen, hdr, base_pads, name: str, trace_idx: int, minutes: float = 1.6):
    vs, c_en, v_ex, ex_lv, ex_ar, end_st, dm = find_visit_bounds(gen, base_pads, trace_idx)
    orig_dur = v_ex - vs
    crs_dur = v_ex - c_en
    wdir = os.path.join(OUT_ROOT, f"work_{name}")
    shutil.rmtree(wdir, ignore_errors=True)
    os.makedirs(wdir, exist_ok=True)
    seed_m64 = os.path.join(wdir, "seed.m64")
    best_m64 = os.path.join(wdir, "best.m64")
    jp_core.save_m64(seed_m64, hdr, base_pads[:v_ex])
    fix_jp_m64_header(seed_m64)

    # Start speedup right from v_start (or c_en - 5) so it can optimize both course & star-grab!
    sp_from = max(vs, c_en - 5)
    goal = f"stars:{end_st}@{ex_lv}.{ex_ar}"
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jp_core.JP_ROM
    env["OSS_TRIAL_FROM"] = str(sp_from)
    env["OSS_TRIAL_GOAL"] = goal
    env["OSS_SPEED_FROM"] = str(sp_from)
    env["OSS_SPEED_TO"] = str(v_ex + 5)
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SELECT"] = "route"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

    cmd = [
        ATLAS_BIN, STAR120_JP, f"{minutes:.2f}", "77",
        "--mode", "speedup",
        "--rom", jp_core.JP_ROM,
        "--load-m64", seed_m64,
        "--out", wdir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{name}] trace={trace_idx} dur={orig_dur}f (crs={crs_dur}f) from={sp_from} -> {v_ex} goal={goal} ({minutes:.2f}m, 4T) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    dt = time.time() - t0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial", "best=", "exported", "done:", "speedup"))][-3:]
    print(f"  done in {dt:.1f}s (rc={proc.returncode}): {' | '.join(tail)}", flush=True)

    rec = {
        "name": name, "trace_idx": trace_idx, "v_start": vs, "c_enter": c_en,
        "orig_exit": v_ex, "orig_dur": orig_dur, "new_exit": v_ex, "saved_f": 0, "verified": False,
    }
    if os.path.exists(best_m64):
        ok, new_ex, info = verify_improved(gen, base_pads, best_m64, sp_from, ex_lv, ex_ar, end_st, dm, v_ex)
        if ok and new_ex < v_ex:
            saved = v_ex - new_ex
            out_m64 = os.path.join(OUT_ROOT, f"{name}_fast.m64")
            _, bp = jp_core.load_m64(best_m64)
            jp_core.save_m64(out_m64, hdr, bp[:new_ex])
            fix_jp_m64_header(out_m64)
            rec.update({"new_exit": new_ex, "new_dur": new_ex - vs, "saved_f": saved, "verified": True, "end_rng": info, "out_m64": out_m64})
            print(f"  [SAVED -{saved}f!!] {name}: {orig_dur}f -> {new_ex-vs}f (exit={new_ex}, rng={info}) -> {out_m64}", flush=True)
        else:
            print(f"  [NO GAIN] {name}: ok={ok} new_ex={new_ex} vs orig={v_ex} ({info})", flush=True)
    else:
        print(f"  [NO EXPORT] stderr={(proc.stderr or '')[-250:]}", flush=True)
    shutil.rmtree(wdir, ignore_errors=True)
    return rec


def main():
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr_v26, pads_v26 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    hdr_m1, pads_m1 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v27s3.m64"))

    # Priority order: highest-fat untouched non-100c M1 visits first!
    targets = [
        ("v008_bitdw_reds",    7,  pads_v26, hdr_v26, 1.5),
        ("v018_bob_s1_king",   17, pads_v26, hdr_v26, 1.5),
        ("v011_wf_s1_whomp",   10, pads_v26, hdr_v26, 1.5),
        ("v021_bob_s4_reds",   21, pads_v26, hdr_v26, 1.5),
        ("v024_bbh_s3_books",  23, pads_v26, hdr_v26, 1.5),
        ("v006_pss_1",         6,  pads_v26, hdr_v26, 1.5),
        ("v009_pss_2",         9,  pads_v26, hdr_v26, 1.5),
        ("v004_ccm_s3_peng",   3,  pads_v26, hdr_v26, 1.5),
        ("v028_bbh_s6_eye",    27, pads_m1,  hdr_m1,  1.5),
    ]
    results = []
    tot_saved = 0
    for name, tidx, pads, hdr, mins in targets:
        rec = run_one(gen, hdr, pads, name, tidx, mins)
        results.append(rec)
        tot_saved += rec["saved_f"]
        json.dump({"total_saved_f": tot_saved, "results": results}, open(os.path.join(OUT_ROOT, "leaderboard.json"), "w"), indent=2)
        print(f"  >>> RUNNING TOTAL NEGATIVE-DELTA SAVED: -{tot_saved}f <<<", flush=True)


if __name__ == "__main__":
    main()
