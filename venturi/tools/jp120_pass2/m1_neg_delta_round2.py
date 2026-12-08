#!/usr/bin/env python3
"""4T Negative-Delta Milestone-1 Speedup Sweep — Round 2 (`V000..V028`, ZERO overlap with @scout-2 / @scout-3!).

Targets:
1. V018 BoB:S1 King Bob-omb follow-up (already 1,262f = -33f vs US; focus right on throw fight + star spawn!)
2. V011 WF:S1 Whomp King arena-locked (from c_en+460 so search cannot detour to WF:S6!)
3. V000 VCutM 8 Red Coins (`stars:1@16.1`, 834f) & V000 CCM:S1 Slide (`stars:2@6.1`, 843f)
4. V017 BoB:S6 Chain Chomp (`874f`, +4f vs US 870f)
5. V022 BoB:S5 Wings to Sky (`1,048f`) & V020 BoB:S3 Island in Sky (`834f`)
6. V015 WF:S5 Caged Island (`676f`) & V012 WF:S2 Top of Fortress (`714f`)
7. V025 BBH:S4 Merry-Go-Round (`850f`)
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


def run_segment(gen, hdr, base_pads, name: str, sp_from: int, v_start: int, v_exit: int, exit_lv: int, exit_ar: int, end_st: int, delta_mask, minutes: float = 1.5):
    wdir = os.path.join(OUT_ROOT, f"work_{name}")
    shutil.rmtree(wdir, ignore_errors=True)
    os.makedirs(wdir, exist_ok=True)
    seed_m64 = os.path.join(wdir, "seed.m64")
    best_m64 = os.path.join(wdir, "best.m64")
    jp_core.save_m64(seed_m64, hdr, base_pads[:v_exit])
    fix_jp_m64_header(seed_m64)

    goal = f"stars:{end_st}@{exit_lv}.{exit_ar}"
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
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

    cmd = [
        ATLAS_BIN, STAR120_JP, f"{minutes:.2f}", "91",
        "--mode", "speedup",
        "--rom", jp_core.JP_ROM,
        "--load-m64", seed_m64,
        "--out", wdir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{name}] dur={v_exit-v_start}f sp_from={sp_from} -> {v_exit} goal={goal} ({minutes:.2f}m, 4T) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    dt = time.time() - t0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial", "best=", "exported", "done:"))][-3:]
    print(f"  done in {dt:.1f}s (rc={proc.returncode}): {' | '.join(tail)}", flush=True)

    rec = {"name": name, "orig_dur": v_exit - v_start, "orig_exit": v_exit, "new_exit": v_exit, "saved_f": 0, "verified": False}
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
    hdr_v18, pads_v18 = jp_core.load_m64(os.path.join(OUT_ROOT, "v018_bob_s1_king_fast.m64"))

    results = []
    tot_saved = 0

    # 1. V018 BoB:S1 King Bob-omb follow-up (already 1,262f = -33f vs US; focus on fight + star grab from 22806+650!)
    results.append(run_segment(gen, hdr_v18, pads_v18, "v018_bob_s1_r2", 22806 + 650, 22806, len(pads_v18), 6, 1, 21, None, 1.5))

    # 2. V011 WF:S1 Whomp King arena-locked (start at f_enter + 480 right at Whomp King arena so it can ONLY kill Whomp King!)
    vs, c_en, v_ex, ex_lv, ex_ar, end_st, dm = find_visit_bounds(gen, pads_v26, 10)
    results.append(run_segment(gen, hdr_v26, pads_v26, "v011_wf_s1_arena", c_en + 480, vs, v_ex, ex_lv, ex_ar, end_st, dm, 1.5))

    # 3. V000 VCutM 8 Red Coins (1784 -> 2618, stars:1@16.1) & V000 CCM:S1 Slide (3327 -> 4171, stars:2@6.1)
    results.append(run_segment(gen, hdr_v26, pads_v26, "v000_vcutm_reds", 1780, 0, 2619, 16, 1, 1, None, 1.5))
    results.append(run_segment(gen, hdr_v26, pads_v26, "v000_ccm_s1_slide", 3322, 0, 4171, 6, 1, 2, None, 1.5))

    # 4. Remaining untouched M1 visits (V017 BoB:S6, V019/V020 BoB:S5/S3, V015 WF:S5, V012 WF:S2, V025 BBH:S4)
    for name, tidx in [
        ("v017_bob_s6_chomp", 16),
        ("v022_bob_s5_wings", 19),
        ("v020_bob_s3_sky",   20),
        ("v015_wf_s5_cage",   14),
        ("v012_wf_s2_top",    11),
        ("v025_bbh_s4_mgr",   24),
    ]:
        vs, c_en, v_ex, ex_lv, ex_ar, end_st, dm = find_visit_bounds(gen, pads_v26, tidx)
        results.append(run_segment(gen, hdr_v26, pads_v26, name, max(vs, c_en - 5), vs, v_ex, ex_lv, ex_ar, end_st, dm, 1.25))

    tot_saved = sum(r["saved_f"] for r in results)
    json.dump({"round2_saved_f": tot_saved, "results": results}, open(os.path.join(OUT_ROOT, "leaderboard_r2.json"), "w"), indent=2)
    print(f"\n=== ROUND 2 COMPLETE: total saved = -{tot_saved}f ===", flush=True)


if __name__ == "__main__":
    main()
