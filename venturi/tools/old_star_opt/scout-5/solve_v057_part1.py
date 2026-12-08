#!/usr/bin/env python3
"""Pure-clockwise V057 ACT_FLYING shooting solver (Hops 1 -> 5b: 28c -> 45c + SW BC & NW BC alive forever!).

Uses task-1087's proven Hop1 (T=44f, SW Pokey kill) + Hop2a (T=12f, [-5920,72,-760/-920] +2c -> 30c, SW BC spawned!):
  Hop 1:  rel=1175 -> SW Pokey Head kill [-5372, 540, 3090] (T=44f, proven!)
  Hop 2a: -> [-5920, 72, -760/-920] (+2c -> 30c, SW BC spawned!, T=12f, proven!)
  Hop 3:  -> 3 Pyramid North Ledge coins [-2290/-2130/-1970, 768, -2180] (+3c -> 33c)
  Hop 4:  -> North Red Coin [3380, 10, -4900] (+2c -> 35c)
  Hop 5a: -> E Blue Coin slot=196 (+5c -> 40c)
  Hop 5b: -> SE Blue Coin slot=137 (+5c -> 45c)
Saves incremental checkpoint -> runs/old_star_opt/scout-5/v057_ckpt_45c.json!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, find_sw_pokey_head, find_sw_blue_coin, yaw_err, decode_knots
from solve_v057_fly_hops_v2 import shoot_hop_v2

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 72197: # rel=1175
        sess.step_once()
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    j_start = len(sess.jp_pads)
    print(f"Start rel=1175 (j={j_start}): c={sj.coins} pos={[round(v,1) for v in sj.pos]}", flush=True)

    all_pads = []
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_ckpt_45c.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    def save_ckpt(stage_name):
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

    # HOP 1 (proven exact seed=11 from task-1087 -> T=44f!)
    def chk_h1(g, s, pads):
        hd = find_sw_pokey_head(s)
        bc = find_sw_blue_coin(s)
        hit = (hd is not None and hd[2] == 101) or (bc is not None)
        st = read_fly_state(s)
        north_ok = (st[5] < -23500 or st[5] > 23500) and (st[0] > -6800.0) and (-1650 <= st[4] <= -700) and (st[6] > -2250)
        return (hit and north_ok), (1 if hit else 0), f"c={s.coins} fa0={st[4]} av0={st[6]} fa1={st[5]} x={st[0]:.0f}"
    h1 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(-2000.0, 480.0, 4800.0, 600.0), (-5372.0, 540.0, 3090.0, 60.0)],
                      T_range=[41, 42, 43, 44, 45],
                      next_target=(-5920.0, 85.0, -760.0),
                      min_y=150.0, end_y_range=(360.0, 520.0), end_pitch_max=(-1450, -900),
                      wasm_check_fn=chk_h1, K=7, gens=65, pop_n=180, seed=11,
                      tag="Hop1_SWKill")
    if not h1: return
    all_pads.extend(h1[4]); snap_cur = h1[5]; save_ckpt("Hop1")

    # HOP 2a: [-5920, 72, -760/-920] (+2c -> 30c), pointing NE straight toward Pyramid North Ledge!
    def chk_h2a(g, s, pads):
        return (s.coins >= 30), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)}"
    h2a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                       waypoints=[(-5920.0, 95.0, -760.0, 60.0), (-5920.0, 95.0, -920.0, 60.0)],
                       T_range=[11, 12, 13],
                       next_target=(-2290.0, 800.0, -2180.0),
                       min_y=75.0, end_y_range=(75.0, 240.0),
                       wasm_check_fn=chk_h2a, K=4, gens=55, pop_n=160, seed=21,
                       tag="Hop2a_Line+2c")
    if not h2a: return
    all_pads.extend(h2a[4]); snap_cur = h2a[5]; save_ckpt("Hop2a")

    # HOP 3: 3 Pyramid North Ledge coins [-2290, -2130, -1970, 768, -2180] (+3c -> 33c)!
    def chk_h3(g, s, pads):
        return (s.coins >= 33), s.coins, f"c={s.coins}"
    h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(-2290.0, 800.0, -2180.0, 55.0), (-1970.0, 800.0, -2180.0, 55.0)],
                      T_range=[10, 11, 12, 13, 14, 15, 16],
                      next_target=(3380.0, 50.0, -4900.0),
                      min_y=90.0, end_y_range=(750.0, 1050.0),
                      wasm_check_fn=chk_h3, K=5, gens=60, pop_n=170, seed=33, tag="Hop3_PyrLedge+3c")
    if not h3: return
    all_pads.extend(h3[4]); snap_cur = h3[5]; save_ckpt("Hop3")

    # HOP 4: North Red Coin [3380, 10, -4900] (+2c -> 35c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    def chk_h4(g, s, pads):
        return (s.coins >= 35), s.coins, f"c={s.coins}"
    h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(3380.0, 45.0, -4900.0, 70.0)],
                      T_range=[16, 17, 18, 19, 20, 22, 24],
                      next_target=(e_pos[0], e_pos[1]+45.0, e_pos[2]),
                      min_y=120.0, end_y_range=(50.0, 340.0),
                      wasm_check_fn=chk_h4, K=5, gens=55, pop_n=160, seed=44, tag="Hop4_NRed+2c")
    if not h4: return
    all_pads.extend(h4[4]); snap_cur = h4[5]; save_ckpt("Hop4")

    # HOP 5a: E Blue Coin slot=196 (+5c -> 40c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    print(f"  Live E BC={tuple(round(v,1) for v in e_pos)} SE BC={tuple(round(v,1) for v in se_pos)} SW BC={find_sw_blue_coin(sj)}", flush=True)
    def chk_h5a(g, s, pads):
        return (s.coins >= 40), s.coins, f"c={s.coins}"
    h5a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                       waypoints=[(e_pos[0], e_pos[1]+45.0, e_pos[2]+30.0, 65.0)],
                       T_range=[16, 17, 18, 19, 20, 22, 24],
                       next_target=(se_pos[0], se_pos[1]+45.0, se_pos[2]),
                       min_y=180.0, end_y_range=(155.0, 380.0),
                       wasm_check_fn=chk_h5a, K=5, gens=55, pop_n=160, seed=51, tag="Hop5a_E+5c")
    if not h5a: return
    all_pads.extend(h5a[4]); snap_cur = h5a[5]; save_ckpt("Hop5a")

    # HOP 5b: SE Blue Coin slot=137 (+5c -> 45c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    def chk_h5b(g, s, pads):
        return (s.coins >= 45), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)} nw_bc={get_obj_pos(s,153)}"
    h5b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                       waypoints=[(se_pos[0], se_pos[1]+45.0, se_pos[2]-20.0, 65.0)],
                       T_range=[10, 11, 12, 13, 14, 15, 16],
                       next_target=(-7450.0, 45.0, 7560.0),
                       min_y=110.0, end_y_range=(45.0, 260.0),
                       wasm_check_fn=chk_h5b, K=4, gens=55, pop_n=160, seed=52, tag="Hop5b_SE+5c")
    if not h5b: return
    all_pads.extend(h5b[4]); snap_cur = h5b[5]; save_ckpt("Hop5b")

    print(f"\n*** HOPS 1-5b COMPLETE in {time.time()-t0:.1f}s! fly_f={len(all_pads)} (rel={1175+len(all_pads)}) c={sj.coins} -> {out_path} ***")

if __name__ == "__main__":
    main()
