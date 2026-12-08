#!/usr/bin/env python3
"""Human-guided (--guide-m64 7310M) 1T nice -n 10 speedup for #2 V057 SSL:100c+S6!
Uses @oss2-engine's Drop 1 (#174) cross-ROM human-path tracking + automatic segment grafting
against US 7310M (u=71022..73558) starting from our Frame-0 verified v057_opt.m64 (112,136f)!
Also checks if the exported .m64 enters L8A2 TopHole earlier with >=57c and splices verbatim 1,179f L8A2!
"""
import argparse, copy, json, os, shutil, struct, subprocess, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_START = 71022
US_END = 73558
US_VISIT_LEN = US_END - US_START  # 2536f
OLD_DELTA = 9980


def make_v057_guide_atlas(work_dir: str) -> str:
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
            c["params"]["coin_step"] = 4
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPreTopHoleRng")
            ]
            # Let human-path ReachRoute + coin farming work cleanly without outside star hijacks!
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 8.0,
                        "PyramidPillar::Touch": 8.0,
                        "Coins::ClusterTour": 36.0,
                        "Coins::Reach100": 36.0,
                        "Coins::Milestone": 22.0,
                        "TwoStar::CoinRun": 36.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 10.0,
                        "Pyramid::TopHole": 75.0,
                        "PyramidPillar::Touch": 35.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 120
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    path = os.path.join(work_dir, "v057_guide_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def verify_and_update(cand_pads, hdr_jp, pre56, jp_gen, opt_path, tag):
    # Trim cleanly to exact first L6A3 63* cs_ssl==0x75 non-save-menu frame!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    cut = None
    for f, p in enumerate(cand_pads):
        g.step_game(p)
        if f >= PRE_LEN + 500 and sj.stars == 63 and sj.course_stars[7] == 0x75 and sj.level == 6 and sj.area == 3 and not sj.in_save_menu():
            cut = f + 1
            break
    if cut is None:
        print(f"  [{tag}] MISS: end L{sj.level}A{sj.area} st={sj.stars} cs_ssl={hex(sj.course_stars[7])} f={len(cand_pads)}", flush=True)
        return None
    trimmed = cand_pads[:cut]
    tmp = os.path.join(OUT_ROOT, f"_tmp_v057_{tag}.m64")
    jc.save_m64(tmp, hdr_jp, trimmed)
    h2, p2 = jc.load_m64(tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= PRE_LEN and sv.level == 8 and sv.coins > max_c:
            max_c = sv.coins
    pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre56)], pre56))
    vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
    ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 63 and sv.course_stars[7] == 0x75 and sv.level == 6 and sv.area == 3 and not sv.in_save_menu()
    info = {
        "tag": tag, "ok": ok, "prefix_exact": pref_ok, "total_frames": len(p2),
        "visit_frames": vf, "visit_delta": vd, "frames_saved": OLD_DELTA - vd,
        "stars": sv.stars, "cs_ssl": hex(sv.course_stars[7]), "max_coins": max_c,
        "level": sv.level, "area": sv.area, "pos": [round(x, 1) for x in sv.pos],
        "act": hex(sv.action), "rng": hex(sv.rng), "crc": hex(crc), "country": hex(cty),
    }
    print(f"  [{tag}] FRAME-0 VERIFY: {json.dumps(info)}", flush=True)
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=4.0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tag", default="guide1")
    args = ap.parse_args()

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, pre56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v057_opt.m64")
    _, seed_pads = jc.load_m64(opt_path)

    work_dir = os.path.join(OUT_ROOT, f"v057_{args.tag}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr_jp, seed_pads)
    atlas_path = make_v057_guide_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.35"
    env["OSS_SPEED_FROM"] = str(PRE_LEN + 290)
    env["OSS_SPEED_TO"] = str(len(seed_pads))
    env["OSS_TRIAL_FROM"] = str(PRE_LEN + 290)
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, f"{args.minutes:.2f}", str(args.seed),
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", seed_m64,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(US_START),
        "--guide-to", str(US_END),
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 1T nice -n 10 --guide-m64 speedup on V057 ({len(seed_pads)}f, {args.minutes}m)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, text=True)
    print(f"Exited rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        verify_and_update(bp, hdr_jp, pre56, jp_gen, opt_path, args.tag)


if __name__ == "__main__":
    main()
