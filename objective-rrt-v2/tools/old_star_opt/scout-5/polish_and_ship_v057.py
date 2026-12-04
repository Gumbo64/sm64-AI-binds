#!/usr/bin/env python3
"""Polish & Ship V057 SSL:100c+S6 (1T nice -n 10):
  1. 180s --mode speedup --load-m64 runs/old_star_opt/scout-5/v057_opt_floor.m64 (110,112f!)
     (plus check tree.bin for fastest L8A2 TopHole c>=57 cell -> verbatim 1,179f L8A2 splice!)
  2. 180s Front-Door L8A2 explore from v057_c46_stage_b/best.m64[:107366] (c=52, already in L8A2 @ 107,366f!)
  3. Select strictly fastest Frame-0 verified .m64 -> runs/old_star_opt/scout-5/v057_opt.m64
  4. Independent continuous Frame-0 verification on baserom.jp.z64 + #211 20-trial RNG & RNG+GT invariance probe
     -> runs/old_star_opt/scout-5/v057_portfolio.json.
"""
import copy, ctypes, json, os, random, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
PRE_LEN = 104205
US_VISIT_LEN = 2536
OLD_V057_DELTA = 9980
CUR_OPT1_TOTAL = 112135

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_frontdoor_l8a2 as FD
import solve_v057_opt2 as S2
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
            entry_info = {
                "frame": PRE_LEN,
                "lvl": f"{s.level}.{s.area}",
                "stars": s.stars,
                "rng": hex(s.rng),
                "pos": [round(x, 1) for x in s.pos],
                "act": hex(s.action),
            }
        if f >= PRE_LEN:
            if s.level == 8 and s.coins > max_c:
                max_c = s.coins
            if s.stars > prev_st:
                st_events.append({"frame": f + 1, "stars": s.stars, "cs_ssl": hex(s.course_stars[7]), "lvl": f"{s.level}.{s.area}"})
        prev_st = s.stars

    # Capture exit state BEFORE running invariance probes!
    exit_info = {
        "stars": s.stars,
        "cs_ssl": hex(s.course_stars[7]),
        "lvl": f"{s.level}.{s.area}",
        "act": hex(s.action),
        "pos": [round(x, 1) for x in s.pos],
        "rng": hex(s.rng),
    }
    ok_f0 = (
        s.stars == 63
        and s.course_stars[7] == 0x75
        and s.level == 6
        and s.area == 3
        and not s.busy()
        and not s.in_save_menu()
    )
    assert ok_f0, f"Frame-0 verify FAILED: {exit_info}"

    visit_pads = pads[PRE_LEN:]
    visit_f = len(visit_pads)
    visit_delta = visit_f - US_VISIT_LEN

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

    return {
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
        "exit": exit_info,
        "max_coins": max_c,
        "star_events": st_events,
        "invariance_probe_211": {
            "rng_only": f"{rng_pass}/20",
            "rng_plus_gt": f"{rng_gt_pass}/20",
            "rng_trials": rng_det,
            "rng_gt_trials": rng_gt_det,
        },
    }


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    candidates = []
    floor_path = os.path.join(OUT_RUNS, "v057_opt_floor.m64")
    _, fp = C.load_m64(floor_path)
    candidates.append((len(fp), "floor_p0_tophole", floor_path))

    # ------------------------------------------------------------------
    # SHOT 1: 180s --mode speedup --load-m64 v057_opt_floor.m64 (1T nice -n 10)
    # ------------------------------------------------------------------
    print("\n================ SHOT 1: 180s --mode speedup on v057_opt_floor.m64 (110,112f) ================", flush=True)
    atlas_sp = os.path.join(OUT_TOOLS, "atlas_v057_full_speedup.json")
    w1 = os.path.join(OUT_RUNS, "v057_full_speedup")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")

    env1 = base_env()
    env1["OSS_TRIAL_FROM"] = str(PRE_LEN)
    env1["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd1 = [
        "nice", "-n", "10", ATLAS_BIN, atlas_sp, "3.00", "1",
        "--mode", "speedup",
        "--load-m64", floor_path,
        "--out", w1,
        "--export-m64", b1,
    ]
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=OBRRT_ROOT, env=env1, capture_output=True, text=True, timeout=300)
    print(f"[Shot 1 Speedup] rc={p1.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p1.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)
    if p1.returncode != 0:
        for ln in (p1.stderr or "").splitlines()[-8:]:
            print("  ERR:", ln, flush=True)

    if os.path.exists(b1):
        p_fin, info = FD.verify_and_trim(b1, pads56, hdr56, jp_gen)
        print("[Shot 1 Direct Verify]:", info, flush=True)
        if p_fin is not None:
            out1 = os.path.join(OUT_RUNS, "v057_speedup_direct.m64")
            C.save_m64(out1, hdr56, p_fin)
            candidates.append((info["total_frames"], "speedup_direct", out1))

    # Also check cells.jsonl of Shot 1 for ANY faster L8A2 TopHole cell (c>=57) -> verbatim 1,179f splice!
    cj1 = os.path.join(w1, "cells.jsonl")
    if os.path.exists(cj1):
        pyr_cands = []
        with open(cj1) as f:
            for ln in f:
                d = json.loads(ln)
                kv = {(a, b): v for a, b, v in d["key"]}
                if kv.get((0, 0)) == 2050 and d["frames"] >= PRE_LEN + 300 and d["frames"] < 108933:
                    # check coins if keyed
                    c_k = kv.get((6, 5), kv.get((5, 5), 0))
                    if c_k >= 56 or c_k == 0:
                        pyr_cands.append((d["frames"], d["node"]))
        pyr_cands.sort()
        print(f"[Shot 1 Tree] Found {len(pyr_cands)} earlier L8A2 cells (<108,933f); checking top 12 for TopHole c>=57...", flush=True)
        checked = 0
        for fr, nid in pyr_cands:
            if checked >= 12:
                break
            pads_n = extract_node_from_run(w1, nid)
            if pads_n[:PRE_LEN] != pads56:
                continue
            out_sp = os.path.join(OUT_RUNS, f"v057_speedup_splice_{nid}.m64")
            ok_s, info_s = S2.splice_l8a2_and_verify(hdr56, pads_n, us_gen, jp_gen, us_pads, pads56, v57, out_sp)
            checked += 1
            if ok_s:
                print(f"  *** TREE TOPHOLE SPLICE HIT! node={nid} total={info_s['total_frames']}f (saved {info_s['saved_vs_opt1']}f vs opt1!) ***", flush=True)
                candidates.append((info_s["total_frames"], f"speedup_splice_{nid}", out_sp))
                break

    # ------------------------------------------------------------------
    # SHOT 2: 180s Front-Door L8A2 explore from v057_c46_stage_b/best.m64[:107366] (c=52 @ 107,366f!)
    # ------------------------------------------------------------------
    print("\n================ SHOT 2: 180s Front-Door L8A2 explore from f=107,366 (c=52) ================", flush=True)
    _, fd_raw = C.load_m64(os.path.join(OUT_RUNS, "v057_c46_stage_b/best.m64"))
    seed_fd = os.path.join(OUT_TOOLS, "v057_c52_fd_107366_seed.m64")
    C.save_m64(seed_fd, hdr56, fd_raw[:107366])
    atlas_fd = os.path.join(OUT_TOOLS, "atlas_v057_l8a2.json")
    FD.make_l8a2_atlas(atlas_fd)
    w2 = os.path.join(OUT_RUNS, "v057_c52_fd_l8a2_exp")
    shutil.rmtree(w2, ignore_errors=True)
    os.makedirs(w2, exist_ok=True)
    b2 = os.path.join(w2, "best.m64")

    env2 = base_env()
    env2["OSS_TRIAL_FROM"] = "107366"
    env2["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd2 = ["nice", "-n", "10", ATLAS_BIN, atlas_fd, "3.00", "1", "--mode", "explore", "--seed", seed_fd, "--out", w2, "--export-m64", b2]
    t0 = time.time()
    p2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=300)
    print(f"[Shot 2 FD L8A2] rc={p2.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p2.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    if os.path.exists(b2):
        p_fin2, info2 = FD.verify_and_trim(b2, pads56, hdr56, jp_gen)
        print("[Shot 2 Frame-0 Verify]:", info2, flush=True)
        if p_fin2 is not None:
            out2 = os.path.join(OUT_RUNS, "v057_c52_fd_opt.m64")
            C.save_m64(out2, hdr56, p_fin2)
            candidates.append((info2["total_frames"], "c52_fd_l8a2", out2))

    # ------------------------------------------------------------------
    # SELECT WINNER, INDEPENDENT FRAME-0 VERIFY + #211 INVARIANCE PROBE
    # ------------------------------------------------------------------
    candidates.sort()
    print("\n================ ALL VERIFIED CANDIDATES ================", flush=True)
    for tot, tag, path in candidates:
        print(f"  {tot}f (dur={tot-PRE_LEN}f, delta={tot-PRE_LEN-US_VISIT_LEN:+d}f, saved_vs_opt1={CUR_OPT1_TOTAL-tot}f, saved_vs_chain={OLD_V057_DELTA-(tot-PRE_LEN-US_VISIT_LEN)}f) [{tag}] {path}", flush=True)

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
