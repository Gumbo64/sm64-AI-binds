#!/usr/bin/env python3
"""Ultra-fast V057 SSL:100c+S6 solver (+9,980f -> target < +1,000f, saving 9,000+ frames!):
Exploits our breakthrough discovery:
  ANY L8A1 run that enters L8A2 via the Pyramid TopHole (pos=[0, 5500, 256], yaw=-32768)
  with >= 57 coins completes SSL:100c + SSL:S6 (cs_ssl=0x75, 63*, L6A3, d=0.00u) in
  EXACTLY 1,179 frames via verbatim 7310M LockstepSession (u=72390..73558)!

Pipeline (strictly RAYON_NUM_THREADS=1, nice -n 10):
  1. Immediately build & Frame-0 verify the 112,136f baseline splice from chain/v057.m64[:110957].
  2. Run 1T atlas_search from f=106,851 (52c, only +5c + TopHole!) -> splice verbatim L8A2 -> verify!
  3. Run 1T atlas_search from f=105,618 (40c, only +17c + TopHole!) -> splice verbatim L8A2 -> verify!
"""
import copy
import json
import os
import shutil
import struct
import subprocess
import sys
import time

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


def splice_l8a2_and_verify(hdr, jp_l8a1_pads, us_gen, jp_gen, us_pads, v57, out_path):
    """Find first L8A2 TopHole frame (>=57c, pos~[0,5500,256]), splice verbatim 7310M L8A2,
    and verify continuously from Frame 0 in JP WASM!
    """
    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    j_cut = None
    for f, p in enumerate(jp_l8a1_pads):
        g_jp.step_game(p)
        if f >= PRE_LEN + 290 and sj.level == 8 and sj.area == 2:
            j_cut = f + 1
            break
    if j_cut is None:
        return False, {"reason": "never_entered_L8A2", "end_la": (sj.level, sj.area), "end_coins": sj.coins}
    pos = sj.pos
    is_tophole = abs(pos[0]) < 50.0 and pos[1] > 5000.0 and abs(pos[2] - 256.0) < 50.0
    if sj.coins < 57 or not is_tophole:
        return False, {
            "reason": "bad_L8A2_entry",
            "j_cut": j_cut,
            "coins": sj.coins,
            "pos": [round(x, 1) for x in pos],
            "is_tophole": is_tophole,
        }

    # Replay US to u=72390 (exact L8A2 TopHole entry frame)
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(72390):
        g_us.step_game(us_pads[f])
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags

    sess = jc.LockstepSession(
        g_us, 72390, g_jp, us_pads,
        jp_pads_out=list(jp_l8a1_pads[:j_cut]),
        prev_jp_btn=jp_l8a1_pads[j_cut - 1].button,
        jp_gen=jp_gen,
    )
    while sess.u_idx < 73558:
        sess.step_once()
    req_sb = jc.target_star_bits(us_cs0, su.course_stars)
    req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
    ok_ls = jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3)
    if not ok_ls:
        for _ in range(45):
            if jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3):
                ok_ls = True
                break
            sess._step_jp(jc.save_menu_mash_pad(sj, sess.prev_jp_btn))
    if not ok_ls:
        return False, {"reason": "L8A2_lockstep_fail", "coins": sj.coins, "stars": sj.stars, "cs_ssl": hex(sj.course_stars[7])}

    jc.save_m64(out_path, hdr, sess.jp_pads)

    # Strict Frame-0 verification in fresh JP WASM!
    hdr2, pads2 = jc.load_m64(out_path)
    crc, country = struct.unpack_from("<IH", hdr2, 0xE4)
    g_v = jp_gen.create_game()
    sv = jc.FastState(g_v, jc.JP)
    max_c = 0
    for f, p in enumerate(pads2):
        g_v.step_game(p)
        if f >= PRE_LEN and sv.level == 8 and sv.coins > max_c:
            max_c = sv.coins
    visit_f = len(pads2) - PRE_LEN
    visit_delta = visit_f - US_VISIT_LEN
    ok_f0 = (
        crc == 0x4EAA3D0E
        and country == 0x004A
        and sv.stars == 63
        and sv.course_stars[7] == 0x75
        and sv.level == 6
        and sv.area == 3
        and not sv.busy()
        and not sv.in_save_menu()
    )
    return ok_f0, {
        "ok": ok_f0,
        "total_frames": len(pads2),
        "l8a2_entry_frame": j_cut,
        "l8a1_frames": j_cut - (PRE_LEN + 290),
        "visit_frames": visit_f,
        "visit_delta": visit_delta,
        "frames_saved": 9980 - visit_delta,
        "stars": sv.stars,
        "cs_ssl": hex(sv.course_stars[7]),
        "level": sv.level,
        "area": sv.area,
        "pos": [round(x, 1) for x in sv.pos],
        "rng": hex(sv.rng),
        "max_coins": max_c,
        "crc": hex(crc),
        "country": hex(country),
    }


def make_l8a1_57c_atlas(work_dir: str) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["stage_bonus"] = 90
            c["params"]["coin_step"] = 3
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPreTopHoleRng")
            ]
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Coins::ClusterTour": 40.0,
                        "Coins::Reach100": 36.0,
                        "Coins::Milestone": 26.0,
                        "TwoStar::CoinRun": 36.0,
                        "TwoStar::WingRing": 28.0,
                        "RedCoin::Next": 30.0,
                        "RedCoin::Chain2": 20.0,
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
                        "PyramidPillar::Touch": 0.0,
                        "WarpHole::Enter": 95.0,
                        "Warp::Enter": 95.0,
                        "Pyramid::TopHole": 95.0,
                        "Coins::ClusterTour": 4.0,
                        "Coins::Reach100": 4.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["stage_bonus"] = 200
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["PyramidPillar::Touch"] = 0.0
    dw["Npc::Talk"] = 0.0
    dw["WarpHole::Enter"] = 60.0
    dw["Star::Collect"] = 0.0
    dw["Pyramid::TopHole"] = 60.0
    path = os.path.join(work_dir, "l8a1_57c_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def run_l8a1_stage(tag, seed_pads, hdr, minutes, us_gen, jp_gen, us_pads, v57, opt_path):
    work_dir = os.path.join(OUT_ROOT, f"v057_l8a1_{tag}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)
    atlas_path = make_l8a1_57c_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{tag}] 1T nice -n 10 atlas_search from f={len(seed_pads)} ({minutes}m, goal=zone:8.2 >=57c TopHole) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("trial (", "exported ", "done:", "Course_SSL:"))][-6:]
    for ln in tail:
        print(" ", ln, flush=True)
    print(f"  [{tag}] finished rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)

    if not os.path.exists(best_m64):
        print(f"  [{tag}] NO best.m64", flush=True)
        return None
    _, cand_pads = jc.load_m64(best_m64)
    cand_out = os.path.join(work_dir, "spliced_verified.m64")
    ok, info = splice_l8a2_and_verify(hdr, cand_pads, us_gen, jp_gen, us_pads, v57, cand_out)
    print(f"  [{tag}] SPLICE+VERIFY: {json.dumps(info)}", flush=True)
    if ok:
        update_best(cand_out, opt_path, info)
    return info if ok else None


def update_best(cand_path, opt_path, info):
    if os.path.exists(opt_path):
        _, old_pads = jc.load_m64(opt_path)
        if len(old_pads) <= info["total_frames"]:
            print(f"  Keeping existing {opt_path} ({len(old_pads)}f <= {info['total_frames']}f)", flush=True)
            return
    shutil.copy2(cand_path, opt_path)
    print(f"  >>> NEW BEST {opt_path}: {info['total_frames']}f | visit_delta={info['visit_delta']:+d}f | SAVED={info['frames_saved']:+d}f <<<", flush=True)


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, jp_v57_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v057.m64"))
    opt_path = os.path.join(OUT_ROOT, "v057_opt.m64")

    # 1. Guaranteed baseline splice from chain/v057.m64[:110957] (already 57c at TopHole!)
    base_out = os.path.join(OUT_ROOT, "v057_splice_baseline.m64")
    ok0, info0 = splice_l8a2_and_verify(hdr, jp_v57_pads[:110960], us_gen, jp_gen, us_pads, v57, base_out)
    print("BASELINE SPLICE:", json.dumps(info0), flush=True)
    if ok0:
        update_best(base_out, opt_path, info0)

    # 1b. Quick 0.5m sanity from f=109,929 (already 57c ON TOP OF PYRAMID!)
    run_l8a1_stage("from57c_109929", jp_v57_pads[:109929], hdr, 0.5, us_gen, jp_gen, us_pads, v57, opt_path)

    # 2. Fast L8A1 from f=106,851 (52c -> only +5c + TopHole!)
    run_l8a1_stage("from52c_106851", jp_v57_pads[:106851], hdr, 1.5, us_gen, jp_gen, us_pads, v57, opt_path)

    # 3. Ultra-fast L8A1 from f=105,618 (40c -> only +17c + TopHole!)
    run_l8a1_stage("from40c_105618", jp_v57_pads[:105618], hdr, 2.5, us_gen, jp_gen, us_pads, v57, opt_path)


if __name__ == "__main__":
    main()
