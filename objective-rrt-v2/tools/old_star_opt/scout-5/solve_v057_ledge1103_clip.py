#!/usr/bin/env python3
"""From [n9473] node=5465 (f=106,596, c=52, standing flat on fy=1103 south ledge [-2027,1103,-427]):
  1. Walk north past S2 star (-2050,1200,-580) along x=-1920..-1951 -> backflip/sideflip/DJ onto
     flat fy=1280 under-cap bay (-1951, 1280, -860)! (Or 30s tiny atlas_search backup!)
  2. Execute 2-frame zero-pillar standing Pyramid Top Clip (S2.try_pyramid_top_clip) -> L8A2 [0,5500,256]!
  3. Verbatim 735f 7310M L8A2 Lockstep -> u_rel=2135 (c=95+, ALL 5 SECRETS DONE, S6 SPAWNED at [803,1229,2337]!)
  4. 180s atlas_search c96_finisher -> grab 5 coins at (-322..+318,1774,2794) -> 100c + S6 -> L6A3!
  5. Strict independent Frame-0 verification on baserom.jp.z64 + #211 20-trial probe
     -> runs/old_star_opt/scout-5/v057_fast2.m64 + v057_fast2_portfolio.json!
"""
import copy, json, math, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
PRE_LEN = 104205

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_frontdoor_l8a2 as FD
import solve_v057_opt2 as S2
import solve_v057_tophole_ship as TH
from solve_v057_stage_b_c import extract_node_from_run
from polish_and_ship_v057 import standalone_verify_and_probe
from sm64_binds import SM64GameGenerator, GamePad


def try_bay1280_and_clip(jp_gen, g, s, base_pads):
    """From flat fy=1103 south ledge, climb up onto fy=1280 under-cap bay and execute 2-frame Top Clip!"""
    snap = C.dump_mutable(jp_gen, g)
    # Try multiple clean climb recipes from fy=1103 -> fy=1280 bay (-1951, 1280, -860)!
    # Note: y=1103 ledge extends from z ≈ -350 to z ≈ -750, x ≈ -2200 to -1850; S2 star is at (-2050, 1200, -580).
    # Walking north along x=-1890..-1940 completely clears S2 star!
    # First dodge EAST past S2 star (-2050, 1200, -580) (radius ~140u) before heading north!
    for x_lane in (-1860.0, -1830.0, -1885.0, -2220.0):
        for z_stop in (-660.0, -690.0, -720.0, -745.0):
            for mode in ("backflip", "sideflip", "dj", "tj"):
                C.restore_mutable(jp_gen, g, snap); s.refresh_base()
                b2 = []; prev_btn = 0; phase = 0
                for k in range(150):
                    mx, my, mz = s.pos
                    fy = C.read_f32(s.base, C.JP["gMarioStates"] + 112)
                    if s.stars > 61 or my < 950.0:
                        break
                    # Check if on fy=1280 under-cap bay!
                    if abs(fy - 1280.0) < 3.0 and abs(my - 1280.0) < 15.0 and -2180 < mx < -1830 and -980 < mz < -740:
                        cp = S2.try_pyramid_top_clip(jp_gen, g, s)
                        if cp is not None:
                            return base_pads + b2 + cp, s.coins, (x_lane, z_stop, mode, k)
                        break

                    if mz > z_stop and phase == 0:
                        # If still south of S2 star and too close to x=-2050, sidestep straight to x_lane FIRST!
                        if mz > -680.0 and ((x_lane > -2000 and mx < x_lane - 25.0) or (x_lane < -2100 and mx > x_lane + 25.0)):
                            tx, tz = x_lane, mz
                        else:
                            tx, tz = x_lane, z_stop - 80.0
                        p = S2.walk_step(g, s, tx, tz, btn=0, mag=115.0)
                        b2.append(p); prev_btn = 0
                        continue

                    # At z <= z_stop: execute climb maneuver onto y=1280 bay (-1951, -860)!
                    phase += 1
                    if mode == "backflip":
                        if phase <= 5:
                            p = S2.walk_step(g, s, x_lane, mz + 250.0, btn=0, mag=127.0)  # turn south
                        elif phase <= 10:
                            p = GamePad(C.Z_TRIG, 0, 0); g.step_game(p)
                        elif phase <= 16:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=C.Z_TRIG | C.A_BTN, mag=127.0)
                        else:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=0, mag=127.0)
                        b2.append(p)
                    elif mode == "sideflip":
                        if phase <= 8:
                            p = S2.walk_step(g, s, x_lane, mz + 250.0, btn=0, mag=127.0)
                        elif phase <= 14:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=C.A_BTN, mag=127.0)
                        else:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=0, mag=127.0)
                        b2.append(p)
                    elif mode == "dj":
                        btn = C.A_BTN if (s.action in (0x4000440, 0x4000470, 0x4000472, 0xc400201) and not (prev_btn & C.A_BTN)) else (C.A_BTN if (prev_btn & C.A_BTN and phase % 12 < 7) else 0)
                        p = S2.walk_step(g, s, -1951.1, -860.0, btn=btn, mag=127.0)
                        b2.append(p); prev_btn = btn
                    elif mode == "tj":
                        # Crouch-stop then backflip directly facing south
                        if phase <= 6:
                            p = GamePad(0, 0, 0); g.step_game(p)
                        elif phase <= 9:
                            p = S2.walk_step(g, s, mx, mz + 200.0, btn=0, mag=70.0)
                        elif phase <= 13:
                            p = GamePad(C.Z_TRIG, 0, 0); g.step_game(p)
                        elif phase <= 20:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=C.Z_TRIG | C.A_BTN, mag=127.0)
                        else:
                            p = S2.walk_step(g, s, -1951.1, -860.0, btn=0, mag=127.0)
                        b2.append(p)
    return None, 0, None


def main():
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    wdir = os.path.join(OUT_RUNS, "v057_ledge_n9473")
    pads_5465 = extract_node_from_run(wdir, 5465)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in pads_5465: g.step_game(p)
    print(f"Start node=5465: f={len(pads_5465)} c={s.coins} pos={[round(x,1) for x in s.pos]} fy={C.read_f32(s.base, C.JP['gMarioStates']+112):.1f} act={hex(s.action)}", flush=True)

    full_top, c_top, meta = try_bay1280_and_clip(jp_gen, g, s, pads_5465)
    if full_top is None:
        print("Deterministic backflip missed; printing debug trace for x_lane=-1890 z_stop=-690 backflip:", flush=True)
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        for p in pads_5465: g2.step_game(p)
        phase = 0
        for k in range(60):
            mx, my, mz = s2.pos
            if mz > -690.0 and phase == 0:
                tx, tz = (-1860.0, mz) if mx < -1885.0 else (-1860.0, -770.0)
                S2.walk_step(g2, s2, tx, tz, btn=0, mag=115.0)
            else:
                phase += 1
                if phase <= 5: S2.walk_step(g2, s2, -1890.0, mz + 250.0, btn=0, mag=127.0)
                elif phase <= 10: g2.step_game(GamePad(C.Z_TRIG, 0, 0))
                elif phase <= 16: S2.walk_step(g2, s2, -1951.1, -860.0, btn=C.Z_TRIG | C.A_BTN, mag=127.0)
                else: S2.walk_step(g2, s2, -1951.1, -860.0, btn=0, mag=127.0)
            if k % 3 == 0:
                fy = C.read_f32(s2.base, C.JP["gMarioStates"] + 112)
                print(f"  k={k:2d} ph={phase:2d} pos=({s2.pos[0]:6.0f},{s2.pos[1]:4.0f},{s2.pos[2]:6.0f}) fy={fy:6.1f} act={hex(s2.action)} st={s2.stars}")
        return

    print(f"*** TOP CLIP WIN!! meta={meta} top_f={len(full_top)} (dur={len(full_top)-PRE_LEN}f) c={c_top} ***", flush=True)
    C.save_m64(os.path.join(OUT_RUNS, "v057_fast2_topclip_seed.m64"), hdr56, full_top)

    # Stage C: Verbatim 735f 7310M L8A2 lockstep -> u_rel=2135 (c=95+, ALL 5 SECRETS DONE, S6 SPAWNED!)
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    u_a2 = None
    for f_u in range(71022 + 1450):
        g_us.step_game(us_pads[f_u])
        if f_u >= 71022 + 1340 and su.level == 8 and su.area == 2 and su.pos[1] >= 3500.0:
            u_a2 = f_u + 1; break
    g_jp = jp_gen.create_game(); sj2 = C.FastState(g_jp, C.JP)
    for p in full_top: g_jp.step_game(p)
    sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(full_top), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71022 + 2135:
        sess.step_once()
    pads_c95 = list(sess.jp_pads)
    print(f"Stage C L8A2 Lockstep -> u_rel=2135: f={len(pads_c95)} (dur={len(pads_c95)-PRE_LEN}f) c={sj2.coins} st={sj2.stars} pos={[round(v,1) for v in sj2.pos]}", flush=True)

    # Stage D: 180s c96_finisher -> grab 5 coins at (-322..+318,1774,2794) -> 100c + S6 -> L6A3!
    seed_d = os.path.join(OUT_TOOLS, "v057_fast2_c95_seed.m64")
    C.save_m64(seed_d, hdr56, pads_c95)
    atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
    TH.make_c96_finisher_atlas(atlas_d)
    wd = os.path.join(OUT_RUNS, "v057_fast2_c95_fin")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    bd = os.path.join(wd, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(len(pads_c95))
    env["OSS_TRIAL_GOAL"] = "stars:63@6.3"

    cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "3.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
    print(f"\n=== Stage D: 180s c={sj2.coins} -> 100c + S6 -> L6A3 (1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=300)
    print(f"Stage D rc={pd.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pd.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    if os.path.exists(bd):
        p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
        print("Stage D Verify:", info, flush=True)
        if p_fin is not None:
            out_fast2 = os.path.join(OUT_RUNS, "v057_fast2.m64")
            C.save_m64(out_fast2, hdr56, p_fin)
            summary = standalone_verify_and_probe(out_fast2, pads56, jp_gen)
            summary["winner_tag"] = "ledge1103_topclip_c95"
            summary["saved_vs_ship1_110111"] = 110111 - summary["total_frames"]
            port2 = os.path.join(OUT_RUNS, "v057_fast2_portfolio.json")
            json.dump(summary, open(port2, "w"), indent=2)
            print("\n================ FINAL VERIFIED V057 FAST2 ================", flush=True)
            print(json.dumps({k: v for k, v in summary.items() if k != "invariance_probe_211"}, indent=2), flush=True)
            print("INVARIANCE #211:", summary["invariance_probe_211"]["rng_only"], "RNG |", summary["invariance_probe_211"]["rng_plus_gt"], "RNG+GT", flush=True)


if __name__ == "__main__":
    main()
