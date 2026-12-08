#!/usr/bin/env python3
"""Proactive JP Pass-1 Lookahead Scout (#122, max 3 threads).

Tests the highest-risk remaining Pass-1 stars on LIVE JP ROM (`baserom.jp.z64`):
  1. V107 BitS:S1 (8 reds + BitSPipe) — checks JP A2=3 steep wall-kick bonk impact + min_stars gate!
  2. TTC STOPPED (`ttc_speed=0`) S1/S2/S4/S5 — checks Thwomp/MovingBars reachability + facets!
  3. V096 RR:S4 (Swingin' in the Breeze) — checks JP A2=3 slide-kick wall-bonk + rr.rs pendulum!
  4. V087 WDW:S3 (Secrets in the Shallows & Sky) — checks SecretTour + water.rs facets!
"""
import copy
import json
import os
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

ATLAS_SRC = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_DIR = os.path.join(BASE, "tools/tas120_explore/scout_runs")
BIN = os.path.join(BASE, "target/release/atlas_search")


def inspect_ttc_stopped_objects():
    """Check exact live JP positions of TTC stars, Thwomp, and MovingBars on ttc_speed=0."""
    seed = os.path.join(BASE, "runs/coin100_ttc_jp_stopped_seed.m64")
    _, pads = jc.load_m64(seed)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    # Step 60 frames to see if MovingBars / Thwomp move on ttc_speed=0
    import re
    jp_rs = open(os.path.join(BASE, "core/src/layout/jp.rs")).read()
    bhv = {int(m.group(1), 16): m.group(2) for m in re.finditer(r'\((0x[0-9a-fA-F]+),\s*"(bhv[A-Za-z0-9_]+)"\)', jp_rs)}
    def snap_ttc():
        out = {}
        pool = jc.JP["gObjectPool"]
        for i in range(240):
            off = pool + i * jc.OBJECT_SIZE
            if jc.read_i16(sj.base, off + jc.OBJ_activeFlags) == 0: continue
            b = jc.read_u32(sj.base, off + jc.OBJ_behavior)
            nm = bhv.get(b, "")
            if any(k in nm for k in ("MovingBar", "Thwomp", "Star", "Treadmill", "Elevator")):
                x = round(jc.read_f32(sj.base, off + jc.OBJ_oPosX), 1)
                y = round(jc.read_f32(sj.base, off + jc.OBJ_oPosY), 1)
                z = round(jc.read_f32(sj.base, off + jc.OBJ_oPosZ), 1)
                bp = jc.read_u32(sj.base, off + jc.OBJ_oBehParams)
                out.setdefault(nm, []).append((i, (bp >> 24) & 0xFF, (x, y, z)))
        return out
    s0 = snap_ttc()
    for _ in range(90):
        g.step_game(jc.NEUTRAL_PAD)
    s1 = snap_ttc()
    print("=== TTC STOPPED (ttc_speed=0) OBJECT CHECK ===", flush=True)
    print(f"  seed_len={len(pads)} L{sj.level}A{sj.area} ttc_speed={sj.ttc_speed} stars={sj.stars} cs_ttc={hex(sj.course_stars[13])}", flush=True)
    for nm in sorted(s0.keys()):
        if any(k in nm for k in ("MovingBar", "Thwomp", "Star")):
            moved = (s0.get(nm) != s1.get(nm))
            print(f"  {nm:26s} moved_in_90f={moved} | {s0[nm][:6]}", flush=True)


def make_scoped_atlas(name, stage_names, overrides=None, drop_100c_rules=False):
    """Build a visit-scoped JP atlas from star120_jp.json with widened min_stars/max_stars."""
    data = json.load(open(ATLAS_SRC))
    data["config"]["version"] = "jp"
    # Keep only Root -> selected stages (+ Castle Upstairs/Lobby if needed)
    root = data["atlas"]
    kept = []
    def collect(node):
        if isinstance(node, dict):
            if node.get("kind") == "Stage" and node.get("name") in stage_names:
                st = copy.deepcopy(node)
                p = st.setdefault("params", {})
                p["min_stars"] = 0
                p["max_stars"] = 120
                p.pop("require_100c_first", None)
                if drop_100c_rules:
                    # For standalone single-star tests, drop coin-100c suppression rules so Star::Collect is always active!
                    p["directive_rules"] = [r for r in p.get("directive_rules", []) if "has_100c" not in r]
                    p["key_coins"] = False
                    p["key_coin_pareto"] = False
                    p["key_supply_sig"] = False
                if overrides and st["name"] in overrides:
                    for k, v in overrides[st["name"]].items():
                        p[k] = v
                kept.append(st)
                return
            for ch in node.get("children", []):
                collect(ch)
    collect(root)
    root["children"] = kept
    path = os.path.join(OUT_DIR, f"{name}.json")
    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump(data, open(path, "w"), indent=2)
    return path


def run_scout(name, seed, atlas_path, goal, timeout_s, trial_from, threads=3):
    out = os.path.join(OUT_DIR, name)
    os.makedirs(out, exist_ok=True)
    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = str(threads)
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(trial_from)
    env["OSS_TRIAL_GOAL"] = goal
    env["OSS_SAVE_BUDGET_MB"] = "256"
    mins = round(timeout_s / 60.0, 2)
    cmd = [
        BIN, atlas_path, str(mins), "1",
        "--mode", "explore",
        "--load-m64", seed,
        "--out", out,
        "--export-m64", os.path.join(out, "best.m64"),
    ]
    t0 = time.time()
    p = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=timeout_s + 60)
    dt = time.time() - t0
    open(os.path.join(out, "stdout.log"), "w").write(p.stdout + "\n--- STDERR ---\n" + p.stderr)
    stats_p = os.path.join(out, "stats.json")
    res = {"name": name, "elapsed": round(dt, 1), "rc": p.returncode}
    if os.path.exists(stats_p):
        st = json.load(open(stats_p))
        res["cells"] = st.get("cells")
        res["frames"] = st.get("frames")
        res["fps"] = round(st.get("fps", 0))
        res["best_stars"] = st.get("best_stars")
        res["goal_hit"] = ("TRIAL GOAL" in p.stdout) or os.path.exists(os.path.join(out, "best.m64"))
        ga_k = st.get("ga", {}).get("kinds", {})
        top_dirs = []
        for k, v in sorted(ga_k.items(), key=lambda x: -x[1].get("tried", 0))[:10]:
            top_dirs.append(f"{k}:{v.get('met',0)}/{v.get('tried',0)}(+{v.get('added',0)})")
        res["top_dirs"] = top_dirs
        grps = st.get("groups", [])
        if isinstance(grps, list):
            res["groups"] = {g.get("name", "?"): g.get("cells", 0) for g in grps if isinstance(g, dict)}
        elif isinstance(grps, dict):
            res["groups"] = {k: v.get("cells", 0) if isinstance(v, dict) else v for k, v in grps.items()}
        cj = os.path.join(out, "cells.jsonl")
        max_y = -99999.0
        max_rc = 0
        stars_seen = set()
        if os.path.exists(cj):
            for line in open(cj):
                try:
                    c = json.loads(line)
                    if c.get("frame", 0) >= trial_from:
                        pos = c.get("pos", [0, -99999, 0])
                        if pos[1] > max_y: max_y = pos[1]
                        if c.get("stars", 0) > 0: stars_seen.add(c["stars"])
                        key = c.get("key", "")
                        for tok in key.split():
                            if "red_coins=" in tok:
                                rc = int(tok.split("=")[1])
                                if rc > max_rc: max_rc = rc
                except Exception:
                    pass
        res["max_y"] = round(max_y, 1)
        res["max_rc"] = max_rc
        res["stars_seen"] = sorted(stars_seen)
        # Check which specific TTC/RR/WDW/BitS star bits were collected in best.m64 if present
        best_p = os.path.join(out, "best.m64")
        if os.path.exists(best_p):
            for ln in p.stdout.splitlines():
                if "TRIAL GOAL" in ln or "exported" in ln.lower():
                    res.setdefault("notes", []).append(ln.strip())
    print(f"\n[SCOUT {name}] {res}", flush=True)
    return res


def main():
    inspect_ttc_stopped_objects()

    results = []
    # 1. V107 BitS:S1 + Pipe (60s, 3T)
    a_bits = make_scoped_atlas("atlas_bits", {"Course_BitS", "Bowser3"})
    results.append(run_scout(
        "v107_bits",
        os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v107_seed.m64"),
        a_bits, "stars:100@34.1", timeout_s=60, trial_from=144140, threads=3
    ))

    # 2. TTC STOPPED (ttc_speed=0) standalone stars S1/S2/S4/S5 (60s, 3T)
    a_ttc = make_scoped_atlas("atlas_ttc_stopped", {"Course_TTC", "Upstairs_74to118"}, drop_100c_rules=True)
    results.append(run_scout(
        "ttc_stopped_stars",
        os.path.join(BASE, "runs/coin100_ttc_jp_stopped_seed.m64"),
        a_ttc, "stars:99@6.2", timeout_s=60, trial_from=142700, threads=3
    ))

    # 3. V096 RR:S4 (Swingin' in the Breeze, 45s, 3T)
    a_rr = make_scoped_atlas("atlas_rr_s4", {"Course_RR", "Upstairs_74to118"}, drop_100c_rules=True)
    results.append(run_scout(
        "v096_rr_s4",
        os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v096_seed.m64"),
        a_rr, "stars:95@6.2", timeout_s=45, trial_from=139330, threads=3
    ))

    # 4. V087 WDW:S3 (5 Secrets, 45s, 3T)
    a_wdw = make_scoped_atlas("atlas_wdw_s3", {"Course_WDW", "Upstairs_74to118"}, drop_100c_rules=True)
    results.append(run_scout(
        "v087_wdw_s3",
        os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v087_seed.m64"),
        a_wdw, "stars:89@6.2", timeout_s=45, trial_from=134625, threads=3
    ))

    # 5. V081 SL:S5 standalone Red Coins (45s, 3T)
    a_sl = make_scoped_atlas("atlas_sl_s5", {"Course_SL", "Upstairs_74to118"}, drop_100c_rules=True)
    results.append(run_scout(
        "v081_sl_s5",
        os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v081_seed.m64"),
        a_sl, "stars:84@6.2", timeout_s=45, trial_from=131000, threads=3
    ))

    out_json = os.path.join(OUT_DIR, "scout_results.json")
    json.dump(results, open(out_json, "w"), indent=2)
    print("\n=== ALL 4 SCOUT RUNS COMPLETE ->", out_json, "===", flush=True)


if __name__ == "__main__":
    main()
