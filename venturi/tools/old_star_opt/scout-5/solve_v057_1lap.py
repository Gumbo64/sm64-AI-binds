#!/usr/bin/env python3
"""SINGLE-LAP V057 ACT_FLYING Solver (~153f after rel=1175 -> +11..+18f vs US 7310M!).

Follows Mario's exact existing clockwise av1=-1306 momentum at rel=1175 (c=28, pos=[-3103,840,-4040]):
  Hop 1 (~26f): rel=1175 -> E Blue Coin slot=196 [4877, 136, 694] (+5c -> 33c)
  Hop 2 (~11f): -> SE Blue Coin slot=137 [4736, 0, 4279] (+5c -> 38c)
  Hop 3 (~29f): -> SW Pokey Head kill [-5372, 540, 3090] (act=101 -> spawns +5c SW BC!)
  Hop 4 (~15f): -> SWRed [-7450, 10, 7560] (+2c -> 40c, CCW teardrop turn_dir=+1)
  Hop 5 (~26f): -> CCW loop around (-2600, 5600) -> SW Blue Coin (live landed pos!) (+5c -> 45c)
  Hop 6 (~21f): -> West 2-coin line [-5920, 72, -760/-920] (+2c -> 47c) -> NW Blue Coin slot=153 (+5c -> 52c)
  Hop 7 (~11f): -> NW Pit Red [-5270, -170, -6780] (+2c -> 54c, straight NNE!)
  Hop 8 (~16f): -> Pyramid North Ledge [-2290/-2130/-1970, 768, -2180] (+3c -> 57c!!)
Saves incremental checkpoint after EVERY hop -> runs/old_star_opt/scout-5/v057_1lap_ckpt.json!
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

def predict_sw_bc_pos(jp_gen, g_jp, sj, snap_cur, frames_ahead=28):
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    last = find_sw_blue_coin(sj)
    for _ in range(frames_ahead):
        g_jp.step_game(GamePad(0, 0, -127))
        bc = find_sw_blue_coin(sj)
        if bc is not None:
            last = bc
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    return last

def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_1lap_ckpt.json")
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
        stage_done = "Start"
        all_pads = []

    for sx, sy in all_pads:
        g_jp.step_game(GamePad(0, sx, sy))
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} (fly_f={len(all_pads)}, rel={1175+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fv={st[3]:.1f} fa1={st[5]} av1={st[7]}", flush=True)

    STAGE_ORDER = ["Start", "Hop1", "Hop2", "Hop3", "Hop4", "Hop5", "Hop6", "Hop7", "Hop8_57c"]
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

    # HOP 1: rel=1175 [-3103, 840, -4040] (av1=-1306!) -> E Blue Coin slot=196 [4877, 136, 694] (+5c -> 33c)
    if need("Hop1"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        e_pos = get_obj_pos(sj, 196) or (4877.0, 136.0, 694.0)
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        def chk_h1(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 33 and st1[7] <= 200), s.coins, f"c={s.coins} fa1={st1[5]} av1={st1[7]}"
        h1 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(e_pos[0], e_pos[1]+30.0, e_pos[2]+20.0, 45.0)],
                          T_range=[25, 26, 27, 28, 29, 30, 31],
                          next_target=(se_pos[0], se_pos[1]+35.0, se_pos[2]),
                          min_y=210.0, end_y_range=(155.0, 380.0),
                          wasm_check_fn=chk_h1, K=9, gens=65, pop_n=180, seed=11, tag="Hop1_E+5c", turn_dir=-1)
        if not h1: return
        all_pads.extend(h1[4]); snap_cur = h1[5]; save_ckpt("Hop1")

    # HOP 2: E BC -> SE Blue Coin slot=137 (+5c -> 38c)
    if need("Hop2"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        se_pos = get_obj_pos(sj, 137) or (4736.0, 0.0, 4279.0)
        def chk_h2(g, s, pads):
            st2 = read_fly_state(s)
            return (s.coins >= 38 and st2[7] <= 200), s.coins, f"c={s.coins} fa1={st2[5]} av1={st2[7]}"
        h2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+35.0, se_pos[2]-20.0, 45.0)],
                          T_range=[10, 11, 12, 13, 14, 15],
                          next_target=(-5372.0, 540.0, 3090.0),
                          min_y=90.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h2, K=7, gens=65, pop_n=170, seed=21, tag="Hop2_SE+5c", turn_dir=-1)
        if not h2: return
        all_pads.extend(h2[4]); snap_cur = h2[5]; save_ckpt("Hop2")

    # HOP 3: SE BC -> SW Pokey Head kill [-5372, 540, 3090] (heading W/SW to start CCW teardrop!)
    if need("Hop3"):
        def chk_h3(g, s, pads):
            hd = find_sw_pokey_head(s)
            bc = find_sw_blue_coin(s)
            hit = (hd is not None and hd[2] == 101) or (bc is not None)
            st3 = read_fly_state(s)
            dir_ok = (-22000 <= st3[5] <= -5000) and (st3[0] > -6800.0)
            return (hit and dir_ok), (1 if hit else 0), f"hit={hit} fa1={st3[5]} av1={st3[7]} y={st3[1]:.0f}"
        h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5372.0, 540.0, 3090.0, 55.0)],
                          T_range=[28, 29, 30, 31, 32, 33, 35],
                          next_target=(-7450.0, 40.0, 7560.0),
                          min_y=120.0, end_y_range=(360.0, 580.0),
                          wasm_check_fn=chk_h3, K=9, gens=70, pop_n=180, seed=31, tag="Hop3_SWPokeyKill", turn_dir=0)
        if not h3: return
        all_pads.extend(h3[4]); snap_cur = h3[5]; save_ckpt("Hop3")

    # HOP 4: SW Pokey -> SWRed [-7450, 10, 7560] (+2c -> 40c, turning CCW av1 > 0 toward SE/E!)
    if need("Hop4"):
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= 40 and st4[7] >= 0), s.coins, f"c={s.coins} fa1={st4[5]} av1={st4[7]} sw_bc={find_sw_blue_coin(s)}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-7450.0, 40.0, 7560.0, 45.0)],
                          T_range=[14, 15, 16, 17, 18, 19, 20],
                          next_target=(-2600.0, 260.0, 5600.0),
                          min_y=80.0, end_y_range=(35.0, 260.0),
                          wasm_check_fn=chk_h4, K=8, gens=65, pop_n=180, seed=41, tag="Hop4_SWRed+2c", turn_dir=+1)
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4")

    # HOP 5: SWRed -> CCW teardrop around (-2600, 5600) -> SW Blue Coin (+5c -> 45c, heading NNW!)
    if need("Hop5"):
        pred_bc = predict_sw_bc_pos(jp_gen, g_jp, sj, snap_cur, frames_ahead=28)
        sw_pos = pred_bc[1] if pred_bc else (-5200.0, 0.0, 3200.0)
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        print(f"  Predicted landed SW BC={pred_bc} | Live NW BC={tuple(round(v,1) for v in nw_pos)}", flush=True)
        def chk_h5(g, s, pads):
            st5 = read_fly_state(s)
            return (s.coins >= 45), s.coins, f"c={s.coins} fa1={st5[5]} av1={st5[7]}"
        h5 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2600.0, 260.0, 5600.0, 800.0), (sw_pos[0], sw_pos[1]+35.0, sw_pos[2], 45.0)],
                          T_range=[24, 25, 26, 27, 28, 29, 30, 32],
                          next_target=(-5920.0, 85.0, -760.0),
                          min_y=95.0, end_y_range=(35.0, 260.0),
                          wasm_check_fn=chk_h5, K=9, gens=70, pop_n=180, seed=51, tag="Hop5_SWBC+5c", turn_dir=0)
        if not h5: return
        all_pads.extend(h5[4]); snap_cur = h5[5]; save_ckpt("Hop5")

    # HOP 6: Straight NNW -> West 2-coin line [-5920, 72, -760/-920] (+2c -> 47c) -> NW Blue Coin slot=153 (+5c -> 52c)!
    if need("Hop6"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        nw_pos = get_obj_pos(sj, 153) or (-6939.0, 18.0, -3623.0)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            return (s.coins >= 52), s.coins, f"c={s.coins} fa1={st6[5]} av1={st6[7]}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5920.0, 88.0, -840.0, 45.0), (nw_pos[0], nw_pos[1]+35.0, nw_pos[2], 45.0)],
                          T_range=[20, 21, 22, 23, 24, 25, 26],
                          next_target=(-5270.0, -135.0, -6780.0),
                          min_y=70.0, end_y_range=(45.0, 260.0),
                          wasm_check_fn=chk_h6, K=9, gens=70, pop_n=180, seed=61, tag="Hop6_West2+NWBC_52c", turn_dir=-1)
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6")

    # HOP 7: NW BC -> NW Pit Red [-5270, -170, -6780] (+2c -> 54c, straight NNE!)
    if need("Hop7"):
        def chk_h7(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 54), s.coins, f"c={s.coins} fa1={st7[5]} av1={st7[7]}"
        h7 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5270.0, -135.0, -6780.0, 45.0)],
                          T_range=[10, 11, 12, 13, 14, 15],
                          next_target=(-2290.0, 795.0, -2180.0),
                          min_y=60.0, end_y_range=(-140.0, 200.0),
                          wasm_check_fn=chk_h7, K=7, gens=65, pop_n=180, seed=71, tag="Hop7_NWPitRed+2c_54c", turn_dir=-1)
        if not h7: return
        all_pads.extend(h7[4]); snap_cur = h7[5]; save_ckpt("Hop7")

    # HOP 8: NW Pit Red -> Pyramid North Ledge [-2290/-2130/-1970, 768, -2180] (+3c -> 57c!!)
    if need("Hop8_57c"):
        def chk_h8(g, s, pads):
            st8 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa1={st8[5]} av1={st8[7]}"
        h8 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2290.0, 795.0, -2180.0, 45.0), (-1970.0, 795.0, -2180.0, 45.0)],
                          T_range=[15, 16, 17, 18, 19, 20, 22],
                          next_target=(-2048.0, 1350.0, -1024.0),
                          min_y=90.0, end_y_range=(755.0, 1020.0),
                          wasm_check_fn=chk_h8, K=8, gens=70, pop_n=180, seed=81, tag="Hop8_PyrLedge+3c_57c", turn_dir=-1)
        if not h8: return
        all_pads.extend(h8[4]); snap_cur = h8[5]; save_ckpt("Hop8_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    print(f"\n*** SINGLE-LAP 57c REACHED IN AIRBORNE ACT_FLYING!! fly_f={len(all_pads)} (rel={1175+len(all_pads)}, vs 7310M rel=1325: {len(all_pads)-150:+d}f before TopClip!) c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)

if __name__ == "__main__":
    main()
