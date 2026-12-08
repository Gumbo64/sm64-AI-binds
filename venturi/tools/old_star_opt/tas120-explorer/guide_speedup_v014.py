#!/usr/bin/env python3
"""Human-guided (--guide-m64 7310M) 1T nice -n 10 speedup for #13 V014 WF:100c+S4!
Uses @oss2-engine's Drop 1 (#174) cross-ROM human-path tracking + automatic segment grafting
against US 7310M (u=18161..19996) starting from our current best v014_opt.m64!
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
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = US_END - US_START  # 1835f
OLD_DELTA = 354


def make_v014_guide_atlas(work_dir: str) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_WF":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 90
            c["params"]["coin_step"] = 4
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 90.0
    path = os.path.join(work_dir, "v014_guide_atlas.json")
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
    ap.add_argument("--minutes", type=float, default=2.5)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--tag", default="guide1")
    args = ap.parse_args()

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")
    seed_src = opt_path if os.path.exists(opt_path) else os.path.join(BASE, "tools/jp_port/chain/v014.m64")
    _, seed_pads = jc.load_m64(seed_src)

    work_dir = os.path.join(OUT_ROOT, f"v014_{args.tag}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr_jp, seed_pads)
    atlas_path = make_v014_guide_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.35"
    env["OSS_SPEED_FROM"] = str(PRE_LEN + 250)
    env["OSS_SPEED_TO"] = str(len(seed_pads))
    env["OSS_TRIAL_FROM"] = str(PRE_LEN + 250)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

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
    print(f"Launching 1T nice -n 10 --guide-m64 speedup on V014 ({len(seed_pads)}f, {args.minutes}m)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, text=True)
    print(f"Exited rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        verify_and_update(bp, hdr_jp, pre13, jp_gen, opt_path, args.tag)


if __name__ == "__main__":
    main()
