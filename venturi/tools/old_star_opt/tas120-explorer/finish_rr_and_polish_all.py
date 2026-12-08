#!/usr/bin/env python3
"""1) Solve the last 2 edges (3f_ttc_to_rr, 3f_wmotr_to_rr) with Painting::Enter=0 + WallKick/Guide 7310M.
2) Polish ALL 11 #195 hub edges with --mode speedup --load-m64 (0.55m each, 1T nice -n 10).
3) Clean scratch files, run unified Frame-0 JP WASM verification across all 11 edges, and write edges.json!
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import jp_core as jc
import solve_hub_matrix as hm
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = hm.ATLAS_BIN
CHAIN_DIR = hm.CHAIN_DIR
OUT_ROOT = hm.OUT_ROOT

# Critical fix for RR: Painting::Enter=0 so search does NOT dive back into the closer TTC clock!
W_RR_CLEAN = {
    "Painting::Enter": 0.0,
    "WarpHole::*": 95.0,
    "SecretEntrance::*": 95.0,
    "WallKick::Climb": 95.0,
    "TripleJumpWallKick::Climb": 95.0,
    "TtcClock::*": 0.0,
    "TtcClock::EnterAt": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
}


def extend_to_idle_in_zone(jp_gen, pads, target_L, target_A):
    """Ensure the seed passed to --mode speedup --load-m64 reaches !busy() inside (target_L, target_A)."""
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    out = list(pads)
    for p in out:
        g.step_game(p)
    for k in range(120):
        if sj.level == target_L and sj.area == target_A and not sj.busy():
            break
        p = GamePad(0x8000 if (sj.act_select and k % 2 == 0) else 0, 0, 0)
        g.step_game(p)
        out.append(p)
    return out


def solve_rr_edge(jp_gen, hdr_jp, edge, start_m64, seed_m64, mins=1.00):
    _, pre_pads = jc.load_m64(os.path.join(CHAIN_DIR, start_m64))
    _, seed_pads = jc.load_m64(seed_m64)
    start_f = len(pre_pads)
    seed_f = len(seed_pads)
    start_stars, _, _, _ = hm.get_checkpoint_state(jp_gen, pre_pads)

    work = os.path.join(OUT_ROOT, f"_work_rr_{edge}")
    if os.path.exists(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    atlas_path = os.path.join(work, "atlas.json")
    best_m64 = os.path.join(work, "best.m64")
    hm.make_edge_atlas(atlas_path, "Upstairs_74to118", "Course_RR", start_stars, W_RR_CLEAN)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(seed_f)
    env["OSS_TRIAL_GOAL"] = "zone:15.1"

    t0 = time.time()
    proc = subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{mins:.2f}", "1",
            "--mode", "explore",
            "--seed", seed_m64,
            "--guide-m64", jc.US_M64,
            "--guide-rom", jc.US_ROM,
            "--guide-from", "112800",
            "--guide-to", "113060",
            "--out", work,
            "--export-m64", best_m64,
        ],
        cwd=BASE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    if not os.path.exists(best_m64):
        print(f"[{edge}] NO best.m64 ({time.time()-t0:.1f}s)\n" + "\n".join(proc.stdout.splitlines()[-8:]), flush=True)
        return False
    _, raw = jc.load_m64(best_m64)
    trimmed, end_f = hm.trim_to_target(jp_gen, raw, start_f, 15, 1)
    if trimmed is None:
        print(f"[{edge}] MISS L15A1 raw={len(raw)} ({time.time()-t0:.1f}s)\n" + "\n".join(proc.stdout.splitlines()[-8:]), flush=True)
        return False
    out_m64 = os.path.join(OUT_ROOT, f"{edge}.m64")
    jc.save_m64(out_m64, hdr_jp, trimmed)
    shutil.rmtree(work, ignore_errors=True)
    print(f"[{edge}] SOLVED L15A1!! dur={end_f - start_f}f ({time.time()-t0:.1f}s)", flush=True)
    return True


def speedup_polish_edge(jp_gen, hdr_jp, spec, mins=0.55):
    edge, batch, start_m64, hub_facet, course_facet, target_L, target_A, kind, extra_w = spec
    out_m64 = os.path.join(OUT_ROOT, f"{edge}.m64")
    if not os.path.exists(out_m64):
        print(f"[POLISH {edge}] SKIP (missing {out_m64})", flush=True)
        return
    if edge == "3f_ttc_to_wmotr":
        print(f"[POLISH {edge}] SKIP (already 269f WR from v106)", flush=True)
        return

    _, pre_pads = jc.load_m64(os.path.join(CHAIN_DIR, start_m64))
    _, cur_pads = jc.load_m64(out_m64)
    start_f = len(pre_pads)
    start_stars, _, _, _ = hm.get_checkpoint_state(jp_gen, pre_pads)

    # For bsmt_lll_to_lobby, polish the v052 -> L22A1 entry first, then re-append optimal Pause->Exit!
    if kind == "lll_pause_exit":
        cur_entry, _ = hm.trim_to_target(jp_gen, cur_pads, start_f, 22, 1)
        if cur_entry is None:
            return
        cur_load_pads = extend_to_idle_in_zone(jp_gen, cur_entry, 22, 1)
        cur_dur_cmp = len(cur_pads) - start_f
    else:
        cur_load_pads = extend_to_idle_in_zone(jp_gen, cur_pads, target_L, target_A)
        cur_dur_cmp = len(cur_pads) - start_f

    work = os.path.join(OUT_ROOT, f"_work_sp_{edge}")
    if os.path.exists(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    load_m64 = os.path.join(work, "load.m64")
    best_m64 = os.path.join(work, "best.m64")
    atlas_path = os.path.join(work, "atlas.json")
    jc.save_m64(load_m64, hdr_jp, cur_load_pads)
    w_use = W_RR_CLEAN if target_L == 15 else extra_w
    hm.make_edge_atlas(atlas_path, hub_facet, course_facet, start_stars, w_use)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_SPEED_FROM"] = str(start_f)
    env["OSS_SPEED_TO"] = str(len(cur_load_pads))
    env["OSS_TRIAL_GOAL"] = f"zone:{target_L}.{target_A}"

    t0 = time.time()
    proc = subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{mins:.2f}", "1",
            "--mode", "speedup",
            "--load-m64", load_m64,
            "--out", work,
            "--export-m64", best_m64,
        ],
        cwd=BASE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    if not os.path.exists(best_m64):
        print(f"[POLISH {edge}] no best.m64 ({time.time()-t0:.1f}s), kept {cur_dur_cmp}f\n" + "\n".join(proc.stdout.splitlines()[-4:]), flush=True)
        shutil.rmtree(work, ignore_errors=True)
        return
    _, raw = jc.load_m64(best_m64)
    trimmed, end_f = hm.trim_to_target(jp_gen, raw, start_f, target_L, target_A)
    if trimmed is None:
        print(f"[POLISH {edge}] trim miss ({time.time()-t0:.1f}s), kept {cur_dur_cmp}f", flush=True)
        shutil.rmtree(work, ignore_errors=True)
        return
    if kind == "lll_pause_exit":
        cand_pads, ok_exit = hm.append_lll_pause_exit(jp_gen, trimmed)
        if not ok_exit:
            print(f"[POLISH {edge}] pause-exit miss, kept {cur_dur_cmp}f", flush=True)
            shutil.rmtree(work, ignore_errors=True)
            return
    else:
        cand_pads = trimmed

    new_dur = len(cand_pads) - start_f
    if new_dur < cur_dur_cmp:
        jc.save_m64(out_m64, hdr_jp, cand_pads)
        print(f"[POLISH {edge}] IMPROVED!! {cur_dur_cmp}f -> {new_dur}f (saved {cur_dur_cmp - new_dur}f!) in {time.time()-t0:.1f}s", flush=True)
    else:
        print(f"[POLISH {edge}] kept {cur_dur_cmp}f (cand={new_dur}f) in {time.time()-t0:.1f}s", flush=True)
    shutil.rmtree(work, ignore_errors=True)


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))

    # Step 1: Solve the last 2 RR edges if not present yet
    for edge, start_m64, seed_name in [
        ("3f_ttc_to_rr", "v100.m64", "_seed_3f_ttc_to_rr.m64"),
        ("3f_wmotr_to_rr", "v106.m64", "_seed_3f_wmotr_to_rr.m64"),
    ]:
        if not os.path.exists(os.path.join(OUT_ROOT, f"{edge}.m64")):
            solve_rr_edge(jp_gen, hdr_jp, edge, start_m64, os.path.join(OUT_ROOT, seed_name), mins=1.00)

    # Step 2: --mode speedup --load-m64 polish ALL edges!
    for spec in hm.EDGES:
        speedup_polish_edge(jp_gen, hdr_jp, spec, mins=0.55)

    # Step 3: Clean scratch files (_seed_*, _work_*)
    for fn in os.listdir(OUT_ROOT):
        if fn.startswith("_seed_") or fn.startswith("_work_"):
            p = os.path.join(OUT_ROOT, fn)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)

    # Step 4: Unified Frame-0 JP WASM verification across ALL 11 edges + write edges.json!
    print("\n================ FINAL FRAME-0 JP WASM VERIFICATION ================", flush=True)
    records = []
    for spec in hm.EDGES:
        edge, batch, start_m64, hub_facet, course_facet, target_L, target_A, kind, _ = spec
        out_m64 = os.path.join(OUT_ROOT, f"{edge}.m64")
        if not os.path.exists(out_m64):
            print(f"  [MISSING] {edge}", flush=True)
            continue
        _, pre_pads = jc.load_m64(os.path.join(CHAIN_DIR, start_m64))
        start_stars, _, _, spos = hm.get_checkpoint_state(jp_gen, pre_pads)
        final_L, final_A = (6, 1) if kind == "lll_pause_exit" else (target_L, target_A)
        ok, info = hm.verify_edge_frame0(jp_gen, pre_pads, out_m64, final_L, final_A, is_ttc=(final_L == 14))
        rec = {
            "edge": edge,
            "batch": batch,
            "m64": f"runs/hub_matrix/tas120-explorer/{edge}.m64",
            "start_m64": f"tools/jp_port/chain/{start_m64}",
            "start_stars": start_stars,
            "start_pos": spos,
            "verified": ok,
            **info,
        }
        records.append(rec)
        print(
            f"  [{edge:18s}] ok={ok} dur={info['dur_f']:4d}f (portal={str(info['portal_touch_dt']):>4s}, as={str(info['act_select_dt']):>4s}) "
            f"zone={info['end_zone']:4s} ttc={info['ttc_speed']}({info['ttc_speed_name']}) pos={info['end_pos']} rng={info['rng']}",
            flush=True,
        )
        assert ok, f"FAILED {edge}: {info}"

    edges_json = os.path.join(OUT_ROOT, "edges.json")
    with open(edges_json, "w") as f:
        json.dump({"edges": records}, f, indent=2)
    print(f"\nALL {len(records)}/{len(hm.EDGES)} VERIFIED PASS! Wrote {edges_json}", flush=True)


if __name__ == "__main__":
    main()
