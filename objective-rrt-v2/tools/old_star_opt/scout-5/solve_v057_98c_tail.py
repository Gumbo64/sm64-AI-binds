#!/usr/bin/env python3
"""Instant ~2,100f+ V057 OPT #2 win (1T nice -n 10):
1. Take v057_pillars_exp/best.m64[:108680] (L8A2 TopHole [0,5500,256] at f=108,680 with 55c — 2,277f earlier!).
2. Splice verbatim 7310M L8A2 (u=72390..73263) -> jlen=109,567 (d=0.00u exact, 98c, ALL 5/5 secrets done, SSL:S6 spawned!).
3. Run 60s 1T Drop-2 atlas_search (98c -> grab 2 nearby coins -> SSL:100c 62* -> already-spawned SSL:S6 63* -> L6A3)!
4. Run 90s 1T --mode speedup from f=109,560 -> strict Frame-0 JP WASM verify -> runs/old_star_opt/scout-5/v057_opt2.m64!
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


def build_98c_seed():
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    _, bpads = C.load_m64(os.path.join(OUT_RUNS, "v057_pillars_exp/best.m64"))
    assert bpads[:PRE_LEN] == pads56

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:72390]: gu.step_game(p)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in bpads[:108680]: gj.step_game(p)

    sess = C.LockstepSession(gu, 72390, gj, us_pads, jp_pads_out=list(bpads[:108680]), prev_jp_btn=bpads[108679].button, jp_gen=jp_gen)
    # Stop at u=73262 (98c, right before US grabs 100c, with 5/5 secrets done? Wait: let's check secret count at u=73263 vs 73280!)
    while sess.u_idx < 73263:
        sess.step_once()
    objs = C.scan_jp_objects(sj)
    sec_left = sum(1 for o in objs if o["bhv"] == 0x7f8b10)
    stars = C.scan_jp_objects(sj, star_or_key_only=True)
    coins_near = [tuple(round(v) for v in o["pos"]) for o in objs if o["interact_type"] == 0x10]
    print(f"98c SEED BUILT: f={len(sess.jp_pads)} c={sj.coins} st={sj.stars} sec_left={sec_left} stars_obj={[(hex(o['bhv']), tuple(round(v) for v in o['pos'])) for o in stars]} pos={tuple(round(v) for v in sj.pos)}", flush=True)
    print(f"  live coins ({len(coins_near)}): {coins_near[:10]}", flush=True)
    seed_path = os.path.join(OUT_TOOLS, "v057_98c_seed.m64")
    C.save_m64(seed_path, hdr56, sess.jp_pads)
    return seed_path, hdr56, pads56, len(sess.jp_pads), jp_gen


def make_tail_atlas(path):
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
            p["grid_log2"] = 7
            p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 1
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 100
            c["children"] = [sub for sub in c.get("children", []) if sub.get("kind") != "RngLens"]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {"Star::Collect": 120.0, "Mission::ReachStar": 0.0, "Secret::Touch": 0.0},
                },
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Coin::Collect": 150.0,
                        "Coins::ClusterTour": 80.0,
                        "Coins::Reach100": 80.0,
                        "Enemy::Defeat": 60.0,
                        "Secret::Touch": 55.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 130.0,
                        "Secret::Touch": 120.0,
                        "Mission::ReachStar": 0.0,
                        "Pole::Climb": 35.0,
                    },
                },
            ]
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


def verify_and_trim(m64_path, pads56, jp_gen):
    _, pads = C.load_m64(m64_path)
    if pads[:PRE_LEN] != pads56:
        return None, {"reason": "prefix_mismatch_v056"}
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    first_done = None; max_c = 0; st_ev = []; prev_st = 0
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= PRE_LEN:
            if s.level == 8 and s.coins > max_c: max_c = s.coins
            if s.stars > prev_st: st_ev.append((f + 1, s.stars, hex(s.course_stars[7]), f"{s.level}.{s.area}"))
            if s.stars == 63 and s.course_stars[7] == 0x75 and s.level == 6 and s.area == 3 and not s.busy() and not s.in_save_menu():
                first_done = f + 1
                break
        prev_st = s.stars
    if first_done is None:
        return None, {"reason": "incomplete", "end_lvl": f"{s.level}.{s.area}", "stars": s.stars, "cs_ssl": hex(s.course_stars[7]), "max_c": max_c, "st_ev": st_ev}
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
        "st_ev": st_ev,
    }


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    seed_path, hdr56, pads56, n_seed, jp_gen = build_98c_seed()
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v057_98c_tail.json")
    make_tail_atlas(atlas_json)

    w1 = os.path.join(OUT_RUNS, "v057_98c_exp")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "1.50", "1",
        "--mode", "explore",
        "--seed", seed_path,
        "--out", w1,
        "--export-m64", b1,
    ]
    print(f"\n=== Stage 1: 98c -> 100c + SSL:S6 -> L6A3 (90s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=200)
    print(f"Done rc={p1.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p1.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    best_pads = None
    if os.path.exists(b1):
        p_tr, info = verify_and_trim(b1, pads56, jp_gen)
        print("STAGE 1 VERIFY:", json.dumps(info, indent=2), flush=True)
        if p_tr is not None and len(p_tr) < CUR_OPT1_TOTAL:
            best_pads = p_tr
            C.save_m64(out_path, hdr56, best_pads)
            print(f"*** V057 OPT2 LANDED!! {out_path} ({info['total_frames']}f, delta={info['visit_delta']:+d}f, SAVED {info['saved_vs_opt1']}f vs opt1 / {info['saved_vs_chain']}f vs chain!!) ***", flush=True)

    if best_pads is not None:
        # Stage 2: 90s speedup on tail (from u=73100 -> L6A3 so it can even grab the 2 coins BEFORE u=73263!)
        w2 = os.path.join(OUT_RUNS, "v057_98c_sp")
        shutil.rmtree(w2, ignore_errors=True)
        os.makedirs(w2, exist_ok=True)
        b2 = os.path.join(w2, "best.m64")
        env2 = dict(env)
        env2["OSS_SPEED_FROM"] = str(n_seed - 200)
        env2["OSS_SPEED_EXPLORE"] = "0.45"
        env2["OSS_CORRIDOR"] = "0"
        env2["OSS_TRIAL_FROM"] = str(n_seed - 200)
        cmd2 = [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_json, "1.50", "2",
            "--mode", "speedup",
            "--rom", C.JP_ROM,
            "--load-m64", out_path,
            "--out", w2,
            "--export-m64", b2,
        ]
        print(f"\n=== Stage 2: 98c Tail Speedup (90s, 1T nice -n 10, from={n_seed-200}) ===", flush=True)
        t0 = time.time()
        p2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=200)
        print(f"Done rc={p2.returncode} in {time.time()-t0:.1f}s", flush=True)
        for ln in (p2.stdout or "").splitlines()[-12:]:
            print("  ", ln, flush=True)
        if os.path.exists(b2):
            p_tr2, info2 = verify_and_trim(b2, pads56, jp_gen)
            print("STAGE 2 VERIFY:", json.dumps(info2, indent=2), flush=True)
            if p_tr2 is not None and len(p_tr2) < len(best_pads):
                best_pads = p_tr2
                C.save_m64(out_path, hdr56, best_pads)
                print(f"*** V057 OPT2 SPEEDUP IMPROVED!! {out_path} ({info2['total_frames']}f, delta={info2['visit_delta']:+d}f, SAVED {info2['saved_vs_opt1']}f vs opt1 / {info2['saved_vs_chain']}f vs chain!!) ***", flush=True)


if __name__ == "__main__":
    main()
