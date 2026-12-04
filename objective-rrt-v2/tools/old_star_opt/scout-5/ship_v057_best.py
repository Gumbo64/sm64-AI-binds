#!/usr/bin/env python3
"""SHIP-FIRST V057 SSL:100c+S6 Optimizer + Verifier + #211 Portfolio Probe (1T nice -n 10).

Starts from our already Frame-0 verified floor:
  runs/old_star_opt/scout-5/v057_opt_floor.m64 (110,112f, -2,023f vs v057_opt, -6,609f vs chain).

Runs two targeted shots to push even faster:
  Shot A: node=7915 (f=107,212, c=53, pos=[-333,270,-2061], OPEN TOP right at Pyramid!)
          -> 90s TopHole-only explore -> verbatim 7310M L8A2 lockstep
          -> (direct splice if c>=57 else 120s c96+ finisher to 100c+S6 -> L6A3!)
  Shot B: 120s --mode speedup on v057_p0_stage_b/best.m64 (108,933f TopHole c=57)
          -> re-splice verbatim 1,179f 7310M L8A2 lockstep!

Then selects the strictly fastest Frame-0 verified winner, copies to
  runs/old_star_opt/scout-5/v057_opt.m64,
runs standalone continuous Frame-0 verification on baserom.jp.z64, and runs the
#211 20-trial RNG & 20-trial RNG+GT invariance probe at v056 exit (f=104,205) ->
  runs/old_star_opt/scout-5/v057_portfolio.json.
"""
import copy, ctypes, json, os, random, shutil, struct, subprocess, sys, time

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
import solve_v057_frontdoor_l8a2 as FD
import solve_v057_opt2 as S2
import solve_v057_tophole_ship as TH
from solve_v057_stage_b_c import extract_node_from_run
from sm64_binds import SM64GameGenerator


def base_env():
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    return env


def make_tophole_speedup_atlas(path, min_coins=57):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61
            p["max_stars"] = 61
            p["grid_log2"] = 8
            p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 4
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [sub for sub in c.get("children", []) if sub.get("kind") != "RngLens"]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["min_y"] = 3500.0
            c["params"]["min_coins"] = min_coins
            c["params"]["stage_bonus"] = 260
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def run_shot_a(hdr56, pads56, us_gen, jp_gen, us_pads, v57):
    """node=7915 (f=107,212, c=53, pos=[-333,270,-2061], OPEN TOP) -> TopHole -> L8A2 -> 63* L6A3."""
    print("\n================ SHOT A: node=7915 (c=53 @ Pyramid) -> TopHole ================", flush=True)
    pads_53 = extract_node_from_run(os.path.join(OUT_RUNS, "v057_c46_stage_a"), 7915)
    assert pads_53[:PRE_LEN] == pads56
    seed_b = os.path.join(OUT_TOOLS, "v057_n7915_seed.m64")
    C.save_m64(seed_b, hdr56, pads_53)

    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_n7915_top.json")
    TH.make_tophole_only_atlas(atlas_b)
    # Give a mild boost to Coin::Collect along the climb so Pyr North Ledge (+3c) is welcome
    ad = json.load(open(atlas_b))
    for ch in ad["atlas"]["children"]:
        if ch["name"] == "Course_SSL":
            for r in ch["params"].get("directive_rules", []):
                r["weights"]["Coin::Collect"] = 35.0
                r["weights"]["CoinFormation::Sweep"] = 35.0
    json.dump(ad, open(atlas_b, "w"), indent=2)

    wb = os.path.join(OUT_RUNS, "v057_n7915_top_b")
    shutil.rmtree(wb, ignore_errors=True)
    os.makedirs(wb, exist_ok=True)
    bb = os.path.join(wb, "best.m64")

    env = base_env()
    env["OSS_TRIAL_FROM"] = str(len(pads_53))
    env["OSS_TRIAL_GOAL"] = "zone:8.2"
    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "1.50", "1", "--mode", "explore", "--seed", seed_b, "--out", wb, "--export-m64", bb]
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=200)
    print(f"[Shot A Stage B] rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)

    top_pads = None; f_a2 = None; c_a2 = 0; pos_a2 = None
    if os.path.exists(bb):
        _, bpads = C.load_m64(bb)
        g = jp_gen.create_game(); s = C.FastState(g, C.JP)
        for f, p in enumerate(bpads):
            g.step_game(p)
            if f >= len(pads_53) and s.level == 8 and s.area == 2 and s.pos[1] >= 3500.0:
                f_a2 = f + 1; c_a2 = s.coins; pos_a2 = tuple(round(v, 1) for v in s.pos)
                top_pads = bpads[:f_a2]
                break
    print(f"[Shot A Stage B] TOP HOLE check: f_a2={f_a2} c={c_a2} pos={pos_a2}", flush=True)
    if top_pads is None:
        return None, None

    if c_a2 >= 57:
        out_a = os.path.join(OUT_RUNS, "v057_shot_a.m64")
        ok, info = S2.splice_l8a2_and_verify(hdr56, top_pads, us_gen, jp_gen, us_pads, pads56, v57, out_a)
        print("[Shot A Direct Splice >=57c]:", ok, info, flush=True)
        return (out_a, info) if ok else (None, None)

    # Stage C: verbatim 7310M L8A2 lockstep to u_rel=2135 (c=96..99, S6 spawned!)
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    u_a2 = None
    for f in range(71022 + 1450):
        g_us.step_game(us_pads[f])
        if f >= 71022 + 1340 and su.level == 8 and su.area == 2 and su.pos[1] >= 3500.0:
            u_a2 = f + 1; break
    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in top_pads: g_jp.step_game(p)
    sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(top_pads), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71022 + 2135:
        sess.step_once()
    pads_c96 = list(sess.jp_pads)
    print(f"[Shot A Stage C] L8A2 u_rel=2135: f={len(pads_c96)} L{sj.level}A{sj.area} c={sj.coins} st={sj.stars} pos={[round(v,1) for v in sj.pos]}", flush=True)

    # Stage D: 120s finisher from pads_c96 -> 100c + S6 -> L6A3
    seed_d = os.path.join(OUT_TOOLS, "v057_n7915_c96_seed.m64")
    C.save_m64(seed_d, hdr56, pads_c96)
    atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_n7915_fin.json")
    TH.make_c96_finisher_atlas(atlas_d)
    wd = os.path.join(OUT_RUNS, "v057_n7915_fin")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    bd = os.path.join(wd, "best.m64")

    env_d = base_env()
    env_d["OSS_TRIAL_FROM"] = str(len(pads_c96))
    env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
    t0 = time.time()
    pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
    print(f"[Shot A Stage D] rc={pd.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pd.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)

    if os.path.exists(bd):
        p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
        print("[Shot A Frame-0 Verify]:", info, flush=True)
        if p_fin is not None:
            out_a = os.path.join(OUT_RUNS, "v057_shot_a.m64")
            C.save_m64(out_a, hdr56, p_fin)
            return out_a, info
    return None, None


def run_shot_b(hdr56, pads56, us_gen, jp_gen, us_pads, v57):
    """120s --mode speedup on v057_p0_stage_b/best.m64 (108,933f TopHole c=57) -> re-splice verbatim L8A2!"""
    print("\n================ SHOT B: --mode speedup on v057_p0_stage_b (TopHole c=57) ================", flush=True)
    seed_b = os.path.join(OUT_RUNS, "v057_p0_stage_b/best.m64")
    atlas_sp = os.path.join(OUT_TOOLS, "atlas_v057_p0_speedup.json")
    make_tophole_speedup_atlas(atlas_sp, min_coins=57)
    ws = os.path.join(OUT_RUNS, "v057_p0_speedup")
    shutil.rmtree(ws, ignore_errors=True)
    os.makedirs(ws, exist_ok=True)
    bs = os.path.join(ws, "best.m64")

    env = base_env()
    env["OSS_TRIAL_FROM"] = str(PRE_LEN)
    env["OSS_TRIAL_GOAL"] = "zone:8.2"
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_sp, "2.00", "3", "--mode", "speedup", "--seed", seed_b, "--out", ws, "--export-m64", bs]
    t0 = time.time()
    ps = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=220)
    print(f"[Shot B Speedup] rc={ps.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (ps.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)

    if os.path.exists(bs):
        _, bpads = C.load_m64(bs)
        out_b = os.path.join(OUT_RUNS, "v057_shot_b.m64")
        ok, info = S2.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, out_b)
        print("[Shot B Splice Verify]:", ok, info, flush=True)
        if ok:
            return out_b, info
    return None, None


def standalone_verify_and_probe(m64_path, pads56, jp_gen):
    """Strict independent continuous Frame-0 verify + #211 20-trial RNG & RNG+GT invariance probe."""
    hdr, pads = C.load_m64(m64_path)
    crc, country = struct.unpack_from("<IH", hdr, 0xE4)
    assert len(hdr) == 0x400, f"bad header len {len(hdr)}"
    assert crc == 0x4EAA3D0E and country == 0x004A, f"bad JP header crc={hex(crc)} country={hex(country)}"
    assert pads[:PRE_LEN] == pads56, "prefix mismatch vs tools/jp_port/chain/v056.m64!"

    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    max_c = 0; st_events = []; prev_st = 0; snap_pre = None; entry_info = None
    for f, p in enumerate(pads):
        g.step_game(p)
        if f + 1 == PRE_LEN:
            snap_pre = C.dump_mutable(jp_gen, g)
            entry_info = {"frame": PRE_LEN, "lvl": f"{s.level}.{s.area}", "stars": s.stars, "rng": hex(s.rng), "pos": [round(x,1) for x in s.pos], "act": hex(s.action)}
        if f >= PRE_LEN:
            if s.level == 8 and s.coins > max_c:
                max_c = s.coins
            if s.stars > prev_st:
                st_events.append({"frame": f+1, "stars": s.stars, "cs_ssl": hex(s.course_stars[7]), "lvl": f"{s.level}.{s.area}"})
        prev_st = s.stars

    ok_f0 = (
        s.stars == 63
        and s.course_stars[7] == 0x75
        and s.level == 6
        and s.area == 3
        and not s.busy()
        and not s.in_save_menu()
    )
    assert ok_f0, f"Frame-0 verify FAILED: st={s.stars} cs_ssl={hex(s.course_stars[7])} lvl={s.level}.{s.area} act={hex(s.action)}"

    visit_pads = pads[PRE_LEN:]
    visit_f = len(visit_pads)
    visit_delta = visit_f - US_VISIT_LEN

    # #211 20-trial RNG-only and 20-trial RNG+GT invariance probes at f=104,205
    rng_addr = C.JP["gRandomSeed16"]
    gt_addr = C.JP["gGlobalTimer"]
    prng = random.Random(570211)

    def run_probe(mutate_gt):
        passed = 0
        details = []
        for t in range(20):
            C.restore_mutable(jp_gen, g, snap_pre); s.refresh_base()
            new_rng = prng.randrange(0, 65536)
            ctypes.c_uint16.from_address(s.base + rng_addr).value = new_rng
            new_gt = None
            if mutate_gt:
                cur_gt = ctypes.c_uint32.from_address(s.base + gt_addr).value
                new_gt = (cur_gt + prng.randrange(1, 50000)) & 0xFFFFFFFF
                ctypes.c_uint32.from_address(s.base + gt_addr).value = new_gt
            for p in visit_pads:
                g.step_game(p)
            ok_t = (s.stars == 63 and s.course_stars[7] == 0x75 and s.level == 6 and s.area == 3 and not s.busy() and not s.in_save_menu())
            if ok_t:
                passed += 1
            details.append({"trial": t, "rng_in": hex(new_rng), "gt_in": new_gt, "ok": ok_t, "end_st": s.stars, "end_lvl": f"{s.level}.{s.area}", "end_rng": hex(s.rng)})
        return passed, details

    rng_pass, rng_det = run_probe(False)
    rng_gt_pass, rng_gt_det = run_probe(True)

    summary = {
        "visit": "V057",
        "course": "SSL:100c+S6",
        "m64_path": m64_path,
        "header_crc": hex(crc),
        "header_country": hex(country),
        "prefix_match_v056": f"{PRE_LEN}/{PRE_LEN}",
        "frame0_verified": True,
        "zero_ram_edits": True,
        "entry": entry_info,
        "total_frames": len(pads),
        "visit_frames": visit_f,
        "us_visit_frames": US_VISIT_LEN,
        "visit_delta": visit_delta,
        "saved_vs_opt1": CUR_OPT1_TOTAL - len(pads),
        "saved_vs_chain": OLD_V057_DELTA - visit_delta,
        "exit": {
            "stars": s.stars,
            "cs_ssl": hex(s.course_stars[7]),
            "lvl": f"{s.level}.{s.area}",
            "act": hex(s.action),
            "pos": [round(x, 1) for x in s.pos],
            "rng": hex(s.rng),
        },
        "max_coins": max_c,
        "star_events": st_events,
        "invariance_probe_211": {
            "rng_only": f"{rng_pass}/20",
            "rng_plus_gt": f"{rng_gt_pass}/20",
            "rng_trials": rng_det,
            "rng_gt_trials": rng_gt_det,
        },
    }
    return summary


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    candidates = []
    floor_path = os.path.join(OUT_RUNS, "v057_opt_floor.m64")
    if os.path.exists(floor_path):
        _, fp = C.load_m64(floor_path)
        candidates.append((len(fp), "floor_p0_tophole", floor_path))

    # Shot A
    pa, ia = run_shot_a(hdr56, pads56, us_gen, jp_gen, us_pads, v57)
    if pa and ia:
        candidates.append((ia["total_frames"], "shot_a_n7915_tophole", pa))

    # Shot B
    pb, ib = run_shot_b(hdr56, pads56, us_gen, jp_gen, us_pads, v57)
    if pb and ib:
        candidates.append((ib["total_frames"], "shot_b_p0_speedup", pb))

    candidates.sort()
    print("\n================ ALL VERIFIED CANDIDATES ================", flush=True)
    for tot, tag, path in candidates:
        print(f"  {tot}f (dur={tot-PRE_LEN}f, delta={tot-PRE_LEN-US_VISIT_LEN:+d}f, saved_vs_opt1={CUR_OPT1_TOTAL-tot}f) [{tag}] {path}", flush=True)

    best_tot, best_tag, best_path = candidates[0]
    final_m64 = os.path.join(OUT_RUNS, "v057_opt.m64")
    shutil.copy2(best_path, final_m64)

    summary = standalone_verify_and_probe(final_m64, pads56, jp_gen)
    summary["winner_tag"] = best_tag
    summary["all_candidates"] = [{"total_frames": t, "tag": g, "path": p} for t, g, p in candidates]

    port_path = os.path.join(OUT_RUNS, "v057_portfolio.json")
    json.dump(summary, open(port_path, "w"), indent=2)
    print("\n================ FINAL VERIFIED V057 SUMMARY ================", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "invariance_probe_211"}, indent=2), flush=True)
    print("INVARIANCE #211:", summary["invariance_probe_211"]["rng_only"], "RNG |", summary["invariance_probe_211"]["rng_plus_gt"], "RNG+GT", flush=True)
    print("PORTFOLIO SAVED:", port_path, flush=True)


if __name__ == "__main__":
    main()
