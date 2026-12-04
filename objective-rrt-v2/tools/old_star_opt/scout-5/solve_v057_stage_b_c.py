#!/usr/bin/env python3
"""Extract exact f=108,838 (57c, p_left=0 OPEN TOP!) cell from v057_p0_stage_a/tree.bin,
run Stage B (75s explore into open TopHole -> verbatim 1,179f L8A2 splice -> Frame-0 verify!),
then run Stage C (150s --mode speedup from f=106,981 -> re-splice verbatim 1,179f L8A2 -> Frame-0 verify!)
-> runs/old_star_opt/scout-5/v057_opt2.m64!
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
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
import solve_v057_p0_57c as P0
from sm64_binds import SM64GameGenerator, GamePad


def extract_node_from_run(run_dir, target_node_id):
    raw = open(os.path.join(run_dir, "tree.bin"), "rb").read()
    n_nodes = struct.unpack_from("<I", raw, 0)[0]
    off = 4
    parents = [0] * n_nodes
    chunks = [b""] * n_nodes
    for i in range(n_nodes):
        parent, length = struct.unpack_from("<iI", raw, off)
        parents[i] = parent
        chunks[i] = raw[off + 8 : off + 8 + 4 * length]
        off += 8 + 4 * length
    # Walk back from target_node_id to root
    chain = []
    cur = target_node_id
    while 0 <= cur < n_nodes:
        chain.append(chunks[cur])
        p = parents[cur]
        if p < 0 or p == cur:
            break
        cur = p
    chain.reverse()
    body = b"".join(chain)
    pads = [GamePad(*struct.unpack_from(">Hbb", body, i * 4)) for i in range(len(body) // 4)]
    return pads


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    stage_a_dir = os.path.join(OUT_RUNS, "v057_p0_stage_a")
    # Pick earliest >=57c cell from stage_a cells.jsonl
    c57 = []
    for ln in open(os.path.join(stage_a_dir, "cells.jsonl")):
        r = json.loads(ln)
        if r["frames"] < 108340:
            continue
        c = max((v for o, fi, v in r["key"] if o == 5 and fi in (5, 9)), default=0)
        if c >= 57:
            c57.append((r["frames"], c, r["node"], r["id"]))
    c57.sort()
    f_best, c_best, node_best, cell_best = c57[0]
    pads_57 = extract_node_from_run(stage_a_dir, node_best)
    assert pads_57[:PRE_LEN] == pads56, "prefix mismatch on extracted node!"
    # Verify extracted state!
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in pads_57: g.step_game(p)
    has_top = any(o["bhv"] == 0x7f8720 for o in C.scan_jp_objects(s))
    print(f"EXTRACTED 57c SEED: cell={cell_best} node={node_best} f={len(pads_57)} c={s.coins} st={s.stars} lvl={s.level}.{s.area} has_top={has_top} pos={tuple(round(v) for v in s.pos)}", flush=True)
    assert s.coins >= 57 and s.stars == 61 and s.level == 8 and s.area == 1 and not has_top

    seed_b = os.path.join(OUT_TOOLS, "v057_p0_57c_seed.m64")
    C.save_m64(seed_b, hdr56, pads_57)
    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_stage_b.json")
    P0.make_stage_b_atlas(atlas_b)

    wb = os.path.join(OUT_RUNS, "v057_p0_stage_b")
    shutil.rmtree(wb, ignore_errors=True)
    os.makedirs(wb, exist_ok=True)
    bb = os.path.join(wb, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(len(pads_57))
    env["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd_b = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_b, "1.25", "1",
        "--mode", "explore",
        "--seed", seed_b,
        "--out", wb,
        "--export-m64", bb,
    ]
    print(f"\n=== Stage B: f={len(pads_57)} (57c, p_left=0 OPEN TOP!) -> TopHole L8A2 (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=180)
    print(f"Stage B done rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    best_total = CUR_OPT1_TOTAL
    if not os.path.exists(bb):
        print("Stage B: no best.m64!", flush=True)
        return
    _, bpads = C.load_m64(bb)
    cand_b = os.path.join(wb, "spliced_verified.m64")
    ok_b, info_b = S.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, cand_b)
    print(f"\nSTAGE B SPLICE + FRAME-0 VERIFY:\n{json.dumps(info_b, indent=2)}", flush=True)
    if not ok_b:
        return
    if info_b["total_frames"] < best_total:
        best_total = info_b["total_frames"]
        shutil.copyfile(cand_b, out_path)
        print(f"*** V057 OPT2 STAGE B WIN!! {best_total}f (delta={info_b['visit_delta']:+d}f, SAVED {info_b['saved_vs_opt1']}f vs opt1 / {info_b['saved_vs_chain']}f vs chain!!) -> {out_path} ***", flush=True)

    # Stage C: 150s 1T --mode speedup on the full L8A1 tail (106,981..TopHole -> 57c TopHole!)
    # Load the FULL Stage B spliced run (so OSS_TRIAL_GOAL="stars:63@6.3" guarantees >=57c TopHole + 100c+S6!)
    # AND set OSS_SPEED_FROM=106981, OSS_SPEED_TO=info_b["l8a2_entry_frame"]+10!
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61; p["max_stars"] = 61
            p["key_coins"] = True; p["coin_step"] = 1; p["key_coin_pareto"] = False; p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPillarNear", "SSLOasisEnemies")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False, "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "Pyramid::TopHole": 0.0,
                        "PyramidPillar::Touch": 100.0, "Enemy::Defeat": 95.0,
                        "Coin::Collect": 95.0, "Coins::ClusterTour": 80.0,
                    },
                },
                {
                    "has_100c": False, "min_coins": 57, "max_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "PyramidPillar::Touch": 110.0, "Pyramid::TopHole": 110.0,
                    },
                },
                {
                    "has_100c": False, "min_coins": 57, "min_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "PyramidPillar::Touch": 110.0, "Pyramid::TopHole": 140.0, "WarpHole::Enter": 140.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61; c["params"]["max_stars"] = 63; c["params"]["stage_bonus"] = 180
            kept.append(c)
    kept.append({
        "kind": "Stage", "name": "Basement_SSL_Done",
        "params": {"level": 6, "area": 3, "min_stars": 63, "max_stars": 63, "grid_log2": 9, "stage_bonus": 260},
        "children": [],
    })
    d["atlas"]["children"] = kept
    d["config"].setdefault("directive_weights", {})["Npc::Talk"] = 0.0
    atlas_c = os.path.join(OUT_TOOLS, "atlas_v057_stage_c.json")
    json.dump(d, open(atlas_c, "w"), indent=2)

    wc = os.path.join(OUT_RUNS, "v057_p0_stage_c")
    shutil.rmtree(wc, ignore_errors=True)
    os.makedirs(wc, exist_ok=True)
    bc = os.path.join(wc, "best.m64")

    env_c = dict(env)
    env_c["OSS_SPEED_FROM"] = "106981"
    env_c["OSS_SPEED_TO"] = str(info_b["l8a2_entry_frame"] + 15)
    env_c["OSS_SPEED_EXPLORE"] = "0.45"
    env_c["OSS_CORRIDOR"] = "0"
    env_c["OSS_TRIAL_FROM"] = "106981"
    env_c["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd_c = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_c, "2.50", "3",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", out_path,
        "--out", wc,
        "--export-m64", bc,
    ]
    print(f"\n=== Stage C: 150s 1T Speedup on L8A1 [106981..{info_b['l8a2_entry_frame']+15}] (goal=stars:63@6.3) ===", flush=True)
    t0 = time.time()
    pc = subprocess.run(cmd_c, cwd=OBRRT_ROOT, env=env_c, capture_output=True, text=True, timeout=270)
    print(f"Stage C done rc={pc.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pc.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if os.path.exists(bc):
        _, cpads = C.load_m64(bc)
        cand_c = os.path.join(wc, "spliced_verified.m64")
        ok_c, info_c = S.splice_l8a2_and_verify(hdr56, cpads, us_gen, jp_gen, us_pads, pads56, v57, cand_c)
        print(f"\nSTAGE C SPLICE + FRAME-0 VERIFY:\n{json.dumps(info_c, indent=2)}", flush=True)
        if ok_c and info_c["total_frames"] < best_total:
            best_total = info_c["total_frames"]
            shutil.copyfile(cand_c, out_path)
            print(f"*** V057 OPT2 STAGE C IMPROVED!! {best_total}f (delta={info_c['visit_delta']:+d}f, SAVED {info_c['saved_vs_opt1']}f vs opt1 / {info_c['saved_vs_chain']}f vs chain!!) -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
