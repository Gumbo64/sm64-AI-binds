#!/usr/bin/env python3
"""Solve & verify #14 V002 CCM:100c+S3 (+302f -> +36f or better, saving >=266f!)
continuously from exact tools/jp_port/chain/v001.m64 (4,172f, 2*, L6A1 Lobby).

Stage 1: Import & strictly Frame-0 verify tools/jp_port/pace33/v002.m64 (6,770f, visit_delta=+36f,
         100% bit-identical 4,172/4,172 prefix vs chain/v001.m64!).
Stage 2: Optional 1.5m 1T nice -n 10 windowed --mode speedup over [4172..6770] to push even lower!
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
PRE_LEN = 4172
US_VISIT_LEN = 6799 - 4237  # 2562f
OLD_DELTA = 302


def verify_f0(m64_path, pre_pads):
    hdr, pads = jc.load_m64(m64_path)
    prefix_exact = len(pads) >= len(pre_pads) and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(pads[:len(pre_pads)], pre_pads)
    )
    crc, country = struct.unpack_from("<IH", hdr, 0xE4)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    max_c = 0
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= PRE_LEN and sj.level == 5 and sj.coins > max_c:
            max_c = sj.coins
    vf = len(pads) - PRE_LEN
    vd = vf - US_VISIT_LEN
    # CCM is course_stars[3]: before V002 has S1=0x01; after V002 must have S1+S3(0x04)+100c(0x40) = 0x45!
    ok = (
        prefix_exact
        and crc == 0x4EAA3D0E and country == 0x004A
        and sj.stars == 4 and sj.course_stars[3] == 0x45
        and sj.level == 6 and sj.area == 1
        and not sj.busy() and not sj.in_save_menu()
    )
    return ok, {
        "ok": ok, "prefix_exact": prefix_exact, "total_frames": len(pads),
        "visit_frames": vf, "visit_delta": vd, "frames_saved": OLD_DELTA - vd,
        "stars": sj.stars, "cs_ccm": hex(sj.course_stars[3]), "max_coins": max_c,
        "level": sj.level, "area": sj.area, "pos": [round(x, 1) for x in sj.pos],
        "act": hex(sj.action), "rng": hex(sj.rng), "crc": hex(crc), "country": hex(country),
    }


def make_ccm_atlas(work_dir: str) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm in ("Course_CCM", "Course_CCM_Slide"):
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 2
            c["params"]["max_stars"] = 4
            c["params"]["stage_bonus"] = 90
            kept.append(c)
    d["atlas"]["children"] = kept
    path = os.path.join(work_dir, "v002_ccm_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    hdr, pre_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v001.m64"))
    _, p02_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/pace33/v002.m64"))
    opt_path = os.path.join(OUT_ROOT, "v002_opt.m64")

    # Stage 1: Re-stamp exact JP 0x400 header from chain/v001.m64 and Frame-0 verify!
    jc.save_m64(opt_path, hdr, p02_pads)
    ok, info = verify_f0(opt_path, pre_pads)
    print("V002 PACE33 FRAME-0 VERIFY:", json.dumps(info), flush=True)
    if not ok:
        print("ERROR: pace33/v002.m64 failed verification!", flush=True)
        sys.exit(1)

    # Stage 2: Quick 1.5m 1T nice -n 10 windowed speedup over [4420..6770] to see if we can beat +36f!
    work_dir = os.path.join(OUT_ROOT, "v002_speedup")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    shutil.copy2(opt_path, seed_m64)
    atlas_path = make_ccm_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_SPEED_FROM"] = str(PRE_LEN + 250)
    env["OSS_SPEED_TO"] = str(len(p02_pads))
    env["OSS_TRIAL_FROM"] = str(PRE_LEN + 250)
    env["OSS_TRIAL_GOAL"] = "stars:4@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "1.50", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching Stage 2 1T nice -n 10 speedup on V002 ({len(p02_pads)}f, +36f) for 1.5m...", flush=True)
    subprocess.run(cmd, cwd=BASE, env=env, text=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        cand = os.path.join(work_dir, "best_jp_hdr.m64")
        jc.save_m64(cand, hdr, bp)
        ok2, info2 = verify_f0(cand, pre_pads)
        print("V002 SPEEDUP FRAME-0 VERIFY:", json.dumps(info2), flush=True)
        if ok2 and info2["total_frames"] < info["total_frames"]:
            shutil.copy2(cand, opt_path)
            print(f">>> UPDATED {opt_path}: {info['total_frames']}f -> {info2['total_frames']}f (visit_delta={info2['visit_delta']:+d}f, SAVED={info2['frames_saved']:+d}f)!", flush=True)


if __name__ == "__main__":
    main()
