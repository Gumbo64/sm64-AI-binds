#!/usr/bin/env python3
"""Finish V019 Visit 1 (BoB:100c+S2 -> 23★ @ 6.1) from v019_u25082_68c.m64 (68c @ +1677f!)
using Drop-2 atlas_search (1T, nice -n 10, cannons disabled for Koopa Race!), then append
verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, +1048f) and verify full Frame-0 continuous JP replay!
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
ATLAS_SEARCH = ROOT / "target/release/atlas_search"
OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_TOOLS.mkdir(parents=True, exist_ok=True)
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def build_atlas(out_path: Path):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = "V019From68cBoB100cS2"
    a["config"]["exclude_directives"] = [
        "Sign::Read",
        "OneUp::Collect",
        "OneUpTrigger::Touch",
        "Mario::Wait",
        "Post::Pound",
        "Cannon::Enter",
        "Cannon::Fire",
    ]
    dw = a["config"]["directive_weights"]
    dw["Post::Circle"] = 55.0
    dw["Coins::ClusterTour"] = 50.0
    dw["Coins::Reach100"] = 45.0
    dw["Coins::Spawn100NearStar"] = 55.0
    dw["CoinFormation::Sweep"] = 45.0
    dw["Coin::Collect"] = 35.0
    dw["Coins::Milestone"] = 25.0
    dw["TwoStar::CoinRun"] = 35.0
    dw["TwoStar::WingRing"] = 25.0
    dw["RedCoin::Next"] = 32.0
    dw["Enemy::Defeat"] = 28.0
    dw["Object::Break"] = 18.0
    dw["KoopaRace::ReachFlag"] = 28.0
    dw["KoopaRace::Claim"] = 0.0
    dw["Cannon::Enter"] = 0.0
    dw["Cannon::Fire"] = 0.0
    dw["Npc::Talk"] = 0.0
    dw["Tech::FastExit"] = 0.0

    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 21
            p["max_stars"] = 23
            p["require_100c_first"] = True
            p["key_coins"] = True
            p["coin_step"] = 5
            p["key_coin_pareto"] = True
            p["key_supply_sig"] = True
            p["stage_bonus"] = 60
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "KoopaRace::Claim": 0.0,
                        "Npc::Talk": 0.0,
                        "Cannon::Enter": 0.0,
                        "Cannon::Fire": 0.0,
                        "Mission::*": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Mission::ReachBox": 0.0,
                        "Mission::ReachHiddenStar": 0.0,
                        "Post::Circle": 60.0,
                        "Coins::ClusterTour": 52.0,
                        "Coins::Reach100": 48.0,
                        "Coins::Spawn100NearStar": 60.0,
                        "CoinFormation::Sweep": 48.0,
                        "Coin::Collect": 38.0,
                        "RedCoin::Next": 34.0,
                        "Enemy::Defeat": 28.0,
                        "KoopaRace::ReachFlag": 24.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 95.0,
                        "KoopaRace::Claim": 0.0,
                        "KoopaRace::ReachFlag": 0.0,
                        "Npc::Talk": 0.0,
                        "Cannon::Enter": 0.0,
                        "Cannon::Fire": 0.0,
                        "Coins::*": 0.0,
                        "Coin::*": 0.0,
                        "CoinFormation::*": 0.0,
                        "Post::Circle": 0.0,
                        "RedCoin::*": 0.0,
                        "Enemy::Defeat": 0.0,
                        "TwoStar::*": 0.0,
                        "Mission::*": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "KoopaRace::ReachFlag": 85.0,
                        "KoopaRace::Claim": 98.0,
                        "Star::Collect": 98.0,
                        "Npc::Talk": 40.0,
                        "Mission::ReachStar": 35.0,
                        "Cannon::Enter": 0.0,
                        "Cannon::Fire": 0.0,
                        "Coins::*": 0.0,
                        "Coin::*": 0.0,
                        "CoinFormation::*": 0.0,
                        "Post::Circle": 0.0,
                        "RedCoin::*": 0.0,
                        "Enemy::Defeat": 0.0,
                        "TwoStar::*": 0.0,
                    },
                },
            ]
            ch["children"] = [
                {"kind": "CapState", "name": "BoBCap", "params": {"timer_step": 150}},
                {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 300}},
                {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"max_dist": 1200}},
                {"kind": "StarCollect", "name": "BoBStar", "params": {"step": 600, "max_dist": 1200, "emit_pos": False}},
            ]
        elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
            ch["params"]["min_stars"] = 23
            ch["params"]["stage_bonus"] = 200
    out_path.write_text(json.dumps(a, indent=2))
    return out_path


def verify_and_append_v022(visit1_m64: Path, out_m64: Path):
    jp_hdr, v1_pads = jc.load_m64(str(visit1_m64))
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    prefix_ok = all(
        v1_pads[i].button == v18_pads[i].button
        and v1_pads[i].stick_x == v18_pads[i].stick_x
        and v1_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v1_pads:
        g_jp.step_game(p)
    cs = sj.course_stars
    print(f"VISIT1 VERIFY: len={len(v1_pads)} (+{len(v1_pads)-len(v18_pads)}f vs US 2769f -> d={len(v1_pads)-len(v18_pads)-2769:+d}f) prefix_ok={prefix_ok} lv={sj.level}.{sj.area} stars={sj.stars} bob_cs={cs[0]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    if not (prefix_ok and sj.level == 6 and sj.area == 1 and sj.stars == 23 and (cs[0] & 0x42) == 0x42):
        print("Visit 1 did not reach 23★ (BoB:100c+S2) @ 6.1 yet.", flush=True)
        return False

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, u=28268..29316)!
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(28268):
        g_us.step_game(us_pads[f])
    ls = jc.LockstepSession(g_us, 28268, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 24 and sj.action == 0x1926:
            break
        if ls.u_idx >= 29316:
            break
    full_pads = list(v1_pads) + list(ls.jp_pads)
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # Full Frame-0 continuous verification!
    g_v = jp_gen.create_game(); sv = jc.FastState(g_v, jc.JP)
    for p in full_pads:
        g_v.step_game(p)
    cs2 = sv.course_stars
    total_dur = len(full_pads) - len(v18_pads)
    old_dur = 40281 - 24924
    new_delta = total_dur - 2769
    print(f"*** FULL FRAME-0 VERIFY {out_m64} ***", flush=True)
    print(f"  len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!) visit_dur={total_dur}f (old={old_dur}f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  prefix_ok={prefix_ok} lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={cs2[0]:#04x} (expect 0x73=S1,S2,S5,S6,100c) act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    return True


def main():
    t0 = time.time()
    seed = OUT_TOOLS / "v019_u25082_68c.m64"
    seed_f = (seed.stat().st_size - 1024) // 4
    atlas_p = build_atlas(OUT_TOOLS / "atlas_v019_from68c.json")
    run_dir = OUT_RUNS / "v019_from68c_run1"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = JP_ROM
    env["OSS_TRIAL_FROM"] = str(seed_f)
    env["OSS_TRIAL_GOAL"] = "stars:23@6.1"
    env["OBRRT_TWOSTAR"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OBRRT_GEO_STEER"] = "1"
    env["OBRRT_FLY"] = "1"

    cmd = [
        "nice", "-n", "10",
        str(ATLAS_SEARCH),
        str(atlas_p),
        "3.0",  # 3 minutes 1T!
        "1",
        "--mode", "explore",
        "--load-m64", str(seed),
        "--out", str(run_dir),
        "--export-m64", str(run_dir / "best.m64"),
    ]
    print(f"Launching 3m 1T nice-10 Drop-2 explore from {seed.name} ({seed_f}f, 68c, wing=1)...", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
    print("\n".join(proc.stdout.splitlines()[-25:]), flush=True)

    if (run_dir / "best.m64").exists():
        verify_and_append_v022(run_dir / "best.m64", OUT_RUNS / "v019_opt.m64")
    print(f"Elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
