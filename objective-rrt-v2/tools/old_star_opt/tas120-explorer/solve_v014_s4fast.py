#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> target +70..+180f, saving 175..285f!):
Two surgical 1T (nice -n 10) stages from chain/v014.m64:
  Stage A (0.75m): From f=20,266 (16*, 100c ALREADY collected, 8/8 reds ALREADY spawned at [4496,353,2470]!)
                   sprint straight downhill to S4 Red Coin Star -> L6A1!
                   (chain/v014 took 303f for this 2,400u downhill sprint; 2 long jumps = ~180f -> saves ~120f!)
  Stage B (1.75m): From f=19,975 (95c, 8/8 reds!) grab last 5c + 100c star right next to S4 -> grab S4 -> L6A1!
                   (saves up to ~250..290f total -> visit_delta ~+65..+105f!)
Both stages strictly verify Frame-0 JP WASM replay, exact 18,496/18,496 chain/v013.m64 prefix,
cs_wf == 0x4f (100c+S4), clean L6A1 exit (0x1926), and proper JP 0x400 header (0x4EAA3D0E/0x004A)!
"""
import copy, json, os, shutil, struct, subprocess, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 18496
US_VISIT_LEN = 1835
OLD_DELTA = 354


def make_wf_s4_atlas(work_dir: str, min_stars: int) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_WF":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = min_stars
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 100
            c["params"]["coin_step"] = 2
            # Drop WhompKing & generic non-red stars!
            c["children"] = [sub for sub in c.get("children", []) if sub["name"] in ("WFStar",)]
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Coins::ClusterTour": 48.0,
                        "Coins::Reach100": 48.0,
                        "Coins::Spawn100NearStar": 60.0,
                        "Enemy::Defeat": 42.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 90.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 30.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 90.0,
                        "Mission::ReachRedCoinStar": 95.0,
                        "Mission::ReachStar": 0.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 95.0
    dw["Star::Collect"] = 90.0
    path = os.path.join(work_dir, "v014_s4_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def verify_and_update(cand_pads, hdr_jp, pre13, jp_gen, opt_path, tag):
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    cut = None
    for f, p in enumerate(cand_pads):
        g.step_game(p)
        if f >= PRE_LEN + 500 and sj.stars == 17 and sj.course_stars[1] == 0x4F and sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
            cut = f + 1
            break
    if cut is None:
        print(f"  [{tag}] MISS: end L{sj.level}A{sj.area} st={sj.stars} cs_wf={hex(sj.course_stars[1])} f={len(cand_pads)}", flush=True)
        return None
    trimmed = cand_pads[:cut]
    tmp = os.path.join(OUT_ROOT, f"_tmp_v014_{tag}.m64")
    jc.save_m64(tmp, hdr_jp, trimmed)
    h2, p2 = jc.load_m64(tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= PRE_LEN and sv.level == 24 and sv.coins > max_c:
            max_c = sv.coins
    pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
    vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
    ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1 and not sv.in_save_menu()
    info = {
        "tag": tag, "ok": ok, "prefix_exact": pref_ok, "total_frames": len(p2),
        "visit_frames": vf, "visit_delta": vd, "frames_saved": OLD_DELTA - vd,
        "stars": sv.stars, "cs_wf": hex(sv.course_stars[1]), "max_coins": max_c,
        "level": sv.level, "area": sv.area, "pos": [round(x, 1) for x in sv.pos],
        "act": hex(sv.action), "rng": hex(sv.rng), "crc": hex(crc), "country": hex(cty),
    }
    print(f"  [{tag}] VERIFY: {json.dumps(info)}", flush=True)
    if ok:
        keep = True
        if os.path.exists(opt_path):
            _, oldp = jc.load_m64(opt_path)
            if len(oldp) <= len(p2):
                keep = False
        if keep:
            shutil.copy2(tmp, opt_path)
            print(f"  >>> NEW BEST {opt_path}: {len(p2)}f (visit_delta={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)
    return info


def run_stage(tag, seed_pads, min_stars, minutes, hdr_jp, pre13, jp_gen, opt_path):
    work_dir = os.path.join(OUT_ROOT, f"v014_{tag}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr_jp, seed_pads)
    atlas_path = make_wf_s4_atlas(work_dir, min_stars=min_stars)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{tag}] 1T nice -n 10 atlas_search from f={len(seed_pads)} (min_stars={min_stars}, {minutes}m) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial (", "exported ", "done:"))][-5:]
    for ln in tail:
        print(" ", ln, flush=True)
    print(f"  [{tag}] rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        verify_and_update(bp, hdr_jp, pre13, jp_gen, opt_path, tag)


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Stage A: Fast downhill sprint from f=20,266 (16* 100c already done -> ONLY S4 Red Coin Star!)
    # Notice min_stars=16 LOCKS atlas_search strictly to f >= 20,266 (ZERO wasted earlier cells!!)!
    run_stage("from16star_20266", v14_pads[:20266], 16, 0.75, hdr_jp, pre13, jp_gen, opt_path)

    # Stage B: From f=19,975 (95c, 8/8 reds -> grab last 5c + 100c star + S4!)
    run_stage("from95c_19975", v14_pads[:19975], 15, 1.75, hdr_jp, pre13, jp_gen, opt_path)


if __name__ == "__main__":
    main()
