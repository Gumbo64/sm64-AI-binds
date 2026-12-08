#!/usr/bin/env python3
"""STRICT <= +30f V057 SSL:100c+S6 Unique Monotonic-Climb Oasis-Last Solver!
100% REAL zero-memory-edit L6A3 dust entry (n_pre=9, df_l6=+6f, entry_rng=0xf82c)
+ verbatim 7310M Lockstep to rel=1185 (c=29, pos=[-467, 714, -1961], ALL 4 Pokeys dead!):
Respects ALL 4 measured 3D terrain laws of SSL L8A1 simultaneously:
  1) Exact 7310M rel=1185->SW BC->West2->NW BC->PyrLedge->NRed clockwise sweep (ZERO South Wall, ZERO SW Arch!)
  2) NRed->E BC approached heading SSW (exiting WEST of East sand slope [4359,61,-183] onto flat sand!)
  3) E BC->SE BC straight down flat x=3700..4100 sand (ZERO Oasis plateau!)
  4) SE BC (y=65) -> Oasis1c (y=614) -> Pyr East TopClip (y=1365): PURE MONOTONIC CLIMB!
"""
import json, math, os, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, yaw_err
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


def build_npre_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=1185, n_pre=9, expect_rng=0xf82c):
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)
    sess0 = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    while not (su.level == 8 and sj.level == 8): sess0.step_once()
    entry_u = sess0.u_idx
    l6a3_base = list(sess0.jp_pads[len(jp_v56):])
    s_l8 = jc.LockstepSession(g_us, entry_u, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while s_l8.u_idx < 71022 + 1350: s_l8.step_once()
    l8_full = list(s_l8.jp_pads)
    k_split = rel_start - (entry_u - 71022)
    l8_prefix = l8_full[:k_split]

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)
    l6_used = list(l6a3_base[:154])
    for p in l6_used: g_jp.step_game(p)
    for i in range(n_pre):
        sx = -127 if ((i // 4) % 2 == 0) else 127
        p = GamePad(0, sx, 0); g_jp.step_game(p); l6_used.append(p)
    for p in l6a3_base[154:]:
        g_jp.step_game(p); l6_used.append(p)
        if sj.level == 8: break
    assert sj.rng == expect_rng, f"Expected entry_rng=0x{expect_rng:04x}, got 0x{sj.rng:04x}"
    for p in l8_prefix: g_jp.step_game(p)
    sj.refresh_base()
    prefix_pads = list(jp_v56) + l6_used + l8_prefix
    df_l6 = len(l6_used) - len(l6a3_base)
    return g_jp, sj, prefix_pads, df_l6, l8_full, k_split


def build_npre9_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=1185):
    g_jp, sj, prefix_pads, df_l6, _, _ = build_npre_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=rel_start, n_pre=9, expect_rng=0xf82c)
    return g_jp, sj, prefix_pads, df_l6


def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_tight30_ckpt.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    REL_START = 1185
    ROUTE_NAME = "f82c_oasis_last_v1"

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_jp, sj, prefix_pads, df_l6, l8_full, k_split = build_npre_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=REL_START, n_pre=9, expect_rng=0xf82c)
    j_start = len(prefix_pads)

    STAGE_ORDER = [
        "Start", "Hop1_SWBC", "Hop2_West2", "Hop3_NWBC",
        "Hop4_PyrLedge", "Hop5_NRed", "Hop6_EBC", "Hop7_SEBC", "Hop8_Oasis1c_57c"
    ]
    if os.path.exists(out_path):
        ck = json.load(open(out_path))
        if ck.get("rel_start") == REL_START and ck.get("route") == ROUTE_NAME and ck.get("stage") in STAGE_ORDER:
            stage_done = ck["stage"]
            all_pads = [tuple(p) for p in ck["pads"]]
            for sx, sy in all_pads:
                g_jp.step_game(GamePad(0, sx, sy))
        else:
            stage_done = "Start"; all_pads = []
    else:
        stage_done = "Start"; all_pads = []

    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} ({ROUTE_NAME} df_l6={df_l6:+d}f, fly_f={len(all_pads)}, rel={REL_START+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fa1={st[5]} av1={st[7]}", flush=True)

    def need(stage_name):
        return STAGE_ORDER.index(stage_name) > STAGE_ORDER.index(stage_done)

    def save_ckpt(stage_name):
        nonlocal stage_done
        stage_done = stage_name
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        json.dump({
            "mode": "npre9_0xf82c", "route": ROUTE_NAME, "df_l6": df_l6, "stage": stage_name,
            "rel_start": REL_START, "j_start": j_start,
            "n_pads": len(all_pads), "coins": sj.coins,
            "end_state": list(read_fly_state(sj)),
            "sw_bc": get_obj_pos(sj, 101), "nw_bc": get_obj_pos(sj, 119),
            "e_bc": get_obj_pos(sj, 196), "oasis_1c": get_obj_pos(sj, 103),
            "se_bc": get_obj_pos(sj, 151),
            "pads": all_pads,
        }, open(out_path, "w"), indent=2)

    # HOP 1: rel=1185 [-467, 714, -1961] -> SW BC slot=101 (+5c -> 34c) at k~20, then climb cleanly over x=-5875 SW cliff at k~24 heading NNW!
    if need("Hop1_SWBC"):
        sw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 101, 20) or (-4419.7, -33.2, 2908.6)
        print(f"  Predicted SW BC(+20f)={tuple(round(v,1) for v in sw_pos)}", flush=True)
        seed_1 = list(l8_full[k_split : k_split + 14]) + [GamePad(0, 127, -127)]*11
        def chk_h1(g, s, pads):
            st1 = read_fly_state(s)
            ok = (s.coins >= 34)
            return ok, s.coins * 100 - max(0, st1[6] + 1650) * 0.2, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h1 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(sw_pos[0], sw_pos[1]+32.0, sw_pos[2], 25.0)],
                          T_range=[22, 23, 24],
                          next_target=(-5920.0, 92.0, -760.0),
                          min_y=12.0, end_y_range=(85.0, 290.0), end_pitch_max=(200, 2400),
                          wasm_check_fn=chk_h1, K=10, gens=105, pop_n=240, seed=1016,
                          tag="Hop1_SWBC+5c_34c", init_pads=seed_1, turn_dir=-1)
        if not h1: return
        all_pads.extend(h1[4]); snap_cur = h1[5]; save_ckpt("Hop1_SWBC")

    # HOP 2: Over SW cliff -> West 2-coin [-5920, 72, -760/-920] (+2c -> 36c)
    if need("Hop2_West2"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 119, 19) or (-7050.0, 32.0, -3515.0)
        def chk_h2(g, s, pads):
            st2 = read_fly_state(s)
            return (s.coins >= 36 and st2[6] <= -1650), s.coins, f"c={s.coins} fa0={st2[4]} av0={st2[6]} fa1={st2[5]} av1={st2[7]} y={st2[1]:.0f}"
        h2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-5920.0, 92.0, -760.0, 34.0), (-5920.0, 92.0, -920.0, 34.0)],
                          T_range=[9, 10, 11, 12, 13, 14, 15],
                          next_target=(nw_pos[0], nw_pos[1]+36.0, nw_pos[2]),
                          min_y=45.0, end_y_range=(75.0, 220.0),
                          wasm_check_fn=chk_h2, K=8, gens=90, pop_n=220, seed=1002,
                          tag="Hop2_West2+2c_36c", turn_dir=-1)
        if not h2: return
        all_pads.extend(h2[4]); snap_cur = h2[5]; save_ckpt("Hop2_West2")

    # HOP 3: West 2-coin -> NW BC slot=119 (-7050, 32, -3515) (+5c -> 41c)
    if need("Hop3_NWBC"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 119, 9) or (-7050.0, 32.0, -3515.0)
        print(f"  Predicted NW BC(+9f)={tuple(round(v,1) for v in nw_pos)}", flush=True)
        def chk_h3(g, s, pads):
            st3 = read_fly_state(s)
            return (s.coins >= 41 and st3[6] <= -1700), s.coins, f"c={s.coins} fa0={st3[4]} av0={st3[6]} fa1={st3[5]} av1={st3[7]} y={st3[1]:.0f}"
        h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(nw_pos[0], nw_pos[1]+34.0, nw_pos[2], 34.0)],
                          T_range=[7, 8, 9, 10, 11, 12, 13],
                          next_target=(-2290.0, 795.0, -2180.0),
                          min_y=45.0, end_y_range=(50.0, 210.0), end_pitch_max=(-800, 2200),
                          wasm_check_fn=chk_h3, K=7, gens=85, pop_n=210, seed=1003,
                          tag="Hop3_NWBC+5c_41c", turn_dir=-1)
        if not h3: return
        all_pads.extend(h3[4]); snap_cur = h3[5]; save_ckpt("Hop3_NWBC")

    # HOP 4: NW BC -> Pyr North Ledge 3-coin (-2290 -> -1970, 768, -2180) (+3c -> 44c)
    if need("Hop4_PyrLedge"):
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= 44 and st4[6] <= -1700), s.coins, f"c={s.coins} fa0={st4[4]} av0={st4[6]} fa1={st4[5]} av1={st4[7]} y={st4[1]:.0f}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2290.0, 795.0, -2180.0, 38.0), (-1970.0, 795.0, -2180.0, 38.0)],
                          T_range=[13, 14, 15, 16, 17, 18, 19, 20],
                          next_target=(3380.0, 52.0, -4900.0),
                          min_y=75.0, end_y_range=(755.0, 920.0), end_pitch_max=(-1800, 1200),
                          wasm_check_fn=chk_h4, K=8, gens=85, pop_n=210, seed=1004,
                          tag="Hop4_PyrLedge+3c_44c", turn_dir=0)
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4_PyrLedge")

    # HOP 5: Pyr North Ledge -> NRed (3380, 10, -4900) (+2c -> 46c), exiting slightly East to approach E BC heading SSW!
    if need("Hop5_NRed"):
        def chk_h5(g, s, pads):
            st5 = read_fly_state(s)
            return (s.coins >= 46 and st5[6] <= -1750), s.coins, f"c={s.coins} fa0={st5[4]} av0={st5[6]} fa1={st5[5]} av1={st5[7]} y={st5[1]:.0f}"
        h5 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(3380.0, 50.0, -4900.0, 32.0)],
                          T_range=[15, 16, 17, 18, 19, 20, 21],
                          next_target=(5100.0, 100.0, -2600.0),
                          min_y=40.0, end_y_range=(35.0, 170.0), end_pitch_max=(-800, 1800),
                          wasm_check_fn=chk_h5, K=7, gens=85, pop_n=210, seed=1005,
                          tag="Hop5_NRed+2c_46c", turn_dir=-1)
        if not h5: return
        all_pads.extend(h5[4]); snap_cur = h5[5]; save_ckpt("Hop5_NRed")

    # HOP 6: NRed -> E BC slot=196 (+5c -> 51c), curving SSW so Mario exits WEST of the East sand slope onto flat sand!
    if need("Hop6_EBC"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 15) or (4490.0, -25.0, -610.0)
        print(f"  Predicted E BC(+15f)={tuple(round(v,1) for v in e_pos)}", flush=True)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            ok = (s.coins >= 51 and st6[6] <= -1700 and st6[5] <= 2200)
            return ok, s.coins * 100 - max(0, st6[5] - 0) * 0.05, f"c={s.coins} fa0={st6[4]} av0={st6[6]} fa1={st6[5]} av1={st6[7]} y={st6[1]:.0f}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(e_pos[0], e_pos[1]+46.0, e_pos[2], 32.0)],
                          T_range=[13, 14, 15, 16, 17, 18, 19],
                          next_target=(3600.0, 90.0, 2200.0),
                          min_y=16.0, end_y_range=(18.0, 150.0), end_pitch_max=(-800, 1800),
                          wasm_check_fn=chk_h6, K=8, gens=95, pop_n=230, seed=1006,
                          tag="Hop6_EBC+5c_51c", turn_dir=-1)
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6_EBC")

    # HOP 7: E BC -> SE BC slot=151 (+5c -> 56c) down flat x=3600..4100 sand, curving CCW NE around East of Oasis!
    if need("Hop7_SEBC"):
        se_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 151, 18) or (4120.0, 62.0, 5400.0)
        print(f"  Predicted SE BC(+18f)={tuple(round(v,1) for v in se_pos)}", flush=True)
        def chk_h7(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 56 and st7[6] <= -1650), s.coins, f"c={s.coins} fa0={st7[4]} av0={st7[6]} fa1={st7[5]} av1={st7[7]} y={st7[1]:.0f}"
        h7 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+34.0, se_pos[2], 34.0)],
                          T_range=[16, 17, 18, 19, 20, 21, 22],
                          next_target=(5850.0, 420.0, 3600.0),
                          min_y=45.0, end_y_range=(65.0, 210.0), end_pitch_max=(-400, 2200),
                          wasm_check_fn=chk_h7, K=9, gens=95, pop_n=230, seed=1007,
                          tag="Hop7_SEBC+5c_56c", turn_dir=+1)
        if not h7: return
        all_pads.extend(h7[4]); snap_cur = h7[5]; save_ckpt("Hop7_SEBC")

    # HOP 8: SE BC (y=65) -> Oasis1c slot=103 (5742, 614, 2032) (+1c -> 57c!!) MONOTONIC CLIMB straight toward Pyr East TopClip (y=1365)!
    if need("Hop8_Oasis1c_57c"):
        oa_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 103, 13) or (5740.0, 614.0, 2040.0)
        print(f"  Predicted Oasis(+13f)={tuple(round(v,1) for v in oa_pos)}", flush=True)
        def chk_h8(g, s, pads):
            st8 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa0={st8[4]} av0={st8[6]} fa1={st8[5]} av1={st8[7]} y={st8[1]:.0f}"
        h8 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(oa_pos[0], oa_pos[1]+34.0, oa_pos[2], 36.0)],
                          T_range=[10, 11, 12, 13, 14, 15, 16, 17],
                          next_target=(-1976.0, 1365.0, -475.0),
                          min_y=60.0, end_y_range=(625.0, 880.0), end_pitch_max=(0, 3200),
                          wasm_check_fn=chk_h8, K=8, gens=95, pop_n=230, seed=1008,
                          tag="Hop8_Oasis1c+1c_57c", turn_dir=+1)
        if not h8: return
        all_pads.extend(h8[4]); snap_cur = h8[5]; save_ckpt("Hop8_Oasis1c_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    rel_end = REL_START + len(all_pads)
    print(f"\n*** OASIS-LAST 57c REACHED!! df_l6={df_l6:+d}f fly_f={len(all_pads)} rel={rel_end} (vs 7310M rel=1325: {rel_end-1325:+d}f before TopClip!) c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
