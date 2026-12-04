import os, sys, json, time, shutil, struct, ctypes, random, subprocess
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = f"{ROOT}/target/release/atlas_search"
ATLAS_JSON = f"{ROOT}/oss2/atlases/star120_jp.json"
JP_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64"
BANK_DIR = f"{ROOT}/runs/old_star_opt/scout-4/subzero_bank"
LEDGER_PATH = f"{BANK_DIR}/ledger.json"
os.makedirs(BANK_DIR, exist_ok=True)

def load_ledger():
    if os.path.exists(LEDGER_PATH):
        return json.load(open(LEDGER_PATH))
    return {"entries": {}}

def save_ledger(data):
    with open(LEDGER_PATH, "w") as f:
        json.dump(data, f, indent=2)

def verify_and_audit(m64_path, prev_path, exp_end_level, exp_end_area, exp_stars):
    hdr, pads = jp_core.load_m64(m64_path)
    _, prev_pads = jp_core.load_m64(prev_path)
    n0 = len(prev_pads)
    crc1, cc = struct.unpack_from("<IH", hdr, 0xE4)
    if len(hdr) != 0x400 or crc1 != 0x4EAA3D0E or cc != 0x004A:
        return False, {"err": f"bad_hdr {crc1:#x}/{cc:#x}"}
    pm = sum(1 for a, b in zip(pads[:n0], prev_pads)
             if a.button == b.button and a.stick_x == b.stick_x and a.stick_y == b.stick_y)
    if pm != n0:
        return False, {"err": f"prefix_mismatch {pm}/{n0}"}

    gen = SM64GameGenerator.from_file(JP_ROM)
    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    st0 = None
    for i, p in enumerate(pads, 1):
        g.step_game(p)
        if i == n0:
            st0 = gen.copy(g)
    ok_end = (s.level == exp_end_level and s.area == exp_end_area and s.stars >= exp_stars)
    if not ok_end:
        return False, {"err": f"bad_end L{s.level}A{s.area} st={s.stars} (exp L{exp_end_level}A{exp_end_area} st={exp_stars})"}
    exit_rng = f"0x{s.rng:04x}"
    exit_act = f"0x{s.action:08x}"
    dur = len(pads) - n0

    # #211 10-trial RNG, GT, RNG+GT invariance at n0
    tail = pads[n0:]
    rng_addr = jp_core.JP["gRandomSeed16"]
    gt_addr = jp_core.JP["gGlobalTimer"]
    inv = {}
    for mode in ("RNG", "GT", "RNG+GT"):
        rgen = random.Random(21100 + {"RNG": 1, "GT": 2, "RNG+GT": 3}[mode])
        passed = 0
        for _ in range(10):
            gen.copy_to(st0, g); s.refresh_base()
            if "RNG" in mode:
                ctypes.c_uint16.from_address(s.base + rng_addr).value = rgen.randrange(0, 65536)
            if "GT" in mode:
                ctypes.c_uint32.from_address(s.base + gt_addr).value = 100000 + rgen.randrange(0, 200000)
            for p in tail:
                g.step_game(p)
            if s.level == exp_end_level and s.area == exp_end_area and s.stars >= exp_stars:
                passed += 1
        inv[mode] = passed

    return True, {
        "len": len(pads),
        "prefix_len": n0,
        "dur": dur,
        "end_zone": f"L{exp_end_level}A{exp_end_area}",
        "end_stars": exp_stars,
        "exit_act": exit_act,
        "exit_rng": exit_rng,
        "inv_rng": inv["RNG"],
        "inv_gt": inv["GT"],
        "inv_rng_gt": inv["RNG+GT"],
    }

def run_visit(spec, minutes=1.8):
    vi = spec["vi"]
    slug = spec["slug"]
    seed_m64 = spec["seed_m64"]
    prev_m64 = spec["prev_m64"]
    us_dur = spec["us_dur"]
    orig_best_dur = spec["orig_best_dur"]
    from_off = spec.get("from_off", 2)

    _, prev_pads = jp_core.load_m64(prev_m64)
    _, seed_pads = jp_core.load_m64(seed_m64)
    n0 = len(prev_pads)
    n1 = len(seed_pads)
    seed_dur = n1 - n0

    work_dir = f"{ROOT}/runs/scout_scout-4_sz_v{vi:03d}"
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = f"{work_dir}/best.m64"

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_SPEED_FROM"] = str(n0 + from_off)
    env["OSS_SPEED_TO"] = str(n1)
    env["OSS_PROP"] = "0.35"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.35"

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, ATLAS_JSON, f"{minutes:.2f}", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
        "--rom", JP_ROM,
    ]
    print(f"\n=== [V{vi:03d} {slug}] seed_dur={seed_dur}f (US={us_dur}f, d={seed_dur-us_dur:+d}f) | {minutes:.2f}m 1T ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
    dt = time.time() - t0
    cand_m64 = best_m64 if os.path.exists(best_m64) else seed_m64
    _, cand_pads = jp_core.load_m64(cand_m64)
    cand_dur = len(cand_pads) - n0
    print(f"  done in {dt:.1f}s (rc={proc.returncode}): cand_dur={cand_dur}f (vs seed {cand_dur-seed_dur:+d}f | vs US {cand_dur-us_dur:+d}f | vs orig_best {cand_dur-orig_best_dur:+d}f)", flush=True)

    # Verify if cand_dur < orig_best_dur OR (cand_dur < us_dur and cand_dur <= seed_dur)
    if cand_dur < orig_best_dur:
        ok, info = verify_and_audit(cand_m64, prev_m64, spec["end_l"], spec["end_a"], spec["end_st"])
        print(f"  VERIFY ok={ok}: {info}", flush=True)
        if ok and info["inv_rng_gt"] == 10 and info["inv_rng"] == 10 and info["inv_gt"] == 10:
            out_path = f"{BANK_DIR}/v{vi:03d}_{slug}.m64"
            shutil.copyfile(cand_m64, out_path)
            led = load_ledger()
            led["entries"][f"V{vi:03d}"] = {
                "vi": vi,
                "slug": slug,
                "m64": out_path,
                "prev_m64": prev_m64,
                "us_dur": us_dur,
                "orig_best_dur": orig_best_dur,
                "new_dur": info["dur"],
                "delta_vs_us": info["dur"] - us_dur,
                "saved_vs_orig": info["dur"] - orig_best_dur,
                **info,
            }
            save_ledger(led)
            print(f"  *** BANKED {out_path}: dur={info['dur']}f (vs US {info['dur']-us_dur:+d}f, saved {info['dur']-orig_best_dur:+d}f, 10/10 RNG+GT!) ***", flush=True)
        else:
            print(f"  [SKIP BANK] failed verify or <10/10 RNG+GT", flush=True)
    # Clean large work dir tree/saves to keep disk clean
    shutil.rmtree(work_dir, ignore_errors=True)

BATCH1 = [
    {
        "vi": 38, "slug": "castle_mips1_toad1",
        "seed_m64": f"{ROOT}/runs/old_star_opt/scout-1/v038_opt.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v037.m64",
        "us_dur": 1283, "orig_best_dur": 1264, "from_off": 200,
        "end_l": 7, "end_a": 2, "end_st": 43,
    },
    {
        "vi": 47, "slug": "castle_mips2",
        "seed_m64": f"{ROOT}/runs/scout_scout-4_subzero_v047/best.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v046.m64",
        "us_dur": 739, "orig_best_dur": 740, "from_off": 115,
        "end_l": 22, "end_a": 2, "end_st": 51,
    },
    {
        "vi": 48, "slug": "lll_s3_puzzle",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v048.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v047.m64",
        "us_dur": 560, "orig_best_dur": 571, "from_off": 2,
        "end_l": 6, "end_a": 3, "end_st": 52,
    },
    {
        "vi": 107, "slug": "bits_s1_reds",
        "seed_m64": f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v106.m64",
        "us_dur": 1892, "orig_best_dur": 1899, "from_off": 420,
        "end_l": 34, "end_a": 1, "end_st": 97,
    },
    {
        "vi": 51, "slug": "lll_s1_bigbully",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v051.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v050.m64",
        "us_dur": 814, "orig_best_dur": 814, "from_off": 240,
        "end_l": 6, "end_a": 3, "end_st": 55,
    },
    {
        "vi": 52, "slug": "lll_s2_bullies",
        "seed_m64": f"{ROOT}/tools/jp_port/chain/v052.m64",
        "prev_m64": f"{ROOT}/tools/jp_port/chain/v051.m64",
        "us_dur": 931, "orig_best_dur": 931, "from_off": 240,
        "end_l": 6, "end_a": 3, "end_st": 56,
    },
]

if __name__ == "__main__":
    for spec in BATCH1:
        run_visit(spec, minutes=1.8)
    print("\n=== BATCH 1 COMPLETE ===")
    print(json.dumps(load_ledger(), indent=2))
