#!/usr/bin/env python3
"""
Targeted 1T nice-10 V078 THI:S4 sub-zero probe:
  1) Explore [58, 56, 57, 59, 60] (581u shorter TSP!) from abs=132356 (right at Secret #3) with BLJ enabled.
  2) Speedup from best (or from chain/v078.m64 with BLJ enabled on post-secret flight & approach).
  3) Verify Frame-0 + 30/30 RNG+GT invariance (10 RNG, 10 GT, 10 RNG+GT).
"""
import json, os, sys, struct, subprocess, time
sys.path.insert(0, os.path.abspath("tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero"
WORK = f"{ROOT}/runs/scout_scout-1_v078_tsp"
os.makedirs(OUT_BASE, exist_ok=True)
os.makedirs(WORK, exist_ok=True)

ATLAS_BIN = f"{ROOT}/target/release/atlas_search"
PREV_M64 = f"{ROOT}/tools/jp_port/chain/v077.m64"
BASE_M64 = f"{ROOT}/tools/jp_port/chain/v078.m64"
US_DUR = 911  # US 7310M V078 tot=911f (265f hub + 646f crs)

def verify_30(m64_path, prev_len, crs_idx, star_bit, label):
    if not os.path.exists(m64_path):
        print(f"[{label}] missing {m64_path}")
        return None
    _, pads = C.load_m64(m64_path)
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    for p in pads[:prev_len]:
        g.step_game(p)
    st0 = s.stars
    mem0 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    tail = list(pads[prev_len:])

    def run(rv=None, gd=0):
        gx = gen.create_game()
        buf = bytearray(mem0)
        if rv is not None:
            struct.pack_into("<H", buf, C.JP["gRandomSeed16"], rv & 0xFFFF)
        if gd != 0:
            gt0 = struct.unpack_from("<I", buf, C.JP["gGlobalTimer"])[0]
            struct.pack_into("<I", buf, C.JP["gGlobalTimer"], (gt0 + gd) & 0xFFFFFFFF)
        gx.memory.write(gx.store, bytes(buf), 0)
        sx = C.FastState(gx, C.JP)
        for k, p in enumerate(tail):
            gx.step_game(p)
            sb = bytes(gx.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
            if sx.level == 6 and sx.area == 2 and (sb[crs_idx] & star_bit) == star_bit and sx.stars > st0 and sx.action in (0x1926, 0x1928, 0x192b, 0x192d):
                return k + 1
        return -1

    d0 = run()
    if d0 < 0:
        print(f"[{label}] FAIL baseline! len={len(tail)} end_check failed")
        return None
    rngs = [0x0000, 0x1234, 0x3456, 0x5678, 0x789a, 0x9abc, 0xabcd, 0xcdef, 0xdead, 0xbeef]
    gts  = [1, 2, 3, 5, 7, 11, 13, 17, 19, 29]
    ok_r = sum(1 for r in rngs if run(r, 0) > 0)
    ok_g = sum(1 for d in gts if run(None, d) > 0)
    ok_b = sum(1 for r, d in zip(rngs, gts) if run(r, d) > 0)
    print(f"[{label}] dur={d0}f (vs US {US_DUR}f: {d0-US_DUR:+d}f) | 30/30: RNG={ok_r}/10 GT={ok_g}/10 RNG+GT={ok_b}/10")
    return {"dur": d0, "delta": d0 - US_DUR, "rng": ok_r, "gt": ok_g, "both": ok_b, "path": m64_path}

def make_env(trial_from, speed_from=None, explore_frac=0.45):
    env = os.environ.copy()
    env.update({
        "RAYON_NUM_THREADS": "1",
        "OSS_SAVE_BUDGET_MB": "256",
        "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": C.JP_ROM,
        "OSS_TRIAL_FROM": str(trial_from),
        "OSS_TRIAL_GOAL": "stars:79@6.2",
        "OSS_CORRIDOR": "0",
        "OSS_SPEED_EXPLORE": str(explore_frac),
        "OBRRT_GEO": "1",
    })
    if speed_from is not None:
        env["OSS_SPEED_FROM"] = str(speed_from)
    return env

def run_atlas(mode, atlas_dict, seed_m64, out_dir, secs, trial_from, speed_from=None, explore_frac=0.45):
    os.makedirs(out_dir, exist_ok=True)
    ap = f"{out_dir}/atlas.json"
    with open(ap, "w") as f:
        json.dump(atlas_dict, f, indent=2)
    mins = secs / 60.0
    best_m64 = f"{out_dir}/best.m64"
    cmd = [
        "nice", "-n", "10", ATLAS_BIN, ap, f"{mins:.2f}", "1",
        "--mode", mode,
        "--load-m64", seed_m64,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n>>> Running {mode} ({secs}s) -> {out_dir}", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, env=make_env(trial_from, speed_from, explore_frac), capture_output=True, text=True)
    print(f"    exit={r.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (r.stdout + "\n" + r.stderr).splitlines()[-12:]:
        if ln.strip():
            print("    |", ln, flush=True)
    return best_m64

if __name__ == "__main__":
    _, p77 = C.load_m64(PREV_M64)
    prev_len = len(p77)
    print(f"Baseline verify chain/v078 (prev={prev_len}):")
    verify_30(BASE_M64, prev_len, 12, 0x08, "chain_v078")

    # Mode 1: Speedup chain/v078 with FULL BLJ/hyperwalk from abs=132350 (Secret #3 onward -> post-secret flight!)
    # AND test full-course speedup from abs=131831!
    atlas_v078_blj = {
        "name": "v078_thi_s4_blj",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Mario::GoToCastle"],
            "directive_weights": {"Star::Collect": 90.0, "Mission::ReachStar": 45.0, "Cannon::Enter": 0.0}
        },
        "atlas": {
            "kind": "Root",
            "name": "Root_v078",
            "params": {"grid_log2": 10},
            "children": [
                {
                    "kind": "Stage", "name": "Hub_Enter",
                    "params": {"level": 6, "area": 2, "min_stars": 78, "max_stars": 78, "grid_log2": 8, "y_grid_log2": 8, "stage_bonus": 10},
                    "children": []
                },
                {
                    "kind": "Stage", "name": "THI_S4_Tiny",
                    "params": {"level": 13, "area": 2, "min_stars": 78, "max_stars": 78, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 60},
                    "children": [
                        {"kind": "StarCollect", "name": "THI_S4_Star", "params": {"max_dist": 2500}}
                    ]
                },
                {
                    "kind": "Stage", "name": "Hub_Done",
                    "params": {"level": 6, "area": 2, "min_stars": 79, "max_stars": 79, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 350},
                    "children": []
                }
            ]
        }
    }

    # First: cut seed at abs=132358 (right at Secret #3: 57!) and explore 59 -> 60 -> Star with BLJ!
    _, p78 = C.load_m64(BASE_M64)
    seed_s3 = f"{WORK}/seed_at_s3.m64"
    hdr, _ = C.load_m64(BASE_M64)
    C.save_m64(seed_s3, hdr, p78[:132358])

    atlas_59_60 = {
        "name": "v078_thi_s4_59_60",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Mario::GoToCastle"],
            "directive_weights": {"Star::Collect": 95.0, "Mission::ReachStar": 50.0, "Cannon::Enter": 0.0}
        },
        "atlas": {
            "kind": "Root",
            "name": "Root_v078_tsp",
            "params": {"grid_log2": 10},
            "children": [
                {
                    "kind": "Stage", "name": "THI_59_60",
                    "params": {
                        "level": 13, "area": 2, "min_stars": 78, "max_stars": 78,
                        "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 60,
                        "progress": {
                            "kind": "thresholds",
                            "steps": [
                                {"min_y": 500.0, "bonus": 30},
                                {"min_y": 1050.0, "bonus": 70},
                                {"max_x": -900.0, "bonus": 110},
                                {"max_z": -1800.0, "bonus": 160},
                                {"max_z": -3500.0, "bonus": 220}
                            ]
                        }
                    },
                    "children": [
                        {"kind": "StarCollect", "name": "THI_S4_Star", "params": {"max_dist": 2500}}
                    ]
                },
                {
                    "kind": "Stage", "name": "Hub_Done",
                    "params": {"level": 6, "area": 2, "min_stars": 79, "max_stars": 79, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 350},
                    "children": []
                }
            ]
        }
    }

    best_tsp = run_atlas("explore", atlas_59_60, seed_s3, f"{WORK}/exp_59_60", 60, trial_from=132358)
    r_tsp = verify_30(best_tsp, prev_len, 12, 0x08, "v078_exp_59_60")

    # Also test speedup on chain/v078 from Secret #5 wake-up (abs=132443) and from course entry (abs=132139) with BLJ enabled!
    best_spd = run_atlas("speedup", atlas_v078_blj, BASE_M64, f"{WORK}/spd_blj_s5", 75, trial_from=prev_len, speed_from=132139, explore_frac=0.55)
    r_spd = verify_30(best_spd, prev_len, 12, 0x08, "v078_spd_blj_crs")

    if r_tsp and r_tsp["dur"] < 911:
        best_tsp_spd = run_atlas("speedup", atlas_v078_blj, best_tsp, f"{WORK}/spd_59_60", 75, trial_from=prev_len, speed_from=132139, explore_frac=0.50)
        verify_30(best_tsp_spd, prev_len, 12, 0x08, "v078_tsp_spd")
