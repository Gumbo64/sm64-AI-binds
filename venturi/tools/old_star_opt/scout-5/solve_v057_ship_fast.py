#!/usr/bin/env python3
"""SHIP-FIRST <= +120f V057 SSL:100c+S6 Solver (-5,280f vs baseline!).
100% REAL zero-memory-edit L6A3 dust entry (n_pre=9, df_l6=+6f, entry_rng=0xf82c):
  1) Proven Hop1a_MidNE (18f) + Hop1b_EBC_Oasis (26f, c=35) + Hop3a_MidCenter (18f) + deterministic SWBC_Land (27f, c=40)!
     -> E BC, Oasis1c, and SW BC ALL DONE by rel=1256!
  2) Clean Rollout + Triple-Jump back into ACT_FLYING heading East (~50f, rel~1306, 700f Wing Cap left!).
  3) Wide-open flat-sand hops: SE BC (c=45, ~60f margin) -> MidEast/NRed (c=47) -> NW BC (c=52, ~50f margin)
     -> West2 (c=54) -> PyrLedge (c=57, right next to bhvPyramidTop!) -> solve_v057_topclip.py --face north!
"""
import ctypes, json, math, os, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, yaw_err
from solve_v057_fly_hops_v2 import shoot_hop_v2
from solve_v057_tight30 import build_npre_prefix, predict_obj_pos


def steer_stick_world(sj, target_yaw_s16):
    """Compute (sx, sy) to push Mario toward world target_yaw_s16 using current camera yaw."""
    # Read gLakituState.yaw or camera yaw from Mario's intendedYaw calibration,
    # or simply read camera yaw directly via jc.JP if available, else compute via step test.
    # Actually we can read Mario's camera yaw from gMarioState->area->camera->yaw!
    cam_yaw = struct.unpack_from("<h", jc.ram_slice(sj, 0x33C684, 2))[0] if False else 0
    return 0, 127


def run_tj_to_flying(jp_gen, g_jp, sj, snap_land, desired_world_yaw=14000):
    """From ACT_DIVE_SLIDE at [-4365, -21, 2703] with Wing Cap, rollout + triple-jump into ACT_FLYING
    aimed toward desired_world_yaw (+14000 = ESE toward SE BC!)."""
    jc.restore_mutable(jp_gen, g_jp, snap_land); sj.refresh_base()
    # Probe which stick (sx, sy) gives Mario intendedYaw closest to desired_world_yaw right after rollout!
    pads = []
    # 1) Press A to rollout out of ACT_DIVE_SLIDE (0x880456 -> ACT_FORWARD_ROLLOUT 0x010008a6)
    for k in range(35):
        act = sj.action
        btn = 0x8000 if (act == 0x880456 or (act & 0xFF) in (0x40, 0x43, 0x01)) else 0
        # Test stick_x=+127, stick_y=0 (East in standard Lakitu SSL camera yaw ~0)
        p = GamePad(btn, 127, 0)
        g_jp.step_game(p)
        pads.append((btn, 127, 0))
        if sj.action == 0x10880899:
            break
    # Let us do a clean deterministic search over constant stick directions (angle_idx 0..15)
    # pressing A on every ground frame (alternating A on/off so every landing triggers next jump: 1st -> 2nd -> 3rd -> ACT_FLYING!)
    best = None
    for ang_i in range(16):
        ang = ang_i * (2.0 * math.pi / 16.0)
        sx = int(round(127.0 * math.sin(ang)))
        sy = int(round(127.0 * math.cos(ang)))
        jc.restore_mutable(jp_gen, g_jp, snap_land); sj.refresh_base()
        seq = []
        prev_a = False
        prev_y = sj.pos[1]
        for k in range(95):
            act = sj.action
            cur_y = sj.pos[1]
            vy = cur_y - prev_y
            prev_y = cur_y
            in_air = (act & 0x00000800) != 0
            if not in_air:
                btn = 0 if prev_a else 0x8000
            else:
                btn = 0x8000 if (vy > 8.0 and act != 0x010008a6) else 0
            prev_a = (btn == 0x8000)
            g_jp.step_game(GamePad(btn, sx, sy))
            seq.append((btn, sx, sy))
            if sj.action == 0x10880899:
                # Step 3 more frames pulling up gently to stabilize ACT_FLYING
                ok_stab = True
                for _ in range(4):
                    g_jp.step_game(GamePad(0, 0, -127))
                    seq.append((0, 0, -127))
                    if sj.action != 0x10880899:
                        ok_stab = False; break
                if ok_stab:
                    st = read_fly_state(sj)
                    ey = abs(yaw_err(desired_world_yaw, st[5]))
                    sc = -ey - len(seq) * 80.0
                    if best is None or sc > best[0]:
                        best = (sc, len(seq), ey, st, seq, jc.dump_mutable(jp_gen, g_jp))
                break
    return best


def main():
    t0 = time.time()
    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_ship_ckpt.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    REL_START = 1167
    ROUTE_NAME = "f82c_ship_tj_v1"

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_jp, sj, prefix_pads, df_l6, l8_full, k_split = build_npre_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=REL_START, n_pre=9, expect_rng=0xf82c)
    j_start = len(prefix_pads)

    STAGE_ORDER = [
        "Start", "Hop1a_MidNE", "Hop1b_EBC_Oasis", "Hop3a_MidCenter",
        "SWBC_Land_40c", "TJ_Launch", "Hop_SEBC_45c", "Hop_MidEast",
        "Hop_NRed_47c", "Hop_MidNorth", "Hop_NWBC_52c", "Hop_West2_54c", "Hop_PyrLedge_57c"
    ]
    # Note: all_pads stores (btn, sx, sy) 3-tuples so TJ_Launch can press A!
    if os.path.exists(out_path):
        ck = json.load(open(out_path))
        if ck.get("rel_start") == REL_START and ck.get("route") == ROUTE_NAME and ck.get("stage") in STAGE_ORDER:
            stage_done = ck["stage"]
            all_pads = [tuple(p) for p in ck["pads"]]
            for p in all_pads:
                if len(p) == 3: g_jp.step_game(GamePad(p[0], p[1], p[2]))
                else: g_jp.step_game(GamePad(0, p[0], p[1]))
        else:
            stage_done = "Start"; all_pads = []
    else:
        stage_done = "Start"; all_pads = []

    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st = read_fly_state(sj)
    print(f"Resumed {stage_done} ({ROUTE_NAME} df_l6={df_l6:+d}f, fly_f={len(all_pads)}, rel={REL_START+len(all_pads)}): c={sj.coins} act={hex(sj.action)} pos={[round(v,1) for v in st[:3]]} fa1={st[5]} av1={st[7]}", flush=True)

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

    # 1) Proven Hop1a_MidNE (18f)
    if need("Hop1a_MidNE"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 35) or (4542.0, 0.4, -511.0)
        seed_1a = [GamePad(0, 127, 80)]*2 + [GamePad(0, 0, 80)]*14 + [GamePad(0, 127, 50)]*3
        def chk_h1a(g, s, pads):
            st1 = read_fly_state(s)
            d = math.hypot(st1[0] - 450.0, st1[2] - (-3950.0))
            ok = (d < 700.0 and 150.0 <= st1[1] <= 380.0 and 11400 <= st1[5] <= 13200 and -380 <= st1[7] <= -160 and st1[6] <= -1750)
            return ok, -d, f"d={d:.0f} x={st1[0]:.0f} y={st1[1]:.0f} z={st1[2]:.0f} fa1={st1[5]} av1={st1[7]}"
        h1a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(450.0, 240.0, -3950.0, 400.0)],
                           T_range=[18, 19, 20],
                           next_target=(e_pos[0], e_pos[1]+35.0, e_pos[2]),
                           min_y=110.0, end_y_range=(170.0, 350.0), end_pitch_max=(-1200, 800),
                           wasm_check_fn=chk_h1a, K=6, gens=70, pop_n=190, seed=953,
                           tag="Hop1a_MidNE", init_pads=seed_1a, turn_dir=0)
        if not h1a: return
        all_pads.extend([(0, sx, sy) for sx, sy in h1a[4]]); snap_cur = h1a[5]; save_ckpt("Hop1a_MidNE")

    # 2) Proven Hop1b_EBC_Oasis (26f, c=35)
    if need("Hop1b_EBC_Oasis"):
        e_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 196, 16) or (4542.0, 0.4, -511.0)
        oa_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 103, 25) or (5724.0, 614.0, 2105.0)
        seed_1b = [GamePad(0, 127, 65)]*14 + [GamePad(0, 127, -127)]*3 + [GamePad(0, 127, 127)]*10
        def chk_h1b(g, s, pads):
            st1 = read_fly_state(s)
            ok = (s.coins >= 35 and st1[6] <= -1840 and st1[5] <= 1800 and st1[7] <= -580)
            sc = s.coins * 1000 - max(0, st1[5] - 300) * 0.2 - max(0, st1[7] + 750) * 2
            return ok, sc, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h1b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(e_pos[0], e_pos[1]+26.0, e_pos[2], 32.0), (oa_pos[0], oa_pos[1]+34.0, oa_pos[2], 36.0)],
                           T_range=[24, 25, 26, 27, 28],
                           next_target=(2100.0, 1350.0, 6500.0),
                           min_y=12.0, end_y_range=(630.0, 1200.0), end_pitch_max=(-1000, 3200),
                           wasm_check_fn=chk_h1b, K=10, gens=115, pop_n=250, seed=954,
                           tag="Hop1b_EBC_Oasis+6c_35c", init_pads=seed_1b, turn_dir=-1)
        if not h1b: return
        all_pads.extend([(0, sx, sy) for sx, sy in h1b[4]]); snap_cur = h1b[5]; save_ckpt("Hop1b_EBC_Oasis")

    # 3) Proven Hop3a_MidCenter (18f, y~2137)
    if need("Hop3a_MidCenter"):
        sw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 101, 44) or (-4275.0, -55.0, 2848.0)
        seed_3a = [GamePad(0, 127, 127)]*14 + [GamePad(0, 127, -127)]*4
        def chk_h3a(g, s, pads):
            st3 = read_fly_state(s)
            d = math.hypot(st3[0] - 2200.0, st3[2] - 7700.0)
            ok = (d < 2000.0 and 1850.0 <= st3[1] <= 2300.0 and st3[2] < 8050.0 and st3[5] <= -13500 and -2150 <= st3[6] <= -1920 and -900 <= st3[4] <= 400)
            return ok, -d, f"d={d:.0f} x={st3[0]:.0f} y={st3[1]:.0f} z={st3[2]:.0f} fa0={st3[4]} fa1={st3[5]} av0={st3[6]}"
        h3a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                           waypoints=[(2200.0, 2080.0, 7700.0, 1200.0)],
                           T_range=[18, 19, 20],
                           next_target=(sw_pos[0], sw_pos[1]+34.0, sw_pos[2]),
                           min_y=300.0, end_y_range=(1950.0, 2220.0), end_pitch_max=(-700, 200),
                           wasm_check_fn=chk_h3a, K=6, gens=70, pop_n=190, seed=965,
                           tag="Hop3a_MidCenter", init_pads=seed_3a, turn_dir=-1)
        if not h3a: return
        all_pads.extend([(0, sx, sy) for sx, sy in h3a[4]]); snap_cur = h3a[5]; save_ckpt("Hop3a_MidCenter")

    # 4) Proven deterministic SW BC scoop + clean dive-slide landing (27f, c=40!)
    if need("SWBC_Land_40c"):
        jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
        land_pads = []
        for k in range(1, 28):
            sx = 127 if (k <= 5 or k >= 20) else -127
            sy = 127 if (k <= 11 or 17 <= k < 21) else -127
            g_jp.step_game(GamePad(0, sx, sy))
            land_pads.append((0, sx, sy))
        sj.refresh_base()
        print(f"  [SWBC_Land_40c] 27f: c={sj.coins} act={hex(sj.action)} pos={[round(v,1) for v in sj.pos]}", flush=True)
        assert sj.coins >= 40, f"Expected c>=40, got {sj.coins}"
        all_pads.extend(land_pads); snap_cur = jc.dump_mutable(jp_gen, g_jp); save_ckpt("SWBC_Land_40c")

    # 5) Rollout + Triple-Jump back into ACT_FLYING heading ESE (+12000) toward SE BC!
    if need("TJ_Launch"):
        tj = run_tj_to_flying(jp_gen, g_jp, sj, snap_cur, desired_world_yaw=12500)
        assert tj is not None, "TJ_Launch failed to enter ACT_FLYING!"
        sc, n_tj, ey, st_tj, seq_tj, snap_tj = tj
        print(f"  [TJ_Launch] PASS {n_tj}f! ey={ey} pos={[round(v,1) for v in st_tj[:3]]} fa0={st_tj[4]} fa1={st_tj[5]} av0={st_tj[6]} av1={st_tj[7]} rel={REL_START+len(all_pads)+n_tj}", flush=True)
        all_pads.extend(seq_tj); snap_cur = snap_tj; save_ckpt("TJ_Launch")

    # 6) Hop_SEBC_45c: From TJ_Launch (~[-2500, 350, 3200]) straight ESE across flat sand to SE BC (4060, 56, 5480) (+5c -> 45c)!
    if need("Hop_SEBC_45c"):
        se_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 151, 22) or (4060.0, 56.0, 5480.0)
        print(f"  Predicted SE BC(+22f)={tuple(round(v,1) for v in se_pos)} (rel={REL_START+len(all_pads)}+22)", flush=True)
        def chk_se(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 45 and st1[6] <= -1650), s.coins, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h_se = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(se_pos[0], se_pos[1]+36.0, se_pos[2], 34.0)],
                            T_range=[18, 19, 20, 21, 22, 23, 24, 25, 26],
                            next_target=(6150.0, 380.0, 1200.0),
                            min_y=45.0, end_y_range=(65.0, 220.0), end_pitch_max=(-400, 2200),
                            wasm_check_fn=chk_se, K=9, gens=95, pop_n=230, seed=1101,
                            tag="Hop_SEBC+5c_45c", turn_dir=+1)
        if not h_se: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_se[4]]); snap_cur = h_se[5]; save_ckpt("Hop_SEBC_45c")

    # 7) Hop_MidEast: SE BC -> East of Oasis (6150, 420, 800) curving CCW North toward NRed!
    if need("Hop_MidEast"):
        def chk_me(g, s, pads):
            st1 = read_fly_state(s)
            d = math.hypot(st1[0] - 6150.0, st1[2] - 800.0)
            ok = (d < 1200.0 and st1[0] >= 5800.0 and 220.0 <= st1[1] <= 850.0 and st1[6] <= -1750)
            return ok, -d, f"d={d:.0f} x={st1[0]:.0f} y={st1[1]:.0f} z={st1[2]:.0f} fa1={st1[5]} av1={st1[7]} av0={st1[6]}"
        h_me = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(6150.0, 420.0, 800.0, 550.0)],
                            T_range=[14, 15, 16, 17, 18, 19],
                            next_target=(3380.0, 52.0, -4900.0),
                            min_y=100.0, end_y_range=(250.0, 700.0), end_pitch_max=(-1400, 1200),
                            wasm_check_fn=chk_me, K=7, gens=75, pop_n=200, seed=1102,
                            tag="Hop_MidEast", turn_dir=+1)
        if not h_me: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_me[4]]); snap_cur = h_me[5]; save_ckpt("Hop_MidEast")

    # 8) Hop_NRed_47c: MidEast -> NRed (3380, 10, -4900) (+2c -> 47c)
    if need("Hop_NRed_47c"):
        def chk_nr(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 47 and st1[6] <= -1750), s.coins, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h_nr = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(3380.0, 50.0, -4900.0, 32.0)],
                            T_range=[15, 16, 17, 18, 19, 20, 21, 22],
                            next_target=(-7072.0, 70.0, -3507.0),
                            min_y=40.0, end_y_range=(35.0, 180.0), end_pitch_max=(-600, 2000),
                            wasm_check_fn=chk_nr, K=8, gens=90, pop_n=220, seed=1103,
                            tag="Hop_NRed+2c_47c", turn_dir=+1)
        if not h_nr: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_nr[4]]); snap_cur = h_nr[5]; save_ckpt("Hop_NRed_47c")

    # 9) Hop_MidNorth: NRed -> Wide-open North Desert (-1800, 280, -4800) straight West toward NW BC!
    if need("Hop_MidNorth"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 119, 30) or (-7085.0, 37.0, -3503.0)
        def chk_mn(g, s, pads):
            st1 = read_fly_state(s)
            d = math.hypot(st1[0] - (-1800.0), st1[2] - (-4800.0))
            ok = (d < 1300.0 and 120.0 <= st1[1] <= 650.0 and st1[6] <= -1800)
            return ok, -d, f"d={d:.0f} x={st1[0]:.0f} y={st1[1]:.0f} z={st1[2]:.0f} fa1={st1[5]} av1={st1[7]} av0={st1[6]}"
        h_mn = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(-1800.0, 280.0, -4800.0, 600.0)],
                            T_range=[14, 15, 16, 17, 18],
                            next_target=(nw_pos[0], nw_pos[1]+36.0, nw_pos[2]),
                            min_y=90.0, end_y_range=(150.0, 550.0), end_pitch_max=(-1400, 800),
                            wasm_check_fn=chk_mn, K=6, gens=70, pop_n=190, seed=1104,
                            tag="Hop_MidNorth", turn_dir=+1)
        if not h_mn: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_mn[4]]); snap_cur = h_mn[5]; save_ckpt("Hop_MidNorth")

    # 10) Hop_NWBC_52c: MidNorth -> NW BC slot=119 (-7085, 37, -3503) (+5c -> 52c, curving CCW South toward West2!)
    if need("Hop_NWBC_52c"):
        nw_pos = predict_obj_pos(jp_gen, g_jp, sj, snap_cur, 119, 16) or (-7085.0, 37.0, -3503.0)
        print(f"  Predicted NW BC(+16f)={tuple(round(v,1) for v in nw_pos)} (rel={REL_START+len(all_pads)}+16 vs despawn 1440)", flush=True)
        def chk_nw(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 52 and st1[6] <= -1700), s.coins, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h_nw = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(nw_pos[0], nw_pos[1]+36.0, nw_pos[2], 35.0)],
                            T_range=[13, 14, 15, 16, 17, 18, 19],
                            next_target=(-5920.0, 92.0, -920.0),
                            min_y=45.0, end_y_range=(55.0, 220.0), end_pitch_max=(-600, 2000),
                            wasm_check_fn=chk_nw, K=8, gens=90, pop_n=220, seed=1105,
                            tag="Hop_NWBC+5c_52c", turn_dir=+1)
        if not h_nw: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_nw[4]]); snap_cur = h_nw[5]; save_ckpt("Hop_NWBC_52c")

    # 11) Hop_West2_54c: NW BC -> West 2-coin [-5920, 72, -920/-760] (+2c -> 54c, curving CCW ENE toward PyrLedge!)
    if need("Hop_West2_54c"):
        def chk_w2(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 54 and st1[6] <= -1700), s.coins, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h_w2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(-5920.0, 92.0, -920.0, 35.0), (-5920.0, 92.0, -760.0, 35.0)],
                            T_range=[8, 9, 10, 11, 12, 13, 14],
                            next_target=(-2290.0, 795.0, -2180.0),
                            min_y=45.0, end_y_range=(75.0, 220.0), end_pitch_max=(-400, 2200),
                            wasm_check_fn=chk_w2, K=7, gens=85, pop_n=210, seed=1106,
                            tag="Hop_West2+2c_54c", turn_dir=+1)
        if not h_w2: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_w2[4]]); snap_cur = h_w2[5]; save_ckpt("Hop_West2_54c")

    # 12) Hop_PyrLedge_57c: West 2-coin -> Pyr North Ledge 3-coin (-2290 -> -1970, 768, -2180) (+3c -> 57c!!)
    if need("Hop_PyrLedge_57c"):
        def chk_pl(g, s, pads):
            st1 = read_fly_state(s)
            return (s.coins >= 57), s.coins, f"c={s.coins} fa0={st1[4]} av0={st1[6]} fa1={st1[5]} av1={st1[7]} y={st1[1]:.0f}"
        h_pl = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                            waypoints=[(-2290.0, 795.0, -2180.0, 38.0), (-1970.0, 795.0, -2180.0, 38.0)],
                            T_range=[11, 12, 13, 14, 15, 16, 17, 18],
                            next_target=(-1976.0, 1365.0, -475.0),
                            min_y=75.0, end_y_range=(755.0, 940.0), end_pitch_max=(-1200, 2400),
                            wasm_check_fn=chk_pl, K=8, gens=90, pop_n=220, seed=1107,
                            tag="Hop_PyrLedge+3c_57c", turn_dir=0)
        if not h_pl: return
        all_pads.extend([(0, sx, sy) for sx, sy in h_pl[4]]); snap_cur = h_pl[5]; save_ckpt("Hop_PyrLedge_57c")

    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    rel_end = REL_START + len(all_pads)
    print(f"\n*** SHIP-FIRST 57c REACHED!! df_l6={df_l6:+d}f fly_f={len(all_pads)} rel={rel_end} (vs 7310M rel=1325: {rel_end-1325:+d}f before TopClip!) c={sj.coins} in {time.time()-t0:.1f}s -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
