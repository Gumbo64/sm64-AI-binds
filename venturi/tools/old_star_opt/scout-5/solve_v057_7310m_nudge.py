#!/usr/bin/env python3
"""7310M-Nudge V057 ACT_FLYING Solver (~+15..+30f vs US 7310M right on chain/v056.m64 AS-IS!).

Follows 7310M's EXACT natural clockwise loop starting at rel=1185 (c=28, pos=[-467,714,-1961]):
  Hop 1  (~21f): rel=1185 -> SW Pokey Head kill [-5372, 540, 3090] (act=101 -> spawns +5c SW BC!)
  Hop 2a (~11f): -> West 2-coin line [-5920, 72, -760/-920] (+2c -> 30c, neutral av1 -> NW BC!)
  Hop 2b (~9f):  -> NW Blue Coin slot=153 [-6939, 18, -3623] (+5c -> 35c)
  Hop 3  (~11f): -> NW Pit Red [-5270, -170, -6780] (+2c -> 37c) [if crater fails, auto-fallback to SWRed on Hop 7!]
  Hop 4  (~25f): -> NRed [3380, 10, -4900] (+2c -> 39c / 37c)
  Hop 5  (~17f): -> E Blue Coin slot=196 [4877, 136, 694] (+5c -> 44c / 42c)
  Hop 6  (~11f): -> SE Blue Coin slot=137 [4736, 0, 4279] (+5c -> 49c / 47c)
  Hop 7  (~28f): -> SW Blue Coin (live landed pos!) (+5c -> 54c) [or SWRed + SW BC if Hop 3 skipped]
  Hop 8  (~18f): -> Pyramid North Ledge [-2290/-2130/-1970, 768, -2180] (+3c -> 57c!!)
Saves incremental checkpoint after EVERY hop -> runs/old_star_opt/scout-5/v057_nudge_ckpt.json!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, find_sw_pokey_head, find_sw_blue_coin, yaw_err
from solve_v057_fly_hops_v2 import shoot_hop_v2

def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_nudge_ckpt.json")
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
    while sess.u_idx < 72207: # rel=1185!
        sess.step_once()
    j_start = len(sess.jp_pads)
    u_start = sess.u_idx # 72207

    if os.path.exists(out_path):
        ck = json.load(open(out_path))
        stage_done = ck["stage"]
        all_pads = [tuple(p) for p in ck["pads"]]
        got_nw_pit = ck.get("got_nw_pit", False)
    else:
        stage_done = "Start"
        all_pads = []
        got_nw_pit = False

    for sx, sy in all_pads:
        g_jp.step_game(GamePad(0, sx, sy))
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} (fly_f={len(all_pads)}, rel={1185+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fv={st[3]:.1f} fa1={st[5]} av1={st[7]} got_nw_pit={got_nw_pit}", flush=True)

    STAGE_ORDER = ["Start", "Hop1", "Hop2a", "Hop2b", "Hop3", "Hop4", "Hop5", "Hop6", "Hop7a", "Hop7b", "Hop8_57c"]
    def need(stage_name):
        return STAGE_ORDER.index(stage_name) > STAGE_ORDER.index(stage_done)

    def save_ckpt(stage_name):
        nonlocal stage_done
        stage_done = stage_name
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        json.dump({
            "stage": stage_name, "rel_start": 1185, "j_start": j_start,
            "n_pads": len(all_pads), "coins": sj.coins, "got_nw_pit": got_nw_pit,
            "end_state": list(read_fly_state(sj)),
            "sw_bc": find_sw_blue_coin(sj),
            "nw_bc": get_obj_pos(sj, 153),
            "e_bc": get_obj_pos(sj, 196),
            "se_bc": get_obj_pos(sj, 137),
            "pads": all_pads
        }, open(out_path, "w"), indent=2)

    # HOP 1: rel=1185 -> SW Pokey Head kill [-5372, 540, 3090] -> curve inside SW cliff to [-6050, 420, 1500] heading NNW!
    if need("Hop1"):
        def chk_h1(g, s, pads):
            hd = find_sw_pokey_head(s)
            bc = find_sw_blue_coin(s)
            hit = (hd is not None and hd[2] == 101) or (bc is not None)
            st1 = read_fly_state(s)
            dir_ok = (st1[5] <= -22000 or st1[5] >= 28000) and (st1[0] > -6500.0) and (st1[2] < 2200.0)
            return (hit and dir_ok), (1 if hit else 0), f"hit={hit} fa1={st1[5]} av1={st1[7]} pos={[round(v) for v in st1[:3]]}"
        h1 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5372.0, 540.0, 3090.0, 55.0), (-6050.0, 360.0, 1400.0, 380.0)],
                          T_range=[26, 27, 28, 29, 30, 31],
                          next_target=(-5920.0, 88.0, -840.0),
                          min_y=140.0, end_y_range=(220.0, 520.0), end_pitch_max=(-2200, 1500),
                          wasm_check_fn=chk_h1, K=9, gens=70, pop_n=180, seed=11,
                          tag="Hop1_SWPokey+ClearCliff", init_pads=us_pads[u_start:u_start+31], turn_dir=-1)
        if not h1: return
        all_pads.extend(h1[4]); snap_cur = h1[5]; save_ckpt("Hop1")

    # HOP 2a: [-6050, 360, 1400] -> West 2-coin line [-5920, 72, -760/-920] (+2c -> 30c), neutral/slight-left av1 for NW BC!
    if need("Hop2a"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        def chk_h2a(g, s, pads):
            st2 = read_fly_state(s)
            return (s.coins >= 30 and st2[7] > -650), s.coins, f"c={s.coins} fa1={st2[5]} av1={st2[7]} sw_bc={find_sw_blue_coin(s)}"
        h2a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(-5920.0, 88.0, -760.0, 50.0), (-5920.0, 88.0, -920.0, 50.0)],
                           T_range=[6, 7, 8, 9, 10, 11],
                           next_target=(nw_pos[0], nw_pos[1]+35.0, nw_pos[2]),
                           min_y=70.0, end_y_range=(65.0, 240.0),
                           wasm_check_fn=chk_h2a, K=5, gens=65, pop_n=180, seed=21,
                           tag="Hop2a_West2+2c", turn_dir=0)
        if not h2a: return
        all_pads.extend(h2a[4]); snap_cur = h2a[5]; save_ckpt("Hop2a")

    # HOP 2b: West 2-coin -> NW Blue Coin slot=153 [-6939, 18, -3623] (+5c -> 35c)
    if need("Hop2b"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        def chk_h2b(g, s, pads):
            st2 = read_fly_state(s)
            return (s.coins >= 35), s.coins, f"c={s.coins} fa1={st2[5]} av1={st2[7]}"
        h2b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(nw_pos[0], nw_pos[1]+35.0, nw_pos[2], 45.0)],
                           T_range=[8, 9, 10, 11, 12, 13],
                           next_target=(-5270.0, -135.0, -6780.0),
                           min_y=55.0, end_y_range=(45.0, 240.0),
                           wasm_check_fn=chk_h2b, K=5, gens=65, pop_n=180, seed=22,
                           tag="Hop2b_NWBC+5c", turn_dir=-1)
        if not h2b: return
        all_pads.extend(h2b[4]); snap_cur = h2b[5]; save_ckpt("Hop2b")

    # HOP 3: OPTIONAL NW Pit Red [-5270, -170, -6780] (+2c -> 37c, straight NNE!)
    if need("Hop3"):
        def chk_h3(g, s, pads):
            st3 = read_fly_state(s)
            return (s.coins >= 37), s.coins, f"c={s.coins} fa1={st3[5]} av1={st3[7]} y={st3[1]:.0f}"
        h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5270.0, -135.0, -6780.0, 45.0)],
                          T_range=[10, 11, 12, 13, 14],
                          next_target=(3380.0, 40.0, -4900.0),
                          min_y=55.0, end_y_range=(-145.0, 220.0),
                          wasm_check_fn=chk_h3, K=6, gens=60, pop_n=170, seed=31,
                          tag="Hop3_NWPitRed+2c", turn_dir=-1)
        if h3:
            got_nw_pit = True
            all_pads.extend(h3[4]); snap_cur = h3[5]
        else:
            print("  [Hop3] NW Pit Red skipped -> will collect SWRed (+2c) on Hop 7a!", flush=True)
            got_nw_pit = False
        save_ckpt("Hop3")

    # HOP 4: -> NRed [3380, 10, -4900] (+2c -> 39c if got_nw_pit else 37c)
    if need("Hop4"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 2
        e_pos = get_obj_pos(sj, 196) or (4877.0, 136.0, 694.0)
        T_h4 = [24, 25, 26, 27, 28, 29, 30] if got_nw_pit else [30, 31, 32, 33, 34, 35, 36]
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= c_goal and st4[5] < 16800 and st4[7] <= 0), s.coins, f"c={s.coins} fa1={st4[5]} av1={st4[7]}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(3380.0, 40.0, -4900.0, 40.0)],
                          T_range=T_h4,
                          next_target=(e_pos[0], e_pos[1]+35.0, e_pos[2]),
                          min_y=90.0, end_y_range=(35.0, 260.0),
                          wasm_check_fn=chk_h4, K=10, gens=70, pop_n=180, seed=41,
                          tag=f"Hop4_NRed+2c_{c_goal}c", turn_dir=-1)
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4")

    # HOP 5: NRed -> E Blue Coin slot=196 (+5c -> 44c / 42c)
    if need("Hop5"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 5
        e_pos = get_obj_pos(sj, 196) or (4877.0, 136.0, 694.0)
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        def chk_h5(g, s, pads):
            st5 = read_fly_state(s)
            return (s.coins >= c_goal and st5[7] <= 200), s.coins, f"c={s.coins} fa1={st5[5]} av1={st5[7]}"
        h5 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(e_pos[0], e_pos[1]+30.0, e_pos[2]+20.0, 45.0)],
                          T_range=[16, 17, 18, 19, 20, 21, 22, 24],
                          next_target=(se_pos[0], se_pos[1]+35.0, se_pos[2]),
                          min_y=150.0, end_y_range=(155.0, 380.0),
                          wasm_check_fn=chk_h5, K=8, gens=65, pop_n=180, seed=51,
                          tag=f"Hop5_E+5c_{c_goal}c", turn_dir=-1)
        if not h5: return
        all_pads.extend(h5[4]); snap_cur = h5[5]; save_ckpt("Hop5")

    # HOP 6: E BC -> SE Blue Coin slot=137 (+5c -> 49c / 47c)
    if need("Hop6"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        c_goal = sj.coins + 5
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        sw_bc = find_sw_blue_coin(sj)
        sw_pos = sw_bc[1] if sw_bc else (-5200.0, 0.0, 3200.0)
        next_t = (sw_pos[0], sw_pos[1]+35.0, sw_pos[2]) if got_nw_pit else (-7450.0, 40.0, 7560.0)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            return (s.coins >= c_goal and st6[7] <= 200), s.coins, f"c={s.coins} fa1={st6[5]} av1={st6[7]} sw_bc={find_sw_blue_coin(s)}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+35.0, se_pos[2]-20.0, 45.0)],
                          T_range=[10, 11, 12, 13, 14, 15],
                          next_target=next_t,
                          min_y=90.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h6, K=7, gens=65, pop_n=170, seed=61,
                          tag=f"Hop6_SE+5c_{c_goal}c", turn_dir=-1)
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6")

    # HOP 7a: ONLY IF got_nw_pit == False -> SWRed [-7450, 10, 7560] (+2c -> 49c)
    if need("Hop7a"):
        if not got_nw_pit:
            jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
            sw_bc = find_sw_blue_coin(sj)
            sw_pos = sw_bc[1] if sw_bc else (-5200.0, 0.0, 3200.0)
            def chk_h7a(g, s, pads):
                st7 = read_fly_state(s)
                return (s.coins >= 49), s.coins, f"c={s.coins} fa1={st7[5]} av1={st7[7]}"
            h7a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                               waypoints=[(-7450.0, 40.0, 7560.0, 45.0)],
                               T_range=[35, 37, 39, 41, 43, 45],
                               next_target=(sw_pos[0], sw_pos[1]+35.0, sw_pos[2]),
                               min_y=110.0, end_y_range=(45.0, 280.0),
                               wasm_check_fn=chk_h7a, K=9, gens=65, pop_n=180, seed=71,
                               tag="Hop7a_SWRed+2c_49c", turn_dir=-1)
            if not h7a: return
            all_pads.extend(h7a[4]); snap_cur = h7a[5]
        save_ckpt("Hop7a")

    # HOP 7b: -> SW Blue Coin (live landed pos!) (+5c -> 54c, heading NNE straight to Pyramid North Ledge!)
    if need("Hop7b"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        sw_bc = find_sw_blue_coin(sj)
        sw_pos = sw_bc[1] if sw_bc else (-5200.0, 0.0, 3200.0)
        print(f"  Live landed SW BC={sw_bc}", flush=True)
        T_h7b = [27, 28, 29, 30, 31, 32, 34] if got_nw_pit else [14, 15, 16, 17, 18, 20, 22]
        def chk_h7b(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 54), s.coins, f"c={s.coins} fa1={st7[5]} av1={st7[7]}"
        h7b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(sw_pos[0], sw_pos[1]+35.0, sw_pos[2], 45.0)],
                           T_range=T_h7b,
                           next_target=(-2290.0, 795.0, -2180.0),
                           min_y=100.0, end_y_range=(45.0, 260.0),
                           wasm_check_fn=chk_h7b, K=9, gens=65, pop_n=180, seed=72,
                           tag="Hop7b_SWBC+5c_54c", turn_dir=-1)
        if not h7b: return
        all_pads.extend(h7b[4]); snap_cur = h7b[5]; save_ckpt("Hop7b")

    # HOP 8: SW BC -> Pyramid North Ledge [-2290/-2130/-1970, 768, -2180] (+3c -> 57c!!)
    if need("Hop8_57c"):
        def chk_h8(g, s, pads):
            st8 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa1={st8[5]} av1={st8[7]}"
        h8 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2290.0, 795.0, -2180.0, 45.0), (-1970.0, 795.0, -2180.0, 45.0)],
                          T_range=[17, 18, 19, 20, 21, 22, 24],
                          next_target=(-2048.0, 1350.0, -1024.0),
                          min_y=120.0, end_y_range=(755.0, 1020.0),
                          wasm_check_fn=chk_h8, K=8, gens=70, pop_n=180, seed=81,
                          tag="Hop8_PyrLedge+3c_57c", turn_dir=-1)
        if not h8: return
        all_pads.extend(h8[4]); snap_cur = h8[5]; save_ckpt("Hop8_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    print(f"\n*** 7310M-NUDGE 57c REACHED IN AIRBORNE ACT_FLYING!! fly_f={len(all_pads)} (rel={1185+len(all_pads)}, vs 7310M rel=1325: {len(all_pads)-140:+d}f before TopClip!) c={sj.coins} got_nw_pit={got_nw_pit} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)

if __name__ == "__main__":
    main()
