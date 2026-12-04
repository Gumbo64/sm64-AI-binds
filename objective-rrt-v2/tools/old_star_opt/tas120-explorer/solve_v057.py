#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 (+9,980f -> target < +1,000f, saving 9,000+ frames!)
continuously from untouched tools/jp_port/chain/v056.m64 (104,205f, 61*, cs_ssl=0x15).

Strategy:
  1. Verbatim LockstepSession from chain/v056.m64 (104,205f) to rel=1185 (j=105,390, L8A1,
     28 coins, 0.00u exact, Wing Cap active right before the 4-Pokey loop!).
  2. Pruned star120_jp.json (Course_SSL coin-only -> TopHole >=53c + Course_SSL_Pyramid
     100c + S6 5-secrets ONLY; no S4 pillars, no S2 outside, no Eyerok L8A3!).
  3. 1-thread nice -n 10 target/release/atlas_search (explore, then optional speedup!).
  4. Full Frame-0 JP WASM verification confirming stars=63, cs_ssl=0x75 (100c+S6),
     clean non-busy L6A3 Castle Basement exit, proper JP 0x400 header (0x4EAA3D0E/0x004A).
"""
import argparse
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


def make_v057_atlas(work_dir: str, min_tophole_coins: int = 53) -> str:
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            # CRITICAL: Lock to V057 (61* -> 63*) so earlier V055/V056 SSL cells (59*/60*) are NEVER expanded!
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 90
            c["params"]["coin_step"] = 5
            # Drop S4 pillars, Klepto, and exterior StarCollect so we NEVER grab S2/S4 outside!
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPreTopHoleRng")
            ]
            # Tighten rules: farm coins to >= min_tophole_coins, NEVER grab outside stars, then TopHole!
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": min_tophole_coins - 1,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Coins::ClusterTour": 36.0,
                        "Coins::Reach100": 36.0,
                        "Coins::Milestone": 24.0,
                        "TwoStar::CoinRun": 36.0,
                        "TwoStar::WingRing": 32.0,
                        "RedCoin::Next": 28.0,
                        "RedCoin::Chain2": 18.0,
                        "Rng::Toggle": 4.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": min_tophole_coins,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 52.0,
                        "WarpHole::Enter": 44.0,
                        "Coins::ClusterTour": 24.0,
                        "Coins::Reach100": 24.0,
                        "TwoStar::CoinRun": 24.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 44.0,
                        "Pyramid::TopHole": 36.0,
                        "PyramidPillar::Touch": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 60.0,
                        "WarpHole::Enter": 48.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            # Lock to V057 (61* -> 63*) and give higher stage_bonus than Course_SSL so Pyramid wins the frontier!
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 63
            c["params"]["stage_bonus"] = 120
            c["params"]["coin_step"] = 5
            # Keep ALL 6 Pyramid facets (BlueSwitch, Secrets, PyramidSecrets, Star, Elevator, Rng)!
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
                        "Star::Collect": 44.0,
                        "Secrets::Tour": 38.0,
                        "SecretTrigger::Touch": 38.0,
                        "Mission::ReachHiddenStar": 42.0,
                        "Mission::ReachStar": 24.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    # Zero out any accidental pillar/outside star bias globally
    dw = d["config"].setdefault("directive_weights", {})
    dw["PyramidPillar::Touch"] = 0.0
    dw["Secrets::Tour"] = 30.0
    dw["SecretTrigger::Touch"] = 32.0
    dw["Mission::ReachHiddenStar"] = 36.0
    dw["BlueCoinSwitch::Press"] = 30.0
    dw["BlueCoinSwitch::Run"] = 34.0
    dw["HiddenBlueCoin::Collect"] = 34.0
    dw["Pyramid::TopHole"] = 42.0
    path = os.path.join(work_dir, "v057_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def verify_frame0(m64_path: str, pre_len: int = 104205, us_visit_len: int = 2536):
    hdr, pads = jc.load_m64(m64_path)
    crc, country = struct.unpack_from("<IH", hdr, 0xE4)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    max_coins = 0
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= pre_len and sj.level == 8 and sj.coins > max_coins:
            max_coins = sj.coins
    visit_len = len(pads) - pre_len
    visit_delta = visit_len - us_visit_len
    ok = (
        crc == 0x4EAA3D0E
        and country == 0x004A
        and sj.stars == 63
        and sj.course_stars[7] == 0x75
        and sj.level == 6
        and sj.area == 3
        and not sj.busy()
        and not sj.in_save_menu()
    )
    info = {
        "ok": ok,
        "total_frames": len(pads),
        "visit_frames": visit_len,
        "visit_delta": visit_delta,
        "frames_saved_vs_9980": 9980 - visit_delta,
        "stars": sj.stars,
        "cs_ssl": hex(sj.course_stars[7]),
        "level": sj.level,
        "area": sj.area,
        "busy": sj.busy(),
        "save_menu": sj.in_save_menu(),
        "pos": [round(x, 1) for x in sj.pos],
        "rng": hex(sj.rng),
        "max_coins": max_coins,
        "crc": hex(crc),
        "country": hex(country),
    }
    return ok, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rel", type=int, default=1185, help="Lockstep rel frame to seed from (0=v56 exit, 1185=L8A1 28c)")
    ap.add_argument("--minutes", type=float, default=2.5)
    ap.add_argument("--mode", default="explore", choices=["explore", "speedup"])
    ap.add_argument("--seed-override", default=None)
    ap.add_argument("--min-tophole-coins", type=int, default=53)
    ap.add_argument("--tag", default="rel1185")
    args = ap.parse_args()

    work_dir = os.path.join(OUT_ROOT, f"v057_{args.tag}_{args.mode}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")

    hdr, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    pre_len = len(jp_v56_pads)

    if args.seed_override:
        _, seed_pads = jc.load_m64(args.seed_override)
        jc.save_m64(seed_m64, hdr, seed_pads)
        trial_from = pre_len + 290 if args.mode == "speedup" else len(seed_pads)
    else:
        us_gen = SM64GameGenerator.from_file(jc.US_ROM)
        jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
        _, us_pads = jc.load_m64(jc.US_M64)
        g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
        for f in range(71022): g_us.step_game(us_pads[f])
        g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
        for p in jp_v56_pads: g_jp.step_game(p)
        sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < 71022 + args.rel:
            sess.step_once()
        seed_pads = sess.jp_pads
        jc.save_m64(seed_m64, hdr, seed_pads)
        trial_from = len(seed_pads)
        print(f"Built seed rel={args.rel} -> j={len(seed_pads)} L{sj.level}A{sj.area} coins={sj.coins} stars={sj.stars} pos={[round(x,1) for x in sj.pos]}", flush=True)

    atlas_path = make_v057_atlas(work_dir, min_tophole_coins=args.min_tophole_coins)
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(trial_from)
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, f"{args.minutes:.2f}", "1",
        "--mode", args.mode,
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 1T nice -n 10 atlas_search ({args.mode}, {args.minutes}m, trial_from={trial_from}, goal=stars:63@6.3)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, text=True)
    print(f"atlas_search exited rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)

    if not os.path.exists(best_m64):
        print("NO best.m64 produced!", flush=True)
        sys.exit(1)

    # Re-stamp exact JP 0x400 header from chain/v056.m64 and verify from Frame 0!
    _, best_pads = jc.load_m64(best_m64)
    # Trim any extra hub frames after clean L6A3 arrival if desired, or verify exact best_m64 first
    out_cand = os.path.join(work_dir, "best_jp_hdr.m64")
    jc.save_m64(out_cand, hdr, best_pads)
    ok, info = verify_frame0(out_cand, pre_len=pre_len)
    print("FRAME-0 VERIFY:", json.dumps(info, indent=2), flush=True)
    if ok:
        opt_path = os.path.join(OUT_ROOT, "v057_opt.m64")
        # Only overwrite if strictly faster than any existing v057_opt.m64
        write_it = True
        if os.path.exists(opt_path):
            ok_old, info_old = verify_frame0(opt_path, pre_len=pre_len)
            if ok_old and info_old["total_frames"] <= info["total_frames"]:
                write_it = False
                print(f"Existing v057_opt.m64 ({info_old['total_frames']}f) <= new ({info['total_frames']}f); keeping existing.", flush=True)
        if write_it:
            shutil.copy2(out_cand, opt_path)
            print(f"SAVED VERIFIED {opt_path} ({info['total_frames']}f, visit_delta={info['visit_delta']:+d}f, saved={info['frames_saved_vs_9980']:+d}f)!", flush=True)


if __name__ == "__main__":
    main()
