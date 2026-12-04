#!/usr/bin/env python3
"""ZERO-RED-COIN Pure-Clockwise V057 ACT_FLYING Solver (28c -> 57c..58c in ~151f after rel=1175!).

Route (100% static coins + 4 Pokey Blue Coins, ZERO red coins, ZERO RNG manip, right on chain/v056.m64 AS-IS!):
  Hop 1 (44f, saved): rel=1175 -> SW Pokey Head kill [-5372, 540, 3090] (spawns +5c SW BC!)
  Hop 2 (~12f): West 5-coin line [-5920, 72, -600..-1240] (+5c -> 33c, or +4c -> 32c)
  Hop 3 (~14f): Pyramid North Ledge 5-coin line [-2610..-1970, 768, -2180] (total >= 37c!)
  Hop 4 (~21f): E Blue Coin slot=196 (+5c -> >= 42c)
  Hop 5 (~11f): SE Blue Coin slot=137 (+5c -> >= 47c)
  Hop 6 (~29f): SW Blue Coin (live slot!) (+5c -> >= 52c)
  Hop 7 (~20f): NW Blue Coin slot=153 (+5c -> >= 57c!! Pointing straight at Pyramid Top!)
Saves incremental checkpoint after EVERY hop -> runs/old_star_opt/scout-5/v057_direct57c_ckpt.json!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, find_sw_blue_coin, yaw_err
from solve_v057_fly_hops_v2 import shoot_hop_v2

def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_direct57c_ckpt.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game()
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 72197: # rel=1175
        sess.step_once()
    j_start = len(sess.jp_pads)

    if os.path.exists(out_path):
        ck = json.load(open(out_path))
        stage_done = ck["stage"]
        all_pads = [tuple(p) for p in ck["pads"]]
    else:
        ck45 = json.load(open(os.path.join(BASE, "runs/old_star_opt/scout-5/v057_ckpt_45c.json")))
        stage_done = "Hop1"
        all_pads = [tuple(p) for p in ck45["pads"][:44]]

    for sx, sy in all_pads:
        g_jp.step_game(GamePad(0, sx, sy))
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} (fly_f={len(all_pads)}, rel={1175+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fv={st[3]:.1f} fa1={st[5]} av1={st[7]} sw_bc={find_sw_blue_coin(sj)}", flush=True)

    STAGE_ORDER = ["Hop1", "Hop2", "Hop3", "Hop4", "Hop5", "Hop6", "Hop7_57c"]
    def need(stage_name):
        return STAGE_ORDER.index(stage_name) > STAGE_ORDER.index(stage_done)

    def save_ckpt(stage_name):
        nonlocal stage_done
        stage_done = stage_name
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        json.dump({
            "stage": stage_name, "rel_start": 1175, "j_start": j_start,
            "n_pads": len(all_pads), "coins": sj.coins,
            "end_state": list(read_fly_state(sj)),
            "sw_bc": find_sw_blue_coin(sj),
            "nw_bc": get_obj_pos(sj, 153),
            "e_bc": get_obj_pos(sj, 196),
            "se_bc": get_obj_pos(sj, 137),
            "pads": all_pads
        }, open(out_path, "w"), indent=2)

    # HOP 2: West 5-coin line [-5920, 72, -600..-1240] (+5c -> 33c, fallback +4c -> 32c)
    if need("Hop2"):
        h2 = None
        for target_c in (33, 32):
            def chk_h2(g, s, pads, tc=target_c):
                st2 = read_fly_state(s)
                return (s.coins >= tc and st2[7] <= 200), s.coins, f"c={s.coins} fa1={st2[5]} av1={st2[7]} sw_bc={find_sw_blue_coin(s)}"
            h2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                              waypoints=[(-5920.0, 88.0, -600.0, 45.0), (-5920.0, 88.0, -1240.0, 45.0)],
                              T_range=[11, 12, 13, 14, 15],
                              next_target=(-2610.0, 795.0, -2180.0),
                              min_y=65.0, end_y_range=(65.0, 260.0),
                              wasm_check_fn=chk_h2, K=6, gens=65, pop_n=180, seed=21, tag=f"Hop2_WestLine_{target_c}c")
            if h2: break
        if not h2: return
        all_pads.extend(h2[4]); snap_cur = h2[5]; save_ckpt("Hop2")

    # HOP 3: Pyramid North Ledge 5-coin line [-2610..-1970, 768, -2180] -> total >= 37c!
    if need("Hop3"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        e_pos = get_obj_pos(sj, 196) or (4877.0, 136.0, 694.0)
        def chk_h3(g, s, pads):
            st3 = read_fly_state(s)
            return (s.coins >= 37 and st3[7] <= 200), s.coins, f"c={s.coins} fa1={st3[5]} av1={st3[7]}"
        h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2530.0, 795.0, -2180.0, 45.0), (-1970.0, 795.0, -2180.0, 45.0)],
                          T_range=[13, 14, 15, 16, 17, 18, 19, 20],
                          next_target=(e_pos[0], e_pos[1]+35.0, e_pos[2]),
                          min_y=95.0, end_y_range=(750.0, 1020.0),
                          wasm_check_fn=chk_h3, K=8, gens=70, pop_n=180, seed=31, tag="Hop3_PyrLedge_37c")
        if not h3: return
        all_pads.extend(h3[4]); snap_cur = h3[5]; save_ckpt("Hop3")

    # HOP 4: E Blue Coin slot=196 (+5c -> >= 42c)
    if need("Hop4"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 5
        e_pos = get_obj_pos(sj, 196) or (4877.0, 136.0, 694.0)
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        print(f"  Live E BC={tuple(round(v,1) for v in e_pos)} SE BC={tuple(round(v,1) for v in se_pos)} SW BC={find_sw_blue_coin(sj)}", flush=True)
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= c_goal and st4[7] <= 200), s.coins, f"c={s.coins} fa1={st4[5]} av1={st4[7]}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(e_pos[0], e_pos[1]+30.0, e_pos[2]+20.0, 45.0)],
                          T_range=[19, 20, 21, 22, 23, 24, 25],
                          next_target=(se_pos[0], se_pos[1]+35.0, se_pos[2]),
                          min_y=150.0, end_y_range=(155.0, 380.0),
                          wasm_check_fn=chk_h4, K=8, gens=65, pop_n=180, seed=41, tag=f"Hop4_E+5c_{c_goal}c")
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4")

    # HOP 5: SE Blue Coin slot=137 (+5c -> >= 47c)
    if need("Hop5"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 5
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        sw_bc = find_sw_blue_coin(sj)
        sw_pos = sw_bc[1] if sw_bc else (-5200.0, 0.0, 3200.0)
        def chk_h5(g, s, pads):
            st5 = read_fly_state(s)
            return (s.coins >= c_goal and st5[7] <= 200), s.coins, f"c={s.coins} fa1={st5[5]} av1={st5[7]} sw_bc={find_sw_blue_coin(s)}"
        h5 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+35.0, se_pos[2]-20.0, 45.0)],
                          T_range=[10, 11, 12, 13, 14, 15],
                          next_target=(sw_pos[0], sw_pos[1]+35.0, sw_pos[2]),
                          min_y=90.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h5, K=7, gens=65, pop_n=170, seed=51, tag=f"Hop5_SE+5c_{c_goal}c")
        if not h5: return
        all_pads.extend(h5[4]); snap_cur = h5[5]; save_ckpt("Hop5")

    # HOP 6: DIRECT SW Blue Coin (+5c -> >= 52c, skipping SWRed completely!)
    if need("Hop6"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 5
        sw_bc = find_sw_blue_coin(sj)
        sw_pos = sw_bc[1] if sw_bc else (-5200.0, 0.0, 3200.0)
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        print(f"  Live SW BC={sw_bc} NW BC={tuple(round(v,1) for v in nw_pos)}", flush=True)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            return (s.coins >= c_goal and st6[7] <= 200), s.coins, f"c={s.coins} fa1={st6[5]} av1={st6[7]}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(sw_pos[0], sw_pos[1]+35.0, sw_pos[2], 45.0)],
                          T_range=[26, 27, 28, 29, 30, 31, 32, 34],
                          next_target=(nw_pos[0], nw_pos[1]+35.0, nw_pos[2]),
                          min_y=110.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h6, K=9, gens=65, pop_n=180, seed=61, tag=f"Hop6_SWBC+5c_{c_goal}c")
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6")

    # HOP 7: NW Blue Coin slot=153 (+5c -> >= 57c!! Heading clockwise toward Pyramid Top!)
    if need("Hop7_57c"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        def chk_h7(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa1={st7[5]} av1={st7[7]}"
        h7 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(nw_pos[0], nw_pos[1]+35.0, nw_pos[2], 45.0)],
                          T_range=[18, 19, 20, 21, 22, 24, 26],
                          next_target=(-2048.0, 1340.0, -1024.0),
                          min_y=95.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h7, K=8, gens=65, pop_n=180, seed=71, tag="Hop7_NWBC+5c_57c")
        if not h7: return
        all_pads.extend(h7[4]); snap_cur = h7[5]; save_ckpt("Hop7_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    print(f"\n*** ZERO-RED-COIN 57c REACHED IN AIRBORNE ACT_FLYING!! fly_f={len(all_pads)} (rel={1175+len(all_pads)}, vs 7310M rel=1325: {len(all_pads)-150:+d}f before TopClip!) c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)

if __name__ == "__main__":
    main()
