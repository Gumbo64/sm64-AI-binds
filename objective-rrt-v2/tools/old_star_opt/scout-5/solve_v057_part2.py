#!/usr/bin/env python3
"""Short-hop (10..23f, 1-waypoint, K=5..7) V057 ACT_FLYING solver from VERIFIED Hop2a (rel=1231, c=30):
  Hop 3a (~23f): -> Corridor North of NE pillar (2200, 380, -3400) heading ESE
  Hop 3b (~15f): -> E Blue Coin slot=196 (+5c -> 35c, arriving due South & gently descending!)
  Hop 4  (~10f): -> SE Blue Coin slot=137 (+5c -> 40c)
  Hop 5a (~18f): -> Mid-South open sand (-1200, 220, 6400)
  Hop 5b (~18f): -> SW Red Coin [-7450, 10, 7560] (+2c -> 42c)
  Hop 5c (~14f): -> SW Blue Coin (live landed pos!) (+5c -> 47c)
  Hop 6  (~20f): -> NW Blue Coin slot=153 (+5c -> 52c)
  Hop 7  (~11f): -> NW Pit Red [-5270, -170, -6780] (+2c -> 54c)
  Hop 8  (~16f): -> Pyramid North Ledge [-2290/-2130/-1970, 768, -2180] (+3c -> 57c!!)
Auto-resumes & saves incremental checkpoint after EVERY hop -> runs/old_star_opt/scout-5/v057_ckpt_57c.json!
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

def predict_obj_pos(jp_gen, g_jp, sj, snap_cur, slot, frames_ahead):
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    last = get_obj_pos(sj, slot)
    for _ in range(frames_ahead):
        g_jp.step_game(GamePad(0, 0, -127))
        p = get_obj_pos(sj, slot)
        if p is not None:
            last = p
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    return last

def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_ckpt_57c.json")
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
        stage_done = "Hop2a"
        all_pads = [tuple(p) for p in ck45["pads"]]

    for sx, sy in all_pads:
        g_jp.step_game(GamePad(0, sx, sy))
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} (fly_f={len(all_pads)}, rel={1175+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fa1={st[5]} av1={st[7]} sw_bc={find_sw_blue_coin(sj)}", flush=True)

    STAGE_ORDER = ["Hop2a", "Hop3a", "Hop3b", "Hop4", "Hop5a", "Hop5b_SWRed", "Hop5c_SWBC", "Hop6_NWBC", "Hop7_PyrLedge", "Hop8_NRed_57c"]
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

    # HOP 3a: Short 23-25f shot to open corridor North of NE pillar (1850, 380, -3550) heading ESE
    if need("Hop3a"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 39) or (4875.4, 140.4, 753.8)
        def chk_h3a(g, s, pads):
            st3 = read_fly_state(s)
            d = math.hypot(st3[0] - 1850.0, st3[2] - (-3550.0))
            ok = (d < 450.0 and 240.0 <= st3[1] <= 550.0 and 4500 <= st3[5] <= 12500 and st3[7] <= -600)
            return ok, -d, f"d={d:.0f} y={st3[1]:.0f} fa1={st3[5]} av1={st3[7]}"
        h3a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(1850.0, 380.0, -3550.0, 220.0)],
                           T_range=[23, 24, 25, 26],
                           next_target=(e_pos[0], e_pos[1]+36.0, e_pos[2]),
                           min_y=120.0, end_y_range=(280.0, 500.0),
                           wasm_check_fn=chk_h3a, K=6, gens=60, pop_n=170, seed=31, tag="Hop3a_Corridor", turn_dir=-1)
        if not h3a: return
        all_pads.extend(h3a[4]); snap_cur = h3a[5]; save_ckpt("Hop3a")

    # HOP 3b: Short 13-17f clockwise descent from corridor -> E BC slot=196 (+5c -> 35c) heading South!
    if need("Hop3b"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 15) or (4875.4, 140.4, 753.8)
        se_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 137, 26) or (4740.6, 0.0, 4239.4)
        print(f"  Predicted E BC(+15f)={tuple(round(v,1) for v in e_pos)} SE BC(+26f)={tuple(round(v,1) for v in se_pos)}", flush=True)
        def chk_h3b(g, s, pads):
            st3 = read_fly_state(s)
            ok = (s.coins >= 35 and 1500 <= st3[5] <= 4200 and -550 <= st3[7] <= 0 and st3[6] <= -1850)
            return ok, s.coins, f"c={s.coins} fa1={st3[5]} av1={st3[7]} fa0={st3[4]} av0={st3[6]}"
        h3b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(e_pos[0], e_pos[1]+36.0, e_pos[2], 35.0)],
                           T_range=[13, 14, 15, 16, 17, 18],
                           next_target=(5200.0, 32.0, 4240.0),
                           min_y=155.0, end_y_range=(160.0, 260.0), end_pitch_max=(-1400, 100),
                           wasm_check_fn=chk_h3b, K=6, gens=65, pop_n=180, seed=32, tag="Hop3b_E+5c_35c", turn_dir=-1)
        if not h3b: return
        all_pads.extend(h3b[4]); snap_cur = h3b[5]; save_ckpt("Hop3b")

    # HOP 4: Short 10-13f glide South -> SE BC slot=137 (+5c -> 40c) banking clockwise!
    if need("Hop4"):
        se_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 137, 10) or (4740.6, 0.0, 4239.4)
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= 40 and st4[5] <= -3500 and st4[7] <= -520), s.coins, f"c={s.coins} fa1={st4[5]} av1={st4[7]} fa0={st4[4]} av0={st4[6]}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+32.0, se_pos[2], 35.0)],
                          T_range=[10, 11, 12, 13],
                          next_target=(-3500.0, 220.0, 7650.0),
                          min_y=60.0, end_y_range=(75.0, 260.0),
                          wasm_check_fn=chk_h4, K=6, gens=65, pop_n=180, seed=41, tag="Hop4_SE+5c_40c", turn_dir=-1)
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4")

    # HOP 5a: Short 13-17f sweep -> SE-South open sand (1400, 280, 7650) heading WSW/W
    if need("Hop5a"):
        def chk_h5a(g, s, pads):
            st5 = read_fly_state(s)
            d = math.hypot(st5[0] - 1400.0, st5[2] - 7650.0)
            ok = (d < 900.0 and 100.0 <= st5[1] <= 1200.0 and st5[2] < 8100.0 and -19000 <= st5[5] <= -11000 and st5[7] <= -700)
            return ok, -d, f"d={d:.0f} y={st5[1]:.0f} z={st5[2]:.0f} fa1={st5[5]} av1={st5[7]}"
        h5a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(1400.0, 260.0, 7650.0, 450.0)],
                           T_range=[13, 14, 15, 16, 17],
                           next_target=(-3500.0, 200.0, 5000.0),
                           min_y=90.0, end_y_range=(150.0, 420.0),
                           wasm_check_fn=chk_h5a, K=6, gens=65, pop_n=180, seed=51, tag="Hop5a_SESouth", turn_dir=-1)
        if not h5a: return
        all_pads.extend(h5a[4]); snap_cur = h5a[5]; save_ckpt("Hop5a")

    # HOP 5b: Direct 27-31f sweep from Hop5a -> SW Red Coin [-7450, 10, 7560] (+2c -> 42c) banking North!
    if need("Hop5b_SWRed"):
        def chk_h5b(g, s, pads):
            st5 = read_fly_state(s)
            ok = (s.coins >= 42 and (st5[5] <= -19500 or st5[5] >= 28000) and st5[7] <= -400)
            return ok, s.coins, f"c={s.coins} fa1={st5[5]} av1={st5[7]} fa0={st5[4]}"
        h5b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(-5600.0, 520.0, 8000.0, 500.0), (-7450.0, 55.0, 7560.0, 35.0)],
                           T_range=[27, 28, 29, 30, 31],
                           next_target=(-7800.0, 150.0, 5500.0),
                           min_y=170.0, end_y_range=(55.0, 220.0), end_pitch_max=(-2200, 2500),
                           wasm_check_fn=chk_h5b, K=8, gens=80, pop_n=200, seed=57, tag="Hop5b_SWRed+2c_42c", turn_dir=-1)
        if not h5b: return
        all_pads.extend(h5b[4]); snap_cur = h5b[5]; save_ckpt("Hop5b_SWRed")

    # HOP 5c: Flat-sand 14-19f sweep West of SW ridge -> landed SW Blue Coin (+5c -> 47c)!
    if need("Hop5c_SWBC"):
        sw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 132, 16) or (-4845.0, 60.0, 3136.0)
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 153, 38) or (-6932.5, 18.8, -3666.7)
        print(f"  Predicted SW BC(+16f)={tuple(round(v,1) for v in sw_pos)} NW BC(+38f)={tuple(round(v,1) for v in nw_pos)}", flush=True)
        def chk_h5c(g, s, pads):
            st5 = read_fly_state(s)
            return (s.coins >= 47), s.coins, f"c={s.coins} fa1={st5[5]} av1={st5[7]} fa0={st5[4]}"
        h5c = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(sw_pos[0], sw_pos[1]+35.0, sw_pos[2], 35.0)],
                           T_range=[14, 15, 16, 17, 18, 19, 20],
                           next_target=(nw_pos[0], nw_pos[1]+35.0, nw_pos[2]),
                           min_y=65.0, end_y_range=(55.0, 220.0), end_pitch_max=(-2400, 2000),
                           wasm_check_fn=chk_h5c, K=7, gens=75, pop_n=190, seed=56, tag="Hop5c_SWBC+5c_47c", turn_dir=0)
        if not h5c: return
        all_pads.extend(h5c[4]); snap_cur = h5c[5]; save_ckpt("Hop5c_SWBC")

    # HOP 6: Short 19-25f -> NW Blue Coin slot=153 (+5c -> 52c)
    if need("Hop6_NWBC"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 153, 22) or (-6936.0, 18.0, -3638.0)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            return (s.coins >= 52), s.coins, f"c={s.coins} fa1={st6[5]} av1={st6[7]}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(nw_pos[0], nw_pos[1]+32.0, nw_pos[2], 35.0)],
                          T_range=[19, 20, 21, 22, 23, 24, 26],
                          next_target=(-2290.0, 795.0, -2180.0),
                          min_y=85.0, end_y_range=(40.0, 250.0),
                          wasm_check_fn=chk_h6, K=7, gens=70, pop_n=180, seed=61, tag="Hop6_NWBC+5c_52c", turn_dir=-1)
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6_NWBC")

    # HOP 7: Short 15-22f -> 3 Pyramid North Ledge coins [-2290/-2130/-1970, 768, -2180] (+3c -> 55c!)
    if need("Hop7_PyrLedge"):
        def chk_h7(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 55), s.coins, f"c={s.coins} fa1={st7[5]} av1={st7[7]}"
        h7 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2290.0, 795.0, -2180.0, 40.0), (-1970.0, 795.0, -2180.0, 40.0)],
                          T_range=[14, 15, 16, 17, 18, 19, 21],
                          next_target=(3380.0, 40.0, -4900.0),
                          min_y=90.0, end_y_range=(755.0, 1020.0),
                          wasm_check_fn=chk_h7, K=7, gens=70, pop_n=180, seed=81, tag="Hop7_PyrLedge+3c_55c", turn_dir=0)
        if not h7: return
        all_pads.extend(h7[4]); snap_cur = h7[5]; save_ckpt("Hop7_PyrLedge")

    # HOP 8: Short 16-24f -> North Red Coin [3380, 10, -4900] (+2c -> 57c!!)
    if need("Hop8_NRed_57c"):
        def chk_h8(g, s, pads):
            st8 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa1={st8[5]} av1={st8[7]}"
        h8 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(3380.0, 40.0, -4900.0, 40.0)],
                          T_range=[16, 17, 18, 19, 20, 21, 22, 24],
                          next_target=(-1536.0, 1353.0, -1024.0),
                          min_y=120.0, end_y_range=(40.0, 260.0),
                          wasm_check_fn=chk_h8, K=7, gens=70, pop_n=180, seed=82, tag="Hop8_NRed+2c_57c", turn_dir=-1)
        if not h8: return
        all_pads.extend(h8[4]); snap_cur = h8[5]; save_ckpt("Hop8_NRed_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    print(f"\n*** 57 COINS REACHED IN AIRBORNE ACT_FLYING!! total_fly_f={len(all_pads)} (rel={1175+len(all_pads)}, vs 7310M rel=1325: {len(all_pads)-150:+d}f before TopClip!) c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)

if __name__ == "__main__":
    main()
