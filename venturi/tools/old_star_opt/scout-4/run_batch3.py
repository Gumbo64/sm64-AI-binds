import os, sys, json, time, shutil, struct, ctypes, random, subprocess
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-4")
import jp_core
from sm64_binds import SM64GameGenerator
from subzero_sweep_driver import verify_and_audit, load_ledger, save_ledger, BANK_DIR, ATLAS_BIN, ATLAS_JSON, JP_ROM

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
gen = SM64GameGenerator.from_file(JP_ROM)

def first_hit(pads, n0, end_l, end_a, end_st):
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    st_f = None; z_f = None
    for i, p in enumerate(pads, 1):
        g.step_game(p)
        if i > n0:
            if s.stars >= end_st and st_f is None: st_f = i
            if (end_st == 0 or st_f is not None) and s.level == end_l and s.area == end_a and z_f is None:
                z_f = i
    return st_f, z_f

def run_targeted(spec):
    vi = spec["vi"]; slug = spec["slug"]
    seed_m64 = spec["seed_m64"]; prev_m64 = spec["prev_m64"]
    us_dur = spec["us_dur"]; minutes = spec["minutes"]
    _, prev_pads = jp_core.load_m64(prev_m64)
    _, seed_pads = jp_core.load_m64(seed_m64)
    n0 = len(prev_pads); n1 = len(seed_pads)
    so, zo = first_hit(seed_pads, n0, spec["end_l"], spec["end_a"], spec["end_st"])
    orig_z_dur = zo - n0

    work_dir = f"{ROOT}/runs/scout_scout-4_b3_v{vi:03d}"
    if os.path.exists(work_dir): shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = f"{work_dir}/best.m64"

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_SPEED_FROM"] = str(spec["speed_from"])
    env["OSS_SPEED_TO"] = str(spec["speed_to"])
    env["OSS_PROP"] = "0.35"
    env["OSS_CORRIDOR"] = str(spec.get("corridor", 0))
    env["OSS_SPEED_EXPLORE"] = str(spec.get("explore", 0.35))

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, ATLAS_JSON, f"{minutes:.2f}", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
        "--rom", JP_ROM,
    ]
    print(f"\n=== [V{vi:03d} {slug}] orig_z_dur={orig_z_dur}f (US={us_dur}f, d={orig_z_dur-us_dur:+d}f) win=[{spec['speed_from']}..{spec['speed_to']}] {minutes:.2f}m ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
    dt = time.time() - t0
    if not os.path.exists(best_m64):
        print(f"  no best.m64 (rc={proc.returncode}, {dt:.1f}s)", flush=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        return
    _, cand_pads = jp_core.load_m64(best_m64)
    sn, zn = first_hit(cand_pads, n0, spec["end_l"], spec["end_a"], spec["end_st"])
    if zn is None:
        print(f"  cand did not reach end zone ({dt:.1f}s)", flush=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        return
    new_z_dur = zn - n0
    real_saved = zn - zo
    print(f"  done {dt:.1f}s: orig_z={zo} -> new_z={zn} (REAL_SAVED={real_saved:+d}f | new_z_dur={new_z_dur}f vs US {us_dur}f: {new_z_dur-us_dur:+d}f)", flush=True)

    if real_saved < 0:
        ok, info = verify_and_audit(best_m64, prev_m64, spec["end_l"], spec["end_a"], spec["end_st"])
        print(f"  VERIFY ok={ok}: {info}", flush=True)
        if ok and info["inv_rng"] == 10 and (info["inv_gt"] == 10 or spec.get("allow_gt_phased", False)):
            tag = "subzero" if new_z_dur < us_dur else "fast"
            out_path = f"{BANK_DIR}/v{vi:03d}_{slug}_{tag}.m64"
            shutil.copyfile(best_m64, out_path)
            led = load_ledger()
            led["entries"][f"V{vi:03d}"] = {
                "vi": vi, "slug": slug, "m64": out_path, "prev_m64": prev_m64,
                "us_dur": us_dur, "orig_z_dur": orig_z_dur, "new_z_dur": new_z_dur,
                "real_saved": real_saved, "delta_vs_us": new_z_dur - us_dur, **info,
            }
            save_ledger(led)
            print(f"  *** BANKED {out_path}: REAL_SAVED={real_saved:+d}f, new_z_dur={new_z_dur}f, RNG={info['inv_rng']}/10 GT={info['inv_gt']}/10 RNG+GT={info['inv_rng_gt']}/10 ***", flush=True)
    shutil.rmtree(work_dir, ignore_errors=True)

SPECS = [
    # 1. V107 BitS: tight window on rel=520..610 (+7f reconv!)
    {
        "vi": 107, "slug": "bits_s1_reconv_win",
        "seed_m64": f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v106.m64",
        "us_dur": 1892, "speed_from": 148360, "speed_to": 148490,
        "end_l": 34, "end_a": 1, "end_st": 97, "minutes": 2.5,
    },
    # 2. V037 Bowser 2: active fight window (r=240..560)
    {
        "vi": 37, "slug": "bowser2",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v037.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v036.m64",
        "us_dur": 1056, "speed_from": 71245, "speed_to": 71700,
        "end_l": 6, "end_a": 3, "end_st": 41, "minutes": 2.0,
    },
    # 3. V048 LLL:S3: +11f -> ALREADY saw -9f in Batch 1 (GT-phased LLL course, 10/10 RNG!)
    {
        "vi": 48, "slug": "lll_s3_puzzle",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v048.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v047.m64",
        "us_dur": 560, "speed_from": 90555, "speed_to": 91124,
        "end_l": 6, "end_a": 3, "end_st": 52, "minutes": 2.0,
        "allow_gt_phased": True,
    },
    # 4. V095 RR:S2
    {
        "vi": 95, "slug": "rr_s2_house",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v095.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v094.m64",
        "us_dur": 785, "speed_from": 142040, "speed_to": 142786,
        "end_l": 6, "end_a": 2, "end_st": 91, "minutes": 1.2,
    },
    # 5. V097 RR:S1
    {
        "vi": 97, "slug": "rr_s1_cruiser",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v097.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v096.m64",
        "us_dur": 861, "speed_from": 142935, "speed_to": 143647,
        "end_l": 6, "end_a": 2, "end_st": 92, "minutes": 1.2,
    },
    # 6. V099 RR:S5
    {
        "vi": 99, "slug": "rr_s5_swing",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v099.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v098.m64",
        "us_dur": 678, "speed_from": 144790, "speed_to": 145317,
        "end_l": 6, "end_a": 2, "end_st": 94, "minutes": 1.2,
    },
]

if __name__ == "__main__":
    for sp in SPECS:
        run_targeted(sp)
    print("\n=== BATCH 3 COMPLETE ===")
    print(json.dumps(load_ledger(), indent=2))
