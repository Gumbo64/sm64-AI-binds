#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 from our already-inside-L8A2 57c Front-Door seed
(runs/old_star_opt/scout-5/v057_1A_52c/best.m64[:107945], 3,012f earlier than v057_opt.m64's L8A2 entry!)
using Drop-2 atlas_search (BlueCoinSwitch::Chain + SSLSecrets + key_coins + require_100c_first)!
Then runs 90s --mode speedup + strict continuous Frame-0 JP WASM verification -> runs/old_star_opt/scout-5/v057_opt2.m64!
"""
import copy, json, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536
OLD_V057_DELTA = 9980
CUR_OPT1_TOTAL = 112135

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


def make_l8a2_atlas(path):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61
            p["max_stars"] = 63
            p["grid_log2"] = 8
            p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 4
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 100
            # Drop RngLens so buckets stay tight & fast
            c["children"] = [sub for sub in c.get("children", []) if sub.get("kind") != "RngLens"]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 110.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                    },
                },
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "BlueCoinSwitch::Chain": 110.0,
                        "BlueCoinSwitch::Press": 70.0,
                        "BlueCoinSwitch::Run": 70.0,
                        "HiddenBlueCoin::Collect": 85.0,
                        "Coin::Collect": 80.0,
                        "CoinFormation::Sweep": 70.0,
                        "Coins::ClusterTour": 65.0,
                        "Coins::Reach100": 60.0,
                        "Coins::Milestone": 40.0,
                        "Enemy::Defeat": 50.0,
                        "Secret::Touch": 65.0,
                        "Pole::Climb": 35.0,
                        "Platform::Ride": 30.0,
                        "Platform::ApexJump": 30.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Secret::Touch": 120.0,
                        "Star::Collect": 110.0,
                        "Mission::ReachStar": 0.0,
                        "Pole::Climb": 45.0,
                        "WallKick::Climb": 40.0,
                        "Platform::Ride": 35.0,
                        "Platform::ApexJump": 35.0,
                    },
                },
            ]
            kept.append(c)
    kept.append({
        "kind": "Stage",
        "name": "Basement_SSL_Done",
        "params": {
            "level": 6,
            "area": 3,
            "min_stars": 63,
            "max_stars": 63,
            "grid_log2": 9,
            "stage_bonus": 260,
        },
        "children": [],
    })
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def verify_and_trim(m64_path, pads56, hdr56, jp_gen):
    _, pads = C.load_m64(m64_path)
    if pads[:PRE_LEN] != pads56:
        return None, {"reason": "prefix_mismatch_v056"}
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    first_done = None
    max_c = 0; st_events = []
    prev_st = 0
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= PRE_LEN:
            if s.level == 8 and s.coins > max_c:
                max_c = s.coins
            if s.stars > prev_st:
                st_events.append((f + 1, s.stars, hex(s.course_stars[7]), f"{s.level}.{s.area}"))
            if s.stars == 63 and s.course_stars[7] == 0x75 and s.level == 6 and s.area == 3 and not s.busy() and not s.in_save_menu():
                first_done = f + 1
                break
        prev_st = s.stars
    if first_done is None:
        return None, {"reason": "incomplete", "end_lvl": f"{s.level}.{s.area}", "stars": s.stars, "cs_ssl": hex(s.course_stars[7]), "max_c": max_c, "st_events": st_events}
    visit_f = first_done - PRE_LEN
    visit_delta = visit_f - US_VISIT_LEN
    return pads[:first_done], {
        "ok": True,
        "total_frames": first_done,
        "visit_frames": visit_f,
        "visit_delta": visit_delta,
        "saved_vs_opt1": CUR_OPT1_TOTAL - first_done,
        "saved_vs_chain": OLD_V057_DELTA - visit_delta,
        "stars": s.stars,
        "cs_ssl": hex(s.course_stars[7]),
        "lvl": f"{s.level}.{s.area}",
        "act": hex(s.action),
        "pos": [round(x, 1) for x in s.pos],
        "rng": hex(s.rng),
        "max_coins": max_c,
        "st_events": st_events,
    }


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    _, fd_pads = C.load_m64(os.path.join(OUT_RUNS, "v057_1A_52c/best.m64"))
    seed_pads = fd_pads[:107945]
    seed_m64 = os.path.join(OUT_TOOLS, "v057_l8a2_57c_fd_seed.m64")
    C.save_m64(seed_m64, hdr56, seed_pads)

    atlas_json = os.path.join(OUT_TOOLS, "atlas_v057_l8a2.json")
    make_l8a2_atlas(atlas_json)

    # Stage 1: Explore L8A2 (57c -> 100c + S6 -> L6A3, 180s, 1T nice -n 10)
    w1 = os.path.join(OUT_RUNS, "v057_fd_l8a2_exp")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "3.00", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", w1,
        "--export-m64", b1,
    ]
    print(f"=== Stage 1: L8A2 Front-Door 57c -> 100c+S6 -> L6A3 (180s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=300)
    print(f"Done rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (proc.stdout or "").splitlines()[-14:]:
        print("  ", ln, flush=True)

    best_pads = None
    best_info = None
    if os.path.exists(b1):
        p1, i1 = verify_and_trim(b1, pads56, hdr56, jp_gen)
        print("STAGE 1 VERIFY:", json.dumps(i1), flush=True)
        if p1 is not None:
            best_pads, best_info = p1, i1
            out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
            C.save_m64(out_path, hdr56, best_pads)
            print(f"*** V057 OPT2 STAGE 1 SAVED: {out_path} ({i1['total_frames']}f, delta={i1['visit_delta']:+d}f, saved {i1['saved_vs_opt1']}f vs opt1 / {i1['saved_vs_chain']}f vs chain!) ***", flush=True)

    # Stage 2: Speedup on L8A2 (120s, 1T nice -n 10) if Stage 1 succeeded!
    if best_pads is not None:
        w2 = os.path.join(OUT_RUNS, "v057_fd_l8a2_sp")
        shutil.rmtree(w2, ignore_errors=True)
        os.makedirs(w2, exist_ok=True)
        b2 = os.path.join(w2, "best.m64")
        sp_in = os.path.join(OUT_RUNS, "v057_opt2.m64")
        env2 = dict(env)
        env2["OSS_SPEED_FROM"] = str(len(seed_pads) - 5)
        env2["OSS_SPEED_EXPLORE"] = "0.45"
        env2["OSS_CORRIDOR"] = "0"
        cmd2 = [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_json, "2.00", "2",
            "--mode", "speedup",
            "--rom", C.JP_ROM,
            "--load-m64", sp_in,
            "--out", w2,
            "--export-m64", b2,
        ]
        print(f"\n=== Stage 2: L8A2 Speedup (120s, 1T nice -n 10, from={len(seed_pads)-5}) ===", flush=True)
        t0 = time.time()
        proc2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=240)
        print(f"Done rc={proc2.returncode} in {time.time()-t0:.1f}s", flush=True)
        for ln in (proc2.stdout or "").splitlines()[-12:]:
            print("  ", ln, flush=True)
        if os.path.exists(b2):
            p2, i2 = verify_and_trim(b2, pads56, hdr56, jp_gen)
            print("STAGE 2 VERIFY:", json.dumps(i2), flush=True)
            if p2 is not None and len(p2) < len(best_pads):
                best_pads, best_info = p2, i2
                out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
                C.save_m64(out_path, hdr56, best_pads)
                print(f"*** V057 OPT2 STAGE 2 IMPROVED!! {out_path} ({i2['total_frames']}f, delta={i2['visit_delta']:+d}f, saved {i2['saved_vs_opt1']}f vs opt1 / {i2['saved_vs_chain']}f vs chain!) ***", flush=True)


if __name__ == "__main__":
    main()
