#!/usr/bin/env python3
"""Run 1T nice -n 10 atlas_search --mode speedup on verified v057_opt.m64 (112,136f, 63*, cs_ssl=0x75)
to cut the bloated L8A1 segment (104,495..110,957) directly!
Also checks if any new best.m64 enters L8A2 TopHole earlier with >=57c and splices verbatim 7310M L8A2 (1,179f).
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
PRE_LEN = 104205
US_VISIT_LEN = 2536


def make_speedup_atlas(work_dir: str) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 90
            c["params"]["coin_step"] = 5
            # Keep SSLCap, SSLPillars, SSLPreTopHoleRng (drop Klepto/SSLStar so no S2/S4!)
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPreTopHoleRng")
            ]
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 14.0,
                        "PyramidPillar::Touch": 14.0,
                        "Coins::ClusterTour": 34.0,
                        "Coins::Reach100": 34.0,
                        "Coins::Milestone": 22.0,
                        "TwoStar::CoinRun": 34.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 70.0,
                        "PyramidPillar::Touch": 40.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 120
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 48.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachHiddenStar": 0.0,
                    },
                },
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachHiddenStar": 0.0,
                        "Coins::ClusterTour": 36.0,
                        "Coins::Reach100": 36.0,
                        "Coins::Milestone": 22.0,
                        "TwoStar::CoinRun": 34.0,
                        "BlueCoinSwitch::Press": 32.0,
                        "BlueCoinSwitch::Run": 36.0,
                        "HiddenBlueCoin::Collect": 36.0,
                        "Coins::Spawn100NearStar": 36.0,
                        "Secrets::Tour": 14.0,
                        "SecretTrigger::Touch": 14.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 48.0,
                        "Secrets::Tour": 48.0,
                        "SecretTrigger::Touch": 48.0,
                        "Mission::ReachHiddenStar": 48.0,
                        "Mission::ReachStar": 24.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Secrets::Tour"] = 40.0
    dw["SecretTrigger::Touch"] = 40.0
    dw["Mission::ReachHiddenStar"] = 44.0
    path = os.path.join(work_dir, "v057_speedup_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def verify_f0(m64_path):
    hdr, pads = jc.load_m64(m64_path)
    _, pre_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    prefix_exact = (len(pads) >= len(pre_pads)) and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(pads[:len(pre_pads)], pre_pads)
    )
    crc, country = struct.unpack_from("<IH", hdr, 0xE4)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in pads: g.step_game(p)
    vf = len(pads) - PRE_LEN
    vd = vf - US_VISIT_LEN
    ok = (
        prefix_exact
        and crc == 0x4EAA3D0E and country == 0x004A
        and sj.stars == 63 and sj.course_stars[7] == 0x75
        and sj.level == 6 and sj.area == 3
        and not sj.busy() and not sj.in_save_menu()
    )
    return ok, {
        "ok": ok, "prefix_exact": prefix_exact, "total_frames": len(pads), "visit_frames": vf, "visit_delta": vd,
        "frames_saved": 9980 - vd, "stars": sj.stars, "cs_ssl": hex(sj.course_stars[7]),
        "level": sj.level, "area": sj.area, "pos": [round(x, 1) for x in sj.pos],
        "act": hex(sj.action), "rng": hex(sj.rng), "crc": hex(crc), "country": hex(country),
    }


def main():
    opt_path = os.path.join(OUT_ROOT, "v057_opt.m64")
    hdr, seed_pads = jc.load_m64(opt_path)
    work_dir = os.path.join(OUT_ROOT, "v057_speedup_pass2")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    shutil.copy2(opt_path, seed_m64)
    atlas_path = make_speedup_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_SPEED_FROM"] = "105400"
    env["OSS_SPEED_TO"] = str(len(seed_pads))
    env["OSS_TRIAL_FROM"] = str(PRE_LEN + 290)
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "6.00", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 1T nice -n 10 speedup on {opt_path} ({len(seed_pads)}f) for 6.0m...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, text=True)
    print(f"Speedup exited rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        cand = os.path.join(work_dir, "best_jp_hdr.m64")
        jc.save_m64(cand, hdr, bp)
        ok, info = verify_f0(cand)
        print("SPEEDUP VERIFY:", json.dumps(info), flush=True)
        if ok and info["total_frames"] < len(seed_pads):
            shutil.copy2(cand, opt_path)
            print(f">>> UPDATED {opt_path}: {len(seed_pads)}f -> {info['total_frames']}f (visit_delta={info['visit_delta']:+d}f, SAVED={info['frames_saved']:+d}f)!", flush=True)

if __name__ == "__main__":
    main()
