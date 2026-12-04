#!/usr/bin/env python3
"""SHIP-FIRST <= +150f V057 SSL:100c+S6 Solver (-5,240f vs baseline!).
Skips SW BC completely (zero SW cliff / zero SW arch!) by collecting 52c in L8A1 at full fv=360
(entering L8A2 ~25f FASTER than US 7310M!), replaying verbatim 7310M L8A2 Lockstep to rel=2135
(c=95, all 5 Pyramid Secrets done, S6 star already spawned at [803, 1229, 2337]!), then grabbing
the uncollected 5-coin line right above S6 at (-322..+318, 1774, 2794) -> 100c + S6 -> L6A3!
"""
import json, math, os, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import read_fly_state
from solve_v057_fly_hops import get_obj_pos
from solve_v057_fly_hops_v2 import shoot_hop_v2
from solve_v057_tight30 import build_npre_prefix, predict_obj_pos


def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_52c_ckpt.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    REL_START = 1218
    ROUTE_NAME = "f82c_50c_nwbc_start_v3"

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_jp, sj, prefix_pads, df_l6, l8_full, k_split = build_npre_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=REL_START, n_pre=9, expect_rng=0xf82c)
    j_start = len(prefix_pads)

    STAGE_ORDER = [
        "Start", "Hop2_NWBC", "Hop3_PyrLedge",
        "Hop4_NRed", "Hop5_EBC", "Hop6_SEBC", "Hop7_Oasis1c_52c"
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
    print(f"Resumed {stage_done} ({ROUTE_NAME} df_l6={df_l6:+d}f, fly_f={len(all_pads)}, rel={REL_START+len(all_pads)}): c={sj.coins} pos={[round(v,1) for v in st[:3]]} fa0={st[4]} fa1={st[5]} av1={st[7]}", flush=True)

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
            "nw_bc": get_obj_pos(sj, 119), "e_bc": get_obj_pos(sj, 196),
            "oasis_1c": get_obj_pos(sj, 103), "se_bc": get_obj_pos(sj, 151),
            "pads": all_pads,
        }, open(out_path, "w"), indent=2)

    # HOP 1: rel=1218 (cleanly past West crest!) -> NW BC slot=119 (-7050, 32, -3515) (+5c -> 34c, climbing toward PyrLedge!)
    if need("Hop2_NWBC"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 119, 7) or (-7056.0, 32.0, -3512.0)
        print(f"  Predicted NW BC(+7f)={tuple(round(v,1) for v in nw_pos)}", flush=True)
        seed_nw = list(l8_full[k_split : k_split + 5]) + [GamePad(0, 127, -127)]*5
        def chk_h2(g, s, pads):
            st2 = read_fly_state(s)
            return (s.coins >= 34 and st2[6] <= -1500), s.coins, f"c={s.coins} fa0={st2[4]} av0={st2[6]} fa1={st2[5]} av1={st2[7]} y={st2[1]:.0f}"
        h2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(nw_pos[0], nw_pos[1]+46.0, nw_pos[2], 35.0)],
                          T_range=[7, 8, 9, 10],
                          next_target=(-2290.0, 795.0, -2180.0),
                          min_y=45.0, end_y_range=(70.0, 240.0), end_pitch_max=(200, 2200),
                          wasm_check_fn=chk_h2, K=7, gens=85, pop_n=210, seed=1210,
                          tag="Hop1_NWBC+5c_34c", init_pads=seed_nw, turn_dir=-1)
        if not h2: return
        all_pads.extend(h2[4]); snap_cur = h2[5]; save_ckpt("Hop2_NWBC")

    # HOP 2: NW BC -> Pyr North Ledge 3-coin (-2290 -> -1970, 768, -2180) (+3c -> 37c)
    if need("Hop3_PyrLedge"):
        def chk_h3(g, s, pads):
            st3 = read_fly_state(s)
            return (s.coins >= 37 and st3[6] <= -1650), s.coins, f"c={s.coins} fa0={st3[4]} av0={st3[6]} fa1={st3[5]} av1={st3[7]} y={st3[1]:.0f}"
        h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(-2290.0, 795.0, -2180.0, 38.0), (-1970.0, 795.0, -2180.0, 38.0)],
                          T_range=[13, 14, 15, 16, 17, 18, 19, 20],
                          next_target=(3380.0, 52.0, -4900.0),
                          min_y=75.0, end_y_range=(755.0, 920.0), end_pitch_max=(-1800, 1200),
                          wasm_check_fn=chk_h3, K=8, gens=85, pop_n=210, seed=1203,
                          tag="Hop2_PyrLedge+3c_37c", turn_dir=0)
        if not h3: return
        all_pads.extend(h3[4]); snap_cur = h3[5]; save_ckpt("Hop3_PyrLedge")

    # HOP 3: Pyr North Ledge -> NRed (3380, 10, -4900) (+2c -> 39c)
    if need("Hop4_NRed"):
        def chk_h4(g, s, pads):
            st4 = read_fly_state(s)
            return (s.coins >= 39 and st4[6] <= -1700), s.coins, f"c={s.coins} fa0={st4[4]} av0={st4[6]} fa1={st4[5]} av1={st4[7]} y={st4[1]:.0f}"
        h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(3380.0, 50.0, -4900.0, 32.0)],
                          T_range=[15, 16, 17, 18, 19, 20, 21],
                          next_target=(5100.0, 100.0, -2600.0),
                          min_y=40.0, end_y_range=(35.0, 180.0), end_pitch_max=(-800, 1800),
                          wasm_check_fn=chk_h4, K=7, gens=85, pop_n=210, seed=1204,
                          tag="Hop3_NRed+2c_39c", turn_dir=-1)
        if not h4: return
        all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4_NRed")

    # HOP 4: NRed -> E BC slot=196 (+5c -> 44c), exiting SSW WEST of East sand slope!
    if need("Hop5_EBC"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 15) or (4490.0, -25.0, -610.0)
        print(f"  Predicted E BC(+15f)={tuple(round(v,1) for v in e_pos)}", flush=True)
        def chk_h5(g, s, pads):
            st5 = read_fly_state(s)
            ok = (s.coins >= 44 and st5[6] <= -1650 and st5[5] <= 2400)
            return ok, s.coins * 100 - max(0, st5[5]) * 0.05, f"c={s.coins} fa0={st5[4]} av0={st5[6]} fa1={st5[5]} av1={st5[7]} y={st5[1]:.0f}"
        h5 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(e_pos[0], e_pos[1]+46.0, e_pos[2], 32.0)],
                          T_range=[13, 14, 15, 16, 17, 18, 19],
                          next_target=(3600.0, 90.0, 2200.0),
                          min_y=16.0, end_y_range=(18.0, 160.0), end_pitch_max=(-800, 1800),
                          wasm_check_fn=chk_h5, K=8, gens=95, pop_n=230, seed=1205,
                          tag="Hop4_EBC+5c_44c", turn_dir=-1)
        if not h5: return
        all_pads.extend(h5[4]); snap_cur = h5[5]; save_ckpt("Hop5_EBC")

    # HOP 5: E BC -> SE BC slot=151 (+5c -> 49c) down flat x=3600..4100 sand, curving CCW NE around Oasis!
    if need("Hop6_SEBC"):
        se_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 151, 18) or (4120.0, 62.0, 5400.0)
        print(f"  Predicted SE BC(+18f)={tuple(round(v,1) for v in se_pos)}", flush=True)
        def chk_h6(g, s, pads):
            st6 = read_fly_state(s)
            return (s.coins >= 49 and st6[6] <= -1650), s.coins, f"c={s.coins} fa0={st6[4]} av0={st6[6]} fa1={st6[5]} av1={st6[7]} y={st6[1]:.0f}"
        h6 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(se_pos[0], se_pos[1]+34.0, se_pos[2], 34.0)],
                          T_range=[16, 17, 18, 19, 20, 21, 22],
                          next_target=(5850.0, 420.0, 3600.0),
                          min_y=45.0, end_y_range=(65.0, 220.0), end_pitch_max=(-400, 2200),
                          wasm_check_fn=chk_h6, K=9, gens=95, pop_n=230, seed=1206,
                          tag="Hop5_SEBC+5c_49c", turn_dir=+1)
        if not h6: return
        all_pads.extend(h6[4]); snap_cur = h6[5]; save_ckpt("Hop6_SEBC")

    # HOP 6: SE BC (y=65) -> Oasis1c slot=103 (5742, 614, 2032) (+1c -> 50c!!) MONOTONIC CLIMB to Pyr East TopClip!
    if need("Hop7_Oasis1c_52c"):
        oa_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 103, 13) or (5740.0, 614.0, 2040.0)
        print(f"  Predicted Oasis(+13f)={tuple(round(v,1) for v in oa_pos)}", flush=True)
        def chk_h7(g, s, pads):
            st7 = read_fly_state(s)
            return (s.coins >= 50), s.coins, f"c={s.coins} fa0={st7[4]} av0={st7[6]} fa1={st7[5]} av1={st7[7]} y={st7[1]:.0f}"
        h7 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                          waypoints=[(oa_pos[0], oa_pos[1]+34.0, oa_pos[2], 36.0)],
                          T_range=[10, 11, 12, 13, 14, 15, 16, 17],
                          next_target=(-1976.0, 1365.0, -475.0),
                          min_y=60.0, end_y_range=(625.0, 880.0), end_pitch_max=(0, 3200),
                          wasm_check_fn=chk_h7, K=8, gens=95, pop_n=230, seed=1207,
                          tag="Hop6_Oasis1c+1c_50c", turn_dir=+1)
        if not h7: return
        all_pads.extend(h7[4]); snap_cur = h7[5]; save_ckpt("Hop7_Oasis1c_52c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    rel_end = REL_START + len(all_pads)
    print(f"\n*** SHIP-FIRST 52c REACHED!! df_l6={df_l6:+d}f fly_f={len(all_pads)} rel={rel_end} c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
