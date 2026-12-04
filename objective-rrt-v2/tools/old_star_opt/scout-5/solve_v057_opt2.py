#!/usr/bin/env python3
"""Multi-checkpoint Drop-2 V057 SSL:100c+S6 optimizer (1T nice -n 10):
Combines:
  1. Drop-2 atlas_search (Tech::HyperFly, SSLOasisEnemies, Shell::Drive, key_coins=true, coin_step=1)
     guided by StageProgress::Thresholds onto Pyramid Top plateau (-1951, 1280, -902) with >=57c!
  2. Verified 2-frame zero-pillar standing Pyramid Top Clip (SE corner act=0x54e + A -> L8A2 [0,5500,256])!
  3. Verbatim 1,179f 7310M L8A2 LockstepSession splice (u=72390..73558 -> 100c+S6, cs_ssl=0x75, 63*, L6A3, d=0.00u)!
  4. Strict continuous Frame-0 JP WASM verification -> runs/old_star_opt/scout-5/v057_opt2.m64!
"""
import copy, json, math, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536
OLD_V057_DELTA = 9980
CUR_OPT1_TOTAL = 112135  # tas120-explorer v057_opt.m64 (+5,394f)

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def walk_step(g, sj, tx, tz, btn=0, mag=127.0):
    mx, _, mz = sj.pos
    sx, sy = world_to_stick(sj.lakitu_yaw, tx - mx, tz - mz, mag=mag)
    p = GamePad(btn, sx, sy)
    g.step_game(p)
    return p


def try_pyramid_top_clip(jp_gen, g, sj):
    """From Mario near (-1951, 1280, -902) on Pyramid top plateau, execute the 2-frame SE-corner
    standing Top Clip into L8A2 [0, 5500, 256]. Returns list of GamePads or None."""
    snap = C.dump_mutable(jp_gen, g)
    pre_pads = []
    # If airborne above plateau, gently steer onto (-1951.1, 1280.0, -902.5)
    for k in range(110):
        mx, my, mz = sj.pos
        dx, dz = -1951.1 - mx, -902.5 - mz
        d = math.hypot(dx, dz)
        if d < 12.0 and abs(my - 1280.0) < 12.0 and sj.fvel < 5.0:
            break
        # Avoid S2 star at (-2050, 1200, -580) by steering slightly east if z > -750
        tx, tz = -1951.1, -902.5
        if mz > -760.0 and mx < -1930.0:
            tx, tz = -1820.0, -860.0
        mag = 127.0 if d > 80 else max(30.0, d * 1.2)
        p = walk_step(g, sj, tx, tz, btn=0, mag=mag)
        pre_pads.append(p)
        if sj.action == 0x54E and sj.pos[2] < -920.0:
            break
        if sj.level == 8 and sj.area == 2 and sj.pos[1] > 5000.0:
            return pre_pads
    if sj.action != 0x54E:
        for _ in range(6):
            p = GamePad(0, 0, 0)
            g.step_game(p); pre_pads.append(p)

    snap_edge = C.dump_mutable(jp_gen, g)
    for ang_deg in range(-75, 95, 10):
        C.restore_mutable(jp_gen, g, snap_edge); sj.refresh_base()
        rad = math.radians(ang_deg)
        dx0 = -1949.0 - sj.pos[0]
        dz0 = -931.0 - sj.pos[2]
        if math.hypot(dx0, dz0) < 1.0:
            dx0, dz0 = 2.0, -28.0
        dx = dx0 * math.cos(rad) - dz0 * math.sin(rad)
        dz = dx0 * math.sin(rad) + dz0 * math.cos(rad)
        pads = []
        hit_54e = False
        for k in range(18):
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=96.0)
            p = GamePad(0, sx, sy)
            g.step_game(p); pads.append(p)
            if sj.action == 0x54E and sj.pos[2] < -920.0:
                hit_54e = True
                break
        if not hit_54e:
            continue
        snap_54e = C.dump_mutable(jp_gen, g)
        for ang2 in (-30, 0, 30, 60):
            C.restore_mutable(jp_gen, g, snap_54e); sj.refresh_base()
            rad2 = math.radians(ang2)
            dx2 = dx * math.cos(rad2) - dz * math.sin(rad2)
            dz2 = dx * math.sin(rad2) + dz * math.cos(rad2)
            sx2, sy2 = world_to_stick(sj.lakitu_yaw, dx2, dz2, mag=84.0)
            tail = [GamePad(0x8000, sx2, sy2)]
            g.step_game(tail[0])
            if sj.pos[1] < 1220.0:
                for k2 in range(44):
                    if k2 < 6:
                        sx3, sy3 = world_to_stick(sj.lakitu_yaw, -1995.0 - sj.pos[0], -971.0 - sj.pos[2], mag=127.0)
                        p3 = GamePad(0, sx3, sy3)
                    else:
                        p3 = GamePad(0, 0, 0)
                    g.step_game(p3); tail.append(p3)
                    if sj.level == 8 and sj.area == 2 and sj.pos[1] > 5000.0:
                        return pre_pads + pads + tail
    C.restore_mutable(jp_gen, g, snap); sj.refresh_base()
    return None


def splice_l8a2_and_verify(hdr, jp_l8a1_pads, us_gen, jp_gen, us_pads, pads56, v57, out_path):
    """Splice verbatim 7310M L8A2 (u=72390..73558) onto L8A1 pads entering TopHole with >=57c,
    then run full continuous Frame-0 JP WASM verification!"""
    if jp_l8a1_pads[:PRE_LEN] != pads56:
        return False, {"reason": "prefix_mismatch_v056"}
    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    j_cut = None
    for f, p in enumerate(jp_l8a1_pads):
        g_jp.step_game(p)
        if f >= PRE_LEN + 290 and sj.level == 8 and sj.area == 2:
            j_cut = f + 1
            break
    if j_cut is None:
        return False, {"reason": "never_entered_L8A2", "coins": sj.coins, "pos": [round(x, 1) for x in sj.pos]}
    pos = sj.pos
    if sj.coins < 57 or not (abs(pos[0]) < 50.0 and pos[1] > 5000.0 and abs(pos[2] - 256.0) < 50.0):
        return False, {"reason": "bad_L8A2_entry", "coins": sj.coins, "pos": [round(x, 1) for x in pos]}

    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    for f in range(72390):
        g_us.step_game(us_pads[f])
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags

    sess = C.LockstepSession(
        g_us, 72390, g_jp, us_pads,
        jp_pads_out=list(jp_l8a1_pads[:j_cut]),
        prev_jp_btn=jp_l8a1_pads[j_cut - 1].button,
        jp_gen=jp_gen,
    )
    while sess.u_idx < 73558:
        sess.step_once()
    req_sb = C.target_star_bits(us_cs0, su.course_stars)
    req_sf = C.target_sf_bits(us_sf0, su.save_flags)
    ok_ls = C.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3)
    if not ok_ls:
        for _ in range(45):
            if C.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3):
                ok_ls = True
                break
            sess._step_jp(C.save_menu_mash_pad(sj, sess.prev_jp_btn))
    if not ok_ls:
        return False, {"reason": "L8A2_lockstep_fail", "coins": sj.coins, "stars": sj.stars, "cs_ssl": hex(sj.course_stars[7])}

    C.save_m64(out_path, hdr, sess.jp_pads)
    hdr2, pads2 = C.load_m64(out_path)
    crc, country = struct.unpack_from("<IH", hdr2, 0xE4)
    g_v = jp_gen.create_game(); sv = C.FastState(g_v, C.JP)
    for p in pads2:
        g_v.step_game(p)
    visit_f = len(pads2) - PRE_LEN
    visit_delta = visit_f - US_VISIT_LEN
    ok_f0 = (
        crc == 0x4EAA3D0E
        and country == 0x004A
        and pads2[:PRE_LEN] == pads56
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
        "visit_frames": visit_f,
        "visit_delta": visit_delta,
        "saved_vs_chain": OLD_V057_DELTA - visit_delta,
        "saved_vs_opt1": CUR_OPT1_TOTAL - len(pads2),
        "stars": sv.stars,
        "cs_ssl": hex(sv.course_stars[7]),
        "lvl": f"{sv.level}.{sv.area}",
        "act": hex(sv.action),
        "pos": [round(x, 1) for x in sv.pos],
        "rng": hex(sv.rng),
    }


def make_plateau_atlas(path, coin_step=1):
    """Guide atlas_search to collect >=57c (using Drop-2 SSLOasisEnemies + Tech::HyperFly + Coins)
    and climb straight onto Pyramid Top plateau (-1951, 1280, -902) (StageProgress::Thresholds + Lens)!"""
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
            p["coin_step"] = coin_step
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            # Keep Drop-2 SSLOasisEnemies + SSLCap + SSLShellNear + add Pyramid Top Plateau Lens!
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLOasisEnemies", "SSLShellNear")
            ]
            c["children"].append({
                "kind": "Lens",
                "name": "SSLPyramidTopPlateau",
                "params": {
                    "center": [-1951.0, 1280.0, -902.0],
                    "radius": 280.0,
                    "grid_log2": 6,
                    "speed_step": 16,
                    "yaw_bins": 8,
                    "min_coins": 57,
                },
            })
            # StageProgress::Thresholds toward Pyramid Top plateau (-1951, 1280, -902) when coins >= 57!
            p["directive_rules"] = [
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
                        "Tech::HyperFly": 95.0,
                        "Shell::Drive": 60.0,
                        "Shell::Ride": 40.0,
                        "Coins::ClusterTour": 65.0,
                        "Coins::Reach100": 55.0,
                        "Coins::Milestone": 40.0,
                        "Coin::Collect": 85.0,
                        "CoinFormation::Sweep": 70.0,
                        "Enemy::Defeat": 65.0,
                        "RedCoin::Next": 55.0,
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
                        "Pyramid::TopHole": 120.0,
                        "WarpHole::Enter": 120.0,
                        "Tech::HyperFly": 80.0,
                        "WallKick::Climb": 35.0,
                        "TripleJumpWallKick::Climb": 35.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["stage_bonus"] = 250
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    dw["PyramidPillar::Touch"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def run_shot(tag, seed_pads, hdr, minutes, coin_step, us_gen, jp_gen, us_pads, pads56, v57, best_total_ref):
    work_dir = os.path.join(OUT_RUNS, f"v057_{tag}")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    atlas_json = os.path.join(work_dir, "atlas.json")
    C.save_m64(seed_m64, hdr, seed_pads)
    make_plateau_atlas(atlas_json, coin_step=coin_step)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{tag}] 1T nice -n 10 Drop-2 explore from f={len(seed_pads)} (+{len(seed_pads)-PRE_LEN}f, {minutes*60:.0f}s) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    print(f"  [{tag}] done rc={proc.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (proc.stdout or "").splitlines()[-10:]:
        print("   ", ln, flush=True)

    # Check 1: Did atlas_search reach L8A2 directly?
    if os.path.exists(best_m64):
        _, bpads = C.load_m64(best_m64)
        cand_out = os.path.join(work_dir, "direct_verified.m64")
        ok, info = splice_l8a2_and_verify(hdr, bpads, us_gen, jp_gen, us_pads, pads56, v57, cand_out)
        print(f"  [{tag}] direct L8A2 splice: {json.dumps(info)}", flush=True)
        if ok and info["total_frames"] < best_total_ref[0]:
            best_total_ref[0] = info["total_frames"]
            final_out = os.path.join(OUT_RUNS, "v057_opt2.m64")
            shutil.copyfile(cand_out, final_out)
            print(f"  *** NEW BEST V057 OPT2 ({tag} direct): {info['total_frames']}f (delta={info['visit_delta']:+d}f, saved {info['saved_vs_opt1']}f vs opt1 / {info['saved_vs_chain']}f vs chain!) -> {final_out} ***", flush=True)
            return
        # Check 1B: Did best.m64 reach >=57c near Pyramid Top plateau (y >= 1150, dist_xz < 600)? Try 2-frame Standing Top Clip!
        g_t = jp_gen.create_game(); s_t = C.FastState(g_t, C.JP)
        clip_cut = None
        for f, p in enumerate(bpads):
            g_t.step_game(p)
            if f >= len(seed_pads) and s_t.level == 8 and s_t.area == 1 and s_t.coins >= 57:
                if s_t.pos[1] >= 1200.0 and math.hypot(s_t.pos[0] + 1951.0, s_t.pos[2] + 902.0) < 420.0:
                    clip_cut = f + 1
                    break
        if clip_cut is not None:
            print(f"  [{tag}] best.m64 hit >=57c on Pyramid Top at f={clip_cut} (c={s_t.coins}, pos={[round(x) for x in s_t.pos]}) -> trying 2-frame Top Clip!", flush=True)
            cpads = try_pyramid_top_clip(jp_gen, g_t, s_t)
            if cpads is not None:
                full_l8a1 = list(bpads[:clip_cut]) + cpads
                cand_out2 = os.path.join(work_dir, "clip_verified.m64")
                ok2, info2 = splice_l8a2_and_verify(hdr, full_l8a1, us_gen, jp_gen, us_pads, pads56, v57, cand_out2)
                print(f"  [{tag}] TOP CLIP + L8A2 splice: {json.dumps(info2)}", flush=True)
                if ok2 and info2["total_frames"] < best_total_ref[0]:
                    best_total_ref[0] = info2["total_frames"]
                    final_out = os.path.join(OUT_RUNS, "v057_opt2.m64")
                    shutil.copyfile(cand_out2, final_out)
                    print(f"  *** NEW BEST V057 OPT2 ({tag} clip): {info2['total_frames']}f (delta={info2['visit_delta']:+d}f, saved {info2['saved_vs_opt1']}f vs opt1 / {info2['saved_vs_chain']}f vs chain!) -> {final_out} ***", flush=True)
                    return

    # Check 2: Scan cells.jsonl for any SSLPryamidTopPlateau cell (or high-y >=57c cell near (-1951, 1280, -902))!
    cells_path = os.path.join(work_dir, "cells.jsonl")
    if os.path.exists(cells_path):
        # Print max coins and any SSLPyramidTopPlateau / Course_SSL_Pyramid hits!
        max_c = 0
        plat_cells = []
        for ln in open(cells_path):
            r = json.loads(ln)
            if r["frames"] < len(seed_pads):
                continue
            # Check lens / coins in key
            has_plat = False
            c_val = 0
            for o, f, v in r["key"]:
                if o == 5 and f in (5, 9):
                    c_val = max(c_val, v)
                if o > 5 and f == 0:
                    pass
            if c_val > max_c:
                max_c = c_val
            if r.get("group") == "Course_SSL" and c_val >= 57:
                plat_cells.append((r["frames"], r["cell"], c_val))
        print(f"  [{tag}] cells.jsonl f>={len(seed_pads)}: max_coin_key={max_c}, >=57c_cells={len(plat_cells)}", flush=True)


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    _, pads57 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v057.m64"))

    best_total_ref = [CUR_OPT1_TOTAL]

    # SHOT 1A: From chain/v057.m64[:106852] (52c, +2647f, right on top of 5-coin line + Pyramid North Ledge!)
    run_shot("1A_52c", pads57[:106852], hdr56, 1.50, 1, us_gen, jp_gen, us_pads, pads56, v57, best_total_ref)

    # SHOT 1B: From chain/v057.m64[:105619] (40c, +1414f, Wing Cap active, only +17c needed!)
    run_shot("1B_40c", pads57[:105619], hdr56, 2.00, 2, us_gen, jp_gen, us_pads, pads56, v57, best_total_ref)


if __name__ == "__main__":
    main()
