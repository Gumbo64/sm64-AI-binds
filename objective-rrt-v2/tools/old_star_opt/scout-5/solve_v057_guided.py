#!/usr/bin/env python3
"""Drop-1+2 Human-Guided (--guide-m64 7310M --guide-rom baserom.us.z64) 1T nice -n 10 speedup
for #2 V057 SSL:100c+S6!
Loads runs/old_star_opt/tas120-explorer/v057_opt.m64 (112,135f, +5,394f) and tracks US 7310M
L8A1 (71268..72395) + L8A2 (72390..73558) with Drop-2 SSLOasisEnemies + SSLPillarNear + Tech::HyperFly
+ Shell::Drive + auto cross-game segment grafting!
Also auto-splices verbatim 1,179f L8A2 onto any improved TopHole (>=57c) L8A2 entry!
"""
import copy, json, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
OPT1_M64 = os.path.join(OBRRT_ROOT, "runs/old_star_opt/tas120-explorer/v057_opt.m64")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536
OLD_V057_DELTA = 9980

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
from sm64_binds import SM64GameGenerator


def make_drop2_guided_atlas(path):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61
            p["max_stars"] = 63
            p["grid_log2"] = 8
            p["y_grid_log2"] = 8
            p["key_coins"] = True
            p["coin_step"] = 3
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            # Keep ALL Drop-2 high-leverage facets!
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPillarNear", "SSLOasisEnemies", "SSLShellNear", "SSLPreTopHoleRng")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 6.0,
                        "PyramidPillar::Touch": 12.0,
                        "Tech::HyperFly": 85.0,
                        "Shell::Drive": 55.0,
                        "Shell::Ride": 35.0,
                        "Coins::ClusterTour": 55.0,
                        "Coins::Reach100": 50.0,
                        "Coins::Milestone": 35.0,
                        "Coin::Collect": 65.0,
                        "CoinFormation::Sweep": 55.0,
                        "Enemy::Defeat": 50.0,
                        "RedCoin::Next": 45.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "Pyramid::TopHole": 95.0,
                        "WarpHole::Enter": 95.0,
                        "PyramidPillar::Touch": 45.0,
                        "Tech::HyperFly": 75.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 180
            kept.append(c)
    kept.append({
        "kind": "Stage",
        "name": "Basement_SSL_Done",
        "params": {"level": 6, "area": 3, "min_stars": 63, "max_stars": 63, "grid_log2": 9, "stage_bonus": 260},
        "children": [],
    })
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    work_dir = os.path.join(OUT_RUNS, "v057_drop2_guided")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    atlas_json = os.path.join(work_dir, "atlas_drop2_guided.json")
    best_m64 = os.path.join(work_dir, "best.m64")
    make_drop2_guided_atlas(atlas_json)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SPEED_FROM"] = "104450"
    env["OSS_SPEED_TO"] = "110960"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_SELECT"] = "route"
    env["OSS_TRIAL_FROM"] = "104450"
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "3.00", "1",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", OPT1_M64,
        "--guide-m64", C.US_M64,
        "--guide-rom", C.US_ROM,
        "--guide-from", "71268",
        "--guide-to", "73558",
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print("Running 1T nice -n 10 Drop-1+2 --mode speedup --guide-m64 on V057 (180s)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=300)
    print(f"Done rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-18:]:
        print("  ", ln, flush=True)

    if not os.path.exists(best_m64):
        print("No best.m64 exported!", flush=True)
        return

    _, bpads = C.load_m64(best_m64)
    # Check 1: Direct trimmed full-visit Frame-0 verify
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    first_done = None
    for f, p in enumerate(bpads):
        g.step_game(p)
        if f >= PRE_LEN and s.stars == 63 and s.course_stars[7] == 0x75 and s.level == 6 and s.area == 3 and not s.busy() and not s.in_save_menu():
            first_done = f + 1
            break
    print(f"DIRECT best.m64: len={len(bpads)} first_done={first_done} end_lvl={s.level}.{s.area} st={s.stars} cs_ssl=0x{s.course_stars[7]:02x}", flush=True)

    # Check 2: Splice verbatim 1,179f L8A2 if best.m64 entered TopHole >=57c!
    cand_splice = os.path.join(work_dir, "spliced_verified.m64")
    ok_sp, info_sp = S.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, cand_splice)
    print(f"VERBATIM L8A2 SPLICE: {json.dumps(info_sp)}", flush=True)

    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    best_total = 112135
    if ok_sp and info_sp["total_frames"] < best_total:
        best_total = info_sp["total_frames"]
        shutil.copyfile(cand_splice, out_path)
        print(f"*** NEW BEST V057 OPT2 (spliced): {best_total}f (delta={info_sp['visit_delta']:+d}f, saved {info_sp['saved_vs_opt1']}f vs opt1 / {info_sp['saved_vs_chain']}f vs chain!) -> {out_path} ***", flush=True)
    if first_done is not None and bpads[:PRE_LEN] == pads56 and first_done < best_total:
        C.save_m64(out_path, hdr56, bpads[:first_done])
        v_delta = (first_done - PRE_LEN) - US_VISIT_LEN
        print(f"*** NEW BEST V057 OPT2 (direct): {first_done}f (delta={v_delta:+d}f, saved {112135 - first_done}f vs opt1 / {OLD_V057_DELTA - v_delta}f vs chain!) -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
